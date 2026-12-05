"""The crew: who uses the app, and what has happened. /api/crew

Pub Golf has no strict roles: anyone signed in can see who else is here (to
link a player to an account, or to invite someone who's missing) and can read
the activity log. The log is the same event log as Admin > Logs, minus IP
addresses, which stay admin-only.
"""

from __future__ import annotations

import json
import sqlite3

from fastapi import APIRouter, Depends, Query

from core.deps import current_user, get_db

router = APIRouter(prefix="/api/crew", tags=["crew"])

# What each filter on the Activity screen covers.
SCOPES = {
    "games": ("game", "bars", "settings"),
    "people": ("auth", "account", "admin"),
    "system": ("system", "security", "testing", "map"),
}


@router.get("/people")
def people(user: sqlite3.Row = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Everyone with an account, and the names used for players so far
    (suggestions when adding players to a new game)."""
    users = conn.execute(
        "SELECT u.id, u.username, u.display_name, u.is_admin, u.is_owner, u.created_at, "
        "(SELECT COUNT(DISTINCT p.game_id) FROM game_players p JOIN games g ON g.id = p.game_id "
        " WHERE p.user_id = u.id AND p.deleted_at IS NULL AND g.deleted_at IS NULL) AS games "
        "FROM users u ORDER BY COALESCE(NULLIF(u.display_name, ''), u.username) COLLATE NOCASE, u.id").fetchall()
    names = conn.execute(
        "SELECT p.name, MAX(p.user_id) AS user_id, COUNT(DISTINCT p.game_id) AS games, MAX(p.created_at) AS last "
        "FROM game_players p JOIN games g ON g.id = p.game_id "
        "WHERE p.deleted_at IS NULL AND g.deleted_at IS NULL "
        "GROUP BY p.name COLLATE NOCASE ORDER BY last DESC LIMIT 300").fetchall()
    return {
        "users": [{"id": u["id"], "username": u["username"], "display_name": u["display_name"],
                   "is_admin": bool(u["is_admin"]), "is_owner": bool(u["is_owner"]),
                   "created_at": u["created_at"], "games": u["games"]} for u in users],
        "names": [{"name": n["name"], "user_id": n["user_id"], "games": n["games"]} for n in names],
    }


@router.get("/log")
def log(
    user: sqlite3.Row = Depends(current_user),
    conn: sqlite3.Connection = Depends(get_db),
    limit: int = Query(50, ge=1, le=200),
    before_id: int | None = Query(None, ge=1, le=2**62, description="page back: pass the smallest id you have"),
    scope: str | None = Query(None, pattern="^(" + "|".join(SCOPES) + ")$"),
    game_id: str | None = Query(None, max_length=36),
) -> dict:
    """Newest first; page with before_id. No IP addresses."""
    where, args = [], []
    if before_id is not None:
        where.append("e.id < ?")
        args.append(before_id)
    if scope:
        where.append("e.category IN (" + ", ".join("?" * len(SCOPES[scope])) + ")")
        args.extend(SCOPES[scope])
    if game_id:
        where.append("e.category = 'game' AND json_extract(e.detail, '$.game_id') = ?")
        args.append(game_id)
    rows = conn.execute(
        "SELECT e.id, e.at, e.level, e.category, e.event, e.user_id, e.detail, u.username, u.display_name "
        "FROM event_log e LEFT JOIN users u ON u.id = e.user_id"
        + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY e.id DESC LIMIT ?",
        (*args, limit)).fetchall()
    events = [{"id": r["id"], "at": r["at"], "level": r["level"], "category": r["category"], "event": r["event"],
               "user_id": r["user_id"], "who": (r["display_name"] or r["username"]) if r["user_id"] else None,
               "detail": json.loads(r["detail"])} for r in rows]
    return {"events": events, "next_before_id": events[-1]["id"] if len(events) == limit else None}
