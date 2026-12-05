import base64
import secrets
import time

import pytest
from fastapi.testclient import TestClient

from core.config import load_settings
from core.main import create_app


def key() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()


def wait_ready(client: TestClient, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if client.get("/health/ready").status_code == 200:
            return
        time.sleep(0.02)
    raise AssertionError("app never became ready")


@pytest.fixture
def make_client(tmp_path):
    """Build a client for a fresh app. Extra kwargs become environment variables."""
    clients = []

    def _make(wait: bool = True, on_fatal=lambda: None, **env):
        base = {
            "APP_ENV": "test",
            "DATA_DIR": str(tmp_path / "data"),
            "SESSION_SIGNING_KEY": key(),
            "FIELD_ENCRYPTION_KEY": key(),
            "BACKUP_ENCRYPTION_KEY": key(),
        }
        base.update({k: str(v) for k, v in env.items()})
        app = create_app(load_settings(base), on_fatal=on_fatal)
        client = TestClient(app, base_url="http://testserver")
        client.__enter__()
        clients.append(client)
        if wait:
            wait_ready(client)
        return client

    yield _make
    for c in clients:
        c.__exit__(None, None, None)


@pytest.fixture
def client(make_client):
    return make_client()
