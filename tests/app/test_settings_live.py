"""The shared seasonal theme and the live event stream that announces it."""

import asyncio
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

import pytest

from app import live
from gamehelpers import new_id
from tests.helpers import db_conn, register, second_client

ROOT = Path(__file__).resolve().parent.parent.parent


def frames(body: str) -> list[dict]:
    return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]


def test_theme_defaults_to_none_and_is_public(client):
    r = client.get("/api/settings/theme")
    assert r.status_code == 200
    assert r.json() == {"theme": "none", "themes": ["none", "christmas", "thanksgiving", "halloween", "stpatricks"]}


def test_any_user_sets_the_theme_for_everyone(client, alice, bob):
    assert second_client(client).put("/api/settings/theme", json={"theme": "halloween"}).status_code == 401
    assert bob.client.put("/api/settings/theme", json={"theme": "easter"}).status_code == 422
    assert bob.client.put("/api/settings/theme", json={"theme": "halloween"}).json() == {"theme": "halloween"}
    assert alice.client.get("/api/settings/theme").json()["theme"] == "halloween"
    bob.client.put("/api/settings/theme", json={"theme": "halloween"})  # no change: no second event
    alice.client.put("/api/settings/theme", json={"theme": "none"})
    rows = db_conn(client).execute("SELECT event, detail, user_id FROM event_log WHERE category = 'settings' "
                                   "ORDER BY id").fetchall()
    assert [json.loads(r["detail"]) for r in rows] == [{"theme": "halloween", "was": "none"},
                                                       {"theme": "none", "was": "halloween"}]


def test_hub_delivers_from_other_threads_and_drops_slow_clients():
    async def scenario():
        hub = live.Hub()
        loop = asyncio.get_running_loop()
        reader, slow = hub.subscribe(loop), hub.subscribe(loop)

        async def publish_from_a_thread(count):
            worker = threading.Thread(target=lambda: [hub.publish({"n": n}) for n in range(count)])
            worker.start()
            while worker.is_alive():
                await asyncio.sleep(0.01)
            await asyncio.sleep(0.05)  # let the loop run the queued deliveries

        await publish_from_a_thread(3)
        assert [json.loads(await reader.queue.get()) for _ in range(3)] == [{"n": 0}, {"n": 1}, {"n": 2}]
        await publish_from_a_thread(live.QUEUE_SIZE)
        assert reader.queue.qsize() == live.QUEUE_SIZE  # a client that keeps up loses nothing
        # A client that never reads overflows: what it missed is dropped and
        # the next thing it gets is the "start over" marker.
        assert slow.queue.get_nowait() is None
        hub.unsubscribe(reader)
        hub.unsubscribe(slow)
        assert hub.count() == 0
        hub.publish({"n": "nobody listening"})
    asyncio.run(scenario())


def test_stream_requires_sign_in(client):
    assert client.get("/api/live").status_code == 401
    assert client.post("/api/live").status_code == 401


@pytest.mark.parametrize("method", ["POST", "GET"])  # the app uses POST, to stay clear of its service worker
def test_stream_says_hello_with_the_theme_and_is_never_cached(alice, monkeypatch, method):
    alice.client.put("/api/settings/theme", json={"theme": "christmas"})
    monkeypatch.setattr(live, "MAX_STREAM_SECONDS", 0)
    r = alice.client.request(method, "/api/live")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["cache-control"] == "no-store"
    got = frames(r.text)
    assert got[0]["type"] == "hello" and got[0]["theme"] == "christmas"
    assert got[-1] == {"type": "bye"}
    assert live.hub_for(type("R", (), {"app": alice.client.app})).count() == 0  # unsubscribed when it ended


