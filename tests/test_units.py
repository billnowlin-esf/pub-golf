import ipaddress
import sqlite3

import pytest

from core import db, identity, schema
from core.backup import write_encrypted_backup
from core.clientip import resolve_client_ip
from core.config import ConfigError, load_settings
from core.crypto import DecryptionError, FieldCipher, decrypt_file, encrypt_file
from core.fence import FenceResult, check_and_advance
from core.ratelimit import Limit, RateLimiter
from tests.conftest import key

NETS = (ipaddress.ip_network("10.0.0.0/8"),)


# --- client IP -------------------------------------------------------------

def test_untrusted_peer_ignores_forwarded_for():
    assert resolve_client_ip("203.0.113.9", "1.2.3.4", NETS) == "203.0.113.9"
    assert resolve_client_ip("10.0.0.5", "1.2.3.4", ()) == "10.0.0.5"


def test_trusted_peer_uses_rightmost_untrusted_hop():
    # Client tried to spoof 9.9.9.9 at the left; the proxy appended the real address.
    assert resolve_client_ip("10.0.0.5", "9.9.9.9, 198.51.100.7", NETS) == "198.51.100.7"
    assert resolve_client_ip("10.0.0.5", "198.51.100.7, 10.0.0.9", NETS) == "198.51.100.7"
    assert resolve_client_ip("10.0.0.5", "garbage", NETS) == "10.0.0.5"


# --- rate limiter ----------------------------------------------------------

def test_rate_limiter_window():
    now = [1000.0]
    rl = RateLimiter(clock=lambda: now[0])
    lim = Limit(2, 60)
    assert rl.hit("k", lim) is None
    assert rl.hit("k", lim) is None
    assert rl.hit("k", lim) == 60
    now[0] += 61
    assert rl.hit("k", lim) is None


def test_rate_limiter_bounded():
    rl = RateLimiter(max_keys=2, clock=lambda: 0.0)
    assert rl.hit("a", Limit(5, 60)) is None
    assert rl.hit("b", Limit(5, 60)) is None
    assert rl.hit("c", Limit(5, 60)) == 1  # full and nothing stale: fail closed


# --- crypto ----------------------------------------------------------------

def test_field_cipher_roundtrip_and_context_binding():
    fc = FieldCipher(bytes(32))
    token = fc.encrypt("secret", "users.email_enc")
    assert token.startswith("v1:") and "secret" not in token
    assert fc.decrypt(token, "users.email_enc") == "secret"
    with pytest.raises(DecryptionError):
        fc.decrypt(token, "users.phone_enc")
    with pytest.raises(DecryptionError):
        FieldCipher(b"\x01" * 32).decrypt(token, "users.email_enc")


def test_file_encryption_roundtrip_and_tamper(tmp_path):
    src, enc, out = tmp_path / "a", tmp_path / "a.enc", tmp_path / "b"
    src.write_bytes(b"x" * 3_000_000)
    k = b"\x02" * 32
    encrypt_file(k, src, enc)
    decrypt_file(k, enc, out)
    assert out.read_bytes() == src.read_bytes()
    data = bytearray(enc.read_bytes())
    data[100] ^= 1
    enc.write_bytes(bytes(data))
    with pytest.raises(DecryptionError):
        decrypt_file(k, enc, tmp_path / "c")


def test_backup_roundtrip(tmp_path):
    dbp = tmp_path / "x.db"
    conn = db.connect(dbp)
    db.migrate(conn, "0.0.1")
    conn.execute("INSERT INTO meta (key, value) VALUES ('hello', 'world')")
    conn.close()
    k = b"\x03" * 32
    bk = tmp_path / "backup" / "x.enc"
    write_encrypted_backup(dbp, bk, k)
    assert sorted(p.name for p in bk.parent.iterdir()) == ["x.enc"]  # no plaintext left behind
    restored = tmp_path / "restored.db"
    decrypt_file(k, bk, restored)
    row = sqlite3.connect(restored).execute("SELECT value FROM meta WHERE key='hello'").fetchone()
    assert row == ("world",)


# --- migrations ------------------------------------------------------------

def test_migrate_creates_then_is_idempotent(tmp_path):
    conn = db.connect(tmp_path / "m.db")
    changes = db.migrate(conn, "0.1.0")
    assert "create table users" in changes
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert db.migrate(conn, "0.1.0") == []


