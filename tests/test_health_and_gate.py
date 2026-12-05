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


def test_proxy_peer_log_only_when_enabled(make_client, caplog, tmp_path):
    caplog.set_level("INFO", logger="pubgolf.proxy")
    off = make_client()
    off.get("/health/live", headers={"X-Forwarded-For": "198.51.100.7"})
    assert "proxy-peer" not in caplog.text

    # Separate data dir: the first app still holds the writer lock on its own.
    on = make_client(LOG_PROXY_PEERS="1", TRUSTED_PROXIES="10.0.0.0/8", DATA_DIR=tmp_path / "other")
    caplog.clear()
    on.get("/health/live", headers={"X-Forwarded-For": "198.51.100.7", "X-Real-IP": "198.51.100.7"})
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("proxy-peer")]
    assert len(lines) == 1  # exactly once per request
    # The test client's peer ("testclient") is not a trusted proxy, so the header is ignored.
    assert "x-forwarded-for='198.51.100.7'" in lines[0] and "x-real-ip='198.51.100.7'" in lines[0]
    assert "resolved=testclient" in lines[0]
