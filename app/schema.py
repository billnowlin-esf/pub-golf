"""App-owned tables. Startup migration merges these with the core tables.

Same rules as core/schema.py: additive only, new columns nullable or NOT NULL
with a constant DEFAULT, never rename or drop. Table, index and trigger
names must not collide with core ones (startup refuses if they do).

A foreign key to users(id) should say ON DELETE SET NULL or CASCADE, because
users can delete their accounts.
"""

TABLES: dict[str, list[tuple[str, str]]] = {
    # Example feature (app/example). new_app.py removes it for a new app.
    "example_items": [
        ("id", "TEXT PRIMARY KEY"),  # client-generated UUID, so a retried create is idempotent
        ("text", "TEXT NOT NULL"),
        ("done", "INTEGER NOT NULL DEFAULT 0"),
        ("created_by", "INTEGER REFERENCES users(id) ON DELETE SET NULL"),
        ("created_at", "INTEGER NOT NULL"),
        ("updated_by", "INTEGER REFERENCES users(id) ON DELETE SET NULL"),
        ("updated_at", "INTEGER NOT NULL"),
        ("deleted_at", "INTEGER"),
    ],
}

INDEXES: dict[str, tuple[bool, str]] = {
    "example_items_updated": (False, "example_items(updated_at)"),
}

TRIGGERS: dict[str, str] = {}

# Wiped by the testing reset, before the core tables.
RESETTABLE_TABLES: tuple[str, ...] = ("example_items",)
