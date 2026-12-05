"""App-owned tables. Startup migration merges these with the core tables.

Same rules as core/schema.py: additive only, new columns nullable or NOT NULL
with a constant DEFAULT, never rename or drop. Table, index and trigger
names must not collide with core ones (startup refuses if they do).

A foreign key to users(id) should say ON DELETE SET NULL or CASCADE, because
users can delete their accounts.

Ids of bars, games and everything inside a game are UUIDs chosen by the
client, so a change made offline can be retried without being applied twice.
Rows are soft-deleted (deleted_at), so a late edit from another phone is
refused instead of bringing a deleted thing back.
"""

_USER = "INTEGER REFERENCES users(id) ON DELETE SET NULL"
_GAME = "TEXT NOT NULL REFERENCES games(id) ON DELETE CASCADE"

TABLES: dict[str, list[tuple[str, str]]] = {
    # Settings shared by everyone, such as the seasonal theme.
    "app_settings": [
        ("key", "TEXT PRIMARY KEY"),
        ("value", "TEXT NOT NULL"),
        ("updated_by", _USER),
        ("updated_at", "INTEGER NOT NULL"),
    ],
    # The bar directory. lat/lng are optional: a bar without them isn't on the map.
    "bars": [
        ("id", "TEXT PRIMARY KEY"),
        ("name", "TEXT NOT NULL"),
        ("address", "TEXT NOT NULL DEFAULT ''"),
        ("lat", "REAL"),
        ("lng", "REAL"),
        ("notes", "TEXT NOT NULL DEFAULT ''"),
        ("created_by", _USER),
        ("created_at", "INTEGER NOT NULL"),
        ("updated_by", _USER),
        ("updated_at", "INTEGER NOT NULL"),
        ("deleted_at", "INTEGER"),
    ],
    # One round of pub golf. status: planned -> live -> finished.
    # rev counts every change to the game or anything in it.
    "games": [
        ("id", "TEXT PRIMARY KEY"),
        ("title", "TEXT NOT NULL"),
        ("status", "TEXT NOT NULL DEFAULT 'planned'"),
        ("play_date", "TEXT NOT NULL DEFAULT ''"),
        ("notes", "TEXT NOT NULL DEFAULT ''"),
        ("forfeit", "TEXT NOT NULL DEFAULT ''"),
        ("caddie", "TEXT NOT NULL DEFAULT ''"),
        ("rev", "INTEGER NOT NULL DEFAULT 0"),
        ("started_at", "INTEGER"),
        ("finished_at", "INTEGER"),
        ("created_by", _USER),
        ("created_at", "INTEGER NOT NULL"),
        ("updated_at", "INTEGER NOT NULL"),
        ("deleted_at", "INTEGER"),
    ],
    # A hole: a bar, a drink and a par. bar_name is kept on the hole so the
    # scorecard still reads right after the bar is renamed or deleted.
    "game_holes": [
        ("id", "TEXT PRIMARY KEY"),
        ("game_id", _GAME),
        ("position", "INTEGER NOT NULL"),
        ("bar_id", "TEXT REFERENCES bars(id) ON DELETE SET NULL"),
        ("bar_name", "TEXT NOT NULL DEFAULT ''"),
        ("drink", "TEXT NOT NULL DEFAULT ''"),
        ("par", "INTEGER NOT NULL DEFAULT 3"),
        ("water", "INTEGER NOT NULL DEFAULT 0"),
        ("bunker", "INTEGER NOT NULL DEFAULT 0"),
        ("note", "TEXT NOT NULL DEFAULT ''"),
        ("deleted_at", "INTEGER"),
        # The tab for this hole's drinks: what it cost, in cents, and the player
        # (game_players.id) who paid. Both optional.
        ("tab_cents", "INTEGER"),
        ("tab_paid_by", "TEXT"),
    ],
    # A player is a name. user_id optionally links them to an account.
    "game_players": [
        ("id", "TEXT PRIMARY KEY"),
        ("game_id", _GAME),
        ("name", "TEXT NOT NULL"),
        ("user_id", _USER),
        ("position", "INTEGER NOT NULL"),
        ("created_at", "INTEGER NOT NULL"),
        ("deleted_at", "INTEGER"),
    ],
    # The game's list of hazards and penalties ("+4 skip a hole"). strokes may
    # be negative for a reward.
    "game_rules": [
        ("id", "TEXT PRIMARY KEY"),
        ("game_id", _GAME),
        ("label", "TEXT NOT NULL"),
        ("strokes", "INTEGER NOT NULL"),
        ("position", "INTEGER NOT NULL"),
        ("deleted_at", "INTEGER"),
    ],
    # Strokes a player took on a hole. strokes NULL means "not played yet".
    "game_scores": [
        ("game_id", _GAME),
        ("player_id", "TEXT NOT NULL REFERENCES game_players(id) ON DELETE CASCADE"),
        ("hole_id", "TEXT NOT NULL REFERENCES game_holes(id) ON DELETE CASCADE"),
        ("strokes", "INTEGER"),
        ("note", "TEXT NOT NULL DEFAULT ''"),
        ("updated_by", _USER),
        ("updated_at", "INTEGER NOT NULL"),
    ],
    # A penalty (or reward) given to a player, on a hole or on the whole round.
    # label and strokes are copied from the rule, so later edits to the list
    # don't change what was handed out.
    "game_penalties": [
        ("id", "TEXT PRIMARY KEY"),
        ("game_id", _GAME),
        ("player_id", "TEXT NOT NULL REFERENCES game_players(id) ON DELETE CASCADE"),
        ("hole_id", "TEXT REFERENCES game_holes(id) ON DELETE CASCADE"),
        ("label", "TEXT NOT NULL"),
        ("strokes", "INTEGER NOT NULL"),
        ("note", "TEXT NOT NULL DEFAULT ''"),
        ("created_by", _USER),
        ("created_at", "INTEGER NOT NULL"),
        ("deleted_at", "INTEGER"),
    ],
}

INDEXES: dict[str, tuple[bool, str]] = {
    "game_holes_game": (False, "game_holes(game_id)"),
    "game_players_game": (False, "game_players(game_id)"),
    "game_players_user": (False, "game_players(user_id)"),
    "game_rules_game": (False, "game_rules(game_id)"),
    "game_scores_cell": (True, "game_scores(player_id, hole_id)"),
    "game_scores_game": (False, "game_scores(game_id)"),
    "game_penalties_game": (False, "game_penalties(game_id)"),
}

TRIGGERS: dict[str, str] = {}

# Wiped by the testing reset, before the core tables. Children first.
RESETTABLE_TABLES: tuple[str, ...] = (
    "game_penalties", "game_scores", "game_rules", "game_players", "game_holes", "games", "bars",
    "app_settings",
)
