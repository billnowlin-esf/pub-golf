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
    token = client.cookies.get("session")
    client.post("/api/auth/logout")
    client.cookies.clear()
    # Replay the old token.
    assert client.get("/api/account/me", headers={"Cookie": f"session={token}"}).status_code == 401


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


def test_a_group_can_sign_up_from_one_address(client):
    # Everyone at the first bar shares one Wi-Fi address (and, until
    # TRUSTED_PROXIES is set, the proxy's): a dozen sign-ups must not be refused.
    from core.ratelimit import REGISTER_PER_IP
    assert REGISTER_PER_IP.count >= 60 and REGISTER_PER_IP.window_seconds == 3600
    for n in range(12):
        assert register(client, username=f"player{n}").status_code == 201


def _tight(client, monkeypatch, per_ip, per_session):
    """Small API limits from here on; what the set-up used is forgotten."""
    from core import deps
    from core.ratelimit import Limit
    monkeypatch.setattr(deps, "API_PER_IP", Limit(per_ip, 60))
    monkeypatch.setattr(deps, "API_PER_SESSION", Limit(per_session, 60))
    client.app.state.core.limiter.reset()


def test_signed_in_people_on_one_address_are_limited_one_by_one(client, monkeypatch):
    # Everyone in the pub shares one address (and, until TRUSTED_PROXIES is
    # set, so does every visitor). A signed-in phone must not use up another's
    # limit, and signed-out traffic must not use up theirs.
    from tests.helpers import second_client
    bob, stranger = second_client(client), second_client(client)
    register(client, username="alice")
    register(bob, username="bob")
    _tight(client, monkeypatch, per_ip=3, per_session=4)
    assert [client.get("/api/account/me").status_code for _ in range(5)] == [200] * 4 + [429]
    assert [stranger.get("/api/meta/version").status_code for _ in range(4)] == [200] * 3 + [429]
    assert [bob.get("/api/account/me").status_code for _ in range(5)] == [200] * 4 + [429]


def test_an_ended_session_is_limited_by_address_again(client, monkeypatch):
    # Otherwise signing in and out would hand out a fresh limit per old cookie.
    register(client)
    token = client.cookies.get("session")
    client.post("/api/auth/logout")
    client.cookies.clear()
    _tight(client, monkeypatch, per_ip=3, per_session=50)
    old = {"Cookie": f"session={token}"}
    assert [client.get("/api/account/me", headers=old).status_code for _ in range(5)] == [401] * 3 + [429] * 2


def test_a_forged_cookie_is_limited_by_address(client, monkeypatch):
    register(client)
    sid, _sig = client.cookies.get("session").split(".")
    client.cookies.clear()
    _tight(client, monkeypatch, per_ip=3, per_session=50)
    forged = {"Cookie": f"session={sid}.AAAA"}
    assert [client.get("/api/account/me", headers=forged).status_code for _ in range(4)] == [401] * 3 + [429]


def test_validation(client):
    assert register(client, username="a").status_code == 422
    assert register(client, password="short").status_code == 422


def test_forged_token_rejected(client):
    register(client)
    sid, _sig = client.cookies.get("session").split(".")
    client.cookies.clear()
    forged = {"Cookie": f"session={sid}.AAAA"}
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
