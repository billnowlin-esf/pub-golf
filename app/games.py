"""Games: plan a course, tee off, keep score. /api/games

Reads return whole documents. Every change is one small "op" posted to
POST /api/games/{id}/ops, sent through the client outbox so it survives a
dead spot in a basement bar:

  * the client picks every id (UUIDs), so a retried op is never applied twice;
  * each op is fenced per thing it changes (see fence_key), so an older change
    from one phone can't overwrite a newer one from the same phone;
  * a change that can never succeed (the game was deleted, the player was
    removed) is a FinalRefusal: the client drops it and tells the user;
  * anyone signed in may change any game: there are no per-game roles.

Each op bumps the game's rev and is recorded in the event log; after the
commit, open apps are told through app/live.py.

The client applies the same ops to its own copy straight away
(static/app/store.js, applyOp). Keep the two in step.
"""

from __future__ import annotations

import sqlite3
import time
from typing import Annotated, Literal, Union

from fastapi import APIRouter, Body, Depends, HTTPException, Path, Request
from pydantic import BaseModel, Field, StringConstraints

from core import db
from core.deps import client_ip, current_user, get_db, get_state
from core.fence import Fence, FenceResult, FinalRefusal, check_and_advance, require_fence

from . import live
from .scoring import standings

router = APIRouter(prefix="/api/games", tags=["games"])

UUID_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
GAME_ID = Path(pattern=UUID_PATTERN)

MAX_GAMES = 300
MAX_HOLES = 36
MAX_PLAYERS = 60
MAX_RULES = 40
MAX_PENALTIES_PER_PLAYER = 200
# Removed rows stay in the database (soft delete). Adding and removing over and
# over must not grow a game without end, so removed rows count too, up to this
# many times the limit.
CHURN = 4

