"""Local web UI for G2S (zero external dependencies, stdlib http.server)."""

from __future__ import annotations

import html
import json
import os
import shutil
import string
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from g2s.config import WorkLayout, get_default_work_dir
from g2s.db import ManifestDB
from g2s.discover import (
    connect_smb_host,
    discover_synology_targets,
    extract_unc_host,
    is_smb_open,
    list_smb_shares,
    normalize_nas_input,
)
from g2s.exif import ExifToolRunner, find_exiftool
from g2s.stage import stage_media
from g2s.takeout import find_takeout_archives, scan_takeout
from g2s.transfer import transfer_to_nas
from g2s.verify import verify_nas, write_reports

_HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>G2S — Google Photos to Synology</title>
<style>
  :root {
    --bg: #070c18; --card: #111a2e; --panel: #0b1222; --border: #1e2d4a;
    --text: #f1f5f9; --muted: #94a3b8; --accent: #38bdf8; --accent-glow: rgba(56,189,248,0.18);
    --ok: #22c55e; --warn: #f59e0b; --err: #ef4444;
  }
  * { box-sizing: border-box; }
  body { font-family: system-ui, -apple-system, Segoe UI, sans-serif; background: radial-gradient(circle at top center, #111d36 0%, var(--bg) 55%); color: var(--text); margin: 0; padding: 1.75rem 1rem 3rem; line-height: 1.45; min-height: 100vh; }
  .wrap { max-width: 980px; margin: 0 auto; }
  .topbar { display: flex; justify-content: space-between; align-items: flex-start; gap: 1rem; margin-bottom: 1.35rem; flex-wrap: wrap; }
  .brand { display: flex; align-items: center; gap: 0.75rem; }
  .brand-badge { width: 40px; height: 40px; border-radius: 11px; background: linear-gradient(135deg, #38bdf8, #2563eb); color: #fff; font-weight: 800; font-size: 0.95rem; display: flex; align-items: center; justify-content: center; box-shadow: 0 6px 18px rgba(56,189,248,0.25); flex-shrink: 0; }
  h1 { margin: 0; font-size: 1.5rem; letter-spacing: -0.02em; }
  .sub { color: var(--muted); font-size: 0.88rem; margin-top: 0.15rem; }
  .status-pill { display: inline-flex; align-items: center; gap: 0.45rem; padding: 0.38rem 0.85rem; border-radius: 999px; font-size: 0.8rem; font-weight: 600; background: var(--card); border: 1px solid var(--border); color: var(--muted); }
  .status-pill.working { border-color: var(--accent); color: var(--accent); background: var(--accent-glow); }
  .status-pill.done { border-color: rgba(34,197,94,0.5); color: var(--ok); background: rgba(34,197,94,0.12); }
  @keyframes pulse { 0%,100% { opacity: 1; } 50% { opacity: 0.35; } }
  .pulse-dot { width: 8px; height: 8px; border-radius: 50%; background: currentColor; }
  .status-pill.working .pulse-dot { animation: pulse 1.2s infinite ease-in-out; }
  .card { background: var(--card); border-radius: 14px; padding: 1.25rem 1.4rem; margin-bottom: 1rem; border: 1px solid var(--border); box-shadow: 0 8px 24px rgba(0,0,0,0.22); }
  .card-head { display: flex; justify-content: space-between; align-items: center; gap: 0.75rem; margin-bottom: 0.85rem; }
  .card h2 { margin: 0; font-size: 1.02rem; font-weight: 600; display: flex; align-items: center; gap: 0.5rem; }
  .step { display: flex; justify-content: space-between; align-items: center; gap: 1rem; padding: 0.8rem 0.95rem; background: var(--panel); border: 1px solid var(--border); border-left: 3px solid var(--warn); border-radius: 10px; margin-bottom: 0.6rem; flex-wrap: wrap; transition: border-color 0.2s, background 0.2s; }
  .step.ok { border-left-color: var(--ok); }
  .step:hover { border-color: #2d4268; }
  .step.ok:hover { border-left-color: var(--ok); }
  .step:last-child { margin-bottom: 0; }
  .step-info { flex: 1; min-width: 240px; }
  .step-title { font-weight: 600; font-size: 0.92rem; display: flex; align-items: center; gap: 0.5rem; }
  .step-desc { color: var(--muted); font-size: 0.82rem; margin-top: 0.2rem; }
  .summary-strip { display: none; gap: 0.6rem; flex-wrap: wrap; padding: 0.55rem 0.75rem; background: var(--panel); border: 1px solid var(--border); border-radius: 10px; font-size: 0.8rem; color: var(--muted); }
  .summary-item { display: inline-flex; align-items: center; gap: 0.35rem; }
  .dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; background: var(--warn); flex-shrink: 0; box-shadow: 0 0 8px rgba(245,158,11,0.4); }
  .dot.ok { background: var(--ok); box-shadow: 0 0 8px rgba(34,197,94,0.45); }
  .row { display: grid; grid-template-columns: 1fr 1fr; gap: 0.9rem; margin-top: 0.85rem; }
  @media (max-width: 680px) { .row { grid-template-columns: 1fr; } }
  label { display: block; font-size: 0.8rem; color: var(--muted); margin-bottom: 0.3rem; font-weight: 500; }
  .input-group { display: flex; gap: 0.45rem; align-items: center; }
  input[type="text"], input[type="password"], input:not([type]) { width: 100%; padding: 0.55rem 0.75rem; border-radius: 8px; border: 1px solid #334155; background: var(--panel); color: var(--text); font-family: ui-monospace, monospace; font-size: 0.84rem; transition: border-color 0.15s; }
  input:focus { outline: none; border-color: var(--accent); }
  .stats { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 0.55rem; }
  @media (max-width: 780px) { .stats { grid-template-columns: repeat(auto-fit, minmax(115px, 1fr)); } }
  .stat { background: var(--panel); padding: 0.7rem 0.8rem; border-radius: 10px; border: 1px solid var(--border); transition: border-color 0.15s, transform 0.15s; }
  .stat:hover { border-color: #324a73; transform: translateY(-1px); }
  .stat span { font-size: 0.72rem; color: var(--muted); display: block; white-space: nowrap; }
  .stat strong { font-size: 1.24rem; font-variant-numeric: tabular-nums; display: block; margin-top: 0.12rem; }
  .stat small { font-size: 0.7rem; color: var(--muted); display: block; margin-top: 0.1rem; font-variant-numeric: tabular-nums; min-height: 0.9em; }
  button.btn-sm, a.btn-sm { padding: 0.42rem 0.75rem; font-size: 0.8rem; border-radius: 7px; }
  button.btn-ghost, a.btn-ghost { background: rgba(255,255,255,0.04); border: 1px solid var(--border); color: var(--text); }
  button.btn-ghost:hover:not(:disabled), a.btn-ghost:hover { background: rgba(56,189,248,0.1); border-color: rgba(56,189,248,0.45); color: var(--accent); }
  .bar-bg { height: 10px; background: var(--panel); border-radius: 999px; overflow: hidden; margin: 0.45rem 0 0.85rem; border: 1px solid var(--border); }
  .bar-fill { height: 100%; width: 0%; background: linear-gradient(90deg, var(--accent), var(--ok)); transition: width 0.35s ease; border-radius: 999px; position: relative; }
  .bar-fill.working::after { content: ''; position: absolute; inset: 0; background: linear-gradient(90deg, transparent, rgba(255,255,255,0.28), transparent); animation: shimmer 1.4s infinite; }
  @keyframes shimmer { 0% { transform: translateX(-100%); } 100% { transform: translateX(100%); } }
  .perf-bar { display: flex; flex-wrap: wrap; gap: 0.75rem 1.1rem; align-items: center; background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 0.55rem 0.85rem; margin-top: 0.75rem; font-size: 0.82rem; }
  .perf-bar select { background: #131c31; color: var(--text); border: 1px solid #334155; border-radius: 6px; padding: 0.28rem 0.5rem; font-size: 0.8rem; cursor: pointer; }
  .perf-bar label.toggle { display: inline-flex; align-items: center; gap: 0.38rem; margin: 0; cursor: pointer; color: var(--text); font-size: 0.81rem; }
  .stat.clickable { cursor: pointer; transition: border-color 0.15s, transform 0.1s; }
  .stat.clickable:hover { border-color: var(--err); transform: translateY(-1px); }
  .log-controls { display: flex; flex-wrap: wrap; gap: 0.4rem; align-items: center; }
  .log-controls input { width: 150px; padding: 0.25rem 0.5rem; font-size: 0.76rem; border-radius: 6px; }
  .filter-pill { background: #1a2742; color: var(--muted); border: 1px solid var(--border); padding: 0.22rem 0.55rem; border-radius: 999px; font-size: 0.74rem; cursor: pointer; }
  .filter-pill.active { background: rgba(56,189,248,0.14); color: var(--accent); border-color: var(--accent); }
  .issues-table { width: 100%; border-collapse: collapse; font-size: 0.79rem; }
  .issues-table th, .issues-table td { border-bottom: 1px solid var(--border); padding: 0.45rem 0.5rem; text-align: left; word-break: break-word; }
  .issues-table th { color: var(--muted); font-weight: 600; position: sticky; top: 0; background: var(--card); }
  .stages { display: grid; grid-template-columns: repeat(4, 1fr); gap: 0.6rem; margin-top: 0.9rem; }
  @media (max-width: 680px) { .stages { grid-template-columns: repeat(2, 1fr); } }
  .stage-card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 0.65rem 0.75rem; transition: border-color 0.2s, background 0.2s; }
  .stage-card.active { border-color: var(--accent); background: rgba(56,189,248,0.08); box-shadow: 0 0 0 1px rgba(56,189,248,0.15); }
  .stage-card.done { border-color: rgba(34,197,94,0.45); background: rgba(34,197,94,0.07); }
  .stage-head { display: flex; justify-content: space-between; align-items: center; font-size: 0.78rem; font-weight: 600; color: var(--muted); margin-bottom: 0.2rem; gap: 0.35rem; }
  .stage-card.active .stage-head { color: var(--accent); }
  .stage-card.done .stage-head { color: var(--ok); }
  .stage-meta { font-size: 0.75rem; color: var(--muted); font-variant-numeric: tabular-nums; }
  .stage-mini-bg { height: 3px; background: #1a2742; border-radius: 999px; margin-top: 0.45rem; overflow: hidden; }
  .stage-mini-fill { height: 100%; width: 0%; background: var(--accent); transition: width 0.3s ease; }
  .stage-card.done .stage-mini-fill { background: var(--ok); width: 100%; }
  .chip-btn { background: #1a2742; color: var(--text); border: 1px solid #2b3e63; padding: 0.32rem 0.65rem; border-radius: 999px; font-size: 0.78rem; font-weight: 500; }
  .chip-btn:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); background: rgba(56,189,248,0.08); }
  .log-box { background: #040812; padding: 0.8rem 0.9rem; border-radius: 8px; height: 200px; overflow: auto; font-family: ui-monospace, monospace; font-size: 0.79rem; color: #cbd5e1; margin: 0.5rem 0 0; border: 1px solid var(--border); line-height: 1.5; }
  .log-box::-webkit-scrollbar { width: 8px; height: 8px; }
  .log-box::-webkit-scrollbar-thumb { background: #263552; border-radius: 4px; }
  .log-line { white-space: pre-wrap; word-break: break-word; }
  .log-line.err { color: #fca5a5; }
  .log-line.ok { color: #86efac; }
  .log-line.warn { color: #fcd34d; }
  .toast { position: fixed; bottom: 1.25rem; right: 1.25rem; background: #1e293b; color: var(--text); border: 1px solid var(--accent); padding: 0.65rem 1rem; border-radius: 10px; font-size: 0.84rem; box-shadow: 0 12px 28px rgba(0,0,0,0.5); z-index: 2000; opacity: 0; transform: translateY(8px); pointer-events: none; transition: opacity 0.2s, transform 0.2s; }
  .toast.show { opacity: 1; transform: translateY(0); }
  .actions { display: flex; flex-wrap: wrap; gap: 0.55rem; align-items: center; }
  button, a.btn { padding: 0.55rem 0.95rem; border-radius: 8px; border: none; font-weight: 600; cursor: pointer; text-decoration: none; font-size: 0.85rem; display: inline-flex; align-items: center; gap: 0.4rem; white-space: nowrap; transition: background 0.15s, transform 0.1s, opacity 0.15s; }
  button:active:not(:disabled) { transform: translateY(1px); }
  button.primary { background: linear-gradient(135deg, #38bdf8, #0ea5e9); color: #06253b; padding: 0.72rem 1.35rem; font-size: 0.94rem; box-shadow: 0 4px 14px rgba(56,189,248,0.25); }
  button.primary:hover:not(:disabled) { filter: brightness(1.06); }
  button.secondary { background: #22304a; color: var(--text); }
  button.secondary:hover:not(:disabled) { background: #2d3f60; }
  button:disabled { opacity: 0.45; cursor: not-allowed; }
  a.btn-ok { background: var(--ok); color: #052e16; display: none; }
  a.btn-link { background: #22304a; color: var(--text); }
  a.btn-link:hover { background: #2d3f60; }
  .banner-ok { display: none; background: rgba(34,197,94,0.14); border: 1px solid rgba(34,197,94,0.45); color: #bbf7d0; padding: 0.85rem 1rem; border-radius: 10px; margin-bottom: 0.9rem; font-size: 0.92rem; }
  .nas-msg { font-size: 0.82rem; margin-top: 0.35rem; min-height: 1.1em; }
  .ready-pill { font-size: 0.76rem; padding: 0.2rem 0.55rem; border-radius: 999px; background: rgba(34,197,94,0.14); color: var(--ok); border: 1px solid rgba(34,197,94,0.35); display: none; }
  details { margin-top: 0.85rem; }
  summary { cursor: pointer; color: var(--muted); font-size: 0.83rem; user-select: none; }
  pre { background: #040812; padding: 0.8rem 0.9rem; border-radius: 8px; height: 190px; overflow: auto; font-size: 0.79rem; color: #cbd5e1; margin: 0.5rem 0 0; border: 1px solid var(--border); line-height: 1.5; }
  pre::-webkit-scrollbar { width: 8px; height: 8px; }
  pre::-webkit-scrollbar-thumb { background: #263552; border-radius: 4px; }

  /* Modal Dialog */
  .modal-overlay { display: none; position: fixed; inset: 0; background: rgba(0,0,0,0.75); backdrop-filter: blur(3px); z-index: 1000; align-items: center; justify-content: center; padding: 1rem; }
  .modal-overlay.open { display: flex; }
  .modal { background: var(--card); border: 1px solid var(--border); border-radius: 14px; width: 100%; max-width: 650px; display: flex; flex-direction: column; max-height: 85vh; box-shadow: 0 20px 45px rgba(0,0,0,0.65); overflow: hidden; }
  .modal-head { display: flex; justify-content: space-between; align-items: center; padding: 1rem 1.25rem; border-bottom: 1px solid var(--border); }
  .modal-head h3 { margin: 0; font-size: 1.08rem; }
  .btn-close { background: transparent; border: none; color: var(--muted); font-size: 1.4rem; cursor: pointer; padding: 0.2rem 0.5rem; line-height: 1; }
  .btn-close:hover { color: var(--text); }
  .modal-body { padding: 1rem 1.25rem; overflow-y: auto; flex: 1; }
  .modal-foot { padding: 0.85rem 1.25rem; border-top: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center; gap: 0.75rem; background: var(--panel); flex-wrap: wrap; }
  .drive-pill { background: #1e293b; border: 1px solid #334155; padding: 0.3rem 0.65rem; border-radius: 6px; font-size: 0.8rem; cursor: pointer; color: var(--text); font-family: ui-monospace, monospace; }
  .drive-pill:hover, .drive-pill.active { background: #0284c7; border-color: #38bdf8; color: #fff; }
  .fs-list { list-style: none; margin: 0.6rem 0; padding: 0; border: 1px solid var(--border); border-radius: 8px; background: var(--panel); max-height: 260px; overflow-y: auto; }
  .fs-item { padding: 0.55rem 0.8rem; display: flex; align-items: center; gap: 0.5rem; border-bottom: 1px solid #1e293b; cursor: pointer; font-size: 0.86rem; }
  .fs-item:last-child { border-bottom: none; }
  .fs-item:hover { background: #1e293b; color: var(--accent); }
  .fs-item .icon { font-size: 1rem; opacity: 0.85; }
  .fs-item .badge { margin-left: auto; font-size: 0.72rem; padding: 0.15rem 0.45rem; border-radius: 4px; background: #0369a1; color: #e0f2fe; }
</style>
</head>
<body>
<div class="wrap">
  <div class="topbar">
    <div class="brand">
      <div class="brand-badge">G2S</div>
      <div>
        <h1>Google Photos &rarr; Synology NAS</h1>
        <div class="sub">100% SHA-256 verified migration &middot; Working files stay on <code id="subWorkDir">__WORK_DIR__</code></div>
      </div>
    </div>
    <div id="topStatusPill" class="status-pill"><span class="pulse-dot"></span><span id="topStatusText">Idle</span></div>
  </div>

  <div class="card">
    <div class="card-head" style="margin-bottom:0.65rem;">
      <h2>Before You Start (3 Quick Checks) <span id="readyAllPill" class="ready-pill">All 3 Ready &check;</span></h2>
      <button type="button" id="toggleSetupBtn" class="secondary btn-sm" onclick="toggleSetup()">Hide</button>
    </div>

    <div id="setupCollapsedSummary" class="summary-strip">
      <span class="summary-item"><span id="sumDotExif" class="dot"></span> ExifTool</span>
      <span>&middot;</span>
      <span class="summary-item"><span id="sumDotTakeout" class="dot"></span> <span id="sumTakeoutText">Takeout</span></span>
      <span>&middot;</span>
      <span class="summary-item"><span id="sumDotNas" class="dot"></span> <span id="sumNasText">NAS</span></span>
    </div>

    <div id="setupBody">

    <div id="stepExif" class="step">
      <div class="step-info">
        <div class="step-title"><span id="dotExif" class="dot"></span> 1. ExifTool (restores original photo dates &amp; GPS)</div>
        <div id="descExif" class="step-desc">Checking...</div>
      </div>
      <div class="actions">
        <a class="btn btn-sm btn-ghost" href="https://exiftool.org/" target="_blank">&#8681; Download ExifTool</a>
        <button class="btn-sm btn-ghost" onclick="openFolder('tools')">&#128194; Open tools</button>
      </div>
    </div>

    <div id="stepTakeout" class="step">
      <div class="step-info">
        <div class="step-title"><span id="dotTakeout" class="dot"></span> 2. Google Takeout .zip Files</div>
        <div id="descTakeout" class="step-desc">Checking...</div>
      </div>
      <div class="actions">
        <a class="btn btn-sm btn-ghost" href="https://takeout.google.com/" target="_blank">&#8599; Google Takeout</a>
        <button class="btn-sm btn-ghost" onclick="openFolder('takeout')">&#128194; Open takeout</button>
      </div>
    </div>

    <div id="stepNas" class="step">
      <div class="step-info">
        <div class="step-title"><span id="dotNas" class="dot"></span> 3. Synology NAS Folder</div>
        <div id="descNas" class="step-desc">Enter an IP (<code>192.168.1.100</code>), hostname (<code>DiskStation</code>), mapped drive (<code>Z:\\Photos</code>), or click Auto-Detect.</div>
      </div>
      <div class="actions">
        <button class="btn-sm btn-ghost" onclick="discoverNas()">&#128269; Auto-Detect NAS</button>
        <button class="btn-sm btn-ghost" onclick="testNas()">&#9889; Test NAS Connection</button>
        <button id="btnOpenNas" class="btn-sm btn-ghost" style="display:none;" onclick="openNasExplorer()">&#128194; Open NAS</button>
      </div>
    </div>

    <div id="nasChoices" class="actions" style="margin:0.55rem 0;"></div>

    <div class="row">
      <div>
        <label>Work Folder <span id="labelWorkDrive" style="color:var(--muted)"></span></label>
        <div class="input-group">
          <input id="workDir" value="__WORK_DIR__" onchange="applyWorkDir(this.value)" onkeydown="if(event.key==='Enter')applyWorkDir(this.value)">
          <button type="button" class="secondary btn-sm" onclick="openFsPicker('workDir')">&#128193; Browse...</button>
        </div>
      </div>
      <div>
        <div style="display:flex; justify-content:space-between; align-items:center; gap:0.5rem; margin-bottom:0.35rem;">
          <label style="margin:0;">Synology NAS Destination (IP, Hostname, Drive, or SMB Path)</label>
          <select id="nasSpace" onchange="testNas()" style="background:#131c31; color:var(--text); border:1px solid #334155; border-radius:6px; padding:0.15rem 0.45rem; font-size:0.75rem;" title="Synology Photos Space used when entering a bare IP or hostname">
            <option value="personal" selected>Personal Space (\\home\\Photos)</option>
            <option value="shared">Shared Space (\\photo)</option>
          </select>
        </div>
        <div class="input-group">
          <input id="destDir" placeholder="\\\\192.168.1.100\\home\\Photos\\GooglePhotos" onchange="testNas()">
          <button type="button" class="secondary btn-sm" onclick="openFsPicker('destDir')">&#128193; Browse...</button>
        </div>
        <div id="nasMsg" class="nas-msg"></div>
        <div id="nasAuthBox" style="display:none; margin-top:0.6rem; padding:0.75rem; border-radius:8px; background:var(--panel); border:1px solid #334155;">
          <div style="font-size:0.8rem; color:var(--text); margin-bottom:0.5rem; font-weight:600;">Sign in to Synology NAS (<span id="nasAuthHost"></span>)</div>
          <div style="display:flex; gap:0.45rem; flex-wrap:wrap; margin-bottom:0.5rem;">
            <input id="nasUser" placeholder="Synology Username" style="flex:1; min-width:120px;">
            <input id="nasPass" type="password" placeholder="Password" style="flex:1; min-width:120px;" onkeydown="if(event.key==='Enter')nasLogin()">
          </div>
          <div style="display:flex; gap:0.45rem; flex-wrap:wrap; align-items:center;">
            <button type="button" class="primary btn-sm" onclick="nasLogin()">Sign In &amp; Connect</button>
            <button type="button" class="secondary btn-sm" onclick="openNasExplorer()">Open in File Explorer</button>
          </div>
          <div id="nasAuthMsg" class="nas-msg"></div>
        </div>
      </div>
    </div>
    </div>
  </div>

  <div class="card">
    <div id="verifiedBanner" class="banner-ok">
      <strong>100% VERIFIED:</strong> Every unique photo &amp; video from Google Takeout is confirmed byte-for-byte on your Synology NAS.
    </div>

    <div class="stats">
      <div class="stat" title="Total media files inventoried from Takeout"><span>Total in Takeout</span><strong id="cTotal">0</strong><small id="pTotal">&nbsp;</small></div>
      <div class="stat" title="Files waiting in Stage 2 queue"><span>Queued to Stage</span><strong id="cScanned">0</strong><small id="pScanned">&nbsp;</small></div>
      <div class="stat" title="Files deduplicated, EXIF-restored, and staged"><span>Staged</span><strong id="cStaged">0</strong><small id="pStaged">0%</small></div>
      <div class="stat" title="Exact SHA-256 duplicates skipped"><span>Duplicates</span><strong id="cDup">0</strong><small id="pDup">&nbsp;</small></div>
      <div class="stat" title="Files copied to your Synology NAS"><span>Transferred</span><strong id="cTrans">0</strong><small id="pTrans">0%</small></div>
      <div class="stat" title="Files SHA-256 verified byte-for-byte on NAS"><span>Verified 100%</span><strong id="cVer" style="color:var(--ok)">0</strong><small id="pVer">0%</small></div>
      <div class="stat clickable" id="statFailCard" onclick="openIssuesModal()" title="Click to inspect failed or flagged files"><span>Failed</span><strong id="cFail" style="color:var(--err)">0</strong><small id="pFail">Inspect</small></div>
    </div>

    <div class="stages">
      <div id="st1" class="stage-card">
        <div class="stage-head"><span>1. Scan Takeout</span><span id="st1Badge">Pending</span></div>
        <div id="st1Meta" class="stage-meta">0 files</div>
        <div class="stage-mini-bg"><div id="st1Bar" class="stage-mini-fill"></div></div>
      </div>
      <div id="st2" class="stage-card">
        <div class="stage-head"><span>2. Fix EXIF &amp; Stage</span><span id="st2Badge">Pending</span></div>
        <div id="st2Meta" class="stage-meta">Waiting</div>
        <div class="stage-mini-bg"><div id="st2Bar" class="stage-mini-fill"></div></div>
      </div>
      <div id="st3" class="stage-card">
        <div class="stage-head"><span>3. Transfer to NAS</span><span id="st3Badge">Pending</span></div>
        <div id="st3Meta" class="stage-meta">Waiting</div>
        <div class="stage-mini-bg"><div id="st3Bar" class="stage-mini-fill"></div></div>
      </div>
      <div id="st4" class="stage-card">
        <div class="stage-head"><span>4. Verify 100%</span><span id="st4Badge">Pending</span></div>
        <div id="st4Meta" class="stage-meta">Waiting</div>
        <div class="stage-mini-bg"><div id="st4Bar" class="stage-mini-fill"></div></div>
      </div>
    </div>

    <div id="progressLabel" style="display:flex; justify-content:space-between; font-size:0.84rem; color:var(--muted); margin:0.9rem 0 0.35rem;">
      <span id="phaseText">Idle</span>
      <span id="phasePct">0%</span>
    </div>
    <div class="bar-bg" style="margin-top:0;"><div id="barFill" class="bar-fill"></div></div>

    <div class="actions">
      <button id="startBtn" class="primary" onclick="runAction('run')">Start Migration &amp; Verify 100%</button>
      <button id="pauseBtn" class="secondary" style="display:none; border:1px solid var(--warn); color:var(--warn);" onclick="pauseMigration()">&#9208; Pause</button>
      <a id="reportLink" class="btn btn-ok" href="/report" target="_blank">Open Audit Report</a>
      <button id="issuesBtn" class="secondary" style="display:none;" onclick="openIssuesModal()">Inspect Issues</button>
      <button id="cleanupBtn" class="secondary" style="display:none;" onclick="cleanupTemp()">Reclaim Local Temp Space</button>
    </div>
    <div class="perf-bar">
      <div style="display:flex; align-items:center; gap:0.45rem;">
        <span style="color:var(--muted);">SMB Speed:</span>
        <select id="workersSelect" title="Parallel SMB worker threads for Transfer &amp; Verify">
          <option value="8">8 workers (Gentle)</option>
          <option value="16">16 workers (Balanced)</option>
          <option value="24">24 workers (Fast)</option>
          <option value="32" selected>32 workers (Super Fast)</option>
          <option value="48">48 workers (Max SMB)</option>
        </select>
      </div>
      <label class="toggle" title="Skip .g2s_tmp + rename per file on NAS. Still 100% SHA-256 verified in Stage 4 &amp; safely resumable.">
        <input type="checkbox" id="turboMode" checked> &#9889; Turbo Direct Copy
      </label>
      <label class="toggle" style="margin-left:auto;" title="Skip ExifTool metadata embedding during Stage 2">
        <input type="checkbox" id="noExif"> Skip ExifTool
      </label>
    </div>
    <div id="spaceInfo" class="step-desc" style="margin-top:0.5rem;"></div>

    <details>
      <summary>Advanced: Run individual steps</summary>
      <div class="actions" style="margin-top:0.6rem;">
        <button class="secondary" onclick="runAction('scan')">1. Scan Takeout</button>
        <button class="secondary" onclick="runAction('stage')">2. Fix EXIF &amp; Stage</button>
        <button class="secondary" onclick="runAction('transfer')">3. Transfer to NAS</button>
        <button class="secondary" onclick="runAction('verify')">4. Verify 100%</button>
      </div>
    </details>
  </div>

  <div class="card">
    <div class="card-head" style="margin-bottom:0.4rem; flex-wrap:wrap; gap:0.5rem;">
      <label style="margin:0;">Activity Log <span id="runState"></span></label>
      <div class="log-controls">
        <button type="button" class="filter-pill active" onclick="setLogFilter('all', this)">All</button>
        <button type="button" class="filter-pill" onclick="setLogFilter('warn', this)">Errors &amp; Warnings</button>
        <button type="button" class="filter-pill" onclick="setLogFilter('milestone', this)">Milestones</button>
        <input id="logSearch" placeholder="Filter logs..." oninput="renderLogs()">
        <button type="button" id="copyLogBtn" class="secondary" style="padding:0.28rem 0.65rem; font-size:0.76rem;" onclick="copyLogs()">Copy Logs</button>
      </div>
    </div>
    <div id="logs" class="log-box"></div>
  </div>

  <footer style="text-align:center; color:var(--muted); font-size:0.8rem; margin-top:1.25rem; padding-top:0.75rem; border-top:1px solid var(--border);">
    Built by <strong style="color:var(--text);">Tareq Halaby</strong> &middot;
    <a href="https://tareq.im" target="_blank" rel="noopener" style="color:var(--accent); text-decoration:none;">tareq.im</a> &middot;
    <a href="https://github.com/tareq-halaby" target="_blank" rel="noopener" style="color:var(--accent); text-decoration:none;">GitHub</a>
  </footer>
</div>

<div id="toast" class="toast"></div>

<!-- In-Browser Folder Browser Modal -->
<div id="fsModal" class="modal-overlay" onclick="if(event.target===this)closeFsModal()">
  <div class="modal">
    <div class="modal-head">
      <h3 id="fsModalTitle">Browse Folder</h3>
      <button class="btn-close" onclick="closeFsModal()">&times;</button>
    </div>
    <div class="modal-body">
      <div style="display:flex; gap:0.5rem; margin-bottom:0.75rem;">
        <input id="fsCurrentInput" style="flex:1;" onkeydown="if(event.key==='Enter')loadFsPath(this.value)">
        <button type="button" class="secondary" onclick="loadFsPath(document.getElementById('fsCurrentInput').value)">Go</button>
        <button type="button" class="secondary" onclick="browseNativeModal()" title="Open native Windows Folder Picker">System Dialog</button>
      </div>

      <div style="margin-bottom:0.75rem;">
        <span style="font-size:0.78rem; color:var(--muted); margin-right:0.4rem;">Drives:</span>
        <span id="fsDrives" style="display:inline-flex; gap:0.35rem; flex-wrap:wrap;"></span>
      </div>

      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:0.4rem;">
        <button type="button" id="btnFsUp" class="secondary" style="padding:0.3rem 0.65rem; font-size:0.8rem;" onclick="loadFsPath(fsParentPath)">&uarr; Up One Level</button>
        <button type="button" class="secondary" style="padding:0.3rem 0.65rem; font-size:0.8rem;" onclick="createNewFolderPrompt()">+ New Folder</button>
      </div>

      <ul id="fsList" class="fs-list"></ul>
    </div>
    <div class="modal-foot">
      <span id="fsSummary" style="font-size:0.8rem; color:var(--muted);"></span>
      <div style="display:flex; gap:0.5rem;">
        <button type="button" class="secondary" onclick="closeFsModal()">Cancel</button>
        <button type="button" class="primary" onclick="confirmFsSelection()">Select This Folder</button>
      </div>
    </div>
  </div>
</div>

<!-- Issues Inspector Modal -->
<div id="issuesModal" class="modal-overlay" onclick="if(event.target===this)closeIssuesModal()">
  <div class="modal" style="max-width:820px;">
    <div class="modal-head">
      <h3>Issues &amp; Failed Files</h3>
      <button class="btn-close" onclick="closeIssuesModal()">&times;</button>
    </div>
    <div class="modal-body">
      <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.5rem; margin-bottom:0.75rem;">
        <div id="issuesSummary" style="font-size:0.84rem; color:var(--muted);">Loading...</div>
        <div class="log-controls">
          <button type="button" class="filter-pill active" onclick="setIssuesFilter('all', this)">All Flagged</button>
          <button type="button" class="filter-pill" onclick="setIssuesFilter('failed', this)">Failed Only</button>
          <button type="button" class="filter-pill" onclick="setIssuesFilter('unknown_date', this)">UnknownDate</button>
        </div>
      </div>
      <div style="max-height:360px; overflow:auto; border:1px solid var(--border); border-radius:8px;">
        <table class="issues-table">
          <thead><tr><th>Source File</th><th>Status</th><th>Year</th><th>Note / Error</th></tr></thead>
          <tbody id="issuesTbody"></tbody>
        </table>
      </div>
    </div>
    <div class="modal-foot">
      <button type="button" class="secondary" onclick="runAction('transfer'); closeIssuesModal();">Retry Failed Transfers</button>
      <button type="button" class="primary" onclick="closeIssuesModal()">Close</button>
    </div>
  </div>
</div>

<script>
let currentFsTargetId = 'workDir';
let fsCurrentPath = '';
let fsParentPath = null;
let rateSamples = []; // [{ time, count, bytes, stage }]
let runStartedAt = null;
let lastLogs = [];
let logFilter = 'all';
let cachedIssues = [];
let issuesFilter = 'all';
let notifiedDone = false;
let toastTimer = null;
let refreshTimer = null;
let userToggledSetup = false;

function showToast(msg) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.classList.add('show');
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 2600);
}

function formatDuration(seconds) {
  const s = Math.max(0, Math.round(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  if (h > 0) return h + 'h ' + m + 'm';
  if (m > 0) return m + 'm ' + rem + 's';
  return rem + 's';
}

function formatEta(seconds) {
  if (!isFinite(seconds) || seconds <= 0) return '';
  const finishAt = new Date(Date.now() + seconds * 1000);
  const hh = String(finishAt.getHours()).padStart(2, '0');
  const mm = String(finishAt.getMinutes()).padStart(2, '0');
  return '~' + formatDuration(seconds) + ' left (ETA ' + hh + ':' + mm + ')';
}

function setLogFilter(mode, btn) {
  logFilter = mode;
  document.querySelectorAll('.filter-pill').forEach(p => p.classList.remove('active'));
  if (btn) btn.classList.add('active');
  renderLogs();
}

function renderLogs() {
  const logBox = document.getElementById('logs');
  const query = (document.getElementById('logSearch')?.value || '').trim().toLowerCase();
  const wasNearBottom = (logBox.scrollHeight - logBox.scrollTop - logBox.clientHeight) < 40;
  logBox.innerHTML = '';
  (lastLogs || []).forEach(line => {
    const isErr = line.includes('ERROR:') || line.includes('Warning:') || line.includes('failed');
    const isMile = line.includes('Step ') || line.includes('finished:') || line.includes('100%') || line.includes('Paused') || line.includes('Connected!');
    if (logFilter === 'warn' && !isErr) return;
    if (logFilter === 'milestone' && !isMile) return;
    if (query && !line.toLowerCase().includes(query)) return;
    const div = document.createElement('div');
    let cls = 'log-line';
    if (line.includes('ERROR:')) cls += ' err';
    else if (line.includes('Warning:')) cls += ' warn';
    else if (line.includes('finished:') || line.includes('100%') || line.includes('Connected!')) cls += ' ok';
    div.className = cls;
    div.textContent = line;
    logBox.appendChild(div);
  });
  if (wasNearBottom) {
    logBox.scrollTop = logBox.scrollHeight;
  }
}

function setIssuesFilter(mode, btn) {
  issuesFilter = mode;
  document.querySelectorAll('#issuesModal .filter-pill').forEach(p => p.classList.remove('active'));
  if (btn) btn.classList.add('active');
  renderIssuesTable();
}

function renderIssuesTable() {
  const tbody = document.getElementById('issuesTbody');
  const rows = (cachedIssues || []).filter(r => {
    if (issuesFilter === 'failed') return r.status === 'verify_failed';
    if (issuesFilter === 'unknown_date') return r.capture_year === 'UnknownDate';
    return true;
  });
  if (rows.length === 0) {
    tbody.innerHTML = '<tr><td colspan="4" style="color:var(--ok);">No matching issues in this filter.</td></tr>';
    return;
  }
  tbody.innerHTML = '';
  rows.forEach(r => {
    const tr = document.createElement('tr');
    const td1 = document.createElement('td'); td1.textContent = r.source_path || '';
    const td2 = document.createElement('td'); td2.textContent = r.status || '';
    const td3 = document.createElement('td'); td3.textContent = r.capture_year || '';
    const td4 = document.createElement('td'); td4.textContent = r.error || (r.json_path ? '' : 'No JSON sidecar (used fallback date)');
    tr.append(td1, td2, td3, td4);
    tbody.appendChild(tr);
  });
}

async function openIssuesModal() {
  document.getElementById('issuesModal').classList.add('open');
  const tbody = document.getElementById('issuesTbody');
  const sum = document.getElementById('issuesSummary');
  tbody.innerHTML = '<tr><td colspan="4" style="color:var(--muted);">Loading...</td></tr>';
  try {
    const workDirVal = document.getElementById('workDir').value.trim();
    const res = await fetch('/api/issues?work_dir=' + encodeURIComponent(workDirVal));
    const d = await res.json();
    cachedIssues = d.issues || [];
    sum.textContent = d.total_issues === 0
      ? 'No issues found — everything is clean!'
      : 'Showing ' + cachedIssues.length + ' of ' + d.total_issues + ' flagged items.';
    renderIssuesTable();
  } catch (e) {
    sum.textContent = 'Failed to load issues.';
  }
}

function closeIssuesModal() {
  document.getElementById('issuesModal').classList.remove('open');
}

function toggleSetup(forceState) {
  const body = document.getElementById('setupBody');
  const sum = document.getElementById('setupCollapsedSummary');
  const btn = document.getElementById('toggleSetupBtn');
  const showBody = typeof forceState === 'boolean' ? forceState : (body.style.display === 'none');
  if (typeof forceState !== 'boolean') userToggledSetup = true;
  body.style.display = showBody ? 'block' : 'none';
  sum.style.display = showBody ? 'none' : 'flex';
  btn.textContent = showBody ? 'Hide' : 'Show';
}

async function copyLogs() {
  const text = Array.from(document.querySelectorAll('#logs .log-line')).map(n => n.textContent).join('\\n');
  try {
    await navigator.clipboard.writeText(text);
    const btn = document.getElementById('copyLogBtn');
    btn.textContent = 'Copied!';
    showToast('Activity logs copied to clipboard');
    setTimeout(() => { btn.textContent = 'Copy Logs'; }, 1500);
  } catch (e) {}
}

function scheduleNextRefresh(isRunning) {
  if (refreshTimer) clearTimeout(refreshTimer);
  refreshTimer = setTimeout(refresh, isRunning ? 850 : 2000);
}

async function refresh() {
  let isRunning = false;
  try {
    const workDirVal = document.getElementById('workDir').value.trim();
    const res = await fetch('/api/status?work_dir=' + encodeURIComponent(workDirVal));
    const d = await res.json();
    isRunning = !!d.running;

    document.getElementById('cTotal').textContent = (d.counts.total || 0).toLocaleString();
    document.getElementById('cScanned').textContent = (d.counts.scanned || 0).toLocaleString();
    document.getElementById('cStaged').textContent = (d.counts.staged || 0).toLocaleString();
    document.getElementById('cDup').textContent = (d.counts.duplicate_skipped || 0).toLocaleString();
    document.getElementById('cTrans').textContent = (d.counts.transferred || 0).toLocaleString();
    document.getElementById('cVer').textContent = (d.counts.verified || 0).toLocaleString();
    document.getElementById('cFail').textContent = (d.counts.verify_failed || 0).toLocaleString();

    const destInput = document.getElementById('destDir');
    if (!destInput.value && d.dest_dir) {
      destInput.value = d.dest_dir;
      localStorage.setItem('g2s_destDir', d.dest_dir);
    }
    if (d.nas_connected) {
      document.getElementById('dotNas').className = 'dot ok';
      document.getElementById('stepNas').className = 'step ok';
      document.getElementById('sumDotNas').className = 'dot ok';
      document.getElementById('btnOpenNas').style.display = 'inline-flex';
    }

    document.getElementById('subWorkDir').textContent = d.work_dir;

    const dotExif = document.getElementById('dotExif');
    const descExif = document.getElementById('descExif');
    if (d.exiftool_found) {
      dotExif.className = 'dot ok';
      document.getElementById('stepExif').className = 'step ok';
      document.getElementById('sumDotExif').className = 'dot ok';
      descExif.textContent = 'Ready! ExifTool is installed and will restore dates & GPS.';
    } else {
      dotExif.className = 'dot';
      document.getElementById('stepExif').className = 'step';
      document.getElementById('sumDotExif').className = 'dot';
      descExif.textContent = 'Place exiftool.exe inside ' + d.work_dir + '\\\\tools\\\\ (or check "Skip ExifTool").';
    }

    const dotTakeout = document.getElementById('dotTakeout');
    const descTakeout = document.getElementById('descTakeout');
    if (d.takeout_zip_count > 0) {
      dotTakeout.className = 'dot ok';
      document.getElementById('stepTakeout').className = 'step ok';
      document.getElementById('sumDotTakeout').className = 'dot ok';
      const gb = (d.takeout_zip_bytes / (1024 * 1024 * 1024)).toFixed(2);
      const names = (d.takeout_zip_names || []).join(', ');
      descTakeout.textContent = 'Ready! Found ' + d.takeout_zip_count + ' .zip file(s) (' + gb + ' GB)' + (names ? ': ' + names : '.');
      document.getElementById('sumTakeoutText').textContent = d.takeout_zip_count + ' zip (' + gb + ' GB)';
    } else {
      dotTakeout.className = 'dot';
      document.getElementById('stepTakeout').className = 'step';
      document.getElementById('sumDotTakeout').className = 'dot';
      descTakeout.textContent = 'Export Google Photos (50 GB zips) and put them in ' + d.work_dir + '\\\\takeout\\\\ (or directly in work folder).';
      document.getElementById('sumTakeoutText').textContent = 'No zips';
    }

    const nasOk = document.getElementById('dotNas').classList.contains('ok');
    document.getElementById('sumNasText').textContent = nasOk ? 'NAS Connected' : 'NAS Not Connected';
    const allChecksOk = (d.exiftool_found || document.getElementById('noExif').checked) && d.takeout_zip_count > 0 && nasOk;
    document.getElementById('readyAllPill').style.display = allChecksOk ? 'inline-block' : 'none';
    if (allChecksOk && d.running && !userToggledSetup) {
      toggleSetup(false);
    }

    const total = d.counts.total || 0;
    const uniqueExpected = Math.max(0, total - d.counts.duplicate_skipped);
    const transferredDone = d.counts.transferred + d.counts.verified;
    const stagedDone = d.counts.staged + d.counts.duplicate_skipped + transferredDone + d.counts.verify_failed;
    const allPassed = total > 0 && d.counts.verified === uniqueExpected && d.counts.verify_failed === 0 && !d.running;

    document.getElementById('pStaged').textContent = total > 0 ? Math.round((stagedDone / total) * 100) + '%' : '0%';
    document.getElementById('pTrans').textContent = uniqueExpected > 0 ? Math.round((transferredDone / uniqueExpected) * 100) + '%' : '0%';
    document.getElementById('pVer').textContent = uniqueExpected > 0 ? Math.round((d.counts.verified / uniqueExpected) * 100) + '%' : '0%';

    const setStage = (num, state, badge, meta, barPct) => {
      const el = document.getElementById('st' + num);
      el.className = 'stage-card' + (state ? ' ' + state : '');
      document.getElementById('st' + num + 'Badge').textContent = badge;
      document.getElementById('st' + num + 'Meta').textContent = meta;
      const bar = document.getElementById('st' + num + 'Bar');
      if (bar) bar.style.width = (state === 'done' ? 100 : (barPct || 0)) + '%';
    };

    let pct = 0;
    let phaseText = d.running ? 'Stage 1/4: Extracting & Scanning Takeout...' : 'Ready';
    let activeStageNum = 1;
    let activeDone = 0;
    let activeLeft = 0;

    if (allPassed) {
      pct = 100;
      phaseText = 'Completed & 100% Verified!';
      setStage(1, 'done', 'Done', total.toLocaleString() + ' scanned', 100);
      setStage(2, 'done', 'Done', stagedDone.toLocaleString() + ' staged', 100);
      setStage(3, 'done', 'Done', transferredDone.toLocaleString() + ' transferred', 100);
      setStage(4, 'done', 'Done', d.counts.verified.toLocaleString() + ' verified', 100);
    } else if (total > 0) {
      const uDenom = Math.max(1, uniqueExpected);
      const stageRatio = Math.min(1, stagedDone / total);
      const transRatio = Math.min(1, transferredDone / uDenom);
      const verRatio = Math.min(1, d.counts.verified / uDenom);
      pct = Math.round((0.10 + stageRatio * 0.40 + transRatio * 0.30 + verRatio * 0.20) * 100);

      const stageLeft = Math.max(0, total - stagedDone);
      const transLeft = Math.max(0, uniqueExpected - transferredDone);
      const verLeft = Math.max(0, uniqueExpected - d.counts.verified);

      setStage(1, 'done', 'Done', total.toLocaleString() + ' files found', 100);

      if (d.counts.verified > 0 || (uniqueExpected > 0 && transferredDone >= uniqueExpected)) {
        activeStageNum = 4; activeDone = d.counts.verified; activeLeft = verLeft;
        const p4 = Math.round(verRatio * 100);
        phaseText = 'Stage 4/4: Verifying SHA-256 on NAS — ' + verLeft.toLocaleString() + ' left';
        setStage(2, 'done', 'Done', stagedDone.toLocaleString() + ' staged', 100);
        setStage(3, 'done', 'Done', transferredDone.toLocaleString() + ' transferred', 100);
        setStage(4, 'active', p4 + '%', verLeft.toLocaleString() + ' left', p4);
      } else if (transferredDone > 0 || stagedDone >= total) {
        activeStageNum = 3; activeDone = transferredDone; activeLeft = transLeft;
        const p3 = Math.round(transRatio * 100);
        phaseText = 'Stage 3/4: Transferring to NAS — ' + transLeft.toLocaleString() + ' left';
        setStage(2, 'done', 'Done', stagedDone.toLocaleString() + ' staged', 100);
        setStage(3, 'active', p3 + '%', transLeft.toLocaleString() + ' left', p3);
        setStage(4, '', 'Pending', verLeft.toLocaleString() + ' left', 0);
      } else {
        activeStageNum = 2; activeDone = stagedDone; activeLeft = stageLeft;
        const p2 = Math.round(stageRatio * 100);
        phaseText = 'Stage 2/4: Fixing EXIF & Staging — ' + stageLeft.toLocaleString() + ' left';
        setStage(2, 'active', p2 + '%', stageLeft.toLocaleString() + ' left', p2);
        setStage(3, '', 'Pending', transLeft.toLocaleString() + ' left', 0);
        setStage(4, '', 'Pending', verLeft.toLocaleString() + ' left', 0);
      }
    } else {
      setStage(1, d.running ? 'active' : '', d.running ? 'Working' : 'Pending', d.running ? 'Unpacking...' : '0 files', d.running ? 25 : 0);
      setStage(2, '', 'Pending', 'Waiting', 0);
      setStage(3, '', 'Pending', 'Waiting', 0);
      setStage(4, '', 'Pending', 'Waiting', 0);
    }

    let etaStr = '';
    const bStats = d.bytes || {};
    const activeBytesDone = activeStageNum === 4 ? (bStats.verified || 0) : (activeStageNum === 3 ? ((bStats.transferred || 0) + (bStats.verified || 0)) : 0);
    if (d.running) {
      const now = Date.now();
      if (!runStartedAt) runStartedAt = now;
      const runElapsed = formatDuration((now - runStartedAt) / 1000);
      etaStr = ' · Elapsed ' + runElapsed;
      if (activeLeft > 0) {
        if (rateSamples.length > 0 && (rateSamples[0].stage !== activeStageNum || activeDone < rateSamples[rateSamples.length - 1].count)) {
          rateSamples = [];
        }
        rateSamples.push({ time: now, count: activeDone, bytes: activeBytesDone, stage: activeStageNum });
        while (rateSamples.length > 2 && (now - rateSamples[0].time) > 15000) {
          rateSamples.shift();
        }
        const first = rateSamples[0];
        const elapsedSec = (now - first.time) / 1000;
        const delta = activeDone - first.count;
        const deltaBytes = activeBytesDone - first.bytes;
        if (elapsedSec >= 2 && delta > 0) {
          const rate = delta / elapsedSec;
          const mbps = (deltaBytes / (1024 * 1024)) / elapsedSec;
          const mbStr = mbps > 0.05 ? ' (' + mbps.toFixed(1) + ' MB/s)' : '';
          etaStr += ' · ' + rate.toFixed(1) + ' files/s' + mbStr + ' · ' + formatEta(activeLeft / rate);
        }
      }
    } else {
      rateSamples = [];
      runStartedAt = null;
    }

    const barEl = document.getElementById('barFill');
    barEl.style.width = pct + '%';
    barEl.classList.toggle('working', !!d.running);
    document.getElementById('phaseText').textContent = phaseText;
    document.getElementById('phasePct').textContent = pct + '% overall' + etaStr;
    document.getElementById('verifiedBanner').style.display = allPassed ? 'block' : 'none';
    document.getElementById('cleanupBtn').style.display = allPassed ? 'inline-flex' : 'none';
    document.getElementById('issuesBtn').style.display = (d.counts.verify_failed > 0 || (d.unknown_date_count || 0) > 0) ? 'inline-flex' : 'none';
    if (allPassed && !notifiedDone) {
      notifiedDone = true;
      if ('Notification' in window && Notification.permission === 'granted') {
        new Notification('G2S Migration Complete', { body: '100% SHA-256 verified on your Synology NAS!' });
      }
    } else if (!allPassed) {
      notifiedDone = false;
    }
    const freeGb = (d.work_free_bytes / (1024 * 1024 * 1024)).toFixed(1);
    const uniqueGb = ((bStats.unique || 0) / (1024 * 1024 * 1024)).toFixed(2);
    const doneGb = (((bStats.transferred || 0) + (bStats.verified || 0)) / (1024 * 1024 * 1024)).toFixed(2);
    document.getElementById('spaceInfo').textContent = (bStats.unique > 0 ? ('Transferred: ' + doneGb + ' / ' + uniqueGb + ' GB · ') : '') + 'Free space on work drive: ' + freeGb + ' GB';
    document.title = d.running ? ('G2S · ' + pct + '% (Stage ' + activeStageNum + '/4)') : (allPassed ? 'G2S · 100% Verified' : 'G2S — Google Photos → Synology NAS');

    const pill = document.getElementById('topStatusPill');
    const pillText = document.getElementById('topStatusText');
    if (d.running) {
      pill.className = 'status-pill working';
      pillText.textContent = 'Working (Stage ' + activeStageNum + '/4)';
    } else if (allPassed) {
      pill.className = 'status-pill done';
      pillText.textContent = '100% Verified';
    } else {
      pill.className = 'status-pill';
      pillText.textContent = 'Idle';
    }

    const startBtn = document.getElementById('startBtn');
    const pauseBtn = document.getElementById('pauseBtn');
    pauseBtn.style.display = d.running ? 'inline-flex' : 'none';
    if (d.running) {
      startBtn.textContent = d.paused ? 'Pausing...' : 'Migration Running...';
      pauseBtn.disabled = !!d.paused;
      pauseBtn.textContent = d.paused ? 'Pausing...' : '⏸ Pause';
    } else if (allPassed) {
      startBtn.textContent = 'Migration Complete (100% Verified)';
    } else if (total > 0 && (stagedDone > 0 || d.counts.transferred > 0)) {
      startBtn.textContent = '▶ Resume Migration & Verify 100%';
    } else {
      startBtn.textContent = 'Start Migration & Verify 100%';
    }

    document.getElementById('runState').textContent = d.running ? (d.paused ? '(Pausing...)' : '(Working...)') : (d.paused ? '(Paused — ready to resume)' : '(Idle)');
    document.querySelectorAll('button:not(.btn-close):not(#fsModal button):not(#toggleSetupBtn):not(#copyLogBtn):not(#pauseBtn)').forEach(b => b.disabled = d.running);
    document.getElementById('reportLink').style.display = d.report_exists ? 'inline-flex' : 'none';

    lastLogs = d.logs || [];
    renderLogs();
  } finally {
    scheduleNextRefresh(isRunning);
  }
}

async function applyWorkDir(newVal) {
  if (!newVal || !newVal.trim()) return;
  const res = await fetch('/api/set-work-dir', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({work_dir: newVal.trim()})
  });
  const d = await res.json();
  if (d.ok && d.work_dir) {
    document.getElementById('workDir').value = d.work_dir;
    localStorage.setItem('g2s_workDir', d.work_dir);
  }
  refresh();
}

function openFsPicker(targetId) {
  currentFsTargetId = targetId;
  const initial = document.getElementById(targetId).value.trim();
  document.getElementById('fsModalTitle').textContent = targetId === 'workDir' ? 'Select Work Folder' : 'Select Destination Folder';
  document.getElementById('fsModal').classList.add('open');
  loadFsPath(initial);
}

function closeFsModal() {
  document.getElementById('fsModal').classList.remove('open');
}

async function loadFsPath(targetPath) {
  const res = await fetch('/api/browse-fs?path=' + encodeURIComponent(targetPath || ''));
  const d = await res.json();
  if (!d.ok) return;

  fsCurrentPath = d.current;
  fsParentPath = d.parent;
  document.getElementById('fsCurrentInput').value = d.current;

  // Render Drive pills
  const drivesContainer = document.getElementById('fsDrives');
  drivesContainer.innerHTML = '';
  (d.drives || []).forEach(drv => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'drive-pill' + (d.current.toUpperCase().startsWith(drv.path.toUpperCase()) ? ' active' : '');
    btn.textContent = drv.label + ' (' + drv.free_gb + ' GB free)';
    btn.onclick = () => loadFsPath(drv.path);
    drivesContainer.appendChild(btn);
  });

  document.getElementById('btnFsUp').disabled = !d.parent;

  // Render Folders & Archives
  const list = document.getElementById('fsList');
  list.innerHTML = '';

  if (d.folders.length === 0 && d.archives.length === 0) {
    const emptyLi = document.createElement('li');
    emptyLi.className = 'fs-item';
    emptyLi.style.color = 'var(--muted)';
    emptyLi.textContent = '(Folder is empty)';
    list.appendChild(emptyLi);
  }

  d.folders.forEach(f => {
    const li = document.createElement('li');
    li.className = 'fs-item';
    li.innerHTML = '<span class="icon">&#128194;</span> <span>' + f.name + '</span>';
    li.onclick = () => loadFsPath(f.path);
    list.appendChild(li);
  });

  d.archives.forEach(a => {
    const li = document.createElement('li');
    li.className = 'fs-item';
    li.innerHTML = '<span class="icon">&#128230;</span> <span>' + a.name + '</span> <span class="badge">Zip (' + a.size_mb + ' MB)</span>';
    list.appendChild(li);
  });

  document.getElementById('fsSummary').textContent = d.folders.length + ' folder(s)' + (d.archives.length ? ', ' + d.archives.length + ' zip(s)' : '');
}

async function browseNativeModal() {
  const initial = fsCurrentPath || document.getElementById('fsCurrentInput').value.trim();
  const res = await fetch('/api/browse-native', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({initial_dir: initial, title: document.getElementById('fsModalTitle').textContent})
  });
  const d = await res.json();
  if (d.ok && d.path) {
    document.getElementById(currentFsTargetId).value = d.path;
    closeFsModal();
    if (currentFsTargetId === 'workDir') {
      applyWorkDir(d.path);
    } else {
      testNas();
    }
  }
}

async function createNewFolderPrompt() {
  const name = prompt('Enter new folder name:');
  if (!name || !name.trim()) return;
  const res = await fetch('/api/create-folder', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({parent: fsCurrentPath, name: name.trim()})
  });
  const d = await res.json();
  if (d.ok && d.path) {
    loadFsPath(d.path);
  } else {
    alert(d.error || 'Could not create folder.');
  }
}

function confirmFsSelection() {
  const chosen = fsCurrentPath || document.getElementById('fsCurrentInput').value.trim();
  if (!chosen) return;
  document.getElementById(currentFsTargetId).value = chosen;
  closeFsModal();
  if (currentFsTargetId === 'workDir') {
    applyWorkDir(chosen);
  } else {
    testNas();
  }
}

async function discoverNas() {
  const box = document.getElementById('nasChoices');
  box.innerHTML = '<span class="step-desc">Scanning local network for Synology NAS...</span>';
  const res = await fetch('/api/discover-nas', { method: 'POST', body: '{}' });
  const d = await res.json();
  if (!d.targets.length) {
    box.innerHTML = '<span class="step-desc">No Synology SMB shares auto-detected. Enter your NAS IP (e.g. 192.168.1.100) below.</span>';
    return;
  }
  box.innerHTML = '';
  d.targets.forEach(t => {
    const btn = document.createElement('button');
    btn.className = 'chip-btn';
    btn.textContent = t.label;
    btn.onclick = () => { document.getElementById('destDir').value = t.path; testNas(); };
    box.appendChild(btn);
  });
}

let currentNasHost = '';

async function testNas() {
  const dest = document.getElementById('destDir').value;
  const space = document.getElementById('nasSpace')?.value || 'personal';
  const msgEl = document.getElementById('nasMsg');
  const authBox = document.getElementById('nasAuthBox');
  msgEl.textContent = 'Testing connection...';
  msgEl.style.color = '#94a3b8';
  const res = await fetch('/api/test-nas', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({dest, space})
  });
  const d = await res.json();
  if (d.normalized_path) {
    document.getElementById('destDir').value = d.normalized_path;
  }
  localStorage.setItem('g2s_destDir', document.getElementById('destDir').value);
  document.getElementById('dotNas').className = d.ok ? 'dot ok' : 'dot';
  document.getElementById('stepNas').className = d.ok ? 'step ok' : 'step';
  document.getElementById('sumDotNas').className = d.ok ? 'dot ok' : 'dot';
  document.getElementById('sumNasText').textContent = d.ok ? 'NAS Connected' : 'NAS Not Connected';
  document.getElementById('btnOpenNas').style.display = d.ok ? 'inline-flex' : 'none';
  msgEl.textContent = d.message;
  msgEl.style.color = d.ok ? '#22c55e' : '#f59e0b';

  if (d.needs_auth && d.host) {
    currentNasHost = d.host;
    document.getElementById('nasAuthHost').textContent = '\\\\\\\\' + d.host;
    authBox.style.display = 'block';
  } else if (d.ok) {
    authBox.style.display = 'none';
  }
}

async function nasLogin() {
  const host = currentNasHost;
  const username = document.getElementById('nasUser').value.trim();
  const password = document.getElementById('nasPass').value;
  const authMsg = document.getElementById('nasAuthMsg');
  if (!username) {
    authMsg.textContent = 'Please enter your Synology username.';
    authMsg.style.color = '#f59e0b';
    return;
  }
  authMsg.textContent = 'Signing in...';
  authMsg.style.color = '#94a3b8';
  const res = await fetch('/api/nas-login', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({host, username, password})
  });
  const d = await res.json();
  authMsg.textContent = d.message;
  authMsg.style.color = d.ok ? '#22c55e' : '#ef4444';
  if (d.ok) {
    document.getElementById('nasPass').value = '';
    if (d.shares && d.shares.length) {
      const box = document.getElementById('nasChoices');
      box.innerHTML = '';
      d.shares.forEach(s => {
        const btn = document.createElement('button');
        btn.className = 'chip-btn';
        const bs = String.fromCharCode(92);
        const targetPath = s.toLowerCase() === 'home'
          ? bs + bs + host + bs + 'home' + bs + 'Photos' + bs + 'GooglePhotos'
          : bs + bs + host + bs + s + bs + 'GooglePhotos';
        btn.textContent = bs + bs + host + bs + s;
        btn.onclick = () => { document.getElementById('destDir').value = targetPath; testNas(); };
        box.appendChild(btn);
      });
    }
    showToast('Signed in to ' + host);
    testNas();
  }
}

async function openNasExplorer() {
  await fetch('/api/open-nas-explorer', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({host: currentNasHost, dest: document.getElementById('destDir').value})
  });
}

async function openFolder(kind) {
  await fetch('/api/open-folder', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({kind, work_dir: document.getElementById('workDir').value})
  });
}

async function cleanupTemp() {
  if (!confirm('Remove extracted/ and staging/ folders? Your verified files on the Synology NAS and the audit report are kept.')) return;
  await fetch('/api/cleanup', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({work_dir: document.getElementById('workDir').value})
  });
  refresh();
}

async function runAction(action) {
  const destVal = document.getElementById('destDir').value.trim();
  if ((action === 'run' || action === 'transfer') && !destVal) {
    const destEl = document.getElementById('destDir');
    const msgEl = document.getElementById('nasMsg');
    msgEl.textContent = 'Please enter or select your Synology NAS destination first.';
    msgEl.style.color = '#f59e0b';
    destEl.focus();
    showToast('Select your Synology NAS destination first');
    return;
  }
  if ('Notification' in window && Notification.permission === 'default') {
    Notification.requestPermission().catch(() => {});
  }
  const payload = {
    action,
    work_dir: document.getElementById('workDir').value,
    dest: destVal,
    space: document.getElementById('nasSpace')?.value || 'personal',
    no_exiftool: document.getElementById('noExif').checked,
    workers: parseInt(document.getElementById('workersSelect').value || '32', 10),
    turbo: document.getElementById('turboMode').checked
  };
  await fetch('/api/action', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload)
  });
  showToast('Started: ' + action.toUpperCase());
  refresh();
}

async function pauseMigration() {
  const btn = document.getElementById('pauseBtn');
  btn.disabled = true;
  btn.textContent = 'Pausing...';
  await fetch('/api/pause', { method: 'POST', body: '{}' });
  showToast('Pausing after current files finish...');
  refresh();
}

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && document.getElementById('fsModal').classList.contains('open')) {
    closeFsModal();
  }
});

const savedWorkDir = localStorage.getItem('g2s_workDir');
if (savedWorkDir) {
  document.getElementById('workDir').value = savedWorkDir;
}
const savedDest = localStorage.getItem('g2s_destDir');
if (savedDest && !document.getElementById('destDir').value) {
  document.getElementById('destDir').value = savedDest;
  testNas();
}
refresh();
</script>
</body>
</html>
"""


class _UIState:
    def __init__(self, work_dir: Path | None = None) -> None:
        self.work_dir = Path(work_dir) if work_dir is not None else get_default_work_dir()
        self.dest_dir: str = ""
        self.nas_connected: bool = False
        self.lock = threading.Lock()
        self.running = False
        self.paused = False
        self.stop_event = threading.Event()
        self.logs: list[str] = [
            "Ready. Follow the 3 checks above, then click 'Start Migration & Verify 100%'."
        ]
        self._load_prefs()

    def _prefs_file(self) -> Path:
        return WorkLayout(self.work_dir).state_dir / "ui_prefs.json"

    def _load_prefs(self) -> None:
        try:
            pf = self._prefs_file()
            if pf.is_file():
                data = json.loads(pf.read_text(encoding="utf-8"))
                if data.get("dest_dir") and not self.dest_dir:
                    self.dest_dir = str(data["dest_dir"])
        except Exception:
            pass

    def save_dest_pref(self, dest_dir: str) -> None:
        if not dest_dir:
            return
        try:
            pf = self._prefs_file()
            pf.parent.mkdir(parents=True, exist_ok=True)
            pf.write_text(json.dumps({"dest_dir": dest_dir}), encoding="utf-8")
        except Exception:
            pass

    def set_work_dir(self, wd: Path | str) -> WorkLayout:
        p = Path(wd)
        try:
            resolved = p.resolve()
        except Exception:
            resolved = p
        with self.lock:
            self.work_dir = resolved
        layout = WorkLayout(resolved)
        try:
            layout.ensure_dirs()
        except Exception as exc:
            self.log(f"Warning: Could not create directories in {layout.work_dir}: {exc}")
        self._load_prefs()
        return layout

    def log(self, msg: str) -> None:
        with self.lock:
            self.logs.append(msg)
            if len(self.logs) > 300:
                self.logs = self.logs[-300:]


def get_windows_drives() -> list[dict[str, Any]]:
    """Return all available Windows drives with free and total disk capacity."""
    drives: list[dict[str, Any]] = []
    if sys.platform == "win32":
        for letter in string.ascii_uppercase:
            drive_root = f"{letter}:\\"
            if os.path.exists(drive_root):
                try:
                    usage = shutil.disk_usage(drive_root)
                    drives.append(
                        {
                            "path": drive_root,
                            "label": f"{letter}:",
                            "free_gb": round(usage.free / (1024**3), 1),
                            "total_gb": round(usage.total / (1024**3), 1),
                        }
                    )
                except Exception:
                    drives.append(
                        {"path": drive_root, "label": f"{letter}:", "free_gb": 0, "total_gb": 0}
                    )
    else:
        try:
            usage = shutil.disk_usage("/")
            drives.append(
                {
                    "path": "/",
                    "label": "/",
                    "free_gb": round(usage.free / (1024**3), 1),
                    "total_gb": round(usage.total / (1024**3), 1),
                }
            )
        except Exception:
            pass
    return drives


def list_fs_directory(path_str: str | None) -> dict[str, Any]:
    """List subfolders and archives for in-browser directory browsing."""
    drives = get_windows_drives()
    if not path_str or not path_str.strip():
        target_path = get_default_work_dir()
    else:
        target_path = Path(path_str.strip())

    if not target_path.exists():
        if target_path.anchor and os.path.exists(target_path.anchor):
            target_path = Path(target_path.anchor)
        else:
            target_path = get_default_work_dir()

    try:
        target_path = target_path.resolve()
    except Exception:
        pass

    parent = str(target_path.parent) if target_path.parent != target_path else None

    folders: list[dict[str, str]] = []
    archives: list[dict[str, Any]] = []

    try:
        with os.scandir(target_path) as it:
            for entry in it:
                try:
                    if entry.name.startswith("$") or entry.name == "System Volume Information":
                        continue
                    if entry.is_dir():
                        folders.append({"name": entry.name, "path": entry.path})
                    elif entry.is_file() and entry.name.lower().endswith(".zip"):
                        size_mb = round(entry.stat().st_size / (1024 * 1024), 1)
                        archives.append({"name": entry.name, "size_mb": size_mb})
                except OSError:
                    continue
    except OSError:
        pass

    folders.sort(key=lambda x: x["name"].lower())
    archives.sort(key=lambda x: x["name"].lower())

    return {
        "ok": True,
        "current": str(target_path),
        "parent": parent,
        "drives": drives,
        "folders": folders,
        "archives": archives,
    }


def _run_native_folder_picker(initial_dir: str = "", title: str = "Select Folder") -> str:
    """Invoke the OS native folder picker dialog via lightweight subprocess."""
    script = (
        "import tkinter as tk, sys\n"
        "from tkinter import filedialog\n"
        "root = tk.Tk()\n"
        "root.withdraw()\n"
        "root.attributes('-topmost', True)\n"
        "root.lift()\n"
        "root.focus_force()\n"
        "initial = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else ''\n"
        "title = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else 'Select Folder'\n"
        "path = filedialog.askdirectory(initialdir=initial, title=title)\n"
        "print(path or '')\n"
    )
    try:
        res = subprocess.run(
            [sys.executable, "-c", script, initial_dir, title],
            capture_output=True,
            text=True,
            timeout=120,
        )
        return res.stdout.strip()
    except Exception:
        return ""


def _test_nas_writable(dest: Path) -> tuple[bool, str, bool, str | None]:
    """Verify the NAS SMB share is reachable and writable without leaving junk.

    Returns (ok, message, needs_auth, unc_host).
    """
    dest_str = str(dest).strip()
    if not dest_str:
        return False, "Please enter your Synology SMB destination path.", False, None
    unc_host = extract_unc_host(dest_str)
    try:
        anchor = Path(dest.anchor) if dest.anchor else dest
        if not anchor.exists():
            if unc_host and is_smb_open(unc_host):
                return (
                    False,
                    f"NAS {unc_host} is reachable on your LAN, but Windows is not signed in yet. Sign in below or open it in File Explorer.",
                    True,
                    unc_host,
                )
            return (
                False,
                f"Cannot reach {anchor}. Make sure you are on the same LAN, SMB is enabled on your NAS, and the shared folder exists.",
                bool(unc_host),
                unc_host,
            )
        if not unc_host and not dest.parent.exists():
            return (
                False,
                f"Cannot reach {dest.parent}. Make sure the parent folder exists.",
                False,
                None,
            )
        dest.mkdir(parents=bool(unc_host), exist_ok=True)
        probe = dest / ".g2s_write_test"
        probe.write_bytes(b"ok")
        probe.unlink()
        free_gb = shutil.disk_usage(dest).free / (1024 * 1024 * 1024)
        return True, f"Connected! {dest} is writable ({free_gb:.1f} GB free).", False, unc_host
    except PermissionError:
        return (
            False,
            f"Access denied to {dest}. Sign in with a Synology user that has write permission.",
            bool(unc_host),
            unc_host,
        )
    except OSError as exc:
        return False, f"Cannot write to {dest}: {exc}", bool(unc_host), unc_host


def _open_local_folder(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


def create_ui_server(
    work_dir: Path | None = None, host: str = "127.0.0.1", port: int = 8765
) -> ThreadingHTTPServer:
    """Create the local HTTP server for the G2S web dashboard."""
    init_dir = Path(work_dir) if work_dir is not None else get_default_work_dir()
    state = _UIState(init_dir)
    layout = state.set_work_dir(init_dir)

    def _run_worker(payload: dict[str, Any]) -> None:
        try:
            req_wd = payload.get("work_dir")
            if req_wd:
                active_layout = state.set_work_dir(req_wd)
            else:
                active_layout = WorkLayout(state.work_dir)
                active_layout.ensure_dirs()

            db = ManifestDB(active_layout.manifest_db)
            db.init_schema()
            action = payload.get("action")
            dest = Path(payload.get("dest") or "")
            no_exif = bool(payload.get("no_exiftool", False))

            if action in ("scan", "run"):
                state.log("Step 1/4: Scanning Takeout archives...")
                res = scan_takeout(active_layout, db, on_progress=state.log)
                state.log(f"Scan finished: {res}")
                if state.stop_event.is_set():
                    state.log("Paused after Step 1. Progress saved — click Resume anytime.")
                    return

            if action in ("stage", "run"):
                state.log("Step 2/4: Restoring EXIF metadata & staging...")
                exif_path = None if no_exif else find_exiftool(active_layout)
                if not no_exif and exif_path is None:
                    state.log(
                        f"ERROR: ExifTool not found in {active_layout.tools_dir} or PATH. "
                        "Place exiftool.exe there or check 'Skip ExifTool'."
                    )
                    return
                if exif_path is not None:
                    with ExifToolRunner(exif_path, active_layout.tmp_dir) as runner:
                        res = stage_media(
                            active_layout,
                            db,
                            exif_runner=runner,
                            on_progress=state.log,
                            stop_event=state.stop_event,
                        )
                else:
                    res = stage_media(
                        active_layout,
                        db,
                        exif_runner=None,
                        on_progress=state.log,
                        stop_event=state.stop_event,
                    )
                state.log(f"Stage finished: {res}")
                if state.stop_event.is_set():
                    state.log("Paused during Step 2. Progress saved — click Resume anytime.")
                    return

            if action in ("transfer", "run"):
                space = str(payload.get("space") or "personal")
                norm = normalize_nas_input(str(dest), space=space)
                if norm["kind"] == "quickconnect":
                    state.log(f"ERROR: {norm['message']}")
                    return
                dest = Path(norm["path"])
                if not str(dest).strip():
                    state.log("ERROR: Synology NAS destination path is required.")
                    return
                max_workers = max(1, min(64, int(payload.get("workers", 32))))
                atomic_mode = not bool(payload.get("turbo", False))
                mode_label = "Atomic (.g2s_tmp)" if atomic_mode else "Turbo Direct"
                state.save_dest_pref(str(dest))
                state.log(
                    f"Step 3/4: Transferring files to {dest} ({max_workers} workers, {mode_label})..."
                )
                res = transfer_to_nas(
                    active_layout,
                    db,
                    dest,
                    on_progress=state.log,
                    stop_event=state.stop_event,
                    max_workers=max_workers,
                    atomic=atomic_mode,
                )
                state.log(f"Transfer finished: {res}")
                if state.stop_event.is_set():
                    state.log("Paused during Step 3. Progress saved — click Resume anytime.")
                    return

            if action in ("verify", "run"):
                max_workers = max(1, min(64, int(payload.get("workers", 32))))
                state.log(f"Step 4/4: Verifying SHA-256 checksums on NAS ({max_workers} parallel workers)...")
                res = verify_nas(
                    active_layout,
                    db,
                    on_progress=state.log,
                    stop_event=state.stop_event,
                    max_workers=max_workers,
                )
                if state.stop_event.is_set():
                    state.log(f"Paused during Step 4 ({res}). Progress saved — click Resume anytime.")
                    return
                html_path, _ = write_reports(active_layout, db)
                state.log(f"Verify finished: {res} | Report: {html_path}")
        except Exception as exc:
            state.log(f"ERROR: {exc}")
        finally:
            with state.lock:
                state.running = False

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, data: dict[str, Any]) -> None:
            body = json.dumps(data).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)

            if parsed.path == "/api/status":
                qs = urllib.parse.parse_qs(parsed.query)
                req_work_dir = qs.get("work_dir", [None])[0]
                if req_work_dir and req_work_dir.strip():
                    active_layout = state.set_work_dir(req_work_dir.strip())
                else:
                    active_layout = WorkLayout(state.work_dir)
                    active_layout.ensure_dirs()

                db = ManifestDB(active_layout.manifest_db)
                db.init_schema()
                zips = find_takeout_archives(active_layout)
                zip_bytes = sum(z.stat().st_size for z in zips)
                with state.lock:
                    logs = list(state.logs)
                    running = state.running
                    paused = state.paused
                    dest_dir = state.dest_dir
                    nas_connected = state.nas_connected

                try:
                    free_bytes = shutil.disk_usage(active_layout.work_dir).free
                except Exception:
                    free_bytes = 0

                self._send_json(
                    HTTPStatus.OK,
                    {
                        "work_dir": str(active_layout.work_dir),
                        "dest_dir": dest_dir,
                        "nas_connected": nas_connected,
                        "work_free_bytes": free_bytes,
                        "counts": db.summary_counts(),
                        "bytes": db.summary_bytes(),
                        "unknown_date_count": db.unknown_date_count(),
                        "exiftool_found": find_exiftool(active_layout) is not None,
                        "takeout_zip_count": len(zips),
                        "takeout_zip_bytes": zip_bytes,
                        "takeout_zip_names": [z.name for z in zips],
                        "report_exists": (active_layout.reports_dir / "audit_report.html").is_file(),
                        "running": running,
                        "paused": paused,
                        "logs": logs,
                    },
                )
                return

            if parsed.path == "/api/issues":
                qs = urllib.parse.parse_qs(parsed.query)
                req_work_dir = qs.get("work_dir", [None])[0]
                active_layout = (
                    WorkLayout(req_work_dir.strip())
                    if req_work_dir and req_work_dir.strip()
                    else WorkLayout(state.work_dir)
                )
                db = ManifestDB(active_layout.manifest_db)
                db.init_schema()
                issues = db.list_issues()
                self._send_json(
                    HTTPStatus.OK,
                    {"total_issues": len(issues), "issues": issues[:200]},
                )
                return

            if parsed.path == "/api/browse-fs":
                qs = urllib.parse.parse_qs(parsed.query)
                target_path = qs.get("path", [None])[0]
                data = list_fs_directory(target_path)
                self._send_json(HTTPStatus.OK, data)
                return

            if parsed.path == "/report":
                report = WorkLayout(state.work_dir).reports_dir / "audit_report.html"
                if not report.is_file():
                    self.send_error(HTTPStatus.NOT_FOUND, "Report not generated yet")
                    return
                body = report.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            page = _HTML_PAGE.replace(
                "__WORK_DIR__", html.escape(str(state.work_dir))
            ).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def do_POST(self) -> None:
            if self.path == "/api/set-work-dir":
                payload = self._read_json()
                new_dir = payload.get("work_dir")
                if not new_dir or not str(new_dir).strip():
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing work_dir"})
                    return
                active_layout = state.set_work_dir(str(new_dir).strip())
                self._send_json(
                    HTTPStatus.OK, {"ok": True, "work_dir": str(active_layout.work_dir)}
                )
                return

            if self.path == "/api/browse-native":
                payload = self._read_json()
                initial = payload.get("initial_dir", "")
                title = payload.get("title", "Select Folder")
                chosen = _run_native_folder_picker(initial, title)
                self._send_json(HTTPStatus.OK, {"ok": True, "path": chosen})
                return

            if self.path == "/api/create-folder":
                payload = self._read_json()
                parent = payload.get("parent")
                name = payload.get("name")
                if not parent or not name:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST, {"error": "parent and name are required"}
                    )
                    return
                try:
                    new_path = Path(parent) / name.strip()
                    new_path.mkdir(parents=True, exist_ok=True)
                    self._send_json(HTTPStatus.OK, {"ok": True, "path": str(new_path)})
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if self.path == "/api/discover-nas":
                self._send_json(HTTPStatus.OK, {"targets": discover_synology_targets()})
                return

            if self.path == "/api/test-nas":
                payload = self._read_json()
                space = str(payload.get("space") or "personal")
                norm = normalize_nas_input(payload.get("dest") or "", space=space)
                if norm["kind"] in ("empty", "quickconnect"):
                    with state.lock:
                        state.nas_connected = False
                    self._send_json(HTTPStatus.OK, {"ok": False, "message": norm["message"]})
                    return
                ok, msg, needs_auth, host = _test_nas_writable(Path(norm["path"]))
                with state.lock:
                    state.dest_dir = norm["path"]
                    state.nas_connected = ok
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": ok,
                        "message": msg,
                        "normalized_path": norm["path"],
                        "needs_auth": needs_auth,
                        "host": host,
                    },
                )
                return

            if self.path == "/api/nas-login":
                payload = self._read_json()
                host = (payload.get("host") or "").strip()
                username = (payload.get("username") or "").strip()
                password = payload.get("password") or ""
                ok, msg = connect_smb_host(host, username, password)
                shares = list_smb_shares(host) if ok else []
                self._send_json(
                    HTTPStatus.OK,
                    {"ok": ok, "message": msg, "shares": shares, "host": host},
                )
                return

            if self.path == "/api/open-nas-explorer":
                payload = self._read_json()
                host = (payload.get("host") or "").strip().lstrip("\\")
                if not host:
                    host = extract_unc_host(payload.get("dest") or "") or ""
                if host and sys.platform == "win32":
                    subprocess.Popen(["explorer", rf"\\{host}"])
                self._send_json(HTTPStatus.OK, {"ok": True})
                return

            if self.path == "/api/open-folder":
                payload = self._read_json()
                active_layout = WorkLayout(Path(payload.get("work_dir") or state.work_dir))
                active_layout.ensure_dirs()
                kind = payload.get("kind")
                target = {
                    "takeout": active_layout.takeout_dir,
                    "tools": active_layout.tools_dir,
                    "reports": active_layout.reports_dir,
                }.get(kind, active_layout.work_dir)
                _open_local_folder(target)
                self._send_json(HTTPStatus.OK, {"opened": str(target)})
                return

            if self.path == "/api/cleanup":
                payload = self._read_json()
                active_layout = WorkLayout(Path(payload.get("work_dir") or state.work_dir))
                db = ManifestDB(active_layout.manifest_db)
                counts = (
                    db.summary_counts() if active_layout.manifest_db.is_file() else {"total": 0}
                )
                unique_expected = counts.get("total", 0) - counts.get("duplicate_skipped", 0)
                all_passed = (
                    counts.get("total", 0) > 0
                    and counts.get("verified", 0) == unique_expected
                    and counts.get("verify_failed", 0) == 0
                )
                if not all_passed:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "Cleanup is locked until 100% verification passes."},
                    )
                    return
                for folder in (active_layout.extracted_dir, active_layout.staging_dir):
                    if folder.exists():
                        shutil.rmtree(folder)
                    folder.mkdir(parents=True, exist_ok=True)
                state.log(f"Cleaned up extracted/ and staging/ folders in {active_layout.work_dir}.")
                self._send_json(HTTPStatus.OK, {"cleaned": True})
                return

            if self.path == "/api/pause":
                with state.lock:
                    if state.running:
                        state.paused = True
                        state.stop_event.set()
                state.log("Pause requested — finishing current batch safely...")
                self._send_json(HTTPStatus.OK, {"pausing": True})
                return

            if self.path != "/api/action":
                self.send_error(HTTPStatus.NOT_FOUND)
                return

            payload = self._read_json()
            with state.lock:
                if state.running:
                    self._send_json(HTTPStatus.CONFLICT, {"error": "Already running"})
                    return
                if payload.get("dest"):
                    state.dest_dir = str(payload.get("dest")).strip()
                state.paused = False
                state.stop_event.clear()
                state.running = True
            threading.Thread(target=_run_worker, args=(payload,), daemon=True).start()
            self._send_json(HTTPStatus.ACCEPTED, {"started": True})

    return ThreadingHTTPServer((host, port), Handler)


def launch_ui(work_dir: Path | None = None, port: int = 8765) -> None:
    """Start the local UI server and open it in the default browser."""
    target_dir = Path(work_dir) if work_dir is not None else get_default_work_dir()
    server = create_ui_server(work_dir=target_dir, port=port)
    url = f"http://127.0.0.1:{port}/"
    print(f"G2S Web UI running at {url} (Ctrl+C to stop)")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
