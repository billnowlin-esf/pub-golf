"""SQLite storage: connections, startup migration, and the single-writer lock.

The database is one SQLite file in WAL mode on the persistent volume. Only one
process may ever write it. Railway already refuses to mount a volume into two
deployments at once and does not allow replicas on a service with a volume.
The writer lock below also covers the in-container case, such as someone
starting uvicorn with --workers 2: the second process waits instead of
corrupting the file.
"""

from __future__ import annotations

import fcntl
import logging
import os
import re
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from . import schema

log = logging.getLogger("core.db")

_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


def connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=10, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    # FULL: every commit is fsynced. Write volume is tiny; durability matters more.
    conn.execute("PRAGMA synchronous = FULL")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """BEGIN IMMEDIATE ... COMMIT, rolling back on error."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


class WriterLock:
    """Exclusive advisory lock on a file next to the database."""

    def __init__(self, path: Path):
        self.path = path
        self._fd: int | None = None

    def try_acquire(self) -> bool:
        if self._fd is not None:
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            return False
        os.ftruncate(fd, 0)
        os.write(fd, f"{os.getpid()}\n".encode())
        self._fd = fd
        return True

    def release(self) -> None:
        if self._fd is not None:
            fcntl.flock(self._fd, fcntl.LOCK_UN)
            os.close(self._fd)
            self._fd = None


def _check_ident(name: str) -> str:
    if not _IDENT.match(name):
        raise ValueError(f"unsafe SQL identifier: {name!r}")
    return name


def migrate(conn: sqlite3.Connection, app_version: str) -> list[str]:
    """Create missing tables, add missing columns and indexes. Returns what changed."""
    mode = conn.execute("PRAGMA journal_mode = WAL").fetchone()[0]
    if str(mode).lower() != "wal":
        raise RuntimeError(f"could not enable WAL mode (got {mode!r})")

    changes: list[str] = []
    with transaction(conn):
        existing = {
            row["name"]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        for table, columns in schema.all_tables().items():
            _check_ident(table)
            if table not in existing:
                cols = ", ".join(f"{_check_ident(c)} {d}" for c, d in columns)
                conn.execute(f"CREATE TABLE {table} ({cols})")
                changes.append(f"create table {table}")
                continue
            have = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
            for col, definition in columns:
                if col in have:
                    continue
                upper = definition.upper()
                if "PRIMARY KEY" in upper or "UNIQUE" in upper:
                    raise RuntimeError(f"cannot add {table}.{col}: PRIMARY KEY/UNIQUE not allowed")
                if "NOT NULL" in upper and "DEFAULT" not in upper:
                    raise RuntimeError(f"cannot add {table}.{col}: NOT NULL needs a DEFAULT")
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {_check_ident(col)} {definition}")
                changes.append(f"add column {table}.{col}")

        for name, (unique, target) in schema.all_indexes().items():
            _check_ident(name)
            kind = "UNIQUE INDEX" if unique else "INDEX"
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'index' AND name = ?", (name,)
            ).fetchone()
            if not exists:
                conn.execute(f"CREATE {kind} {name} ON {target}")
                changes.append(f"create index {name}")

        changes += ensure_triggers(conn)

        conn.execute(
            "INSERT INTO meta (key, value) VALUES ('schema_app_version', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (app_version,),
        )
        conn.execute(
            "INSERT INTO meta (key, value) VALUES ('migrated_at', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (str(int(time.time())),),
        )
    for change in changes:
        log.info("migration: %s", change)
    return changes


def ensure_triggers(conn: sqlite3.Connection) -> list[str]:
    """Create missing triggers and replace changed ones. Call inside a transaction."""
    changes: list[str] = []
    for name, sql in schema.all_triggers().items():
        _check_ident(name)
        row = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name = ?",
                           (name,)).fetchone()
        if row is not None and row["sql"] == sql:
            continue
        if row is not None:
            conn.execute(f"DROP TRIGGER {name}")
        conn.execute(sql)
        changes.append(f"{'replace' if row else 'create'} trigger {name}")
    return changes


def drop_triggers(conn: sqlite3.Connection) -> None:
    """Testing reset only, inside its transaction; ensure_triggers puts them back."""
    for name in schema.all_triggers():
        conn.execute(f"DROP TRIGGER IF EXISTS {_check_ident(name)}")
