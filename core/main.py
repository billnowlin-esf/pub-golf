"""App factory for the template core. The ASGI entry point is app/main.py
(`uvicorn app.main:app`), which calls create_app().

Startup order:
  1. Settings are validated at import. A misconfigured process exits at once,
     so Railway's ON_FAILURE restart policy shows the failure.
  2. The server starts listening. /health/live answers immediately.
  3. In the background: take the writer lock, run migrations, check that an
     admin exists or can be bootstrapped, mark ready. Until then /api/* and
     /health/ready answer 503.
  4. The maintenance timer starts: encrypted backup, then event-log pruning.
On shutdown (SIGTERM): stop the timer, write a final backup, release the lock.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Callable
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI

from app import routes as app_routes
from app.version import VERSION

from . import client, db, identity
from .backup import write_encrypted_backup
from .config import Settings, load_settings
from .deps import api_guard
from .middleware import HeadersMiddleware, HttpsMiddleware, ProxyPeerLogMiddleware, StartupGateMiddleware
from .routes import account, admin, auth, bootstrap, health, meta, testing
from .state import AppState

log = logging.getLogger("core")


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
        await asyncio.to_thread(_prepare_database, st)
        st.ready = True
        log.info("ready: version %s, env %s, data in %s", VERSION, s.app_env, s.data_dir)
        st.tasks.append(asyncio.create_task(_maintenance_loop(st)))
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        st.startup_error = f"{type(exc).__name__}: {exc}"
        log.exception("startup failed")
        st.events.write("startup_failed", category="system", level="error",
                        detail={"version": VERSION, "error": st.startup_error})
        on_fatal()


def _prepare_database(st: AppState) -> None:
    s = st.settings
    conn = db.connect(s.db_path)
    try:
        changes = db.migrate(conn, VERSION)
        has_admin = bootstrap.admin_exists(conn)
        if not has_admin and s.admin_bootstrap_password is None and s.is_deployed:
            raise RuntimeError("no admin exists and ADMIN_BOOTSTRAP_PASSWORD is not set; "
                               "set it so the first admin can be bootstrapped")
        st.events.record(conn, "started", category="system", detail={
            "version": VERSION, "env": s.app_env, "migrations": changes,
            "admin_exists": has_admin, "bootstrap_enabled": s.admin_bootstrap_password is not None})
        if has_admin and s.admin_bootstrap_password is not None and s.app_env != "testing":
            st.events.record(conn, "bootstrap_password_still_set", category="admin", level="warning",
                             detail={"next_step": "remove ADMIN_BOOTSTRAP_PASSWORD from this environment"})
        removed = st.events.prune(conn, s.log_retention_days)
        if removed:
            log.info("pruned %d event-log rows older than %d days", removed, s.log_retention_days)
    finally:
        conn.close()


def _backup_once(st: AppState) -> None:
    s = st.settings
    try:
        write_encrypted_backup(s.db_path, s.backup_path, s.backup_encryption_key)
        st.last_backup_at, st.last_backup_error = int(time.time()), None
    except Exception as exc:
        st.last_backup_error = f"{type(exc).__name__}: {exc}"
        log.exception("encrypted backup failed")
        st.events.write("backup_failed", category="system", level="error",
                        detail={"error": st.last_backup_error})
        raise


def _prune_events(st: AppState) -> None:
    conn = db.connect(st.settings.db_path)
    try:
        st.events.prune(conn, st.settings.log_retention_days)
    finally:
        conn.close()


async def _maintenance_loop(st: AppState) -> None:
    while True:
        await asyncio.sleep(st.settings.backup_interval_seconds)
        for job in (_backup_once, _prune_events):
            try:
                await asyncio.to_thread(job, st)
            except Exception:
                log.exception("maintenance job %s failed; will retry next interval", job.__name__)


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
                    await asyncio.to_thread(_backup_once, st)
                    log.info("final encrypted backup written")
                except Exception:
                    pass  # already logged and recorded by _backup_once
            st.ready = False
            st.lock.release()

    app = FastAPI(
        title=identity.load().name,
        version=VERSION,
        lifespan=lifespan,
        docs_url=None if st.settings.app_env == "production" else "/api/docs",
        redoc_url=None,
        openapi_url=None if st.settings.app_env == "production" else "/api/openapi.json",
    )
    app.state.core = st

    app.include_router(health.router)
    guarded = [Depends(api_guard)]
    for module in (meta, auth, account, bootstrap, admin):
        app.include_router(module.router, dependencies=guarded)
    for router in app_routes.ROUTERS:
        app.include_router(router, dependencies=guarded)
    if st.settings.enable_test_reset:
        app.include_router(testing.router, dependencies=guarded)
        log.warning("ENABLE_TEST_RESET is on: POST /api/testing/reset wipes the database")

    client.mount(app)  # the PWA shell, /core/* and /app/* (after the API routes)

    # Added last = outermost. Headers wraps the gate so 503s get headers too.
    app.add_middleware(StartupGateMiddleware, state_getter=lambda: st)
    app.add_middleware(HeadersMiddleware)
    app.add_middleware(HttpsMiddleware, enforce=st.settings.is_deployed)
    if st.settings.log_proxy_peers:
        app.add_middleware(ProxyPeerLogMiddleware, trusted_proxies=st.settings.trusted_proxies)
        log.warning("LOG_PROXY_PEERS is on: logging socket peers and forwarding headers")
    return app

