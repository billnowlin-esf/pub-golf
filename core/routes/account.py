"""The signed-in user's own account: profile, password, sessions, deletion.

All responses are no-store (the /api/account prefix). Every change is
recorded in the event log.
"""

from __future__ import annotations

import sqlite3
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .. import db
from ..deps import client_ip, current_user, enforce, get_db, get_state
from ..ratelimit import ACCOUNT_SENSITIVE_PER_USER
from ..security import hash_password, verify_password

router = APIRouter(prefix="/api/account", tags=["account"])


@router.get("/me")
def me(user: sqlite3.Row = Depends(current_user)) -> dict:
    return {
        "id": user["id"],
        "username": user["username"],
        "display_name": user["display_name"],
        "is_admin": bool(user["is_admin"]),
        "is_owner": bool(user["is_owner"]),
    }


def _clear_cookie(request: Request, response: Response) -> None:
    settings = get_state(request).settings
    response.delete_cookie(settings.session_cookie, path="/", secure=settings.cookie_secure,
                           httponly=True, samesite="strict")


def _check_password(request: Request, conn: sqlite3.Connection, user: sqlite3.Row, password: str,
                    action: str) -> None:
    enforce(request, f"{action}:user:{user['id']}", ACCOUNT_SENSITIVE_PER_USER, user_id=user["id"])
    if not verify_password(user["password_hash"], password):
        get_state(request).events.record(conn, f"{action}_failed", category="account", level="warning",
                                         user_id=user["id"], ip=client_ip(request),
                                         detail={"reason": "wrong password"})
        raise HTTPException(status_code=403, detail="wrong password")


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(min_length=10, max_length=200)


@router.post("/password")
def change_password(body: PasswordChange, request: Request, user: sqlite3.Row = Depends(current_user),
                    conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Change the password and sign out every other device. This one stays signed in."""
    _check_password(request, conn, user, body.current_password, "password_change")
    new_hash = hash_password(body.new_password)
    now = int(time.time())
    with db.transaction(conn):
        conn.execute("UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
                     (new_hash, now, user["id"]))
        revoked = conn.execute(
            "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND id != ? AND revoked_at IS NULL",
            (now, user["id"], user["session_id"])).rowcount
        get_state(request).events.record(conn, "password_changed", category="account", user_id=user["id"],
                                         ip=client_ip(request), detail={"other_sessions_revoked": revoked})
    return {"status": "changed", "other_sessions_revoked": revoked}


@router.post("/sign-out-everywhere")
def sign_out_everywhere(request: Request, response: Response, user: sqlite3.Row = Depends(current_user),
                        conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Revoke every session of this user, including this one."""
    with db.transaction(conn):
        revoked = conn.execute("UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                               (int(time.time()), user["id"])).rowcount
        get_state(request).events.record(conn, "signed_out_everywhere", category="account",
                                         user_id=user["id"], ip=client_ip(request),
                                         detail={"sessions_revoked": revoked})
    _clear_cookie(request, response)
    return {"status": "signed out", "sessions_revoked": revoked}


class DeleteAccount(BaseModel):
    password: str = Field(max_length=200)


@router.post("/delete")
def delete_account(body: DeleteAccount, request: Request, response: Response,
                   user: sqlite3.Row = Depends(current_user),
                   conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Delete the account and its sessions. The protected owner can't be deleted.

    App tables that reference users(id) decide what happens to the user's data
    (ON DELETE CASCADE or SET NULL). Event-log rows keep the event but lose
    the link to the user.
    """
    _check_password(request, conn, user, body.password, "account_delete")
    events = get_state(request).events
    if user["is_owner"]:
        events.record(conn, "account_delete_refused", category="account", level="warning",
                      user_id=user["id"], ip=client_ip(request), detail={"reason": "protected owner"})
        raise HTTPException(status_code=403, detail="the owner account can't be deleted")
    with db.transaction(conn):
        conn.execute("DELETE FROM users WHERE id = ?", (user["id"],))
        events.record(conn, "account_deleted", category="account", level="warning",
                      ip=client_ip(request), detail={"deleted_user_id": user["id"]})
    _clear_cookie(request, response)
    return {"status": "deleted"}
