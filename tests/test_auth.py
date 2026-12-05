def register(client, username="alice", password="correct horse battery"):
    return client.post("/api/auth/register", json={"username": username, "password": password})


def test_register_me_logout(client):
    r = register(client)
    assert r.status_code == 201
    assert r.headers["cache-control"] == "no-store"
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie

    me = client.get("/api/account/me")
    assert me.status_code == 200 and me.json()["username"] == "alice"
    assert me.headers["cache-control"] == "no-store"

    assert client.post("/api/auth/logout").status_code == 200
    client.cookies.clear()
    assert client.get("/api/account/me").status_code == 401


def test_logout_revokes_server_side(client):
    register(client)
    token = client.cookies.get("pg_session")
    client.post("/api/auth/logout")
    client.cookies.clear()
    # Replay the old token.
    assert client.get("/api/account/me", headers={"Cookie": f"pg_session={token}"}).status_code == 401


def test_login(client):
    register(client)
    client.cookies.clear()
    assert client.post("/api/auth/login", json={"username": "ALICE", "password": "nope nope nope"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "ghost", "password": "whatever123"}).status_code == 401
    ok = client.post("/api/auth/login", json={"username": "ALICE", "password": "correct horse battery"})
    assert ok.status_code == 200
    assert client.get("/api/account/me").status_code == 200


def test_duplicate_username_case_insensitive(client):
    assert register(client).status_code == 201
    assert register(client, username="Alice").status_code == 409


def test_validation(client):
    assert register(client, username="a").status_code == 422
    assert register(client, password="short").status_code == 422


def test_forged_token_rejected(client):
    register(client)
    sid, _sig = client.cookies.get("pg_session").split(".")
    client.cookies.clear()
    forged = {"Cookie": f"pg_session={sid}.AAAA"}
    assert client.get("/api/account/me", headers=forged).status_code == 401


def test_cross_origin_write_refused(client):
    r = client.post("/api/auth/login", json={"username": "x", "password": "y"},
                    headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_admin_requires_admin(client):
    assert client.get("/api/admin/stats").status_code == 401
    register(client)
    r = client.get("/api/admin/stats")
    assert r.status_code == 403 and r.headers["cache-control"] == "no-store"


def test_login_rate_limited_per_user(client):
    register(client)
    client.cookies.clear()
    codes = [client.post("/api/auth/login", json={"username": "alice", "password": "wrong password"}).status_code
             for _ in range(11)]
    assert codes[:10] == [401] * 10
    assert codes[10] == 429
