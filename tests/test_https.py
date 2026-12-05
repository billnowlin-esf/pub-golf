"""HttpsMiddleware: redirect http to https and send HSTS on deployed environments."""

BOOT = "bootstrap-secret-123456"


def deployed(make_client, tmp_path):
    return make_client(APP_ENV="staging", ADMIN_BOOTSTRAP_PASSWORD=BOOT, DATA_DIR=tmp_path / "staging")


def test_http_is_redirected_to_https(make_client, tmp_path):
    client = deployed(make_client, tmp_path)
    r = client.get("/api/meta/version?x=1", headers={"X-Forwarded-Proto": "http", "Host": "app.example"},
                   follow_redirects=False)
    assert r.status_code == 308
    assert r.headers["location"] == "https://app.example/api/meta/version?x=1"
    post = client.post("/api/auth/login", json={}, headers={"X-Forwarded-Proto": "http"}, follow_redirects=False)
    assert post.status_code == 308  # 308 keeps the method, unlike a 301


def test_https_gets_hsts(make_client, tmp_path):
    client = deployed(make_client, tmp_path)
    r = client.get("/", headers={"X-Forwarded-Proto": "https"})
    assert r.status_code == 200
    assert r.headers["strict-transport-security"] == "max-age=31536000"


def test_health_and_direct_requests_pass_through(make_client, tmp_path):
    client = deployed(make_client, tmp_path)
    live = client.get("/health/live", headers={"X-Forwarded-Proto": "http"}, follow_redirects=False)
    assert live.status_code == 200
    direct = client.get("/")  # no X-Forwarded-Proto: Railway's health check, or a local request
    assert direct.status_code == 200 and "strict-transport-security" not in direct.headers


def test_local_environments_are_left_alone(client):
    r = client.get("/", headers={"X-Forwarded-Proto": "http"}, follow_redirects=False)
    assert r.status_code == 200 and "strict-transport-security" not in r.headers