def test_migrate_adds_missing_columns(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "m.db")
    db.migrate(conn, "0.1.0")
    tables = {**schema.TABLES, "users": schema.TABLES["users"] + [("nickname_enc", "TEXT")]}
    monkeypatch.setattr(schema, "TABLES", tables)
    assert db.migrate(conn, "0.1.1") == ["add column users.nickname_enc"]


def test_migrate_refuses_unsafe_added_column(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "m.db")
    db.migrate(conn, "0.1.0")
    tables = {**schema.TABLES, "users": schema.TABLES["users"] + [("x", "TEXT NOT NULL")]}
    monkeypatch.setattr(schema, "TABLES", tables)
    with pytest.raises(RuntimeError, match="NOT NULL needs a DEFAULT"):
        db.migrate(conn, "0.1.1")


def test_writer_lock_is_exclusive(tmp_path):
    a, b = db.WriterLock(tmp_path / "l"), db.WriterLock(tmp_path / "l")
    assert a.try_acquire()
    assert not b.try_acquire()
    a.release()
    assert b.try_acquire()
    b.release()


# --- fence -----------------------------------------------------------------

def test_fence(tmp_path):
    conn = db.connect(tmp_path / "f.db")
    db.migrate(conn, "0.1.0")
    with db.transaction(conn):
        assert check_and_advance(conn, "score:1", "dev-a", 1) is FenceResult.APPLIED
        assert check_and_advance(conn, "score:1", "dev-a", 3) is FenceResult.APPLIED
        assert check_and_advance(conn, "score:1", "dev-a", 3) is FenceResult.DUPLICATE
        assert check_and_advance(conn, "score:1", "dev-a", 2) is FenceResult.STALE
        assert check_and_advance(conn, "score:1", "dev-b", 1) is FenceResult.APPLIED
    with pytest.raises(RuntimeError):
        check_and_advance(conn, "score:1", "dev-a", 4)  # outside a transaction


# --- config ----------------------------------------------------------------

def keys():
    return {"SESSION_SIGNING_KEY": key(), "FIELD_ENCRYPTION_KEY": key(), "BACKUP_ENCRYPTION_KEY": key()}


@pytest.mark.parametrize("env, message", [
    ({"APP_ENV": "production", "DATA_DIR": "/v"}, "SESSION_SIGNING_KEY is required"),
    ({"APP_ENV": "staging", **keys()}, "no persistent volume"),
    ({"APP_ENV": "production", "DATA_DIR": "/v", "ENABLE_TEST_RESET": "1", **keys()}, "ENABLE_TEST_RESET"),
    ({"RAILWAY_ENVIRONMENT_NAME": "production"}, "APP_ENV must be set"),
    ({"APP_ENV": "testing", "DATA_DIR": "/v", "SESSION_SIGNING_KEY": "abc", "FIELD_ENCRYPTION_KEY": key(),
      "BACKUP_ENCRYPTION_KEY": key()}, "32 bytes"),
])
def test_config_refuses_bad_env(env, message):
    with pytest.raises(ConfigError, match=message):
        load_settings(env)


def test_config_refuses_shared_keys():
    k = key()
    env = {"APP_ENV": "testing", "DATA_DIR": "/v", "SESSION_SIGNING_KEY": k, "FIELD_ENCRYPTION_KEY": k,
           "BACKUP_ENCRYPTION_KEY": key()}
    with pytest.raises(ConfigError, match="different"):
        load_settings(env)


def test_config_uses_railway_volume_path():
    s = load_settings({"APP_ENV": "production", "RAILWAY_VOLUME_MOUNT_PATH": "/data", **keys()})
    assert str(s.db_path) == f"/data/{identity.load().slug}.db" and s.cookie_secure and s.session_cookie == "__Host-session"


def test_log_proxy_peers_refused_outside_testing():
    with pytest.raises(ConfigError, match="LOG_PROXY_PEERS"):
        load_settings({"APP_ENV": "staging", "DATA_DIR": "/v", "LOG_PROXY_PEERS": "1", **keys()})
    assert load_settings({"APP_ENV": "testing", "DATA_DIR": "/v", "LOG_PROXY_PEERS": "1", **keys()}).log_proxy_peers
