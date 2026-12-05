"""Password hashing and signed session tokens.

Passwords: Argon2id via argon2-cffi.

Session tokens: "<session id>.<HMAC-SHA256 signature>", both base64url. The
signature is checked before any database lookup, so forged tokens cost nothing.
The database stores only SHA-256(session id), so a leaked database does not
leak usable tokens. Sessions are server-side rows, so logout revokes them.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_hasher = PasswordHasher()
# Verified against when the username does not exist, so the response time
# does not reveal which usernames are registered.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(stored_hash or _DUMMY_HASH, password) and stored_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    return _hasher.check_needs_rehash(stored_hash)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(key: bytes, session_id: bytes) -> bytes:
    return hmac.new(key, b"session:" + session_id, hashlib.sha256).digest()


def new_session_token(key: bytes) -> tuple[str, bytes]:
    """Return (token for the client, hash to store in the database)."""
    session_id = secrets.token_bytes(32)
    token = f"{_b64(session_id)}.{_b64(_sign(key, session_id))}"
    return token, hashlib.sha256(session_id).digest()


def token_hash_if_valid(key: bytes, token: str | None) -> bytes | None:
    """Verify the signature. Return the database lookup hash, or None if invalid."""
    if not token or token.count(".") != 1 or len(token) > 200:
        return None
    sid_text, sig_text = token.split(".")
    try:
        session_id, sig = _unb64(sid_text), _unb64(sig_text)
    except (ValueError, TypeError):
        return None
    if len(session_id) != 32 or not hmac.compare_digest(sig, _sign(key, session_id)):
        return None
    return hashlib.sha256(session_id).digest()
