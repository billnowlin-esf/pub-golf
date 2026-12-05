"""App-owned tables. Startup migration merges these with the core tables.

Same rules as core/schema.py: additive only, new columns nullable or NOT NULL
with a constant DEFAULT, never rename or drop. Table, index and trigger
names must not collide with core ones (startup refuses if they do).

A foreign key to users(id) should say ON DELETE SET NULL or CASCADE, because
users can delete their accounts.
"""

TABLES: dict[str, list[tuple[str, str]]] = {}

INDEXES: dict[str, tuple[bool, str]] = {}

TRIGGERS: dict[str, str] = {}

# Wiped by the testing reset, before the core tables.
RESETTABLE_TABLES: tuple[str, ...] = ()