Id = Annotated[str, StringConstraints(pattern=UUID_PATTERN)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
PlayerName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
PlayDate = Annotated[str, StringConstraints(pattern=r"^(\d{4}-\d{2}-\d{2})?$")]
Strokes = Annotated[int, Field(ge=1, le=99)]
UserId = Annotated[int, Field(ge=1, le=2**31 - 1)]
TabCents = Annotated[int, Field(ge=0, le=1_000_000)]   # up to $10,000.00
PenaltyStrokes = Annotated[int, Field(ge=-50, le=50)]


# --- what an op may contain -----------------------------------------------------

class HoleIn(BaseModel):
    id: Id
    bar_id: Id | None = None
    bar_name: Short = ""
    drink: Short = ""
    par: int = Field(default=3, ge=1, le=20)
    water: bool = False     # water hazard: no trips to the toilet on this hole
    bunker: bool = False    # bunker: a shot, downed in one, to get out
    note: Note = ""


class PlayerIn(BaseModel):
    id: Id
    name: PlayerName
    user_id: UserId | None = None


class RuleIn(BaseModel):
    id: Id
    label: Label
    strokes: PenaltyStrokes


class GameCreate(BaseModel):
    type: Literal["game.create"]
    title: Title
    play_date: PlayDate = ""
    notes: LongText = ""
    forfeit: Note = ""
    caddie: Short = ""
    holes: list[HoleIn] = Field(default_factory=list, max_length=MAX_HOLES)
    players: list[PlayerIn] = Field(default_factory=list, max_length=MAX_PLAYERS)
    rules: list[RuleIn] = Field(default_factory=list, max_length=MAX_RULES)


class GameUpdate(BaseModel):
    """Fields left out (or null) stay as they are."""
    type: Literal["game.update"]
    title: Title | None = None
    play_date: PlayDate | None = None
    notes: LongText | None = None
    forfeit: Note | None = None
    caddie: Short | None = None


class GameStatus(BaseModel):
    type: Literal["game.status"]
    status: Literal["planned", "live", "finished"]


class GameDelete(BaseModel):
    type: Literal["game.delete"]


class HolePut(BaseModel):
    """Add a hole at the end of the course, or change one."""
    type: Literal["hole.put"]
    hole: HoleIn


class HoleDelete(BaseModel):
    type: Literal["hole.delete"]
    id: Id


class HoleTab(BaseModel):
    """The tab for a hole's drinks. A field left out keeps its value; null clears it."""
    type: Literal["hole.tab"]
    hole_id: Id
    cents: TabCents | None = None
    paid_by: Id | None = None


class HolesOrder(BaseModel):
    type: Literal["holes.order"]
    ids: list[Id] = Field(max_length=MAX_HOLES)


class PlayerPut(BaseModel):
    type: Literal["player.put"]
    player: PlayerIn


class PlayerDelete(BaseModel):
    type: Literal["player.delete"]
    id: Id


class RulePut(BaseModel):
    type: Literal["rule.put"]
    rule: RuleIn


class RuleDelete(BaseModel):
    type: Literal["rule.delete"]
    id: Id


class ScoreSet(BaseModel):
    """strokes null clears the score; strokes left out keeps it (a note on its
    own must not touch a score another phone may have changed). note left out
    (or null) keeps the note."""
    type: Literal["score.set"]
    player_id: Id
    hole_id: Id
    strokes: Strokes | None = None
    note: Note | None = None


class PenaltyAdd(BaseModel):
    """hole_id null puts the penalty on the round rather than on one hole."""
    type: Literal["penalty.add"]
    id: Id
    player_id: Id
    hole_id: Id | None = None
    label: Label
    strokes: PenaltyStrokes
    note: Note = ""


class PenaltyDelete(BaseModel):
    type: Literal["penalty.delete"]
    id: Id


Op = Annotated[
    Union[GameCreate, GameUpdate, GameStatus, GameDelete, HolePut, HoleDelete, HoleTab, HolesOrder,
          PlayerPut, PlayerDelete, RulePut, RuleDelete, ScoreSet, PenaltyAdd, PenaltyDelete],
    Field(discriminator="type"),
]


def fence_key(game_id: str, op) -> str:
    """The thing an op changes. static/app/store.js (fenceKey) must agree."""
    kind = op.type
    if kind.startswith("game."):
        return f"game:{game_id}"
    if kind == "holes.order":
        return f"holes:{game_id}"
    if kind == "hole.put":
        return f"hole:{op.hole.id}"
    if kind == "hole.tab":
        return f"tab:{op.hole_id}"
    if kind == "player.put":
        return f"player:{op.player.id}"
    if kind == "rule.put":
        return f"rule:{op.rule.id}"
    if kind == "score.set":
        return f"score:{op.player_id}:{op.hole_id}"
    return f"{kind.split('.')[0]}:{op.id}"  # hole.delete, player.delete, rule.delete, penalty.*


# --- reading --------------------------------------------------------------------

def _rows(conn: sqlite3.Connection, sql: str, *args) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def _children(conn: sqlite3.Connection, game_id: str) -> dict:
    holes = _rows(conn,
                  "SELECT h.id, h.position, h.bar_id, h.bar_name, h.drink, h.par, h.water, h.bunker, h.note, "
                  "b.lat, b.lng, b.address, h.tab_cents, h.tab_paid_by, payer.name AS tab_payer "
                  "FROM game_holes h "
                  "LEFT JOIN bars b ON b.id = h.bar_id AND b.deleted_at IS NULL "
                  # The payer keeps their name on the tab even after being removed from the game.
                  "LEFT JOIN game_players payer ON payer.id = h.tab_paid_by "
                  "WHERE h.game_id = ? AND h.deleted_at IS NULL ORDER BY h.position, h.id", game_id)
    for h in holes:
        h["water"], h["bunker"] = bool(h["water"]), bool(h["bunker"])
    players = _rows(conn,
                    "SELECT p.id, p.name, p.user_id, p.position, u.username, u.display_name FROM game_players p "
                    "LEFT JOIN users u ON u.id = p.user_id "
                    "WHERE p.game_id = ? AND p.deleted_at IS NULL ORDER BY p.position, p.id", game_id)
    rules = _rows(conn, "SELECT id, label, strokes, position FROM game_rules "
                        "WHERE game_id = ? AND deleted_at IS NULL ORDER BY position, id", game_id)
    scores = _rows(conn,
                   "SELECT s.player_id, s.hole_id, s.strokes, s.note, s.updated_at FROM game_scores s "
                   "JOIN game_players p ON p.id = s.player_id AND p.deleted_at IS NULL "
                   "JOIN game_holes h ON h.id = s.hole_id AND h.deleted_at IS NULL "
                   "WHERE s.game_id = ? AND (s.strokes IS NOT NULL OR s.note != '')", game_id)
    penalties = _rows(conn,
                      "SELECT pen.id, pen.player_id, pen.hole_id, pen.label, pen.strokes, pen.note, pen.created_at, "
                      "COALESCE(NULLIF(u.display_name, ''), u.username) AS by FROM game_penalties pen "
                      "JOIN game_players p ON p.id = pen.player_id AND p.deleted_at IS NULL "
                      "LEFT JOIN users u ON u.id = pen.created_by "
                      "WHERE pen.game_id = ? AND pen.deleted_at IS NULL ORDER BY pen.created_at, pen.id", game_id)
    return {"holes": holes, "players": players, "rules": rules, "scores": scores, "penalties": penalties}


_GAME_COLUMNS = ("g.id, g.title, g.status, g.play_date, g.notes, g.forfeit, g.caddie, g.rev, g.started_at, "
                 "g.finished_at, g.created_at, g.updated_at, "
                 "COALESCE(NULLIF(u.display_name, ''), u.username) AS created_by")


def game_document(conn: sqlite3.Connection, game_id: str) -> dict | None:
    row = conn.execute(f"SELECT {_GAME_COLUMNS} FROM games g LEFT JOIN users u ON u.id = g.created_by "
                       "WHERE g.id = ? AND g.deleted_at IS NULL", (game_id,)).fetchone()
    if row is None:
        return None
    return {**dict(row), **_children(conn, game_id)}


def _summary(doc: dict) -> dict:
    """What the games list shows, without the full scorecard."""
    table = standings(doc["holes"], doc["players"], doc["scores"], doc["penalties"])
    started = [r for r in table if r["started"]]
    holes_played = len({s["hole_id"] for s in doc["scores"] if s["strokes"] is not None})
    pick = lambda r: {"name": r["name"], "to_par": r["to_par"], "total": r["total"]}  # noqa: E731
    return {
        **{k: doc[k] for k in ("id", "title", "status", "play_date", "rev", "started_at", "finished_at",
                               "created_at", "updated_at", "created_by")},
        "hole_count": len(doc["holes"]),
        "player_count": len(doc["players"]),
        "holes_played": holes_played,
        "bars": [h["bar_name"] for h in doc["holes"] if h["bar_name"]][:3],
        "leader": pick(started[0]) if started else None,
        "last": pick(started[-1]) if len(started) > 1 else None,
    }


@router.get("")
def list_games(user: sqlite3.Row = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    ids = [r["id"] for r in conn.execute(
        "SELECT id FROM games WHERE deleted_at IS NULL ORDER BY created_at DESC, id LIMIT ?", (MAX_GAMES,))]
    # A game deleted between the two reads has no document any more: leave it out.
    docs = (game_document(conn, game_id) for game_id in ids)
    return {"games": [_summary(doc) for doc in docs if doc is not None]}


@router.get("/{game_id}")
def get_game(game_id: str = GAME_ID, user: sqlite3.Row = Depends(current_user),
             conn: sqlite3.Connection = Depends(get_db)) -> dict:
    doc = game_document(conn, game_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="no such game")
    return {"game": doc}


# --- applying ops ---------------------------------------------------------------
# Each _apply_* runs inside the write transaction, changes rows, and returns
# (event name, detail for the event log). Raise FinalRefusal to refuse.

def _existing_bar(conn: sqlite3.Connection, bar_id: str | None) -> str | None:
    """A hole may point at a bar that never arrived (its own change was
    refused) or was deleted: keep the hole and its name, drop the link."""
    if bar_id is None:
        return None
    row = conn.execute("SELECT 1 FROM bars WHERE id = ? AND deleted_at IS NULL", (bar_id,)).fetchone()
    return bar_id if row else None


def _existing_user(conn: sqlite3.Connection, user_id: int | None) -> int | None:
    if user_id is None:
        return None
    return user_id if conn.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone() else None


def _room_for(conn: sqlite3.Connection, table: str, game_id: str, limit: int, full: str) -> None:
    """Refuse a new row when the game already has `limit` of them, or has had
    CHURN times that many counting the removed ones."""
    kept, ever = conn.execute(f"SELECT COALESCE(SUM(deleted_at IS NULL), 0), COUNT(*) FROM {table} "
                              "WHERE game_id = ?", (game_id,)).fetchone()
    if kept >= limit:
        raise FinalRefusal(422, full)
    if ever >= limit * CHURN:
        raise FinalRefusal(422, "too much has been added to and removed from this game; start a new one")


def _next_position(conn: sqlite3.Connection, table: str, game_id: str) -> int:
    return conn.execute(f"SELECT COALESCE(MAX(position), 0) + 1 FROM {table} WHERE game_id = ?",
                        (game_id,)).fetchone()[0]


def _owned(conn: sqlite3.Connection, table: str, row_id: str, game_id: str, what: str) -> sqlite3.Row | None:
    """The row with this id, or None if it's new. Refuses an id from another
    game and a row that was already removed."""
    row = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (row_id,)).fetchone()
    if row is None:
        return None
    if row["game_id"] != game_id:
        raise FinalRefusal(409, f"that {what} belongs to another game")
    if row["deleted_at"] is not None:
        raise FinalRefusal(410, f"the {what} was removed")
    return row


def _in_game(conn: sqlite3.Connection, table: str, row_id: str, game_id: str, what: str) -> sqlite3.Row:
    row = _owned(conn, table, row_id, game_id, what)
    if row is None:
        raise FinalRefusal(404, f"that {what} isn't in this game")
    return row


def _hole_number(conn: sqlite3.Connection, game_id: str, hole_id: str) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM game_holes WHERE game_id = ? AND deleted_at IS NULL AND "
        "(position < (SELECT position FROM game_holes WHERE id = ?) OR "
        "(position = (SELECT position FROM game_holes WHERE id = ?) AND id <= ?))",
        (game_id, hole_id, hole_id, hole_id)).fetchone()[0]


