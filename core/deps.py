"""FastAPI dependencies shared by the route modules."""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterator
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request

from app.version import MIN_CLIENT_BUILD, parse

from . import db
from .clientip import resolve_client_ip
from .ratelimit import API_PER_IP, API_PER_USER, Limit
from .security import token_hash_if_valid
from .state import AppState

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def get_state(request: Request) -> AppState:
    return request.app.state.core


def client_ip(request: Request) -> str:
    st = get_state(request)
    peer = request.client.host if request.client else None
    return resolve_client_ip(peer, request.headers.get("x-forwarded-for"), st.settings.trusted_proxies)


def enforce(request: Request, key: str, limit: Limit, user_id: int | None = None) -> None:
    """Apply a rate limit. key is "<action>:<kind>:<identifier>"; only "<action>:<kind>" is logged."""
    st = get_state(request)
    retry_after = st.limiter.hit(key, limit)
    if retry_after is not None:
        if st.limiter.should_report(key):
            st.events.write("rate_limited", category="security", level="warning", user_id=user_id,
                            ip=client_ip(request), detail={"scope": ":".join(key.split(":")[:2]),
                                                           "path": request.url.path})
        raise HTTPException(
            status_code=429,
            detail="too many requests",
            headers={"Retry-After": str(retry_after)},
        )


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    conn = db.connect(get_state(request).settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


def _outdated_client(request: Request) -> str | None:
    """The X-Client-Build a write came with, if it's older than MIN_CLIENT_BUILD.

    Requests without the header (scripts, curl) are not checked.
    """
    build = request.headers.get("x-client-build")
    if not build:
        return None
    try:
        return build if parse(build) < parse(MIN_CLIENT_BUILD) else None
    except ValueError:
        return build[:20]


def api_guard(request: Request) -> None:
    """Applied to every /api route: per-IP rate limit, a same-origin check on
    writes, and a refusal of writes from clients older than MIN_CLIENT_BUILD.

    The session cookie is SameSite=Strict, which already stops cross-site
    requests from carrying it. The Origin check is a second layer.

    Outdated clients get 426, which the client outbox treats as "keep the
    change and wait for the update", never as a final refusal. Reads still
    work, so the client learns the minimum from the response headers.
    """
    enforce(request, f"api:ip:{client_ip(request)}", API_PER_IP)
    if request.method in UNSAFE_METHODS:
        outdated = _outdated_client(request)
        if outdated is not None:
            st = get_state(request)
            ip = client_ip(request)
            if st.limiter.should_report(f"outdated:{ip}"):
                st.events.write("outdated_client_refused", category="system", level="warning", ip=ip,
                                detail={"client_build": outdated, "min_client_build": MIN_CLIENT_BUILD,
                                        "path": request.url.path})
            raise HTTPException(status_code=426, detail="update required")
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc != request.headers.get("host"):
            get_state(request).events.write(
                "cross_origin_refused", category="security", level="warning", ip=client_ip(request),
                detail={"origin": origin[:200], "path": request.url.path})
            raise HTTPException(status_code=403, detail="cross-origin request refused")


def current_user(request: Request, conn: sqlite3.Connection = Depends(get_db)) -> sqlite3.Row:
    st = get_state(request)
    token_hash = token_hash_if_valid(st.settings.session_signing_key,
                                     request.cookies.get(st.settings.session_cookie))
    if token_hash is None:
        raise HTTPException(status_code=401, detail="not signed in")
    row = conn.execute(
        "SELECT u.*, s.id AS session_id FROM sessions s JOIN users u ON u.id = s.user_id "
        "WHERE s.token_hash = ? AND s.revoked_at IS NULL AND s.expires_at > ?",
        (token_hash, int(time.time())),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=401, detail="session expired")
    enforce(request, f"api:user:{row['id']}", API_PER_USER, user_id=row["id"])
    return row


def require_admin(user: sqlite3.Row = Depends(current_user)) -> sqlite3.Row:
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="admin only")
    return user
