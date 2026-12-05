"""Core (template-owned) schema. Startup migration makes the database match
it together with the app's own tables from app/schema.py.

Migrations are additive and automatic: on startup, missing tables are created
and missing columns are added. To change the schema, edit this file.

Rules for columns added to a table that already exists in a deployed database
(SQLite's ALTER TABLE ADD COLUMN limits):
  * no PRIMARY KEY or UNIQUE; add a unique index under INDEXES instead
  * NOT NULL only together with a constant DEFAULT
  * never rename or drop a column here; that needs a hand-written migration

Columns holding sensitive data store ciphertext from core.crypto.FieldCipher.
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
        # The protected owner: the admin created by bootstrap. See TRIGGERS.
        ("is_owner", "INTEGER NOT NULL DEFAULT 0"),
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
    # Per-device sequence fence for offline edits (see core.fence).
    "device_fences": [
        ("entity", "TEXT NOT NULL"),
        ("device_id", "TEXT NOT NULL"),
        ("last_seq", "INTEGER NOT NULL"),
        ("updated_at", "INTEGER NOT NULL"),
    ],
    # Everything shown in Admin > Logs (see core.eventlog). Never store secrets here.
    "event_log": [
        ("id", "INTEGER PRIMARY KEY"),
        ("at", "INTEGER NOT NULL"),
        ("level", "TEXT NOT NULL"),
        ("category", "TEXT NOT NULL"),
        ("event", "TEXT NOT NULL"),
        ("user_id", "INTEGER REFERENCES users(id) ON DELETE SET NULL"),
        ("ip_enc", "TEXT"),
        ("detail", "TEXT NOT NULL DEFAULT '{}'"),
    ],
}

# index name -> CREATE INDEX statement body (after "CREATE [UNIQUE] INDEX IF NOT EXISTS <name> ON")
INDEXES: dict[str, tuple[bool, str]] = {
    "users_username_norm": (True, "users(username_norm)"),
    "sessions_token_hash": (True, "sessions(token_hash)"),
    "sessions_user": (False, "sessions(user_id)"),
    "device_fences_key": (True, "device_fences(entity, device_id)"),
    "users_single_owner": (True, "users(is_owner) WHERE is_owner = 1"),
    "event_log_at": (False, "event_log(at)"),
}

# trigger name -> full CREATE TRIGGER statement. Startup creates missing
# triggers and replaces any whose text has changed.
#
# Protected-owner rule, enforced by the database so that no endpoint, present
# or future, can break it: the owner cannot lose admin or owner status and
# cannot be deleted. users_single_owner allows at most one owner.
TRIGGERS: dict[str, str] = {
    "users_owner_keep_rights": (
        "CREATE TRIGGER users_owner_keep_rights BEFORE UPDATE OF is_admin, is_owner ON users "
        "WHEN OLD.is_owner = 1 AND (NEW.is_owner != 1 OR NEW.is_admin != 1) "
        "BEGIN SELECT RAISE(ABORT, 'protected owner'); END"
    ),
    "users_owner_no_delete": (
        "CREATE TRIGGER users_owner_no_delete BEFORE DELETE ON users "
        "WHEN OLD.is_owner = 1 "
        "BEGIN SELECT RAISE(ABORT, 'protected owner'); END"
    ),
}

# Tables wiped by the testing-only reset endpoint, in this order. "meta" is kept.
# The reset lifts the owner triggers for its own transaction only.
RESETTABLE_TABLES = ("event_log", "device_fences", "sessions", "users")


def _merge(kind: str, core: dict, app: dict) -> dict:
    clash = set(core) & set(app)
    if clash:
        raise RuntimeError(f"app/schema.py {kind} collide with core names: {sorted(clash)}")
    return {**core, **app}


def all_tables() -> dict[str, list[tuple[str, str]]]:
    from app import schema as app_schema
    return _merge("tables", TABLES, app_schema.TABLES)


def all_indexes() -> dict[str, tuple[bool, str]]:
    from app import schema as app_schema
    return _merge("indexes", INDEXES, app_schema.INDEXES)


def all_triggers() -> dict[str, str]:
    from app import schema as app_schema
    return _merge("triggers", TRIGGERS, app_schema.TRIGGERS)


def all_resettable() -> tuple[str, ...]:
    """App tables first: they may reference core tables such as users."""
    from app import schema as app_schema
    return tuple(app_schema.RESETTABLE_TABLES) + RESETTABLE_TABLES
