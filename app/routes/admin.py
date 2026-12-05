"""Admin-only endpoints. Every route here depends on require_admin."""

import sqlite3

from fastapi import APIRouter, Depends

from ..deps import get_db, require_admin

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


@router.get("/stats")
def stats(conn: sqlite3.Connection = Depends(get_db)) -> dict:
    return {
        "users": conn.execute("SELECT COUNT(*) FROM users").fetchone()[0],
        "active_sessions": conn.execute(
            "SELECT COUNT(*) FROM sessions WHERE revoked_at IS NULL AND expires_at > strftime('%s','now')"
        ).fetchone()[0],
    }
