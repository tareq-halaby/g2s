"""Smart Synology NAS discovery and destination input normalization."""

from __future__ import annotations

import re
import socket
import subprocess
from typing import Any
from urllib.parse import urlparse

_SYNOLOGY_OUIS = ("00-11-32", "90-09-d0", "00:11:32", "90:09:d0")
_ARP_LINE_RE = re.compile(
    r"(?P<ip>\d{1,3}(?:\.\d{1,3}){3})\s+(?P<mac>(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2})"
)
_NET_USE_RE = re.compile(r"(?P<drive>[A-Z]:)\s+(?P<unc>\\\\[^\s]+)")
_QC_RE = re.compile(
    r"^(?:https?://)?(?P<id>[a-zA-Z0-9-]+)(?:\.[a-zA-Z0-9-]+)*\.quickconnect\.to",
    re.IGNORECASE,
)
_QC_DIRECT_IP_RE = re.compile(r"^(?P<a>\d{1,3})-(?P<b>\d{1,3})-(?P<c>\d{1,3})-(?P<d>\d{1,3})$")


def normalize_nas_input(raw: str, space: str = "personal") -> dict[str, Any]:
    """Normalize user-entered NAS target (IP, hostname, UNC, drive, or QuickConnect URL)."""
    text = raw.strip()
    if not text:
        return {"kind": "empty", "path": "", "message": "Enter a NAS IP, hostname, or shared folder path."}

    m_qc = _QC_RE.match(text)
    if m_qc:
        qc_id = m_qc.group("id")
        m_ip = _QC_DIRECT_IP_RE.match(qc_id)
        if m_ip:
            ip = f"{m_ip.group('a')}.{m_ip.group('b')}.{m_ip.group('c')}.{m_ip.group('d')}"
            share = "photo" if space == "shared" else r"home\Photos"
            return {
                "kind": "smb",
                "path": rf"\\{ip}\{share}\GooglePhotos",
                "message": f"Extracted LAN IP '{ip}' from direct QuickConnect URL.",
            }
        return {
            "kind": "quickconnect",
            "quickconnect_id": qc_id,
            "path": "",
            "message": (
                f"'{qc_id}.quickconnect.to' is a QuickConnect web URL (HTTPS), not a local SMB file share. "
                "Click 'Auto-Detect NAS' on your LAN to connect at full speed."
            ),
        }

    if text.startswith("http://") or text.startswith("https://"):
        parsed = urlparse(text)
        host = parsed.hostname or text
        share = "photo" if space == "shared" else r"home\Photos"
        return {
            "kind": "smb",
            "path": rf"\\{host}\{share}\GooglePhotos",
            "message": f"Converted web URL to SMB path: \\\\{host}\\{share}\\GooglePhotos",
        }

    if text.startswith("\\\\") or text.startswith("//"):
        unc = text.replace("/", "\\")
        return {"kind": "smb", "path": unc, "message": ""}

    if re.match(r"^[A-Za-z]:[\\/]", text) or text.startswith("/"):
        return {"kind": "local_or_mapped", "path": text, "message": ""}

    # Bare IP or hostname (e.g. 192.168.1.100 or DiskStation)
    host = text.strip("\\/")
    share = "photo" if space == "shared" else r"home\Photos"
    return {
        "kind": "smb",
        "path": rf"\\{host}\{share}\GooglePhotos",
        "message": f"Expanded '{host}' to Synology Photos SMB path.",
    }


def extract_unc_host(path_str: str) -> str | None:
    """Extract the host/IP from a UNC path like \\\\192.168.178.20\\home\\Photos."""
    cleaned = path_str.strip().replace("/", "\\")
    if cleaned.startswith("\\\\"):
        parts = [p for p in cleaned.lstrip("\\").split("\\") if p]
        if parts:
            return parts[0]
    return None


