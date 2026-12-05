"""The signed-in user's own account."""

import sqlite3

from fastapi import APIRouter, Depends

from ..deps import current_user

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
