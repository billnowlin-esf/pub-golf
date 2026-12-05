"""Bootstrap the first admin, who becomes the protected owner.

While no admin exists, a signed-in user who knows ADMIN_BOOTSTRAP_PASSWORD
can make themselves admin and owner. Once any admin exists this endpoint
refuses, whatever password is given. On deployed environments the app won't
start while no admin exists and the password is unset (see main._startup).

The owner can't be demoted or deleted; the database enforces it (schema.TRIGGERS).
"""

from __future__ import annotations

import hashlib
import hmac
import sqlite3
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import db
from ..deps import client_ip, current_user, enforce, get_db, get_state
from ..ratelimit import BOOTSTRAP_PER_IP

router = APIRouter(prefix="/api/admin/bootstrap", tags=["admin"])


def admin_exists(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM users WHERE is_admin = 1 LIMIT 1").fetchone() is not None


def _matches(given: str, expected: str) -> bool:
    # Hash first so the comparison is constant-time regardless of length.
    return hmac.compare_digest(hashlib.sha256(given.encode()).digest(),
                               hashlib.sha256(expected.encode()).digest())


@router.get("")
def status(request: Request, user: sqlite3.Row = Depends(current_user),
           conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Whether the client should offer the bootstrap screen."""
    configured = get_state(request).settings.admin_bootstrap_password is not None
    return {"available": configured and not admin_exists(conn)}


class BootstrapBody(BaseModel):
    bootstrap_password: str = Field(max_length=200)


@router.post("")
def bootstrap(body: BootstrapBody, request: Request, user: sqlite3.Row = Depends(current_user),
              conn: sqlite3.Connection = Depends(get_db)) -> dict:
    st = get_state(request)
    enforce(request, f"bootstrap:ip:{client_ip(request)}", BOOTSTRAP_PER_IP, user_id=user["id"])
    expected = st.settings.admin_bootstrap_password
    if expected is None:
        raise HTTPException(status_code=404, detail="bootstrap is not enabled")
    if admin_exists(conn):
        raise HTTPException(status_code=409, detail="an admin already exists")
    if not _matches(body.bootstrap_password, expected):
        st.events.record(conn, "bootstrap_failed", category="admin", level="warning",
                         user_id=user["id"], ip=client_ip(request))
        raise HTTPException(status_code=403, detail="wrong bootstrap password")
    with db.transaction(conn):
        if admin_exists(conn):  # re-check under the write lock
            raise HTTPException(status_code=409, detail="an admin already exists")
        conn.execute("UPDATE users SET is_admin = 1, is_owner = 1, updated_at = ? WHERE id = ?",
                     (int(time.time()), user["id"]))
        st.events.record(conn, "bootstrapped_owner", category="admin", level="warning",
                         user_id=user["id"], ip=client_ip(request),
                         detail={"next_step": "remove ADMIN_BOOTSTRAP_PASSWORD from this environment"
                                 if st.settings.app_env != "testing" else None})
    return {"id": user["id"], "is_admin": True, "is_owner": True}
