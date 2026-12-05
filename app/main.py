"""ASGI entry point: `uvicorn app.main:app`.

Startup order:
  1. Settings are validated at import. A misconfigured process exits at once,
     so Railway's ON_FAILURE restart policy shows the failure.
  2. The server starts listening. /health/live answers immediately.
  3. In the background: take the writer lock, run migrations, mark ready.
     Until then /api/* answers 503 and /health/ready answers 503.
  4. The encrypted-backup timer starts.
On shutdown (SIGTERM): stop the timer, write a final backup, release the lock.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.staticfiles import StaticFiles

from . import db
from .backup import backup_loop, write_encrypted_backup
from .config import Settings, load_settings
from .deps import api_guard
from .middleware import HeadersMiddleware, ProxyPeerLogMiddleware, StartupGateMiddleware
from .routes import account, admin, auth, health, meta, testing
from .state import AppState
from .version import VERSION

log = logging.getLogger("pubgolf")

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


def _hard_exit() -> None:
    # Exit non-zero so Railway's ON_FAILURE restart policy applies.
    os._exit(3)


async def _startup(st: AppState, on_fatal: Callable[[], None]) -> None:
    s = st.settings
    try:
        s.data_dir.mkdir(parents=True, exist_ok=True)
        waited = 0
        while not st.lock.try_acquire():
            if waited % 30 == 0:
                log.error("another process holds %s; waiting. Run exactly one worker per volume.", s.lock_path)
            await asyncio.sleep(1)
            waited += 1
        conn = db.connect(s.db_path)
        try:
            await asyncio.to_thread(db.migrate, conn, VERSION)
        finally:
            conn.close()
        st.ready = True
        log.info("ready: version %s, env %s, data in %s", VERSION, s.app_env, s.data_dir)
        st.tasks.append(asyncio.create_task(
            backup_loop(s.db_path, s.backup_path, s.backup_encryption_key, s.backup_interval_seconds)
        ))
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        st.startup_error = f"{type(exc).__name__}: {exc}"
        log.exception("startup failed")
        on_fatal()


def create_app(settings: Settings | None = None, on_fatal: Callable[[], None] = _hard_exit) -> FastAPI:
    st = AppState(settings or load_settings())

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        st.tasks.append(asyncio.create_task(_startup(st, on_fatal)))
        try:
            yield
        finally:
            for task in st.tasks:
                task.cancel()
            await asyncio.gather(*st.tasks, return_exceptions=True)
            st.tasks.clear()
            if st.ready:
                try:
                    await asyncio.to_thread(write_encrypted_backup, st.settings.db_path,
                                            st.settings.backup_path, st.settings.backup_encryption_key)
                    log.info("final encrypted backup written")
                except Exception:
                    log.exception("final backup failed")
            st.ready = False
            st.lock.release()

    app = FastAPI(
        title="Pub Golf",
        version=VERSION,
        lifespan=lifespan,
        docs_url=None if st.settings.app_env == "production" else "/api/docs",
        redoc_url=None,
        openapi_url=None if st.settings.app_env == "production" else "/api/openapi.json",
    )
    app.state.pg = st

    app.include_router(health.router)
    guarded = [Depends(api_guard)]
    for module in (meta, auth, account, admin):
        app.include_router(module.router, dependencies=guarded)
    if st.settings.enable_test_reset:
        app.include_router(testing.router, dependencies=guarded)
        log.warning("ENABLE_TEST_RESET is on: POST /api/testing/reset wipes the database")

    if STATIC_DIR.is_dir():
        app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")

    # Added last = outermost. Headers wraps the gate so 503s get headers too.
    app.add_middleware(StartupGateMiddleware, state_getter=lambda: st)
    app.add_middleware(HeadersMiddleware)
    if st.settings.log_proxy_peers:
        app.add_middleware(ProxyPeerLogMiddleware, trusted_proxies=st.settings.trusted_proxies)
        log.warning("LOG_PROXY_PEERS is on: logging socket peers and forwarding headers")
    return app


logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
app = create_app()
