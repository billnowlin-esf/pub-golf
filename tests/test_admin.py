import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import _backup_once

BOOT = "bootstrap-secret-123456"


def register(client, username, password="long enough pw"):
    r = client.post("/api/auth/register", json={"username": username, "password": password})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def second_client(client):
    """Another browser on the same running app (no second lifespan)."""
    return TestClient(client.app, base_url="http://testserver")


def db_conn(client):
    return db.connect(client.app.state.pg.settings.db_path)


@pytest.fixture
def owner(make_client):
    client = make_client(ADMIN_BOOTSTRAP_PASSWORD=BOOT)
    register(client, "alice")
    assert client.post("/api/admin/bootstrap", json={"bootstrap_password": BOOT}).status_code == 200
    return client


# --- bootstrap -------------------------------------------------------------------

def test_bootstrap_flow(make_client):
    client = make_client(ADMIN_BOOTSTRAP_PASSWORD=BOOT)
    register(client, "alice")
    assert client.get("/api/admin/bootstrap").json() == {"available": True}
    assert client.get("/api/admin/stats").status_code == 403

    wrong = client.post("/api/admin/bootstrap", json={"bootstrap_password": "nope"})
    assert wrong.status_code == 403 and wrong.headers["cache-control"] == "no-store"

    ok = client.post("/api/admin/bootstrap", json={"bootstrap_password": BOOT})
    assert ok.status_code == 200 and ok.json()["is_owner"] is True
    me = client.get("/api/account/me").json()
    assert me["is_admin"] and me["is_owner"]
    assert client.get("/api/admin/bootstrap").json() == {"available": False}

    bob = second_client(client)
    register(bob, "bob")
    assert bob.post("/api/admin/bootstrap", json={"bootstrap_password": BOOT}).status_code == 409


def test_bootstrap_needs_sign_in_and_password_configured(make_client):
    client = make_client()
    assert client.post("/api/admin/bootstrap", json={"bootstrap_password": BOOT}).status_code == 401
    register(client, "alice")
    assert client.get("/api/admin/bootstrap").json() == {"available": False}
    assert client.post("/api/admin/bootstrap", json={"bootstrap_password": BOOT}).status_code == 404


def test_bootstrap_rate_limited(make_client):
    client = make_client(ADMIN_BOOTSTRAP_PASSWORD=BOOT)
    register(client, "alice")
    codes = [client.post("/api/admin/bootstrap", json={"bootstrap_password": "guess"}).status_code
             for _ in range(6)]
    assert codes == [403] * 5 + [429]


def test_deployed_env_without_admin_requires_bootstrap_password(make_client, tmp_path):
    calls = []
    client = make_client(wait=False, on_fatal=lambda: calls.append(1), APP_ENV="testing")
    for _ in range(200):
        if calls:
            break
        client.get("/health/live")
    assert calls == [1]
    assert "ADMIN_BOOTSTRAP_PASSWORD" in client.get("/health/ready").json()["error"]

    ok = make_client(APP_ENV="testing", ADMIN_BOOTSTRAP_PASSWORD=BOOT, DATA_DIR=tmp_path / "other")
    assert ok.get("/health/ready").status_code == 200


def test_short_bootstrap_password_refused():
    from app.config import ConfigError, load_settings
    with pytest.raises(ConfigError, match="at least 16"):
        load_settings({"ADMIN_BOOTSTRAP_PASSWORD": "short"})


# --- protected owner ---------------------------------------------------------------

def test_owner_cannot_be_demoted_through_the_api(owner):
    bob = second_client(owner)
    bob_id = register(bob, "bob")
    assert owner.put(f"/api/admin/users/{bob_id}/admin", json={"is_admin": True}).status_code == 200

    alice_id = owner.get("/api/account/me").json()["id"]
    refused = bob.put(f"/api/admin/users/{alice_id}/admin", json={"is_admin": False})
    assert refused.status_code == 403
    assert owner.get("/api/account/me").json()["is_admin"] is True

    assert owner.put(f"/api/admin/users/{bob_id}/admin", json={"is_admin": False}).status_code == 200
    assert bob.get("/api/admin/stats").status_code == 403
    assert owner.put("/api/admin/users/999/admin", json={"is_admin": True}).status_code == 404

    users = {u["username"]: u for u in owner.get("/api/admin/users").json()["users"]}
    assert users["alice"]["is_owner"] and not users["bob"]["is_admin"]


def test_owner_rule_is_enforced_by_the_database(owner):
    conn = db_conn(owner)
    with pytest.raises(sqlite3.IntegrityError, match="protected owner"):
        conn.execute("UPDATE users SET is_admin = 0 WHERE is_owner = 1")
    with pytest.raises(sqlite3.IntegrityError, match="protected owner"):
        conn.execute("UPDATE users SET is_owner = 0 WHERE is_owner = 1")
    with pytest.raises(sqlite3.IntegrityError, match="protected owner"):
        conn.execute("DELETE FROM users WHERE is_owner = 1")
    register(second_client(owner), "bob")
    with pytest.raises(sqlite3.IntegrityError):  # users_single_owner
        conn.execute("UPDATE users SET is_admin = 1, is_owner = 1 WHERE username = 'bob'")


def test_reset_removes_owner_and_restores_triggers(make_client):
    client = make_client(ADMIN_BOOTSTRAP_PASSWORD=BOOT, ENABLE_TEST_RESET="1")
    register(client, "alice")
    client.post("/api/admin/bootstrap", json={"bootstrap_password": BOOT})
    assert client.post("/api/testing/reset").status_code == 200

    conn = db_conn(client)
    assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
    triggers = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
    assert triggers == {"users_owner_keep_rights", "users_owner_no_delete"}
    events = [r[0] for r in conn.execute("SELECT event FROM event_log")]
    assert events == ["database_reset"]
    # The owner can be bootstrapped again after a reset.
    register(client, "carol")
    assert client.post("/api/admin/bootstrap", json={"bootstrap_password": BOOT}).status_code == 200