def _insert_hole(conn: sqlite3.Connection, game_id: str, hole: HoleIn, position: int) -> None:
    conn.execute(
        "INSERT INTO game_holes (id, game_id, position, bar_id, bar_name, drink, par, water, bunker, note) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (hole.id, game_id, position, _existing_bar(conn, hole.bar_id), hole.bar_name, hole.drink, hole.par,
         int(hole.water), int(hole.bunker), hole.note))


def _insert_player(conn: sqlite3.Connection, game_id: str, player: PlayerIn, position: int, now: int) -> None:
    conn.execute("INSERT INTO game_players (id, game_id, name, user_id, position, created_at) "
                 "VALUES (?, ?, ?, ?, ?, ?)",
                 (player.id, game_id, player.name, _existing_user(conn, player.user_id), position, now))


def _insert_rule(conn: sqlite3.Connection, game_id: str, rule: RuleIn, position: int) -> None:
    conn.execute("INSERT INTO game_rules (id, game_id, label, strokes, position) VALUES (?, ?, ?, ?, ?)",
                 (rule.id, game_id, rule.label, rule.strokes, position))


def _apply_create(conn, game_id, op: GameCreate, user, now):
    if conn.execute("SELECT COUNT(*) FROM games WHERE deleted_at IS NULL").fetchone()[0] >= MAX_GAMES:
        raise FinalRefusal(422, f"there are already {MAX_GAMES} games; delete an old one first")
    conn.execute(
        "INSERT INTO games (id, title, status, play_date, notes, forfeit, caddie, rev, created_by, created_at, "
        "updated_at) VALUES (?, ?, 'planned', ?, ?, ?, ?, 0, ?, ?, ?)",
        (game_id, op.title, op.play_date, op.notes, op.forfeit, op.caddie, user["id"], now, now))
    for what, items in (("hole", op.holes), ("player", op.players), ("rule", op.rules)):
        if len({item.id for item in items}) != len(items):
            raise FinalRefusal(422, f"two {what}s share an id")
    try:
        for position, hole in enumerate(op.holes, start=1):
            _insert_hole(conn, game_id, hole, position)
        for position, player in enumerate(op.players, start=1):
            _insert_player(conn, game_id, player, position, now)
        for position, rule in enumerate(op.rules, start=1):
            _insert_rule(conn, game_id, rule, position)
    except sqlite3.IntegrityError:
        raise FinalRefusal(409, "an id in this game is already used elsewhere") from None
    return "game_created", {"holes": len(op.holes), "players": len(op.players)}


