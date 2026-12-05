from app.db import WriterLock
from app.version import MIN_CLIENT_BUILD, VERSION
from tests.conftest import wait_ready


def test_gate_blocks_api_until_ready_then_opens(make_client, tmp_path):
    # Hold the writer lock, as an old release still running would.
    blocker = WriterLock(tmp_path / "data" / ".writer.lock")
    assert blocker.try_acquire()
    client = make_client(wait=False)

    assert client.get("/health/live").status_code == 200
    ready = client.get("/health/ready")
    assert ready.status_code == 503 and ready.json()["status"] == "starting"

    gated = client.get("/api/meta/version")
    assert gated.status_code == 503
    assert gated.headers["cache-control"] == "no-store"
    assert gated.headers["retry-after"] == "5"

    blocker.release()
    wait_ready(client)
    ok = client.get("/api/meta/version")
    assert ok.status_code == 200
    assert ok.json() == {"version": VERSION, "min_client_build": MIN_CLIENT_BUILD}
    assert ok.headers["x-min-client-build"] == MIN_CLIENT_BUILD


def test_health_is_no_store(client):
    assert client.get("/health/live").headers["cache-control"] == "no-store"
    assert client.get("/health/ready").json()["version"] == VERSION


def test_startup_failure_is_fatal_and_reported(make_client, tmp_path):
    (tmp_path / "data").write_text("not a directory")  # data dir cannot be created
    calls = []
    client = make_client(wait=False, on_fatal=lambda: calls.append(1))
    for _ in range(200):
        if calls:
            break
        client.get("/health/live")
    assert calls == [1]
    body = client.get("/health/ready").json()
    assert body["status"] == "failed"
    assert client.get("/api/meta/version").status_code == 503


def test_shell_served_no_cache(client):
    r = client.get("/")
    assert r.status_code == 200 and "Pub Golf" in r.text
    assert r.headers["cache-control"] == "no-cache"
    assert client.get("/js/version.js").headers["cache-control"] == "no-cache"


def test_final_backup_written_on_shutdown(make_client, tmp_path):
    client = make_client()
    client.__exit__(None, None, None)
    assert (tmp_path / "data" / "backup" / "pubgolf.db.enc").exists()