def test_changed_trigger_is_replaced(tmp_path, monkeypatch):
    from app import schema
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn, "0.1.0")
    changed = dict(schema.TRIGGERS)
    changed["users_owner_no_delete"] = changed["users_owner_no_delete"].replace("'protected owner'", "'owner'")
    monkeypatch.setattr(schema, "TRIGGERS", changed)
    assert db.migrate(conn, "0.1.1") == ["replace trigger users_owner_no_delete"]
    assert db.migrate(conn, "0.1.1") == []


# --- event log / Admin > Logs ----------------------------------------------------

def events(client, **params):
    r = client.get("/api/admin/logs", params=params)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    return r.json()


def test_features_are_visible_in_admin_logs(owner):
    bob = second_client(owner)
    register(bob, "bob")
    bob.post("/api/auth/logout")
    bob.post("/api/auth/login", json={"username": "bob", "password": "wrong password"})
    bob.post("/api/auth/login", json={"username": "bob", "password": "long enough pw"})

    names = [e["event"] for e in events(owner)["events"]]
    assert names == ["login", "login_failed", "logout", "registered", "bootstrapped_owner",
                     "registered", "started"]

    failed = next(e for e in events(owner)["events"] if e["event"] == "login_failed")
    assert failed["username"] == "bob" and failed["detail"] == {"known_user": True}
    assert failed["ip"] == "testclient" and failed["level"] == "warning"

    auth_only = {e["category"] for e in events(owner, category="auth")["events"]}
    assert auth_only == {"auth"}
    assert {e["event"] for e in events(owner, level="warning")["events"]} == {"login_failed", "bootstrapped_owner"}


def test_logs_are_admin_only_and_paginate(owner):
    bob = second_client(owner)
    register(bob, "bob")
    assert bob.get("/api/admin/logs").status_code == 403

    first = events(owner, limit=2)
    assert len(first["events"]) == 2 and first["next_before_id"] == first["events"][-1]["id"]
    rest = events(owner, limit=100, before_id=first["next_before_id"])
    assert all(e["id"] < first["next_before_id"] for e in rest["events"])
    assert rest["next_before_id"] is None


def test_ip_is_encrypted_at_rest(owner):
    raw = [r[0] for r in db_conn(owner).execute("SELECT ip_enc FROM event_log WHERE ip_enc IS NOT NULL")]
    assert raw and all(v.startswith("v1:") and "testclient" not in v for v in raw)


def test_failed_login_never_records_attempted_username(owner):
    owner.post("/api/auth/login", json={"username": "MyPassw0rd!!", "password": "x"})
    conn = db_conn(owner)
    stored = " ".join(r[0] for r in conn.execute("SELECT detail FROM event_log"))
    assert "MyPassw0rd" not in stored
    row = conn.execute("SELECT user_id, detail FROM event_log WHERE event = 'login_failed'").fetchone()
    assert row["user_id"] is None and row["detail"] == '{"known_user":false}'


def test_rate_limit_is_logged_once_per_key(owner):
    attacker = second_client(owner)
    for _ in range(14):
        attacker.post("/api/auth/login", json={"username": "alice", "password": "wrong password"})
    limited = [e for e in events(owner, category="security")["events"] if e["event"] == "rate_limited"]
    assert len(limited) == 1 and limited[0]["detail"]["scope"] == "login:user"
    assert "alice" not in str(limited[0]["detail"])


def test_cross_origin_refusal_is_logged(owner):
    owner.post("/api/auth/logout", headers={"Origin": "https://evil.example"})
    refused = [e for e in events(owner)["events"] if e["event"] == "cross_origin_refused"]
    assert refused and refused[0]["detail"]["origin"] == "https://evil.example"


def test_backup_status_and_failures_visible(owner, monkeypatch):
    st = owner.app.state.pg
    assert owner.get("/api/admin/stats").json()["last_backup_at"] is None
    _backup_once(st)
    assert owner.get("/api/admin/stats").json()["last_backup_at"] is not None

    import app.main as main
    monkeypatch.setattr(main, "write_encrypted_backup", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        _backup_once(st)
    assert "disk full" in owner.get("/api/admin/stats").json()["last_backup_error"]
    assert any(e["event"] == "backup_failed" for e in events(owner, category="system")["events"])


def test_old_events_are_pruned(owner):
    conn = db_conn(owner)
    conn.execute("INSERT INTO event_log (at, level, category, event) VALUES (1, 'info', 'system', 'ancient')")
    from app.eventlog import EventLog
    assert EventLog.prune(conn, 90) == 1
    assert conn.execute("SELECT COUNT(*) FROM event_log WHERE event = 'ancient'").fetchone()[0] == 0


def test_leftover_bootstrap_password_is_flagged_after_restart(make_client, tmp_path):
    first = make_client(APP_ENV="test", ADMIN_BOOTSTRAP_PASSWORD=BOOT)
    register(first, "alice")
    first.post("/api/admin/bootstrap", json={"bootstrap_password": BOOT})
    first.__exit__(None, None, None)  # stop the app, releasing the writer lock

    again = make_client(APP_ENV="test", ADMIN_BOOTSTRAP_PASSWORD=BOOT)
    names = [r[0] for r in db_conn(again).execute("SELECT event FROM event_log ORDER BY id")]
    assert names[-2:] == ["started", "bootstrap_password_still_set"]
