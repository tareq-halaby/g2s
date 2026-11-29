"""Atomic parallel SMB transfer from local staging to Synology NAS."""

from __future__ import annotations

import os
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable

from g2s.config import WorkLayout
from g2s.db import ManifestDB
from g2s.takeout import sha256_file


def transfer_to_nas(
    layout: WorkLayout,
    db: ManifestDB,
    dest_root: Path,
    on_progress: Callable[[str], None] | None = None,
    stop_event: threading.Event | None = None,
    max_workers: int = 6,
) -> dict[str, int]:
    """Copy staged files to dest_root atomically in parallel via .g2s_tmp + os.replace."""
    dest_root = Path(dest_root)
    rows = db.get_by_status("staged") + db.get_by_status("verify_failed")
    total = len(rows)
    if total == 0:
        return {"transferred": 0, "skipped_existing": 0}

    transferred = 0
    skipped_existing = 0
    created_dirs: set[Path] = set()
    dir_lock = threading.Lock()

    def _ensure_parent(parent: Path) -> None:
        if parent in created_dirs:
            return
        with dir_lock:
            if parent not in created_dirs:
                parent.mkdir(parents=True, exist_ok=True)
                created_dirs.add(parent)

    def _transfer_one(row: dict[str, Any]) -> tuple[int, str, bool]:
        src = layout.staging_dir / row["staged_path"]
        dest = dest_root / row["staged_path"]

        if (
            dest.is_file()
            and dest.stat().st_size == row["staged_size"]
            and sha256_file(dest) == row["staged_sha256"]
        ):
            return (row["id"], str(dest), True)

        _ensure_parent(dest.parent)
        tmp_dest = dest.with_name(dest.name + ".g2s_tmp")
        shutil.copy2(src, tmp_dest)
        os.replace(tmp_dest, dest)
        return (row["id"], str(dest), False)

    batch_size = max(1, max_workers * 4)
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        for start in range(0, total, batch_size):
            if stop_event is not None and stop_event.is_set():
                if on_progress:
                    on_progress(
                        f"Paused transfer at {transferred}/{total} files. Remaining: {total - transferred}."
                    )
                break

            batch = rows[start : start + batch_size]
            futures = [pool.submit(_transfer_one, r) for r in batch]
            for fut in as_completed(futures):
                row_id, dest_str, skipped = fut.result()
                db.update_transfer(row_id, dest_str)
                transferred += 1
                if skipped:
                    skipped_existing += 1
                if on_progress and transferred % 50 == 0:
                    on_progress(f"Transferred {transferred}/{total} files to NAS...")

    return {"transferred": transferred, "skipped_existing": skipped_existing}
