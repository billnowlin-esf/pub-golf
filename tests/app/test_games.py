"""Games: the op endpoint, the documents it produces, and its refusals."""

import json

import pytest

from gamehelpers import Player, new_id
from tests.helpers import db_conn, register, second_client


def events(client, category="game"):
    rows = db_conn(client).execute("SELECT event, level, detail FROM event_log WHERE category = ? ORDER BY id",
                                   (category,)).fetchall()
    return [(r["event"], json.loads(r["detail"])) for r in rows]


def test_create_and_read(alice, course):
    game_id, holes, players, rule = course
    game = alice.game(game_id)
    assert game["title"] == "Murphy's 21st" and game["status"] == "planned" and game["play_date"] == "2026-12-12"
    assert game["created_by"] == "alice" and game["rev"] == 1
    assert [(h["id"], h["position"], h["bar_name"], h["par"], h["water"], h["bunker"]) for h in game["holes"]] == [
        (holes[0], 1, "Mom's Place", 3, False, False),
        (holes[1], 2, "Celtic Crossings", 4, True, False),
        (holes[2], 3, "The Lodge", 1, False, True)]
    assert [p["name"] for p in game["players"]] == ["Murphy", "Seamus"]
    assert game["rules"] == [{"id": rule, "label": "Skip hole", "strokes": 4, "position": 1}]
    assert game["scores"] == [] and game["penalties"] == []

    listed = alice.client.get("/api/games").json()["games"]
    assert len(listed) == 1
    assert listed[0]["id"] == game_id and listed[0]["hole_count"] == 3 and listed[0]["player_count"] == 2
    assert listed[0]["leader"] is None and listed[0]["bars"] == ["Mom's Place", "Celtic Crossings", "The Lodge"]


def test_a_retried_create_is_not_applied_twice(alice):
    game_id = new_id()
    first = alice.op(game_id, seq=1, type="game.create", title="Once")
    again = alice.op(game_id, seq=1, type="game.create", title="Twice?")
    assert first.json() == {"status": "applied", "rev": 1}
    assert again.status_code == 200 and again.json()["status"] == "duplicate"
    assert alice.game(game_id)["title"] == "Once"
    assert len(alice.client.get("/api/games").json()["games"]) == 1


def test_scores_penalties_and_the_leaderboard(alice, course):
    game_id, holes, players, rule = course
    murphy, seamus = players
    alice.ok(game_id, type="game.status", status="live")
    alice.ok(game_id, type="score.set", player_id=murphy, hole_id=holes[0], strokes=2)   # one under
    alice.ok(game_id, type="score.set", player_id=murphy, hole_id=holes[1], strokes=4)   # par
    alice.ok(game_id, type="score.set", player_id=seamus, hole_id=holes[0], strokes=5, note="spilled half")
    penalty = new_id()
    alice.ok(game_id, type="penalty.add", id=penalty, player_id=seamus, hole_id=holes[0], label="Skip hole", strokes=4)

    game = alice.game(game_id)
    assert game["status"] == "live" and game["started_at"]
    cells = {(s["player_id"], s["hole_id"]): (s["strokes"], s["note"]) for s in game["scores"]}
    assert cells == {(murphy, holes[0]): (2, ""), (murphy, holes[1]): (4, ""), (seamus, holes[0]): (5, "spilled half")}
    assert [(p["id"], p["label"], p["strokes"], p["by"]) for p in game["penalties"]] == [(penalty, "Skip hole", 4, "alice")]

    summary = alice.client.get("/api/games").json()["games"][0]
    assert summary["leader"] == {"name": "Murphy", "to_par": -1, "total": 6}
    assert summary["last"] == {"name": "Seamus", "to_par": 6, "total": 9}
    assert summary["holes_played"] == 2

    # Changing a score keeps its note unless a new note is sent; null strokes clears it.
    alice.ok(game_id, type="score.set", player_id=seamus, hole_id=holes[0], strokes=3)
    assert [s for s in alice.game(game_id)["scores"] if s["player_id"] == seamus][0]["note"] == "spilled half"
    alice.ok(game_id, type="score.set", player_id=seamus, hole_id=holes[0], strokes=None, note="")
    assert [s for s in alice.game(game_id)["scores"] if s["player_id"] == seamus] == []
    alice.ok(game_id, type="penalty.delete", id=penalty)
    assert alice.game(game_id)["penalties"] == []
    assert alice.ok(game_id, type="penalty.delete", id=penalty)["status"] == "applied"  # already gone: fine


