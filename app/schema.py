"""Declarative schema. Startup migration makes the database match it.

Migrations are additive and automatic: on startup, missing tables are created
and missing columns are added. To change the schema, edit this file.

Rules for columns added to a table that already exists in a deployed database
(SQLite's ALTER TABLE ADD COLUMN limits):
  * no PRIMARY KEY or UNIQUE; add a unique index under INDEXES instead
  * NOT NULL only together with a constant DEFAULT
  * never rename or drop a column here; that needs a hand-written migration

Columns holding sensitive data store ciphertext from app.crypto.FieldCipher.
Name them with an `_enc` suffix so they are easy to spot.
"""

from __future__ import annotations

# table name -> ordered list of (column name, column definition)
TABLES: dict[str, list[tuple[str, str]]] = {
    "meta": [
        ("key", "TEXT PRIMARY KEY"),
        ("value", "TEXT NOT NULL"),
    ],
    "users": [
        ("id", "INTEGER PRIMARY KEY"),
        ("username", "TEXT NOT NULL"),
        ("username_norm", "TEXT NOT NULL"),
        ("display_name", "TEXT NOT NULL DEFAULT ''"),
        ("password_hash", "TEXT NOT NULL"),
        ("is_admin", "INTEGER NOT NULL DEFAULT 0"),
        ("created_at", "INTEGER NOT NULL"),
        ("updated_at", "INTEGER NOT NULL"),
    ],
    "sessions": [
        ("id", "INTEGER PRIMARY KEY"),
        ("user_id", "INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE"),
        # SHA-256 of the random session id. The raw id only lives in the client's cookie.
        ("token_hash", "BLOB NOT NULL"),
        ("created_at", "INTEGER NOT NULL"),
        ("expires_at", "INTEGER NOT NULL"),
        ("revoked_at", "INTEGER"),
    ],
    # Per-device sequence fence for offline edits (see app.fence).
    "device_fences": [
        ("entity", "TEXT NOT NULL"),
        ("device_id", "TEXT NOT NULL"),
        ("last_seq", "INTEGER NOT NULL"),
        ("updated_at", "INTEGER NOT NULL"),
    ],
}

# index name -> CREATE INDEX statement body (after "CREATE [UNIQUE] INDEX IF NOT EXISTS <name> ON")
INDEXES: dict[str, tuple[bool, str]] = {
    "users_username_norm": (True, "users(username_norm)"),
    "sessions_token_hash": (True, "sessions(token_hash)"),
    "sessions_user": (False, "sessions(user_id)"),
    "device_fences_key": (True, "device_fences(entity, device_id)"),
}

# Tables wiped by the testing-only reset endpoint. "meta" is kept.
RESETTABLE_TABLES = ("device_fences", "sessions", "users")
