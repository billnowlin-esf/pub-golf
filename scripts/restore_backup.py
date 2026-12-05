#!/usr/bin/env python3
"""Decrypt the encrypted database backup into a plain SQLite file.

  BACKUP_ENCRYPTION_KEY=... python3 scripts/restore_backup.py <backup.enc> <output.db>

The key must be the one from the environment that wrote the backup. The output
is a normal SQLite database. Stop the service before copying it over the live
database file, and remove any -wal and -shm files next to it.
"""

import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import _decode_key  # noqa: E402
from core.crypto import decrypt_file  # noqa: E402


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    if dst.exists():
        print(f"refusing to overwrite {dst}", file=sys.stderr)
        return 2
    key = _decode_key("BACKUP_ENCRYPTION_KEY", os.environ.get("BACKUP_ENCRYPTION_KEY", ""))
    try:
        decrypt_file(key, src, dst)
    except Exception:
        dst.unlink(missing_ok=True)  # never leave an unauthenticated partial file
        raise
    result = sqlite3.connect(dst).execute("PRAGMA integrity_check").fetchone()[0]
    print(f"restored to {dst} (integrity_check: {result})")
    return 0 if result == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
