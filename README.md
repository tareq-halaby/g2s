# G2S — 100% Verified Google Photos → Synology NAS Migrator

A simple, open-source, **zero-dependency** Python tool (with a built-in local **Web UI**) to migrate your **Google Takeout** photo & video library to a **Synology NAS** (including ARM/low-RAM models like **DS216play**) and **prove 100% of your files arrived intact** via SHA-256 verification before you delete anything from Google Photos.

---

## Screenshots

### 3 Quick Checks & Folder/NAS Setup
![G2S Setup Checks](docs/screenshots/setup-checks.jpg)

### Live 4-Stage Pipeline, Parallel Transfer & Pause/Resume
![G2S Migration Progress](docs/screenshots/migration-progress.jpg)

---

## Key Features

- **Zero-CLI Setup & Persistent Folder Browser:** Browse drives and folders directly in the Web UI (or via native OS folder dialog), see free space per drive, and auto-create all required working folders (`takeout/`, `extracted/`, `staging/`, `state/`, `tmp/`, `tools/`, `reports/`) in any directory you choose (persisted across restarts).
- **High-Speed Parallel SMB Transfer & Verification:** Uses native Windows `CopyFileW`, pre-created `YYYY/MM` folders, configurable **8–48 parallel SMB workers** (32 by default), **Turbo Direct Copy** (skips `.g2s_tmp` rename overhead while remaining 100% resumable and SHA-256 verified), C-level `hashlib.file_digest`, and SQLite WAL + batched commits.
- **Pause, Resume & Per-File Error Isolation:** Click **⏸ Pause** at any point to stop cleanly after in-flight files finish. Progress (`state/manifest.db`) and NAS settings are saved on disk so you can resume anytime, and individual file errors are isolated and logged without aborting the entire batch.
- **Live 4-Stage Pipeline Dashboard:** Tracks **1. Scan Takeout → 2. Fix EXIF & Stage → 3. Transfer to NAS → 4. Verify 100%** with per-stage progress bars, `GB / GB` transferred, live `files/s` & `MB/s` speedometer, clock-time ETA, browser tab progress, completion notifications, and searchable/filterable Activity Logs.
- **Issues Inspector:** Click the **Failed** card (or **Inspect Issues**) to review failed, pending, or `UnknownDate` files right in the UI and retry failed transfers in one click.
- **Smart Takeout & ExifTool Auto-Detection:** Finds Takeout `.zip` archives in `takeout/`, the work folder, or its parent directory, and automatically unpacks `exiftool*.zip` into `tools/` (converting `exiftool(-k).exe` to non-interactive `exiftool.exe`).
- **1-Click NAS Discovery, Space Selector & Inline SMB Sign-In:** Auto-detects Synology NAS devices on your LAN, supports **Personal Space (`\home\Photos`)** and **Shared Space (`\photo`)**, extracts LAN IPs from direct QuickConnect URLs, and includes an inline Windows SMB sign-in form.
- **Fixes Google Takeout Metadata & Long Paths:** Uses `ExifTool` in `-stay_open` batch mode to restore capture dates, GPS coordinates, and descriptions from `.json` sidecars (`.supplemental-metadata.json`, 46–51 char truncated names, `-edited`, and `(1)` duplicates) into clean `YYYY/MM/` folders, deduplicating exact SHA-256 matches and supporting Windows `\\?\` extended-length paths.
- **100% SHA-256 Audit Report:** Re-reads every file on the NAS after transfer and generates `audit_report.html` + `audit_issues.csv`.

---

## Quick Start (Web UI)

1. **Requirements:** Python 3.11+ and [ExifTool](https://exiftool.org/) (drop the downloaded `exiftool*.zip` or `exiftool.exe` into `<work_dir>\tools\`, or add `exiftool` to `PATH`).
2. **Export from Google Photos:** Go to [takeout.google.com](https://takeout.google.com), select **Google Photos**, set archive size to **50 GB**, and save the `.zip` files into `<work_dir>\takeout\` (or directly in your work folder).
3. **Launch the Web UI:**
   - Double-click **`launch_ui.bat`** (Windows), or run:
     ```bash
     PYTHONPATH=src python -m g2s ui
     ```
4. Pick your **Work Folder** (using **Browse...**), click **Auto-Detect NAS** (or enter your Synology IP/SMB path like `\\192.168.1.100\home\Photos\GooglePhotos`), sign in if prompted, and click **Start Migration & Verify 100%**.
5. Use **⏸ Pause** anytime if you need to stop and resume later. When finished, click **Open Audit Report** and confirm the green **`100% VERIFIED`** badge.

### Pausing & Continuing Tomorrow
1. Click **⏸ Pause** — G2S finishes the current small batch cleanly, saves every completed file in `<work_dir>\state\manifest.db`, and stops without leaving half-written files on your NAS.
2. When you're ready to continue (even after shutting down your PC), launch `launch_ui.bat` again, select your Work Folder, and click **▶ Resume Migration & Verify 100%**. G2S skips everything already completed and picks up from the exact next file.

---

## CLI Usage

```bash
# 1. Initialize workspace folders and manifest.db (defaults to project dir, or pass --work-dir)
PYTHONPATH=src python -m g2s init --work-dir H:\G2S

# 2. Run the full pipeline (scan -> stage -> transfer -> verify)
PYTHONPATH=src python -m g2s run --work-dir H:\G2S --dest "\\192.168.1.100\home\Photos\GooglePhotos"

# Or run individual resumable steps:
PYTHONPATH=src python -m g2s scan --work-dir H:\G2S
PYTHONPATH=src python -m g2s stage --work-dir H:\G2S
PYTHONPATH=src python -m g2s transfer --work-dir H:\G2S --dest "\\192.168.1.100\home\Photos\GooglePhotos"
PYTHONPATH=src python -m g2s verify --work-dir H:\G2S
```

---

## Development & Tests

```bash
python -m pytest -v
```

Licensed under the [MIT License](LICENSE).

---

Built by **Tareq Halaby** · [tareq.im](https://tareq.im) · [GitHub](https://github.com/tareq-halaby)
