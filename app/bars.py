"""The bar directory: /api/bars.

Bars are shared by every game. A hole points at a bar and keeps its own copy
of the name. Writes follow the offline pattern (client-made id, fence,
final refusals), like app/games.py.
"""

from __future__ import annotations

import sqlite3
import time
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request
from pydantic import BaseModel, Field, StringConstraints, model_validator

from core import db
from core.deps import client_ip, current_user, get_db, get_state
from core.fence import Fence, FenceResult, FinalRefusal, check_and_advance, require_fence

from . import live
from .games import UUID_PATTERN

router = APIRouter(prefix="/api/bars", tags=["bars"])

BAR_ID = Path(pattern=UUID_PATTERN)
MAX_BARS = 2000


class BarBody(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    address: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    notes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""

    @model_validator(mode="after")
    def _both_or_neither(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("lat and lng go together")
        return self


def _bar(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "name": row["name"], "address": row["address"], "lat": row["lat"],
            "lng": row["lng"], "notes": row["notes"], "updated_at": row["updated_at"], "games": row["games"]}


# games: how many games (not deleted) have a hole at this bar.
_SELECT = ("SELECT b.*, (SELECT COUNT(DISTINCT h.game_id) FROM game_holes h JOIN games g ON g.id = h.game_id "
           "WHERE h.bar_id = b.id AND h.deleted_at IS NULL AND g.deleted_at IS NULL) AS games FROM bars b")


@router.get("")
def list_bars(user: sqlite3.Row = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    rows = conn.execute(_SELECT + " WHERE b.deleted_at IS NULL ORDER BY b.name COLLATE NOCASE, b.id").fetchall()
    return {"bars": [_bar(r) for r in rows]}


def _refused(request: Request, conn: sqlite3.Connection, user: sqlite3.Row, bar_id: str,
             refusal: FinalRefusal) -> FinalRefusal:
    get_state(request).events.record(
        conn, "bar_change_refused", category="bars", level="warning", user_id=user["id"],
        ip=client_ip(request), detail={"bar_id": bar_id, "reason": refusal.reason})
    return refusal


@router.put("/{bar_id}")
def put_bar(body: BarBody, request: Request, bar_id: str = BAR_ID, fence: Fence = Depends(require_fence),
            user: sqlite3.Row = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Create or change a bar. Renaming it renames the hole in games that
    aren't finished; finished scorecards keep the name they were played under."""
    now = int(time.time())
    touched: list[tuple[str, int]] = []
    try:
        with db.transaction(conn):
            result = check_and_advance(conn, f"bar:{bar_id}", fence.device_id, fence.seq)
            if result is FenceResult.DUPLICATE:
                return {"status": "duplicate"}
            if result is FenceResult.STALE:
                raise FinalRefusal(409, "stale: a newer change from this device was already applied")
            existing = conn.execute("SELECT name, deleted_at FROM bars WHERE id = ?", (bar_id,)).fetchone()
            if existing is not None and existing["deleted_at"] is not None:
                raise FinalRefusal(410, "the bar was deleted")
            if existing is None:
                # Removed bars stay in the table, so they count too, up to four times the limit.
                kept, ever = conn.execute(
                    "SELECT COALESCE(SUM(deleted_at IS NULL), 0), COUNT(*) FROM bars").fetchone()
                if kept >= MAX_BARS or ever >= MAX_BARS * 4:
                    raise FinalRefusal(422, "the bar directory is full")
                conn.execute(
                    "INSERT INTO bars (id, name, address, lat, lng, notes, created_by, created_at, updated_by, "
                    "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (bar_id, body.name, body.address, body.lat, body.lng, body.notes, user["id"], now,
                     user["id"], now))
            else:
                conn.execute("UPDATE bars SET name = ?, address = ?, lat = ?, lng = ?, notes = ?, updated_by = ?, "
                             "updated_at = ? WHERE id = ?",
                             (body.name, body.address, body.lat, body.lng, body.notes, user["id"], now, bar_id))
                # Open games show the bar's place on the map and its name: bump them so apps reload.
                games = [r["id"] for r in conn.execute(
                    "SELECT DISTINCT g.id FROM games g JOIN game_holes h ON h.game_id = g.id "
                    "WHERE h.bar_id = ? AND h.deleted_at IS NULL AND g.deleted_at IS NULL "
                    "AND g.status != 'finished'", (bar_id,))]
                for game_id in games:
                    conn.execute("UPDATE game_holes SET bar_name = ? WHERE game_id = ? AND bar_id = ? "
                                 "AND deleted_at IS NULL", (body.name, game_id, bar_id))
                    conn.execute("UPDATE games SET rev = rev + 1, updated_at = ? WHERE id = ?", (now, game_id))
                    touched.append((game_id, conn.execute("SELECT rev FROM games WHERE id = ?",
                                                          (game_id,)).fetchone()[0]))
            get_state(request).events.record(
                conn, "bar_added" if existing is None else "bar_changed", category="bars", user_id=user["id"],
                ip=client_ip(request),
                detail={"bar_id": bar_id, "bar": body.name, "on_map": body.lat is not None,
                        **({"was": existing["name"]} if existing is not None and existing["name"] != body.name
                           else {})})
    except FinalRefusal as refusal:
        raise _refused(request, conn, user, bar_id, refusal) from None
    live.publish(request, {"type": "bars"})
    for game_id, rev in touched:
        live.publish(request, {"type": "game", "id": game_id, "rev": rev})
    row = conn.execute(_SELECT + " WHERE b.id = ?", (bar_id,)).fetchone()
    return {"status": "applied", "bar": _bar(row)}


@router.delete("/{bar_id}")
def delete_bar(request: Request, bar_id: str = BAR_ID, fence: Fence = Depends(require_fence),
               user: sqlite3.Row = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Soft delete. Holes that used the bar keep its name and lose their map pin."""
    now = int(time.time())
    try:
        with db.transaction(conn):
            result = check_and_advance(conn, f"bar:{bar_id}", fence.device_id, fence.seq)
            if result is FenceResult.DUPLICATE:
                return {"status": "duplicate"}
            if result is FenceResult.STALE:
                raise FinalRefusal(409, "stale: a newer change from this device was already applied")
            existing = conn.execute("SELECT name, deleted_at FROM bars WHERE id = ?", (bar_id,)).fetchone()
            if existing is None:
                raise FinalRefusal(404, "no such bar")
            if existing["deleted_at"] is None:
                conn.execute("UPDATE bars SET deleted_at = ?, updated_by = ?, updated_at = ? WHERE id = ?",
                             (now, user["id"], now, bar_id))
                get_state(request).events.record(conn, "bar_deleted", category="bars", user_id=user["id"],
                                                 ip=client_ip(request),
                                                 detail={"bar_id": bar_id, "bar": existing["name"]})
    except FinalRefusal as refusal:
        raise _refused(request, conn, user, bar_id, refusal) from None
    live.publish(request, {"type": "bars"})
    return {"status": "applied"}
