def test_reset_absent_unless_enabled(client):
    assert client.post("/api/testing/reset").status_code in (404, 405)


def test_reset_wipes_data(make_client):
    client = make_client(ENABLE_TEST_RESET="1")
    client.post("/api/auth/register", json={"username": "bob", "password": "long enough pw"})
    r = client.post("/api/testing/reset")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert client.get("/api/account/me").status_code == 401