def _apply_update(conn, game, op: GameUpdate, user, now):
    changes = {k: v for k, v in op.model_dump(exclude={"type"}).items() if v is not None}
    if changes:
        assignments = ", ".join(f"{column} = ?" for column in changes)  # column names come from the model
        conn.execute(f"UPDATE games SET {assignments} WHERE id = ?", (*changes.values(), game["id"]))
    return "game_updated", {"changed": sorted(changes)}


def _apply_status(conn, game, op: GameStatus, user, now):
    before = game["status"]
    if op.status == before:
        return None
    if op.status == "live":
        conn.execute("UPDATE games SET status = 'live', started_at = COALESCE(started_at, ?), "
                     "finished_at = NULL WHERE id = ?", (now, game["id"]))
        return ("game_reopened" if before == "finished" else "game_started"), {}
    if op.status == "finished":
        conn.execute("UPDATE games SET status = 'finished', started_at = COALESCE(started_at, ?), "
                     "finished_at = ? WHERE id = ?", (now, now, game["id"]))
        return "game_finished", {}
    conn.execute("UPDATE games SET status = 'planned', started_at = NULL, finished_at = NULL WHERE id = ?",
                 (game["id"],))
    return "game_back_to_planning", {}


def _apply_delete(conn, game, op: GameDelete, user, now):
    conn.execute("UPDATE games SET deleted_at = ? WHERE id = ?", (now, game["id"]))
    return "game_deleted", {}


