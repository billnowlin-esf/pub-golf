"""Settings, read once from environment variables.

Secrets (signing and encryption keys) come only from the environment. They are
never written to disk or committed. Each Railway environment (testing, staging,
production) must have its own values. See .env.example for the full list.
"""

from __future__ import annotations

import base64
import ipaddress
import logging
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

from . import identity

log = logging.getLogger("core.config")

DEPLOYED_ENVS = {"testing", "staging", "production"}
LOCAL_ENVS = {"development", "test"}
KEY_VARS = ("SESSION_SIGNING_KEY", "FIELD_ENCRYPTION_KEY", "BACKUP_ENCRYPTION_KEY")


class ConfigError(RuntimeError):
    """Raised when the environment is misconfigured. The process must not start."""


def _decode_key(name: str, raw: str) -> bytes:
    try:
        key = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    except (ValueError, TypeError) as exc:
        raise ConfigError(f"{name} is not valid base64url") from exc
    if len(key) != 32:
        raise ConfigError(f"{name} must decode to 32 bytes (got {len(key)})")
    return key


def _bool(raw: str | None) -> bool:
    return (raw or "").strip().lower() in {"1", "true", "yes", "on"}


def _networks(raw: str | None) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    nets = []
    for item in (raw or "").split(","):
        item = item.strip()
        if not item:
            continue
        try:
            nets.append(ipaddress.ip_network(item, strict=False))
        except ValueError as exc:
            raise ConfigError(f"TRUSTED_PROXIES has an invalid entry: {item!r}") from exc
    return tuple(nets)


@dataclass(frozen=True)
class Settings:
    app_env: str
    data_dir: Path
    slug: str
    session_signing_key: bytes = field(repr=False)
    field_encryption_key: bytes = field(repr=False)
    backup_encryption_key: bytes = field(repr=False)
    trusted_proxies: tuple = ()
    enable_test_reset: bool = False
    log_proxy_peers: bool = False
    admin_bootstrap_password: str | None = field(default=None, repr=False)
    log_retention_days: int = 90
    backup_interval_seconds: int = 900
    session_ttl_seconds: int = 30 * 24 * 3600
    cookie_secure: bool = True

    @property
    def db_path(self) -> Path:
        return self.data_dir / f"{self.slug}.db"

    @property
    def backup_path(self) -> Path:
        return self.data_dir / "backup" / f"{self.slug}.db.enc"

    @property
    def lock_path(self) -> Path:
        return self.data_dir / ".writer.lock"

    @property
    def is_deployed(self) -> bool:
        return self.app_env in DEPLOYED_ENVS

    @property
    def session_cookie(self) -> str:
        # __Host- cookies must be Secure, Path=/ and host-only, so browsers
        # refuse them over plain HTTP; local development uses a plain name.
        return "__Host-session" if self.cookie_secure else "session"


def load_settings(env: dict[str, str] | None = None) -> Settings:
    """Build Settings from the environment, failing loudly on misconfiguration."""
    env = dict(os.environ if env is None else env)

    app_env = env.get("APP_ENV", "development").strip().lower()
    if app_env not in DEPLOYED_ENVS | LOCAL_ENVS:
        raise ConfigError(f"APP_ENV must be one of {sorted(DEPLOYED_ENVS | LOCAL_ENVS)}")

    # Running on Railway but APP_ENV was never set: refuse, rather than start
    # with throwaway development keys.
    if env.get("RAILWAY_ENVIRONMENT_NAME") and app_env in LOCAL_ENVS:
        raise ConfigError("APP_ENV must be set to testing, staging or production on Railway")

    keys: dict[str, bytes] = {}
    for name in KEY_VARS:
        raw = env.get(name, "").strip()
        if raw:
            keys[name] = _decode_key(name, raw)
        elif app_env in DEPLOYED_ENVS:
            raise ConfigError(f"{name} is required when APP_ENV={app_env}")
        else:
            keys[name] = secrets.token_bytes(32)
            log.warning("%s not set; using a throwaway key for this process", name)
    if len(set(keys.values())) != len(keys):
        raise ConfigError("signing and encryption keys must all be different")

    enable_test_reset = _bool(env.get("ENABLE_TEST_RESET"))
    if enable_test_reset and app_env not in {"testing", "test"}:
        raise ConfigError("ENABLE_TEST_RESET may only be set when APP_ENV=testing")

    # Temporary, to discover Railway's proxy range for TRUSTED_PROXIES.
    # The log lines include client IP addresses, so testing only.
    log_proxy_peers = _bool(env.get("LOG_PROXY_PEERS"))
    if log_proxy_peers and app_env not in {"testing", "test"}:
        raise ConfigError("LOG_PROXY_PEERS may only be set when APP_ENV=testing")

    # Lets the first signed-in user become the protected owner. Only needed
    # while no admin exists; see app/routes/bootstrap.py.
    bootstrap = env.get("ADMIN_BOOTSTRAP_PASSWORD", "").strip() or None
    if bootstrap is not None and len(bootstrap) < 16:
        raise ConfigError("ADMIN_BOOTSTRAP_PASSWORD must be at least 16 characters")

    data_dir = env.get("DATA_DIR") or env.get("RAILWAY_VOLUME_MOUNT_PATH")
    if not data_dir:
        if app_env in DEPLOYED_ENVS:
            raise ConfigError("no persistent volume: set DATA_DIR or attach a Railway volume")
        data_dir = "./data"

    try:
        backup_interval = int(env.get("BACKUP_INTERVAL_SECONDS", "900"))
        session_ttl = int(env.get("SESSION_TTL_SECONDS", str(30 * 24 * 3600)))
        log_retention = int(env.get("LOG_RETENTION_DAYS", "90"))
    except ValueError as exc:
        raise ConfigError(
            "BACKUP_INTERVAL_SECONDS, SESSION_TTL_SECONDS and LOG_RETENTION_DAYS must be integers"
        ) from exc
    if log_retention < 1:
        raise ConfigError("LOG_RETENTION_DAYS must be at least 1")
    if backup_interval < 60:
        raise ConfigError("BACKUP_INTERVAL_SECONDS must be at least 60")

    return Settings(
        app_env=app_env,
        data_dir=Path(data_dir),
        slug=identity.load().slug,
        session_signing_key=keys["SESSION_SIGNING_KEY"],
        field_encryption_key=keys["FIELD_ENCRYPTION_KEY"],
        backup_encryption_key=keys["BACKUP_ENCRYPTION_KEY"],
        trusted_proxies=_networks(env.get("TRUSTED_PROXIES")),
        enable_test_reset=enable_test_reset,
        log_proxy_peers=log_proxy_peers,
        admin_bootstrap_password=bootstrap,
        log_retention_days=log_retention,
        backup_interval_seconds=backup_interval,
        session_ttl_seconds=session_ttl,
        cookie_secure=app_env not in LOCAL_ENVS,
    )
