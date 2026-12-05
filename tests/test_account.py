from tests.helpers import BOOT, db_conn, register, second_client


def events(client, name):
    return [r for r in db_conn(client).execute("SELECT * FROM event_log WHERE event = ?", (name,))]


def test_change_password_keeps_this_device_and_signs_out_others(client):
    register(client, "alice")
    other = second_client(client)
    assert other.post("/api/auth/login", json={"username": "alice", "password": "long enough pw"}).status_code == 200

    wrong = client.post("/api/account/password", json={"current_password": "nope", "new_password": "a new long pw"})
    assert wrong.status_code == 403 and wrong.headers["cache-control"] == "no-store"
    ok = client.post("/api/account/password",
                     json={"current_password": "long enough pw", "new_password": "a new long pw"})
    assert ok.status_code == 200 and ok.json()["other_sessions_revoked"] == 1

    assert client.get("/api/account/me").status_code == 200
    assert other.get("/api/account/me").status_code == 401
    assert other.post("/api/auth/login", json={"username": "alice", "password": "long enough pw"}).status_code == 401
    assert other.post("/api/auth/login", json={"username": "alice", "password": "a new long pw"}).status_code == 200
    assert len(events(client, "password_changed")) == 1
    assert len(events(client, "password_change_failed")) == 1


def test_sign_out_everywhere(client):
    register(client, "alice")
    other = second_client(client)
    other.post("/api/auth/login", json={"username": "alice", "password": "long enough pw"})
    r = client.post("/api/account/sign-out-everywhere")
    assert r.status_code == 200 and r.json()["sessions_revoked"] == 2
    assert other.get("/api/account/me").status_code == 401
    client.cookies.clear()
    assert client.get("/api/account/me").status_code == 401


def test_delete_account(client):
    uid = register(client, "alice")
    assert client.post("/api/account/delete", json={"password": "wrong"}).status_code == 403
    assert client.post("/api/account/delete", json={"password": "long enough pw"}).status_code == 200
    conn = db_conn(client)
    assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
    deleted = events(client, "account_deleted")[0]
    assert deleted["user_id"] is None and f'"deleted_user_id":{uid}' in deleted["detail"]
    # Earlier events keep the event but lose the link to the user.
    assert conn.execute("SELECT user_id FROM event_log WHERE event = 'registered'").fetchone()[0] is None
    assert client.post("/api/auth/login", json={"username": "alice", "password": "long enough pw"}).status_code == 401


def test_owner_cannot_delete_their_account(make_client):
    client = make_client(ADMIN_BOOTSTRAP_PASSWORD=BOOT)
    register(client, "alice")
    client.post("/api/admin/bootstrap", json={"bootstrap_password": BOOT})
    r = client.post("/api/account/delete", json={"password": "long enough pw"})
    assert r.status_code == 403
    assert client.get("/api/account/me").json()["is_owner"] is True
    assert len(events(client, "account_delete_refused")) == 1


def test_password_attempts_rate_limited(client):
    register(client, "alice")
    codes = [client.post("/api/account/password", json={"current_password": "x", "new_password": "a new long pw"})
             .status_code for _ in range(11)]
    assert codes == [403] * 10 + [429]