def _apply_hole_put(conn, game, op: HolePut, user, now):
    hole = op.hole
    existing = _owned(conn, "game_holes", hole.id, game["id"], "hole")
    if existing is None:
        _room_for(conn, "game_holes", game["id"], MAX_HOLES, f"a course can have at most {MAX_HOLES} holes")
        _insert_hole(conn, game["id"], hole, _next_position(conn, "game_holes", game["id"]))
        event = "hole_added"
    else:
        conn.execute("UPDATE game_holes SET bar_id = ?, bar_name = ?, drink = ?, par = ?, water = ?, bunker = ?, "
                     "note = ? WHERE id = ?",
                     (_existing_bar(conn, hole.bar_id), hole.bar_name, hole.drink, hole.par, int(hole.water),
                      int(hole.bunker), hole.note, hole.id))
        event = "hole_changed"
    return event, {"hole": _hole_number(conn, game["id"], hole.id), "bar": hole.bar_name, "drink": hole.drink,
                   "par": hole.par}


def _apply_hole_delete(conn, game, op: HoleDelete, user, now):
    row = conn.execute("SELECT * FROM game_holes WHERE id = ? AND game_id = ?", (op.id, game["id"])).fetchone()
    if row is None or row["deleted_at"] is not None:
        return None  # already gone: nothing to do
    number = _hole_number(conn, game["id"], op.id)
    conn.execute("UPDATE game_holes SET deleted_at = ? WHERE id = ?", (now, op.id))
    return "hole_removed", {"hole": number, "bar": row["bar_name"]}


def _apply_hole_tab(conn, game, op: HoleTab, user, now):
    hole = _in_game(conn, "game_holes", op.hole_id, game["id"], "hole")
    cents = op.cents if "cents" in op.model_fields_set else hole["tab_cents"]
    paid_by = op.paid_by if "paid_by" in op.model_fields_set else hole["tab_paid_by"]
    if cents == hole["tab_cents"] and paid_by == hole["tab_paid_by"]:
        return None
    payer = None
    if paid_by is not None:
        if paid_by != hole["tab_paid_by"]:
            payer = _in_game(conn, "game_players", paid_by, game["id"], "player")["name"]
        else:  # unchanged; they may have been removed from the game since
            row = conn.execute("SELECT name FROM game_players WHERE id = ?", (paid_by,)).fetchone()
            payer = row["name"] if row is not None else None
    conn.execute("UPDATE game_holes SET tab_cents = ?, tab_paid_by = ? WHERE id = ?", (cents, paid_by, op.hole_id))
    detail = {"hole": _hole_number(conn, game["id"], op.hole_id), "bar": hole["bar_name"]}
    if cents is None and paid_by is None:
        return "tab_cleared", detail
    return "tab_set", {**detail, "cents": cents, "payer": payer}


def _apply_holes_order(conn, game, op: HolesOrder, user, now):
    current = [r["id"] for r in conn.execute(
        "SELECT id FROM game_holes WHERE game_id = ? AND deleted_at IS NULL ORDER BY position, id", (game["id"],))]
    known = set(current)
    wanted = list(dict.fromkeys(i for i in op.ids if i in known))
    # Holes someone else added meanwhile keep their place after the ones named.
    order = wanted + [i for i in current if i not in set(wanted)]
    if order == current:
        return None
    for position, hole_id in enumerate(order, start=1):
        conn.execute("UPDATE game_holes SET position = ? WHERE id = ?", (position, hole_id))
    return "holes_reordered", {"holes": len(order)}


