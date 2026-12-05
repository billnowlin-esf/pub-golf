"""Public metadata the client needs before signing in."""

from fastapi import APIRouter

from app.version import MIN_CLIENT_BUILD, VERSION

router = APIRouter(prefix="/api/meta", tags=["meta"])


@router.get("/version")
def version() -> dict:
    """Clients compare their CLIENT_BUILD to min_client_build and block if older."""
    return {"version": VERSION, "min_client_build": MIN_CLIENT_BUILD}
