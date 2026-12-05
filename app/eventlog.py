"""The event log behind Admin > Logs.

Every feature records what it does here, so it is visible to admins without
access to Railway's process logs. Each event is also written to Python logging.

Rules for callers:
  * Never put secrets in `detail`: no passwords, tokens, keys or session ids.
  * Don't record free text a user typed into a credential field. A failed
    login records the user id if the account exists, never the attempted name,
    since people sometimes type a password into the username box.
  * IP addresses are personal data. They are stored encrypted (ip_enc).

Logging must never break the feature that logs, so write errors are reported
to Python logging and swallowed.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from pathlib import Path

from . import db
from .crypto import DecryptionError, FieldCipher

log = logging.getLogger("pubgolf.events")

LEVELS = ("info", "warning", "error")
IP_CONTEXT = "event_log.ip_enc"
MAX_DETAIL_CHARS = 2000
DEFAULT_RETENTION_DAYS = 90


class EventLog:
    def __init__(self, db_path: Path, cipher: FieldCipher):
        self.db_path = db_path
        self.cipher = cipher

    def record(self, conn: sqlite3.Connection, event: str, *, category: str, level: str = "info",
               user_id: int | None = None, ip: str | None = None, detail: dict | None = None) -> None:
        """Write on the caller's connection, inside its transaction if it has one."""
        if level not in LEVELS:
            raise ValueError(f"level must be one of {LEVELS}")
        detail_json = json.dumps(detail or {}, separators=(",", ":"), default=str)
        if len(detail_json) > MAX_DETAIL_CHARS:
            detail_json = json.dumps({"truncated": detail_json[:MAX_DETAIL_CHARS]})
        getattr(log, level)("%s %s user=%s %s", category, event, user_id, detail_json)
        try:
            conn.execute(
                "INSERT INTO event_log (at, level, category, event, user_id, ip_enc, detail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (int(time.time()), level, category, event, user_id,
                 self.cipher.encrypt(ip, IP_CONTEXT) if ip else None, detail_json),
            )
        except sqlite3.Error:
            log.exception("could not write event %s to event_log", event)

    def write(self, event: str, **kwargs) -> None:
        """Write on a short-lived connection of its own.

        Use only when the caller holds no open write transaction (background
        tasks, or request code before it starts one), or SQLite will wait on
        the caller's own lock.
        """
        try:
            conn = db.connect(self.db_path)
        except sqlite3.Error:
            log.exception("could not open database to write event %s", event)
            return
        try:
            self.record(conn, event, **kwargs)
        finally:
            conn.close()

    def recent(self, conn: sqlite3.Connection, *, limit: int = 100, before_id: int | None = None,
             category: str | None = None, level: str | None = None) -> list[dict]:
        where, args = [], []
        if before_id is not None:
            where.append("e.id < ?")
            args.append(before_id)
        if category:
            where.append("e.category = ?")
            args.append(category)
        if level:
            where.append("e.level = ?")
            args.append(level)
        sql = ("SELECT e.*, u.username FROM event_log e LEFT JOIN users u ON u.id = e.user_id"
               + (" WHERE " + " AND ".join(where) if where else "")
               + " ORDER BY e.id DESC LIMIT ?")
        rows = conn.execute(sql, (*args, limit)).fetchall()
        return [{
            "id": r["id"],
            "at": r["at"],
            "level": r["level"],
            "category": r["category"],
            "event": r["event"],
            "user_id": r["user_id"],
            "username": r["username"],
            "ip": self._ip(r["ip_enc"]),
            "detail": json.loads(r["detail"]),
        } for r in rows]

    def _ip(self, token: str | None) -> str | None:
        if not token:
            return None
        try:
            return self.cipher.decrypt(token, IP_CONTEXT)
        except DecryptionError:
            return "<undecryptable>"

    @staticmethod
    def prune(conn: sqlite3.Connection, retention_days: int) -> int:
        cutoff = int(time.time()) - retention_days * 86400
        return conn.execute("DELETE FROM event_log WHERE at < ?", (cutoff,)).rowcount
