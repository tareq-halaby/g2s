"""Atomic parallel SMB transfer from local staging to Synology NAS."""

from __future__ import annotations

import ctypes
import os
import shutil
import stat
import threading
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any, Callable

from g2s.config import WorkLayout
from g2s.db import ManifestDB
from g2s.takeout import sha256_file, win_long_path

_COPY_FILE_W = ctypes.windll.kernel32.CopyFileW if os.name == "nt" else None
if _COPY_FILE_W is not None:
    _COPY_FILE_W.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_bool]
    _COPY_FILE_W.restype = ctypes.c_bool


def _fast_copy(src: Path, dst: Path) -> None:
    """Copy file using native Windows CopyFileW over SMB, falling back to shutil.copy2."""
    if _COPY_FILE_W is not None:
        if not _COPY_FILE_W(win_long_path(src), win_long_path(dst), False):
            raise ctypes.WinError()
        return
    shutil.copy2(src, dst)


def transfer_to_nas(
    layout: WorkLayout,
    db: ManifestDB,
    dest_root: Path,
    on_progress: Callable[[str], None] | None = None,
    stop_event: threading.Event | None = None,
    max_workers: int = 24,
    atomic: bool = True,
) -> dict[str, int]:
    """Copy staged files to dest_root in parallel (native CopyFileW on Windows)."""
    dest_root = Path(dest_root)
    rows = db.get_by_status("staged") + db.get_by_status("verify_failed")
    total = len(rows)
    if total == 0:
        return {"transferred": 0, "skipped_existing": 0}

    # Pre-create all unique destination YYYY/MM folders once before starting workers
    unique_parents = {dest_root / Path(r["staged_path"]).parent for r in rows}
    for parent in unique_parents:
        parent.mkdir(parents=True, exist_ok=True)

    transferred = 0
    skipped_existing = 0
    failed = 0

    def _transfer_one(row: dict[str, Any]) -> tuple[int, str, bool, str | None]:
        src = layout.staging_dir / row["staged_path"]
        dest = dest_root / row["staged_path"]

        try:
            try:
                st = dest.stat()
                if (
                    stat.S_ISREG(st.st_mode)
                    and st.st_size == row["staged_size"]
                    and sha256_file(dest) == row["staged_sha256"]
                ):
                    return (row["id"], str(dest), True, None)
            except OSError:
                pass

            if atomic:
                tmp_dest = dest.with_name(dest.name + ".g2s_tmp")
                _fast_copy(src, tmp_dest)
                os.replace(tmp_dest, dest)
            else:
                _fast_copy(src, dest)
            return (row["id"], str(dest), False, None)
        except Exception as exc:
            return (row["id"], str(dest), False, f"Transfer failed: {exc}")

    max_in_flight = max(1, max_workers * 2)
    db_batch: list[tuple[int, str]] = []
    fail_batch: list[tuple[int, bool, str | None]] = []
    row_iter = iter(rows)
    pending: set[Future[tuple[int, str, bool, str | None]]] = set()
    paused = False

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        for _ in range(min(max_in_flight, total)):
            if stop_event is not None and stop_event.is_set():
                paused = True
                break
            pending.add(pool.submit(_transfer_one, next(row_iter)))

        while pending:
            done_futs, pending = wait(pending, return_when=FIRST_COMPLETED)
            for fut in done_futs:
                row_id, dest_str, skipped, err = fut.result()
                if err is not None:
                    fail_batch.append((row_id, False, err))
                    failed += 1
                    if on_progress:
                        on_progress(f"Warning: {err}")
                else:
                    db_batch.append((row_id, dest_str))
                    transferred += 1
                    if skipped:
                        skipped_existing += 1
                done_count = transferred + failed
                if on_progress and done_count % 50 == 0:
                    on_progress(f"Transferred {transferred}/{total} files to NAS...")

            if len(db_batch) >= 25:
                db.update_transfers_batch(db_batch)
                db_batch.clear()
            if len(fail_batch) >= 10:
                db.update_verifies_batch(fail_batch)
                fail_batch.clear()

            if stop_event is not None and stop_event.is_set():
                paused = True
                continue

            while len(pending) < max_in_flight:
                try:
                    next_row = next(row_iter)
                except StopIteration:
                    break
                pending.add(pool.submit(_transfer_one, next_row))

    if db_batch:
        db.update_transfers_batch(db_batch)
        db_batch.clear()
    if fail_batch:
        db.update_verifies_batch(fail_batch)
        fail_batch.clear()

    if paused and on_progress:
        on_progress(
            f"Paused transfer at {transferred}/{total} files. Remaining: {total - transferred - failed}."
        )

    return {"transferred": transferred, "skipped_existing": skipped_existing, "failed": failed}