def test_stream_carries_theme_game_and_bar_changes(alice, bob, monkeypatch):
    monkeypatch.setattr(live, "MAX_STREAM_SECONDS", 1.5)
    monkeypatch.setattr(live, "POLL_SECONDS", 0.05)
    hub = live.hub_for(type("R", (), {"app": alice.client.app}))
    box = {}
    listener = threading.Thread(target=lambda: box.update(body=alice.client.get("/api/live").text))
    listener.start()
    deadline = time.monotonic() + 5
    while hub.count() == 0 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert hub.count() == 1

    bob.client.put("/api/settings/theme", json={"theme": "stpatricks"})
    game_id, bar = new_id(), new_id()
    bob.ok(game_id, type="game.create", title="Live night")
    bob.ok(game_id, type="game.update", title="Live night!")
    bob.put_bar(bar, name="Hopsmith")
    refused = bob.op(new_id(), type="game.update", title="No such game")
    assert refused.status_code == 404
    listener.join(timeout=10)

    got = frames(box["body"])
    assert got[0]["type"] == "hello" and got[0]["theme"] == "none"
    assert got[1:-1] == [{"type": "theme", "theme": "stpatricks"},
                         {"type": "game", "id": game_id, "rev": 1},
                         {"type": "game", "id": game_id, "rev": 2},
                         {"type": "bars"}]  # nothing for the refused change
    assert got[-1] == {"type": "bye"}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_open_streams_do_not_hold_up_shutdown(tmp_path):
    """uvicorn waits for open responses before the app's shutdown runs (the
    final backup). A stream must notice SIGTERM and end by itself: Railway
    kills the process 15 seconds after asking it to stop."""
    port = _free_port()
    env = {**os.environ, "APP_ENV": "development", "DATA_DIR": str(tmp_path / "data")}
    for name in ("SESSION_SIGNING_KEY", "FIELD_ENCRYPTION_KEY", "BACKUP_ENCRYPTION_KEY", "RAILWAY_ENVIRONMENT_NAME"):
        env.pop(name, None)
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--no-proxy-headers", "--host", "127.0.0.1",
         "--port", str(port)], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    base = f"http://127.0.0.1:{port}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                         urllib.request.HTTPCookieProcessor(CookieJar()))
    try:
        deadline = time.monotonic() + 20
        while True:
            try:
                if opener.open(base + "/health/ready", timeout=1).status == 200:
                    break
            except OSError:
                pass
            assert time.monotonic() < deadline and proc.poll() is None, "server never became ready"
            time.sleep(0.1)
        body = json.dumps({"username": "alice", "password": "long enough pw"}).encode()
        opener.open(urllib.request.Request(base + "/api/auth/register", data=body,
                                           headers={"Content-Type": "application/json"}), timeout=10)
        stream = opener.open(base + "/api/live", timeout=20)
        assert json.loads(stream.readline()[6:])["type"] == "hello"

        asked = time.monotonic()
        proc.send_signal(signal.SIGTERM)
        rest = stream.read().decode()  # returns when the server ends the stream
        proc.wait(timeout=10)
        took = time.monotonic() - asked
    finally:
        if proc.poll() is None:
            proc.kill()
    output = proc.stdout.read()
    assert frames(rest)[-1] == {"type": "bye"}
    assert took < 6, f"shutdown took {took:.1f}s with a stream open"
    # uvicorn shuts down cleanly and then re-raises the signal it was stopped with.
    assert proc.returncode in (0, -signal.SIGTERM), output
    assert "final encrypted backup written" in output


@pytest.mark.parametrize("handler,expected", [
    (signal.SIG_DFL, False),
    (lambda *a: None, False),
])
def test_server_exiting_is_false_without_uvicorn(monkeypatch, handler, expected):
    monkeypatch.setattr(signal, "getsignal", lambda sig: handler)
    assert live.server_exiting() is expected


def test_server_exiting_reads_uvicorns_flag(monkeypatch):
    class Server:
        should_exit = False

        def handle_exit(self, sig, frame):
            self.should_exit = True

    server = Server()
    monkeypatch.setattr(signal, "getsignal", lambda sig: server.handle_exit)
    assert live.server_exiting() is False
    server.handle_exit(signal.SIGTERM, None)
    assert live.server_exiting() is True
