"""The bar directory and how bars show up inside games."""

import json

from gamehelpers import new_id
from tests.helpers import db_conn, register


def bars(player):
    return player.client.get("/api/bars").json()["bars"]


def test_create_list_update(alice):
    lodge, moms = new_id(), new_id()
    r = alice.put_bar(lodge, name=" The Lodge ", address="21 W Division St", lat=41.9038, lng=-87.6293)
    assert r.status_code == 200 and r.json()["status"] == "applied"
    assert r.json()["bar"]["name"] == "The Lodge" and r.json()["bar"]["games"] == 0
    alice.put_bar(moms, name="Mom's Place")
    assert [(b["name"], b["lat"]) for b in bars(alice)] == [("Mom's Place", None), ("The Lodge", 41.9038)]
    alice.put_bar(moms, name="Mom's Place", address="441 N Clark St", notes="cash only")
    assert [b for b in bars(alice) if b["id"] == moms][0]["notes"] == "cash only"


def test_validation_and_sign_in(client, alice):
    bar = new_id()
    assert alice.put_bar(bar, name="").status_code == 422
    assert alice.put_bar(bar, name="Half a pin", lat=41.9).status_code == 422
    assert alice.put_bar(bar, name="Off the planet", lat=141.9, lng=-87.6).status_code == 422
    assert alice.put_bar("not-a-uuid", name="x").status_code == 422
    assert client.put(f"/api/bars/{bar}", json={"name": "No fence headers"}).status_code == 422
    assert bars(alice) == []


def test_retry_stale_and_delete(alice, bob):
    bar = new_id()
    assert alice.put_bar(bar, seq=1, name="Clover").json()["status"] == "applied"
    assert alice.put_bar(bar, seq=1, name="Clover again?").json() == {"status": "duplicate"}
    assert alice.put_bar(bar, seq=3, name="Clover Bar").status_code == 200
    assert alice.put_bar(bar, seq=2, name="older").status_code == 409
    assert bars(alice)[0]["name"] == "Clover Bar"

    assert bob.delete_bar(bar).json() == {"status": "applied"}
    assert bars(alice) == []
    late = alice.put_bar(bar, seq=4, name="Edited after it was deleted")
    assert late.status_code == 410
    assert bob.delete_bar(new_id()).status_code == 404
    rows = db_conn(alice.client).execute(
        "SELECT event, detail FROM event_log WHERE category = 'bars' ORDER BY id").fetchall()
    assert [r["event"] for r in rows] == ["bar_added", "bar_changed", "bar_change_refused", "bar_deleted",
                                         "bar_change_refused", "bar_change_refused"]
    assert json.loads(rows[1]["detail"])["was"] == "Clover"


def test_a_hole_at_a_bar_gets_its_place_on_the_map(alice):
    bar, game_id, hole = new_id(), new_id(), new_id()
    alice.put_bar(bar, name="Galway Bay", address="500 W Diversey Pkwy", lat=41.9327, lng=-87.6416)
    alice.ok(game_id, type="game.create", title="Sunday",
             holes=[{"id": hole, "bar_id": bar, "bar_name": "Galway Bay", "drink": "Old Style", "par": 3}])
    h = alice.game(game_id)["holes"][0]
    assert (h["bar_id"], h["lat"], h["lng"], h["address"]) == (bar, 41.9327, -87.6416, "500 W Diversey Pkwy")
    assert bars(alice)[0]["games"] == 1

    # A bar that doesn't exist (its own change never arrived): keep the hole, drop the link.
    ghost = new_id()
    alice.ok(game_id, type="hole.put", hole={"id": ghost, "bar_id": new_id(), "bar_name": "Ghost Bar", "par": 2})
    h2 = alice.game(game_id)["holes"][1]
    assert (h2["bar_id"], h2["bar_name"], h2["lat"]) == (None, "Ghost Bar", None)


def test_renaming_a_bar_renames_open_games_but_not_finished_ones(alice):
    bar = new_id()
    alice.put_bar(bar, name="Jakes Pub", lat=41.93, lng=-87.64)
    planned, finished = new_id(), new_id()
    for game_id in (planned, finished):
        alice.ok(game_id, type="game.create", title="Night", holes=[{"id": new_id(), "bar_id": bar, "bar_name": "Jakes Pub"}])
    alice.ok(finished, type="game.status", status="finished")
    before = alice.game(planned)["rev"], alice.game(finished)["rev"]
    alice.put_bar(bar, name="Jake's Pub", lat=41.93, lng=-87.64)
    assert alice.game(planned)["holes"][0]["bar_name"] == "Jake's Pub"
    assert alice.game(finished)["holes"][0]["bar_name"] == "Jakes Pub"
    assert (alice.game(planned)["rev"], alice.game(finished)["rev"]) == (before[0] + 1, before[1])


def test_deleting_a_bar_keeps_the_hole_and_its_name(alice):
    bar, game_id = new_id(), new_id()
    alice.put_bar(bar, name="Alive One", lat=41.93, lng=-87.65)
    alice.ok(game_id, type="game.create", title="Night", holes=[{"id": new_id(), "bar_id": bar, "bar_name": "Alive One"}])
    alice.delete_bar(bar)
    h = alice.game(game_id)["holes"][0]
    assert (h["bar_name"], h["lat"], h["lng"]) == ("Alive One", None, None)


def test_bars_require_sign_in(client):
    assert client.get("/api/bars").status_code == 401
    register(client, "alice")
    assert client.get("/api/bars").json() == {"bars": []}


def test_the_directory_limit_counts_removed_bars(alice, monkeypatch):
    from app import bars as bars_module
    monkeypatch.setattr(bars_module, "MAX_BARS", 2)
    for _ in range(8):  # four times the limit, counting the removed ones
        bar = new_id()
        assert alice.put_bar(bar, name="Pop-up").status_code == 200
        assert alice.delete_bar(bar).status_code == 200
    r = alice.put_bar(new_id(), name="One too many")
    assert r.status_code == 422 and "full" in r.json()["detail"]