def connect_smb_host(host: str, username: str, password: str) -> tuple[bool, str]:
    """Authenticate Windows SMB session to `host` using `net use` and save with `cmdkey`."""
    host = host.strip().lstrip("\\")
    if not host or not username:
        return False, "Host and username are required."

    # Clear any stale connection to IPC$ first (ignore errors if none exists)
    subprocess.run(
        ["net", "use", rf"\\{host}\IPC$", "/delete", "/y"],
        capture_output=True,
        text=True,
        timeout=5,
    )

    # Authenticate SMB session
    res = subprocess.run(
        ["net", "use", rf"\\{host}\IPC$", f"/user:{username}", password],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if res.returncode != 0:
        err = (res.stderr or res.stdout or "Authentication failed.").strip()
        return False, f"Sign-in failed: {err}"

    # Also store credentials in Windows Credential Manager so File Explorer & restarts remember it
    subprocess.run(
        ["cmdkey", f"/add:{host}", f"/user:{username}", f"/pass:{password}"],
        capture_output=True,
        text=True,
        timeout=5,
    )
    return True, f"Signed in to \\\\{host} as {username}!"


def list_smb_shares(host: str) -> list[str]:
    """List visible Disk shares on a Windows SMB host using `net view`."""
    host = host.strip().lstrip("\\")
    if not host:
        return []
    try:
        out = subprocess.check_output(
            ["net", "view", rf"\\{host}"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=10,
        )
        shares: list[str] = []
        for line in out.splitlines():
            # Lines look like: "home         Disk      Home directory"
            m = re.match(r"^([^\s]+(?:\s[^\s]+)*?)\s{2,}Disk\b", line.strip())
            if m:
                shares.append(m.group(1).strip())
        return shares
    except Exception:
        return []


def parse_arp_synology_ips(arp_output: str) -> list[str]:
    """Extract IPv4 addresses from `arp -a` matching Synology MAC prefixes."""
    ips: list[str] = []
    for match in _ARP_LINE_RE.finditer(arp_output):
        mac = match.group("mac").lower()
        if any(mac.startswith(oui) for oui in _SYNOLOGY_OUIS):
            ip = match.group("ip")
            if ip not in ips:
                ips.append(ip)
    return ips


def is_smb_open(host: str, timeout: float = 0.6) -> bool:
    """Check if TCP port 445 (SMB) is reachable on `host`."""
    try:
        with socket.create_connection((host, 445), timeout=timeout):
            return True
    except OSError:
        return False


def discover_synology_targets() -> list[dict[str, str]]:
    """Find reachable Synology SMB targets and mapped Windows drives on the LAN."""
    targets: list[dict[str, str]] = []
    seen_hosts: set[str] = set()

    # 1. Check ARP table for Synology MAC addresses
    try:
        arp_out = subprocess.check_output(
            ["arp", "-a"], text=True, stderr=subprocess.DEVNULL, timeout=3
        )
        for ip in parse_arp_synology_ips(arp_out):
            if is_smb_open(ip):
                seen_hosts.add(ip)
                targets.append(
                    {
                        "label": f"Synology NAS ({ip}) — Personal Photos",
                        "path": rf"\\{ip}\home\Photos\GooglePhotos",
                    }
                )
                targets.append(
                    {
                        "label": f"Synology NAS ({ip}) — Shared /photo",
                        "path": rf"\\{ip}\photo\GooglePhotos",
                    }
                )
    except Exception:
        pass

    # 2. Check common Synology hostnames
    for name in ("DiskStation", "Synology"):
        try:
            ip = socket.gethostbyname(name)
            if ip not in seen_hosts and is_smb_open(ip):
                seen_hosts.add(ip)
                targets.append(
                    {
                        "label": f"{name} ({ip}) — Personal Photos",
                        "path": rf"\\{name}\home\Photos\GooglePhotos",
                    }
                )
                targets.append(
                    {
                        "label": f"{name} ({ip}) — Shared /photo",
                        "path": rf"\\{name}\photo\GooglePhotos",
                    }
                )
        except OSError:
            continue

    # 3. Check already-mapped network drives (`net use`)
    try:
        net_out = subprocess.check_output(
            ["net", "use"], text=True, stderr=subprocess.DEVNULL, timeout=3
        )
        for m in _NET_USE_RE.finditer(net_out):
            drive = m.group("drive")
            unc = m.group("unc")
            targets.append(
                {
                    "label": f"Mapped Drive {drive} ({unc})",
                    "path": rf"{drive}\GooglePhotos",
                }
            )
    except Exception:
        pass

    return targets
