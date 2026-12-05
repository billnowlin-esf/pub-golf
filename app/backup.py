"""One encrypted copy of the database, refreshed on a timer.

Each refresh takes a consistent snapshot with SQLite's online backup API,
encrypts it with BACKUP_ENCRYPTION_KEY, and atomically replaces the previous
copy. There is only ever one backup file. Restore with scripts/restore_backup.py.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
import time
from pathlib import Path

from .crypto import encrypt_file

log = logging.getLogger("pubgolf.backup")


def write_encrypted_backup(db_path: Path, backup_path: Path, key: bytes) -> None:
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    snapshot = backup_path.with_name(backup_path.name + ".snapshot")
    staged = backup_path.with_name(backup_path.name + ".tmp")
    try:
        src = sqlite3.connect(db_path)
        dst = sqlite3.connect(snapshot)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        encrypt_file(key, snapshot, staged)
        os.replace(staged, backup_path)
    finally:
        for leftover in (snapshot, staged):
            leftover.unlink(missing_ok=True)


async def backup_loop(db_path: Path, backup_path: Path, key: bytes, interval: int) -> None:
    while True:
        await asyncio.sleep(interval)
        started = time.monotonic()
        try:
            await asyncio.to_thread(write_encrypted_backup, db_path, backup_path, key)
            log.info("encrypted backup refreshed in %.2fs", time.monotonic() - started)
        except Exception:
            log.exception("encrypted backup failed; will retry next interval")
