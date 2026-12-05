"""Health endpoints. Not under /api, so the startup gate never blocks them."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.version import VERSION

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
def live() -> dict:
    """The process is up and serving HTTP. Railway's health check uses this."""
    return {"status": "live"}


@router.get("/ready")
def ready(request: Request) -> JSONResponse:
    """200 only once startup (writer lock + migrations) has finished."""
    st = request.app.state.core
    if st.ready:
        return JSONResponse({"status": "ready", "version": VERSION})
    if st.startup_error:
        return JSONResponse({"status": "failed", "error": st.startup_error}, status_code=503)
    return JSONResponse({"status": "starting"}, status_code=503)
