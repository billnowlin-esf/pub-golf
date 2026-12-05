"""Per-device sequence fence for offline edits.

Each device numbers its edits 1, 2, 3, ... per entity. An edit is applied only
if its sequence number is higher than the last one applied from that device for
that entity, so a delayed or replayed older edit can never overwrite a newer one.

Route handlers call check_and_advance() inside the same transaction as the
write it guards, then map the result to a response:
  APPLIED   -> 200, perform the write
  DUPLICATE -> 200, write already applied; the client drops the outbox item
  STALE     -> 409, final refusal; the client drops and logs the item
"""

from __future__ import annotations

import enum
import sqlite3
import time


class FenceResult(enum.Enum):
    APPLIED = "applied"
    DUPLICATE = "duplicate"
    STALE = "stale"


def check_and_advance(conn: sqlite3.Connection, entity: str, device_id: str, seq: int) -> FenceResult:
    """Must run inside an open transaction (see app.db.transaction)."""
    if not conn.in_transaction:
        raise RuntimeError("check_and_advance must run inside a transaction")
    if seq < 1:
        return FenceResult.STALE
    row = conn.execute(
        "SELECT last_seq FROM device_fences WHERE entity = ? AND device_id = ?",
        (entity, device_id),
    ).fetchone()
    if row is not None and seq < row["last_seq"]:
        return FenceResult.STALE
    if row is not None and seq == row["last_seq"]:
        return FenceResult.DUPLICATE
    conn.execute(
        "INSERT INTO device_fences (entity, device_id, last_seq, updated_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(entity, device_id) DO UPDATE SET last_seq = excluded.last_seq, "
        "updated_at = excluded.updated_at",
        (entity, device_id, seq, int(time.time())),
    )
    return FenceResult.APPLIED