def _apply_player_put(conn, game, op: PlayerPut, user, now):
    player = op.player
    existing = _owned(conn, "game_players", player.id, game["id"], "player")
    linked = _existing_user(conn, player.user_id)
    if existing is None:
        _room_for(conn, "game_players", game["id"], MAX_PLAYERS,
                  f"a game can have at most {MAX_PLAYERS} players")
        _insert_player(conn, game["id"], player, _next_position(conn, "game_players", game["id"]), now)
        return "player_added", {"player": player.name, "linked": linked is not None}
    conn.execute("UPDATE game_players SET name = ?, user_id = ? WHERE id = ?", (player.name, linked, player.id))
    return "player_changed", {"player": player.name, "was": existing["name"], "linked": linked is not None}


def _apply_player_delete(conn, game, op: PlayerDelete, user, now):
    row = conn.execute("SELECT * FROM game_players WHERE id = ? AND game_id = ?", (op.id, game["id"])).fetchone()
    if row is None or row["deleted_at"] is not None:
        return None
    conn.execute("UPDATE game_players SET deleted_at = ? WHERE id = ?", (now, op.id))
    return "player_removed", {"player": row["name"]}


def _apply_rule_put(conn, game, op: RulePut, user, now):
    rule = op.rule
    existing = _owned(conn, "game_rules", rule.id, game["id"], "penalty rule")
    if existing is None:
        _room_for(conn, "game_rules", game["id"], MAX_RULES,
                  f"a game can have at most {MAX_RULES} hazards and penalties")
        _insert_rule(conn, game["id"], rule, _next_position(conn, "game_rules", game["id"]))
        event = "rule_added"
    else:
        conn.execute("UPDATE game_rules SET label = ?, strokes = ? WHERE id = ?", (rule.label, rule.strokes, rule.id))
        event = "rule_changed"
    return event, {"rule": rule.label, "strokes": rule.strokes}


def _apply_rule_delete(conn, game, op: RuleDelete, user, now):
    row = conn.execute("SELECT * FROM game_rules WHERE id = ? AND game_id = ?", (op.id, game["id"])).fetchone()
    if row is None or row["deleted_at"] is not None:
        return None
    conn.execute("UPDATE game_rules SET deleted_at = ? WHERE id = ?", (now, op.id))
    return "rule_removed", {"rule": row["label"]}


def _apply_score(conn, game, op: ScoreSet, user, now):
    player = _in_game(conn, "game_players", op.player_id, game["id"], "player")
    hole = _in_game(conn, "game_holes", op.hole_id, game["id"], "hole")
    keep_strokes = "strokes" not in op.model_fields_set
    if keep_strokes and op.note is None:
        return None  # nothing to change
    conn.execute(
        "INSERT INTO game_scores (game_id, player_id, hole_id, strokes, note, updated_by, updated_at) "
        "VALUES (?, ?, ?, ?, COALESCE(?, ''), ?, ?) "
        "ON CONFLICT(player_id, hole_id) DO UPDATE SET "
        "strokes = CASE WHEN ? THEN game_scores.strokes ELSE excluded.strokes END, "
        "note = COALESCE(?, game_scores.note), updated_by = excluded.updated_by, updated_at = excluded.updated_at",
        (game["id"], op.player_id, op.hole_id, op.strokes, op.note, user["id"], now, int(keep_strokes), op.note))
    detail = {"player": player["name"], "hole": _hole_number(conn, game["id"], op.hole_id),
              "bar": hole["bar_name"], "par": hole["par"]}
    if op.note:
        detail["note"] = op.note
    if keep_strokes:
        return "score_noted", detail
    if op.strokes is None:
        return "score_cleared", detail
    return "score_set", {**detail, "strokes": op.strokes}


