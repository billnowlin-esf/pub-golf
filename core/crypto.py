"""Encryption at rest: AES-256-GCM for single fields and for the database backup.

Field ciphertext is bound to its location (e.g. "users.email_enc") through
GCM associated data, so a value copied into another column will not decrypt.
The "v1:" prefix leaves room for key rotation later.
"""

from __future__ import annotations

import base64
import os
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_FIELD_PREFIX = "v1:"
_NONCE = 12
_TAG = 16
_BACKUP_MAGIC = b"PWABK1\n"
# Backups written before the template split used this header. Still readable.
_LEGACY_MAGIC = b"PGBK1\n"
_CHUNK = 1024 * 1024


class DecryptionError(ValueError):
    pass


class FieldCipher:
    def __init__(self, key: bytes):
        self._aead = AESGCM(key)

    def encrypt(self, plaintext: str, context: str) -> str:
        nonce = os.urandom(_NONCE)
        ct = self._aead.encrypt(nonce, plaintext.encode("utf-8"), context.encode("utf-8"))
        return _FIELD_PREFIX + base64.urlsafe_b64encode(nonce + ct).decode("ascii")

    def decrypt(self, token: str, context: str) -> str:
        if not token.startswith(_FIELD_PREFIX):
            raise DecryptionError("unknown ciphertext format")
        try:
            raw = base64.urlsafe_b64decode(token[len(_FIELD_PREFIX):])
            pt = self._aead.decrypt(raw[:_NONCE], raw[_NONCE:], context.encode("utf-8"))
        except Exception as exc:  # InvalidTag, binascii.Error, ...
            raise DecryptionError("field could not be decrypted") from exc
        return pt.decode("utf-8")


def encrypt_file(key: bytes, src: Path, dst: Path) -> None:
    """Stream-encrypt src into dst. Memory use stays flat for any file size."""
    nonce = os.urandom(_NONCE)
    enc = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    enc.authenticate_additional_data(_BACKUP_MAGIC)
    with open(src, "rb") as fin, open(dst, "wb") as fout:
        fout.write(_BACKUP_MAGIC)
        fout.write(nonce)
        while chunk := fin.read(_CHUNK):
            fout.write(enc.update(chunk))
        fout.write(enc.finalize())
        fout.write(enc.tag)
        fout.flush()
        os.fsync(fout.fileno())


def decrypt_file(key: bytes, src: Path, dst: Path) -> None:
    """Reverse of encrypt_file. dst is only valid if this returns without error."""
    size = src.stat().st_size
    with open(src, "rb") as fin:
        start = fin.read(len(_BACKUP_MAGIC))
        if start == _BACKUP_MAGIC:
            magic = _BACKUP_MAGIC
        elif start[:len(_LEGACY_MAGIC)] == _LEGACY_MAGIC:
            magic = _LEGACY_MAGIC
        else:
            raise DecryptionError("not a backup file written by this app")
        header = len(magic) + _NONCE
        if size < header + _TAG:
            raise DecryptionError("backup file is truncated")
        fin.seek(len(magic))
        nonce = fin.read(_NONCE)
        fin.seek(size - _TAG)
        tag = fin.read(_TAG)
        fin.seek(header)
        dec = Cipher(algorithms.AES(key), modes.GCM(nonce, tag)).decryptor()
        dec.authenticate_additional_data(magic)
        remaining = size - header - _TAG
        with open(dst, "wb") as fout:
            while remaining > 0:
                chunk = fin.read(min(_CHUNK, remaining))
                remaining -= len(chunk)
                fout.write(dec.update(chunk))
            try:
                fout.write(dec.finalize())
            except Exception as exc:  # InvalidTag
                raise DecryptionError("backup failed authentication (wrong key or corrupted)") from exc