def test_anyone_signed_in_can_score_any_game(alice, bob, course):
    game_id, holes, players, _ = course
    bob.ok(game_id, type="score.set", player_id=players[0], hole_id=holes[2], strokes=1)
    bob.ok(game_id, type="game.update", title="Renamed by Bob")
    game = alice.game(game_id)
    assert game["title"] == "Renamed by Bob" and game["scores"][0]["strokes"] == 1
    assert game["play_date"] == "2026-12-12"  # fields left out of game.update stay


def test_course_editing(alice, course):
    game_id, holes, players, rule = course
    extra = new_id()
    alice.ok(game_id, type="hole.put", hole={"id": extra, "bar_name": "Hopsmith", "drink": "Nutrl", "par": 4})
    alice.ok(game_id, type="hole.put", hole={"id": holes[0], "bar_name": "Mom's Place", "drink": "High Life", "par": 2})
    alice.ok(game_id, type="holes.order", ids=[extra, holes[2], holes[0], holes[1]])
    game = alice.game(game_id)
    assert [(h["id"], h["position"]) for h in game["holes"]] == [(extra, 1), (holes[2], 2), (holes[0], 3), (holes[1], 4)]
    assert game["holes"][2]["drink"] == "High Life" and game["holes"][2]["par"] == 2

    # A score on a hole that is then removed no longer shows or counts.
    alice.ok(game_id, type="score.set", player_id=players[0], hole_id=holes[1], strokes=9)
    alice.ok(game_id, type="hole.delete", id=holes[1])
    game = alice.game(game_id)
    assert [h["id"] for h in game["holes"]] == [extra, holes[2], holes[0]] and game["scores"] == []
    late = alice.op(game_id, type="score.set", player_id=players[0], hole_id=holes[1], strokes=3)
    assert late.status_code == 410 and "hole was removed" in late.json()["detail"]

    # An order that names a removed hole and misses a current one still works.
    alice.ok(game_id, type="holes.order", ids=[holes[1], holes[0]])
    assert [h["id"] for h in alice.game(game_id)["holes"]] == [holes[0], extra, holes[2]]


def test_players_rules_and_linking(alice, bob, course):
    game_id, holes, players, rule = course
    bob_id = bob.client.get("/api/account/me").json()["id"]
    newcomer = new_id()
    alice.ok(game_id, type="player.put", player={"id": newcomer, "name": "  Coffey ", "user_id": bob_id})
    alice.ok(game_id, type="player.put", player={"id": players[1], "name": "Seamus O.", "user_id": 99999})
    alice.ok(game_id, type="player.delete", id=players[0])
    game = alice.game(game_id)
    assert [(p["name"], p["user_id"], p["username"]) for p in game["players"]] == [
        ("Seamus O.", None, None), ("Coffey", bob_id, "bob")]  # an unknown user id is dropped, not an error

    alice.ok(game_id, type="rule.put", rule={"id": rule, "label": "Skip hole", "strokes": 5})
    reward = new_id()
    alice.ok(game_id, type="rule.put", rule={"id": reward, "label": "Best dressed", "strokes": -2})
    assert [(r["label"], r["strokes"]) for r in alice.game(game_id)["rules"]] == [("Skip hole", 5), ("Best dressed", -2)]
    alice.ok(game_id, type="rule.delete", id=rule)
    assert [r["label"] for r in alice.game(game_id)["rules"]] == ["Best dressed"]

    removed = alice.op(game_id, type="score.set", player_id=players[0], hole_id=holes[0], strokes=3)
    assert removed.status_code == 410


def test_status_changes(alice, course):
    game_id = course[0]
    assert alice.game(game_id)["started_at"] is None
    alice.ok(game_id, type="game.status", status="live")
    started = alice.game(game_id)["started_at"]
    alice.ok(game_id, type="game.status", status="finished")
    done = alice.game(game_id)
    assert done["status"] == "finished" and done["finished_at"] and done["started_at"] == started
    alice.ok(game_id, type="game.status", status="live")
    reopened = alice.game(game_id)
    assert reopened["status"] == "live" and reopened["finished_at"] is None and reopened["started_at"] == started
    rev = reopened["rev"]
    assert alice.ok(game_id, type="game.status", status="live")["rev"] == rev  # no change, no new rev
    names = [e for e, _ in events(alice.client)]
    assert names == ["game_created", "game_started", "game_finished", "game_reopened"]


