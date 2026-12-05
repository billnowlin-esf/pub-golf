"""Register, sign in, sign out.

The session token travels in an HttpOnly, SameSite=Strict cookie, so page
scripts (and any injected script) cannot read it.
"""

from __future__ import annotations

import sqlite3
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .. import db
from ..deps import client_ip, enforce, get_db, get_state
from ..ratelimit import LOGIN_PER_IP, LOGIN_PER_USER, REGISTER_PER_IP
from ..security import hash_password, needs_rehash, new_session_token, token_hash_if_valid, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])

USERNAME_PATTERN = r"^[A-Za-z0-9_.-]{3,32}$"


class RegisterBody(BaseModel):
    username: str = Field(pattern=USERNAME_PATTERN)
    password: str = Field(min_length=10, max_length=200)
    display_name: str = Field(default="", max_length=40)


class LoginBody(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=200)


def _start_session(request: Request, response: Response, conn: sqlite3.Connection, user_id: int) -> None:
    settings = get_state(request).settings
    token, token_hash = new_session_token(settings.session_signing_key)
    now = int(time.time())
    conn.execute(
        "INSERT INTO sessions (user_id, token_hash, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (user_id, token_hash, now, now + settings.session_ttl_seconds),
    )
    response.set_cookie(
        settings.session_cookie,
        token,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
    )


@router.post("/register", status_code=201)
def register(body: RegisterBody, request: Request, response: Response,
             conn: sqlite3.Connection = Depends(get_db)) -> dict:
    enforce(request, f"register:ip:{client_ip(request)}", REGISTER_PER_IP)
    password_hash = hash_password(body.password)  # slow; done outside the write lock
    now = int(time.time())
    try:
        with db.transaction(conn):
            cur = conn.execute(
                "INSERT INTO users (username, username_norm, display_name, password_hash, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (body.username, body.username.lower(), body.display_name.strip() or body.username,
                 password_hash, now, now),
            )
            _start_session(request, response, conn, cur.lastrowid)
            get_state(request).events.record(conn, "registered", category="auth", user_id=cur.lastrowid,
                                             ip=client_ip(request))
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="username already taken") from None
    return {"id": cur.lastrowid, "username": body.username}


@router.post("/login")
def login(body: LoginBody, request: Request, response: Response,
          conn: sqlite3.Connection = Depends(get_db)) -> dict:
    norm = body.username.strip().lower()
    enforce(request, f"login:ip:{client_ip(request)}", LOGIN_PER_IP)
    enforce(request, f"login:user:{norm}", LOGIN_PER_USER)
    row = conn.execute("SELECT id, password_hash FROM users WHERE username_norm = ?", (norm,)).fetchone()
    events = get_state(request).events
    if not verify_password(row["password_hash"] if row else None, body.password):
        # Never record the attempted username: it is sometimes a mistyped password.
        events.record(conn, "login_failed", category="auth", level="warning",
                      user_id=row["id"] if row else None, ip=client_ip(request),
                      detail={"known_user": row is not None})
        raise HTTPException(status_code=401, detail="wrong username or password")
    new_hash = hash_password(body.password) if needs_rehash(row["password_hash"]) else None
    with db.transaction(conn):
        if new_hash:
            conn.execute("UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
                         (new_hash, int(time.time()), row["id"]))
        _start_session(request, response, conn, row["id"])
        events.record(conn, "login", category="auth", user_id=row["id"], ip=client_ip(request),
                      detail={"rehashed": bool(new_hash)})
    return {"id": row["id"]}


@router.post("/logout")
def logout(request: Request, response: Response, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    token_hash = token_hash_if_valid(get_state(request).settings.session_signing_key,
                                     request.cookies.get(get_state(request).settings.session_cookie))
    if token_hash is not None:
        with db.transaction(conn):
            session = conn.execute("SELECT user_id FROM sessions WHERE token_hash = ? AND revoked_at IS NULL",
                                   (token_hash,)).fetchone()
            if session is not None:
                conn.execute("UPDATE sessions SET revoked_at = ? WHERE token_hash = ?",
                             (int(time.time()), token_hash))
                get_state(request).events.record(conn, "logout", category="auth", user_id=session["user_id"],
                                                 ip=client_ip(request))
    settings = get_state(request).settings
    response.delete_cookie(settings.session_cookie, path="/", secure=settings.cookie_secure,
                           httponly=True, samesite="strict")
    return {"status": "signed out"}
