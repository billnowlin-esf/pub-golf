"""Example feature API: /api/example/items. See app/example/__init__.py."""

from __future__ import annotations

import sqlite3
import time

from fastapi import APIRouter, Depends, Path, Request
from pydantic import BaseModel, Field

from core import db
from core.deps import client_ip, current_user, get_db, get_state
from core.fence import Fence, FenceResult, FinalRefusal, check_and_advance, require_fence

router = APIRouter(prefix="/api/example/items", tags=["example"])

ITEM_ID = Path(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def _item(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "text": row["text"], "done": bool(row["done"]),
            "created_by": row["created_by_name"], "updated_at": row["updated_at"]}


_SELECT = ("SELECT i.*, u.username AS created_by_name FROM example_items i "
           "LEFT JOIN users u ON u.id = i.created_by")


@router.get("")
def list_items(user: sqlite3.Row = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    rows = conn.execute(_SELECT + " WHERE i.deleted_at IS NULL ORDER BY i.created_at, i.id").fetchall()
    return {"items": [_item(r) for r in rows]}


class ItemBody(BaseModel):
    text: str = Field(min_length=1, max_length=200)
    done: bool = False


def _refused(request: Request, conn: sqlite3.Connection, user: sqlite3.Row, item_id: str,
             fence: Fence, refusal: FinalRefusal) -> FinalRefusal:
    """Record a final refusal after its transaction rolled back, then hand it back to raise."""
    get_state(request).events.record(
        conn, "item_change_refused", category="example", level="warning", user_id=user["id"],
        ip=client_ip(request),
        detail={"item_id": item_id, "reason": refusal.reason, "device_id": fence.device_id, "seq": fence.seq})
    return refusal


@router.put("/{item_id}")
def put_item(body: ItemBody, request: Request, item_id: str = ITEM_ID, fence: Fence = Depends(require_fence),
             user: sqlite3.Row = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Create or update an item (idempotent: the client picks the id)."""
    events = get_state(request).events
    now = int(time.time())
    try:
        with db.transaction(conn):
            result = check_and_advance(conn, f"example_item:{item_id}", fence.device_id, fence.seq)
            if result is FenceResult.DUPLICATE:
                return {"status": "duplicate"}
            if result is FenceResult.STALE:
                raise FinalRefusal(409, "stale: a newer change from this device was already applied")
            existing = conn.execute("SELECT deleted_at FROM example_items WHERE id = ?", (item_id,)).fetchone()
            if existing is not None and existing["deleted_at"] is not None:
                raise FinalRefusal(410, "gone: the item was deleted")
            if existing is None:
                conn.execute(
                    "INSERT INTO example_items (id, text, done, created_by, created_at, updated_by, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (item_id, body.text, int(body.done), user["id"], now, user["id"], now))
            else:
                conn.execute("UPDATE example_items SET text = ?, done = ?, updated_by = ?, updated_at = ? "
                             "WHERE id = ?", (body.text, int(body.done), user["id"], now, item_id))
            events.record(conn, "item_created" if existing is None else "item_updated", category="example",
                          user_id=user["id"], ip=client_ip(request), detail={"item_id": item_id})
    except FinalRefusal as refusal:
        raise _refused(request, conn, user, item_id, fence, refusal) from None
    row = conn.execute(_SELECT + " WHERE i.id = ?", (item_id,)).fetchone()
    return {"status": "applied", "item": _item(row)}


@router.delete("/{item_id}")
def delete_item(request: Request, item_id: str = ITEM_ID, fence: Fence = Depends(require_fence),
                user: sqlite3.Row = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Soft delete, so a late edit from another device is refused instead of re-creating it."""
    try:
        with db.transaction(conn):
            result = check_and_advance(conn, f"example_item:{item_id}", fence.device_id, fence.seq)
            if result is FenceResult.DUPLICATE:
                return {"status": "duplicate"}
            if result is FenceResult.STALE:
                raise FinalRefusal(409, "stale: a newer change from this device was already applied")
            existing = conn.execute("SELECT deleted_at FROM example_items WHERE id = ?", (item_id,)).fetchone()
            if existing is None:
                raise FinalRefusal(404, "no such item")
            if existing["deleted_at"] is None:
                conn.execute("UPDATE example_items SET deleted_at = ?, updated_by = ?, updated_at = ? WHERE id = ?",
                             (int(time.time()), user["id"], int(time.time()), item_id))
                get_state(request).events.record(conn, "item_deleted", category="example", user_id=user["id"],
                                                 ip=client_ip(request), detail={"item_id": item_id})
    except FinalRefusal as refusal:
        raise _refused(request, conn, user, item_id, fence, refusal) from None
    return {"status": "applied"}