def test_delete_then_late_edits_are_refused_for_good(alice, bob, course):
    game_id, holes, players, _ = course
    bob.ok(game_id, type="game.delete")
    assert alice.client.get(f"/api/games/{game_id}").status_code == 404
    assert alice.client.get("/api/games").json()["games"] == []
    late = alice.op(game_id, type="score.set", player_id=players[0], hole_id=holes[0], strokes=3)
    assert late.status_code == 410 and late.json()["detail"] == "the game was deleted"
    assert alice.op(game_id, type="game.create", title="Back from the dead").status_code == 410
    refused = [d for e, d in events(alice.client) if e == "game_change_refused"]
    assert [r["reason"] for r in refused] == ["the game was deleted"] * 2
    assert refused[0]["op"] == "score.set" and refused[0]["game"] == "Murphy's 21st"


def test_an_older_change_from_the_same_phone_never_wins(alice, course):
    game_id, holes, players, _ = course
    cell = dict(type="score.set", player_id=players[0], hole_id=holes[0])
    assert alice.op(game_id, seq=10, strokes=3, **cell).status_code == 200
    assert alice.op(game_id, seq=12, strokes=5, **cell).status_code == 200
    stale = alice.op(game_id, seq=11, strokes=4, **cell)
    assert stale.status_code == 409
    assert alice.game(game_id)["scores"][0]["strokes"] == 5
    # Another phone has its own sequence.
    other = Player(alice.client, device="device-cccccccc")
    assert other.op(game_id, seq=1, strokes=2, **cell).status_code == 200
    assert alice.game(game_id)["scores"][0]["strokes"] == 2
    # A refused change rolls back, including its fence.
    fence = db_conn(alice.client).execute(
        "SELECT last_seq FROM device_fences WHERE entity = ? AND device_id = ?",
        (f"score:{players[0]}:{holes[0]}", alice.device)).fetchone()[0]
    assert fence == 12


def test_things_from_another_game_are_refused(alice, course):
    game_id, holes, players, rule = course
    other = new_id()
    alice.ok(other, type="game.create", title="Other night")
    assert alice.op(other, type="score.set", player_id=players[0], hole_id=holes[0], strokes=3).status_code == 409
    assert alice.op(other, type="hole.put", hole={"id": holes[0], "par": 3}).status_code == 409
    assert alice.op(other, type="player.put", player={"id": players[0], "name": "Imposter"}).status_code == 409
    assert alice.op(other, type="rule.put", rule={"id": rule, "label": "x", "strokes": 1}).status_code == 409
    unknown = alice.op(other, type="score.set", player_id=new_id(), hole_id=new_id(), strokes=3)
    assert unknown.status_code == 404
    assert alice.op(new_id(), type="game.update", title="Nowhere").status_code == 404
    assert alice.game(game_id)["scores"] == []


@pytest.mark.parametrize("op", [
    {"type": "game.create", "title": ""},
    {"type": "game.create", "title": "x" * 81},
    {"type": "game.create", "title": "ok", "play_date": "next Friday"},
    {"type": "game.create", "title": "ok", "holes": [{"id": "not-a-uuid"}]},
    {"type": "game.create", "title": "ok", "holes": [{"id": "0" * 8 + "-0000-0000-0000-" + "0" * 12, "par": 0}]},
    {"type": "game.status", "status": "cancelled"},
    {"type": "score.set", "player_id": "x", "hole_id": "y", "strokes": 3},
    {"type": "penalty.add", "id": "0" * 8 + "-0000-0000-0000-" + "0" * 12,
     "player_id": "0" * 8 + "-0000-0000-0000-" + "0" * 12, "label": "x", "strokes": 51},
    {"type": "nonsense"},
    {},
])
def test_malformed_ops_are_rejected(alice, op):
    r = alice.client.post(f"/api/games/{new_id()}/ops", json=op, headers=alice.headers())
    assert r.status_code == 422, r.text


