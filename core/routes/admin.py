"""Admin-only endpoints. Every route here depends on require_admin.

Responses are no-store (the /api/admin prefix). The bootstrap endpoints, which
must work before any admin exists, are in bootstrap.py.
"""

from __future__ import annotations

import sqlite3
import time

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from .. import db
from ..deps import client_ip, enforce, get_db, get_state, require_admin
from ..eventlog import LEVELS
from ..ratelimit import ADMIN_WRITE_PER_USER

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


@router.get("/stats")
def stats(request: Request, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    st = get_state(request)
    return {
        "users": conn.execute("SELECT COUNT(*) FROM users").fetchone()[0],
        "admins": conn.execute("SELECT COUNT(*) FROM users WHERE is_admin = 1").fetchone()[0],
        "active_sessions": conn.execute(
            "SELECT COUNT(*) FROM sessions WHERE revoked_at IS NULL AND expires_at > strftime('%s','now')"
        ).fetchone()[0],
        "last_backup_at": st.last_backup_at,
        "last_backup_error": st.last_backup_error,
    }


@router.get("/logs")
def logs(
    request: Request,
    conn: sqlite3.Connection = Depends(get_db),
    limit: int = Query(100, ge=1, le=500),
    before_id: int | None = Query(None, ge=1, description="page back: pass the smallest id you have"),
    category: str | None = Query(None, max_length=32),
    level: str | None = Query(None, pattern="^(" + "|".join(LEVELS) + ")$"),
) -> dict:
    """Admin > Logs. Newest first; page with before_id."""
    events = get_state(request).events.recent(conn, limit=limit, before_id=before_id,
                                              category=category, level=level)
    return {"events": events, "next_before_id": events[-1]["id"] if len(events) == limit else None}


@router.get("/users")
def users(conn: sqlite3.Connection = Depends(get_db)) -> dict:
    rows = conn.execute(
        "SELECT id, username, display_name, is_admin, is_owner, created_at FROM users ORDER BY id"
    ).fetchall()
    return {"users": [{**dict(r), "is_admin": bool(r["is_admin"]), "is_owner": bool(r["is_owner"])}
                      for r in rows]}


class AdminFlag(BaseModel):
    is_admin: bool


@router.put("/users/{user_id}/admin")
def set_admin(user_id: int, body: AdminFlag, request: Request,
              actor: sqlite3.Row = Depends(require_admin),
              conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Grant or revoke admin. The protected owner can't be demoted (enforced by the database)."""
    enforce(request, f"admin_write:user:{actor['id']}", ADMIN_WRITE_PER_USER, user_id=actor["id"])
    events = get_state(request).events
    try:
        with db.transaction(conn):
            cur = conn.execute("UPDATE users SET is_admin = ?, updated_at = ? WHERE id = ?",
                               (int(body.is_admin), int(time.time()), user_id))
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="no such user")
            events.record(conn, "admin_granted" if body.is_admin else "admin_revoked", category="admin",
                          user_id=actor["id"], ip=client_ip(request), detail={"target_user_id": user_id})
    except sqlite3.IntegrityError as exc:
        if "protected owner" not in str(exc):
            raise
        events.record(conn, "owner_change_refused", category="admin", level="warning",
                      user_id=actor["id"], ip=client_ip(request), detail={"target_user_id": user_id})
        raise HTTPException(status_code=403, detail="the owner's admin rights can't be removed") from None
    return {"id": user_id, "is_admin": body.is_admin}