def _apply_penalty_add(conn, game, op: PenaltyAdd, user, now):
    player = _in_game(conn, "game_players", op.player_id, game["id"], "player")
    hole = _in_game(conn, "game_holes", op.hole_id, game["id"], "hole") if op.hole_id else None
    existing = _owned(conn, "game_penalties", op.id, game["id"], "penalty")
    if existing is not None:
        return None  # the same penalty arriving twice
    kept, ever = conn.execute("SELECT COALESCE(SUM(deleted_at IS NULL), 0), COUNT(*) FROM game_penalties "
                              "WHERE player_id = ?", (op.player_id,)).fetchone()
    if kept >= MAX_PENALTIES_PER_PLAYER or ever >= MAX_PENALTIES_PER_PLAYER * CHURN:
        raise FinalRefusal(422, "that player already has the maximum number of penalties")
    conn.execute(
        "INSERT INTO game_penalties (id, game_id, player_id, hole_id, label, strokes, note, created_by, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (op.id, game["id"], op.player_id, op.hole_id, op.label, op.strokes, op.note, user["id"], now))
    detail = {"player": player["name"], "penalty": op.label, "strokes": op.strokes}
    if hole is not None:
        detail["hole"] = _hole_number(conn, game["id"], op.hole_id)
        detail["bar"] = hole["bar_name"]
    if op.note:
        detail["note"] = op.note
    return "penalty_added", detail


def _apply_penalty_delete(conn, game, op: PenaltyDelete, user, now):
    row = conn.execute(
        "SELECT pen.*, p.name AS player_name FROM game_penalties pen JOIN game_players p ON p.id = pen.player_id "
        "WHERE pen.id = ? AND pen.game_id = ?", (op.id, game["id"])).fetchone()
    if row is None or row["deleted_at"] is not None:
        return None
    conn.execute("UPDATE game_penalties SET deleted_at = ? WHERE id = ?", (now, op.id))
    return "penalty_removed", {"player": row["player_name"], "penalty": row["label"], "strokes": row["strokes"]}


_APPLY = {
    "game.update": _apply_update, "game.status": _apply_status, "game.delete": _apply_delete,
    "hole.put": _apply_hole_put, "hole.delete": _apply_hole_delete, "hole.tab": _apply_hole_tab,
    "holes.order": _apply_holes_order,
    "player.put": _apply_player_put, "player.delete": _apply_player_delete,
    "rule.put": _apply_rule_put, "rule.delete": _apply_rule_delete,
    "score.set": _apply_score, "penalty.add": _apply_penalty_add, "penalty.delete": _apply_penalty_delete,
}


@router.post("/{game_id}/ops")
def apply_op(request: Request, op: Op = Body(), game_id: str = GAME_ID, fence: Fence = Depends(require_fence),
             user: sqlite3.Row = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Apply one change to a game. See the module docstring."""
    events = get_state(request).events
    ip = client_ip(request)
    now = int(time.time())
    title = None
    try:
        with db.transaction(conn):
            result = check_and_advance(conn, fence_key(game_id, op), fence.device_id, fence.seq)
            game = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
            title = game["title"] if game is not None else getattr(op, "title", None)
            if result is FenceResult.DUPLICATE:
                return {"status": "duplicate", "rev": game["rev"] if game is not None else 0}
            if result is FenceResult.STALE:
                raise FinalRefusal(409, "stale: a newer change from this device was already applied")
            if game is not None and game["deleted_at"] is not None:
                raise FinalRefusal(410, "the game was deleted")
            if op.type == "game.create":
                # Created twice (the first answer was lost and the fence row with it): nothing to do.
                outcome = _apply_create(conn, game_id, op, user, now) if game is None else None
            elif game is None:
                raise FinalRefusal(404, "no such game")
            else:
                outcome = _APPLY[op.type](conn, game, op, user, now)
            if outcome is None:
                return {"status": "applied", "rev": game["rev"] if game is not None else 0}
            event, detail = outcome
            conn.execute("UPDATE games SET rev = rev + 1, updated_at = ? WHERE id = ?", (now, game_id))
            rev = conn.execute("SELECT rev FROM games WHERE id = ?", (game_id,)).fetchone()[0]
            events.record(conn, event, category="game", user_id=user["id"], ip=ip,
                          detail={"game_id": game_id, "game": title, **detail})
    except FinalRefusal as refusal:
        # The transaction rolled back; the refusal is still worth a line in the log.
        events.record(conn, "game_change_refused", category="game", level="warning", user_id=user["id"], ip=ip,
                      detail={"game_id": game_id, "game": title, "op": op.type, "reason": refusal.reason})
        raise
    live.publish(request, {"type": "game", "id": game_id, "rev": rev})
    return {"status": "applied", "rev": rev}