def test_score_range(alice, course):
    game_id, holes, players, _ = course
    cell = dict(type="score.set", player_id=players[0], hole_id=holes[0])
    assert alice.op(game_id, strokes=100, **cell).status_code == 422
    assert alice.op(game_id, strokes=-1, **cell).status_code == 422
    assert alice.op(game_id, strokes=0, **cell).status_code == 422  # a hole takes at least one sip
    assert alice.op(game_id, strokes=1, **cell).status_code == 200
    assert alice.op(game_id, strokes=99, **cell).status_code == 200


def test_a_note_on_its_own_leaves_the_score_alone(alice, bob, course):
    """A phone whose copy is behind must not wipe a score by saving a note."""
    game_id, holes, players, _ = course
    cell = dict(type="score.set", player_id=players[0], hole_id=holes[0])
    bob.ok(game_id, strokes=4, **cell)
    alice.ok(game_id, note="spilled half of it", **cell)          # no strokes field at all
    assert [(s["strokes"], s["note"]) for s in alice.game(game_id)["scores"]] == [(4, "spilled half of it")]
    alice.ok(game_id, strokes=None, **cell)                        # null still clears
    assert [(s["strokes"], s["note"]) for s in alice.game(game_id)["scores"]] == [(None, "spilled half of it")]
    # A note on a cell with no score yet, then nothing to change at all.
    other = dict(type="score.set", player_id=players[1], hole_id=holes[0])
    rev = alice.ok(game_id, note="left early", **other)["rev"]
    assert alice.ok(game_id, **other)["rev"] == rev
    assert {(s["player_id"], s["strokes"], s["note"]) for s in alice.game(game_id)["scores"]} == {
        (players[0], None, "spilled half of it"), (players[1], None, "left early")}


def test_numbers_too_big_for_the_database_are_refused_not_crashed(alice, course):
    """A 500 would make the phone's outbox retry the same change for ever."""
    game_id, _, players, _ = course
    r = alice.op(game_id, type="player.put", player={"id": players[0], "name": "Bill", "user_id": 2**70})
    assert r.status_code == 422
    assert alice.client.get("/api/crew/log", params={"before_id": 2**70}).status_code == 422


def test_the_list_survives_a_game_deleted_mid_read(alice, course, monkeypatch):
    from app import games
    game_id = course[0]
    other = new_id()
    alice.ok(other, type="game.create", title="Second")
    real = games.game_document
    monkeypatch.setattr(games, "game_document", lambda conn, gid: None if gid == other else real(conn, gid))
    r = alice.client.get("/api/games")
    assert r.status_code == 200 and [g["id"] for g in r.json()["games"]] == [game_id]


def test_caps_count_removed_things_too(alice, monkeypatch):
    from app import games
    monkeypatch.setattr(games, "MAX_GAMES", 2)
    monkeypatch.setattr(games, "MAX_RULES", 2)
    monkeypatch.setattr(games, "MAX_PENALTIES_PER_PLAYER", 2)
    game_id, player = new_id(), new_id()
    alice.ok(game_id, type="game.create", title="One", players=[{"id": player, "name": "Bill"}])
    # Add and remove a rule over and over: allowed up to CHURN times the limit, then refused.
    for _ in range(2 * games.CHURN):
        rule = new_id()
        alice.ok(game_id, type="rule.put", rule={"id": rule, "label": "Spill", "strokes": 1})
        alice.ok(game_id, type="rule.delete", id=rule)
    r = alice.op(game_id, type="rule.put", rule={"id": new_id(), "label": "Spill", "strokes": 1})
    assert r.status_code == 422 and "start a new one" in r.json()["detail"]
    for _ in range(2 * games.CHURN):
        pen = new_id()
        alice.ok(game_id, type="penalty.add", id=pen, player_id=player, label="Spill", strokes=1)
        alice.ok(game_id, type="penalty.delete", id=pen)
    assert alice.op(game_id, type="penalty.add", id=new_id(), player_id=player, label="Spill",
                    strokes=1).status_code == 422
    # Games themselves: the list shows MAX_GAMES, so no more than that may exist.
    alice.ok(new_id(), type="game.create", title="Two")
    third = alice.op(new_id(), type="game.create", title="Three")
    assert third.status_code == 422 and "delete an old one" in third.json()["detail"]
    alice.ok(game_id, type="game.delete")
    alice.ok(new_id(), type="game.create", title="Three")


