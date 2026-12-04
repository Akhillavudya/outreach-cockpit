"""Timestamped copies before anything gets overwritten.

There is no IT department here. A bad merge, a crash mid-write, or a
mistaken re-run should never be able to cost you a fortnight of call notes.
"""

from __future__ import annotations

import datetime as dt
import os
import shutil

KEEP = 20


def snapshot(path: str, backup_dir: str) -> str | None:
    """Copy path into backup_dir with a timestamp. Returns the copy's path."""
    if not os.path.exists(path):
        return None
    os.makedirs(backup_dir, exist_ok=True)

    stem, ext = os.path.splitext(os.path.basename(path))
    stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    dest = os.path.join(backup_dir, f"{stem}_{stamp}{ext}")
    shutil.copy2(path, dest)

    _prune(backup_dir, stem, ext)
    return dest


def _prune(backup_dir: str, stem: str, ext: str) -> None:
    """Keep the most recent KEEP copies of this workbook, drop the rest."""
    entries = sorted(
        (e for e in os.listdir(backup_dir)
         if e.startswith(stem + "_") and e.endswith(ext)),
        reverse=True,
    )
    for old in entries[KEEP:]:
        try:
            os.remove(os.path.join(backup_dir, old))
        except OSError:
            pass


def is_locked(path: str) -> bool:
    """True if the workbook is open in Excel and can't be rewritten yet."""
    if not os.path.exists(path):
        return False
    try:
        with open(path, "a+b"):
            return False
    except (PermissionError, OSError):
        return True
