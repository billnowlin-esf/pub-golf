"""Live updates: GET /api/live is a server-sent event stream.

Every signed-in client keeps one stream open. When something changes, the
route that changed it calls publish() after its transaction commits, and every
open app hears about it within a moment: the seasonal theme switches without
a reload, and scorecards redraw as scores come in.

Events are small JSON objects with a "type":
  hello  {theme}            first message on every stream: the current state
  theme  {theme}            the seasonal theme changed
  game   {id, rev}          a game (or anything in it) changed
  bars   {}                 the bar directory changed
  bye    {}                 the server is ending this stream; reconnect

Events carry no data worth protecting beyond "something changed": clients
fetch what they need through the normal API. A client that misses events
(offline, asleep) simply reloads what it shows when it reconnects.

There is exactly one process (see docs/TEMPLATE.md), so subscribers live in
memory.

Shutdown: uvicorn waits for open responses before it runs the app's shutdown
(the final backup), and a stream never ends on its own. So each stream checks
once a second whether uvicorn has been asked to exit and ends itself. Streams
also end after MAX_STREAM_SECONDS as a backstop; the client reconnects.
"""

from __future__ import annotations

import asyncio
import json
import signal
import sqlite3
import threading
import time
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from core import db
from core.deps import current_user, get_state

router = APIRouter(prefix="/api/live", tags=["live"])

POLL_SECONDS = 1.0          # how often a quiet stream checks for shutdown
HEARTBEAT_SECONDS = 20.0    # a comment line, so proxies keep the connection open
MAX_STREAM_SECONDS = 240.0  # the client reconnects straight away
QUEUE_SIZE = 200


class _Subscriber:
    def __init__(self, loop: asyncio.AbstractEventLoop):
        self.loop = loop
        self.queue: asyncio.Queue[str | None] = asyncio.Queue(maxsize=QUEUE_SIZE)

    def put(self, data: str) -> None:
        """Runs on the subscriber's event loop."""
        try:
            self.queue.put_nowait(data)
        except asyncio.QueueFull:
            # A client this far behind should start over: drop what is queued
            # and end its stream. It reconnects and reloads.
            while not self.queue.empty():
                self.queue.get_nowait()
            self.queue.put_nowait(None)


class Hub:
    """Fan-out of events to the open streams. publish() is safe from any thread."""

    def __init__(self) -> None:
        self._subscribers: set[_Subscriber] = set()
        self._lock = threading.Lock()

    def subscribe(self, loop: asyncio.AbstractEventLoop) -> _Subscriber:
        sub = _Subscriber(loop)
        with self._lock:
            self._subscribers.add(sub)
        return sub

    def unsubscribe(self, sub: _Subscriber) -> None:
        with self._lock:
            self._subscribers.discard(sub)

    def count(self) -> int:
        with self._lock:
            return len(self._subscribers)

    def publish(self, event: dict) -> None:
        data = json.dumps(event, separators=(",", ":"))
        with self._lock:
            subscribers = list(self._subscribers)
        for sub in subscribers:
            try:
                sub.loop.call_soon_threadsafe(sub.put, data)
            except RuntimeError:
                self.unsubscribe(sub)  # its event loop is gone


_hub_lock = threading.Lock()


def hub_for(request: Request) -> Hub:
    """The app's hub, created on first use (one per FastAPI app, so tests
    that build several apps in one process don't hear each other)."""
    state = request.app.state
    hub = getattr(state, "pubgolf_hub", None)
    if hub is None:
        with _hub_lock:
            hub = getattr(state, "pubgolf_hub", None)
            if hub is None:
                hub = state.pubgolf_hub = Hub()
    return hub


def publish(request: Request, event: dict) -> None:
    """Tell every open app that something changed. Call after the commit."""
    hub_for(request).publish(event)


def server_exiting() -> bool:
    """True once uvicorn has been asked to stop (SIGTERM or SIGINT).

    uvicorn installs its Server.handle_exit as the signal handler before it
    imports the app, and sets should_exit there. Under anything else (tests,
    another server) this is simply False and MAX_STREAM_SECONDS applies.
    """
    for sig in (signal.SIGTERM, signal.SIGINT):
        server = getattr(signal.getsignal(sig), "__self__", None)
        if getattr(server, "should_exit", False):
            return True
    return False


def current_theme(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT value FROM app_settings WHERE key = 'seasonal_theme'").fetchone()
    return row["value"] if row else "none"


def _check_signed_in(request: Request) -> None:
    """Check the session on a short-lived connection: a stream must not hold
    a database connection open for minutes."""
    conn = db.connect(get_state(request).settings.db_path)
    try:
        current_user(request, conn)  # raises 401
    finally:
        conn.close()


def _hello(db_path) -> dict:
    conn = db.connect(db_path)
    try:
        return {"type": "hello", "theme": current_theme(conn), "at": int(time.time())}
    finally:
        conn.close()


def _frame(data: str) -> str:
    return f"data: {data}\n\n"


async def _events(hub: Hub, db_path) -> AsyncIterator[str]:
    # Subscribe first, then read the theme for the hello: a theme change in
    # between is then announced twice rather than missed.
    sub = hub.subscribe(asyncio.get_running_loop())
    try:
        hello = await run_in_threadpool(_hello, db_path)
        yield _frame(json.dumps(hello, separators=(",", ":")))
        started = last_beat = time.monotonic()
        while True:
            now = time.monotonic()
            if server_exiting() or now - started >= MAX_STREAM_SECONDS:
                yield _frame('{"type":"bye"}')
                return
            try:
                data = await asyncio.wait_for(sub.queue.get(), timeout=POLL_SECONDS)
            except asyncio.TimeoutError:
                if now - last_beat >= HEARTBEAT_SECONDS:
                    last_beat = now
                    yield ": ping\n\n"
                continue
            if data is None:
                yield _frame('{"type":"bye"}')
                return
            yield _frame(data)
    finally:
        hub.unsubscribe(sub)


# The app opens the stream with POST. Service workers from before 0.4.1 answer
# every GET under /api/ themselves, and a stream held open through one keeps
# it busy, so a new version could not take over until the stream ended. Newer
# workers leave event streams alone, but phones keep an old worker until they
# update. GET stays for anything else that wants to listen (curl, EventSource).
@router.api_route("", methods=["GET", "POST"])
async def stream(request: Request) -> StreamingResponse:
    await run_in_threadpool(_check_signed_in, request)
    return StreamingResponse(
        _events(hub_for(request), get_state(request).settings.db_path),
        media_type="text/event-stream",
        # no-store keeps the service worker from trying to cache a stream;
        # X-Accel-Buffering asks proxies not to hold events back.
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