def test_limits(alice):
    game_id = new_id()
    alice.ok(game_id, type="game.create", title="Big night",
             holes=[{"id": new_id(), "par": 3} for _ in range(36)])
    too_many = alice.op(game_id, type="hole.put", hole={"id": new_id(), "par": 3})
    assert too_many.status_code == 422 and "at most 36 holes" in too_many.json()["detail"]
    too_long = alice.op(new_id(), type="game.create", title="x", holes=[{"id": new_id()} for _ in range(37)])
    assert too_long.status_code == 422
    twins = new_id()
    same = alice.op(new_id(), type="game.create", title="x", holes=[{"id": twins}, {"id": twins}])
    assert same.status_code == 422 and same.json()["detail"] == "two holes share an id"


def test_requires_sign_in_fence_headers_and_valid_ids(client):
    game_id = new_id()
    assert client.get("/api/games").status_code == 401
    assert client.get(f"/api/games/{game_id}").status_code == 401
    register(client, "alice")
    assert client.post(f"/api/games/{game_id}/ops", json={"type": "game.create", "title": "x"}).status_code == 422
    assert client.get("/api/games/not-a-uuid").status_code == 422
    assert client.get(f"/api/games/{game_id}").status_code == 404
    signed_out = second_client(client)
    r = signed_out.post(f"/api/games/{game_id}/ops", json={"type": "game.create", "title": "x"},
                        headers={"X-Device-Id": "device-dddddddd", "X-Device-Seq": "1"})
    assert r.status_code == 401


def test_every_change_is_in_the_event_log_with_readable_detail(alice, course):
    game_id, holes, players, rule = course
    alice.ok(game_id, type="score.set", player_id=players[1], hole_id=holes[1], strokes=6)
    alice.ok(game_id, type="penalty.add", id=new_id(), player_id=players[1], hole_id=holes[2],
             label="Throw up", strokes=3, note="outside, at least")
    log = events(alice.client)
    assert log[-2] == ("score_set", {"game_id": game_id, "game": "Murphy's 21st", "player": "Seamus", "hole": 2,
                                    "bar": "Celtic Crossings", "par": 4, "strokes": 6})
    assert log[-1] == ("penalty_added", {"game_id": game_id, "game": "Murphy's 21st", "player": "Seamus",
                                        "penalty": "Throw up", "strokes": 3, "hole": 3, "bar": "The Lodge",
                                        "note": "outside, at least"})


def test_account_deletion_keeps_the_game_and_unlinks_the_player(alice, bob, course):
    game_id, holes, players, _ = course
    bob_id = bob.client.get("/api/account/me").json()["id"]
    alice.ok(game_id, type="player.put", player={"id": players[0], "name": "Murphy", "user_id": bob_id})
    bob.ok(game_id, type="score.set", player_id=players[0], hole_id=holes[0], strokes=3)
    assert bob.client.post("/api/account/delete", json={"password": "long enough pw"}).status_code == 200
    game = alice.game(game_id)
    assert [(p["name"], p["user_id"]) for p in game["players"]] == [("Murphy", None), ("Seamus", None)]
    assert game["scores"][0]["strokes"] == 3


def test_reset_wipes_game_tables(make_client):
    c = make_client(ENABLE_TEST_RESET="1")
    register(c, "alice")
    alice = Player(c)
    game_id, hole, player = new_id(), new_id(), new_id()
    alice.ok(game_id, type="game.create", title="x", holes=[{"id": hole}], players=[{"id": player, "name": "P"}])
    alice.ok(game_id, type="score.set", player_id=player, hole_id=hole, strokes=3)
    tables = c.post("/api/testing/reset").json()["tables"]
    assert {"games", "game_holes", "game_players", "game_scores", "bars", "app_settings"} <= set(tables)
    assert db_conn(c).execute("SELECT COUNT(*) FROM games").fetchone()[0] == 0


def tabs(player, game_id):
    return [(h["tab_cents"], h["tab_payer"]) for h in player.game(game_id)["holes"]]


