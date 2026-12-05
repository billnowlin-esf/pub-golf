"""Helpers shared by core and app tests. Template-owned: keep these names stable."""

from fastapi.testclient import TestClient

from core import db

BOOT = "bootstrap-secret-123456"


def register(client, username, password="long enough pw"):
    r = client.post("/api/auth/register", json={"username": username, "password": password})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def second_client(client):
    """Another browser on the same running app (no second lifespan)."""
    return TestClient(client.app, base_url="http://testserver")


def db_conn(client):
    return db.connect(client.app.state.core.settings.db_path)
