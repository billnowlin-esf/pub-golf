"""Settings shared by everyone: /api/settings.

The seasonal theme is one value for the whole app. Whoever changes it changes
it for everybody, and every open app switches at once (app/live.py).
"""

from __future__ import annotations

import sqlite3
import time
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from core import db
from core.deps import client_ip, current_user, get_db, get_state

from . import live

router = APIRouter(prefix="/api/settings", tags=["settings"])

THEMES = ("none", "christmas", "thanksgiving", "halloween", "stpatricks")
Theme = Literal["none", "christmas", "thanksgiving", "halloween", "stpatricks"]


@router.get("/theme")
def get_theme(conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Public, so the sign-in screen is dressed up too."""
    return {"theme": live.current_theme(conn), "themes": list(THEMES)}


class ThemeBody(BaseModel):
    theme: Theme


@router.put("/theme")
def set_theme(body: ThemeBody, request: Request, user: sqlite3.Row = Depends(current_user),
              conn: sqlite3.Connection = Depends(get_db)) -> dict:
    now = int(time.time())
    with db.transaction(conn):
        before = live.current_theme(conn)
        if before != body.theme:
            conn.execute(
                "INSERT INTO app_settings (key, value, updated_by, updated_at) VALUES ('seasonal_theme', ?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_by = excluded.updated_by, "
                "updated_at = excluded.updated_at", (body.theme, user["id"], now))
            get_state(request).events.record(conn, "theme_changed", category="settings", user_id=user["id"],
                                             ip=client_ip(request), detail={"theme": body.theme, "was": before})
    if before != body.theme:
        live.publish(request, {"type": "theme", "theme": body.theme})
    return {"theme": body.theme}