def test_the_tab_for_a_hole_and_who_paid(alice, bob, course):
    game_id, holes, players, _ = course
    names = {p["id"]: p["name"] for p in alice.game(game_id)["players"]}
    assert set(tabs(alice, game_id)) == {(None, None)}
    alice.ok(game_id, type="hole.tab", hole_id=holes[0], cents=4250, paid_by=players[0])
    assert tabs(alice, game_id)[0] == (4250, names[players[0]])
    assert alice.game(game_id)["holes"][0]["tab_paid_by"] == players[0]
    # A field left out keeps its value, so two phones can fill in one each.
    bob.ok(game_id, type="hole.tab", hole_id=holes[0], paid_by=players[1])
    assert tabs(alice, game_id)[0] == (4250, names[players[1]])
    bob.ok(game_id, type="hole.tab", hole_id=holes[0], cents=5000)
    assert tabs(alice, game_id)[0] == (5000, names[players[1]])
    # The same values again change nothing.
    rev = alice.game(game_id)["rev"]
    assert alice.ok(game_id, type="hole.tab", hole_id=holes[0], cents=5000)["rev"] == rev
    # Editing the hole itself leaves the tab alone.
    alice.ok(game_id, type="hole.put", hole={"id": holes[0], "bar_name": "Somewhere else", "par": 4})
    assert tabs(alice, game_id)[0] == (5000, names[players[1]])
    # null clears.
    alice.ok(game_id, type="hole.tab", hole_id=holes[0], paid_by=None)
    assert tabs(alice, game_id)[0] == (5000, None)
    alice.ok(game_id, type="hole.tab", hole_id=holes[0], cents=None)
    assert tabs(alice, game_id)[0] == (None, None)


def test_tab_limits_and_refusals(alice, course):
    game_id, holes, players, _ = course
    tab = dict(type="hole.tab", hole_id=holes[0])
    assert alice.op(game_id, cents=-1, **tab).status_code == 422
    assert alice.op(game_id, cents=1_000_001, **tab).status_code == 422
    assert alice.op(game_id, cents=12.5, **tab).status_code == 422
    assert alice.op(game_id, cents=1_000_000, **tab).status_code == 200
    assert alice.op(game_id, cents=0, **tab).status_code == 200
    assert alice.op(game_id, type="hole.tab", hole_id=new_id(), cents=100).status_code == 404
    assert alice.op(game_id, paid_by=new_id(), **tab).status_code == 404
    other, stranger = new_id(), new_id()
    alice.ok(other, type="game.create", title="Another night", players=[{"id": stranger, "name": "Stranger"}])
    assert alice.op(game_id, paid_by=stranger, **tab).status_code == 409


def test_a_removed_player_stays_on_the_tab_they_paid(alice, course):
    game_id, holes, players, _ = course
    name = alice.game(game_id)["players"][0]["name"]
    alice.ok(game_id, type="hole.tab", hole_id=holes[0], cents=3000, paid_by=players[0])
    alice.ok(game_id, type="player.delete", id=players[0])
    hole = alice.game(game_id)["holes"][0]
    assert (hole["tab_cents"], hole["tab_paid_by"], hole["tab_payer"]) == (3000, players[0], name)
    # The amount can still be corrected; a removed player can't be named as a new payer.
    alice.ok(game_id, type="hole.tab", hole_id=holes[0], cents=3500)
    assert tabs(alice, game_id)[0] == (3500, name)
    assert alice.op(game_id, type="hole.tab", hole_id=holes[1], paid_by=players[0]).status_code == 410


def test_tab_changes_are_in_the_event_log(alice, course):
    game_id, holes, players, _ = course
    name = alice.game(game_id)["players"][0]["name"]
    alice.ok(game_id, type="hole.tab", hole_id=holes[0], cents=4250, paid_by=players[0])
    alice.ok(game_id, type="hole.tab", hole_id=holes[0], cents=None, paid_by=None)
    conn = db_conn(alice.client)
    try:
        rows = conn.execute("SELECT event, detail FROM event_log WHERE event LIKE 'tab_%' ORDER BY id").fetchall()
    finally:
        conn.close()
    assert [r["event"] for r in rows] == ["tab_set", "tab_cleared"]
    detail = json.loads(rows[0]["detail"])
    assert (detail["hole"], detail["cents"], detail["payer"]) == (1, 4250, name)
