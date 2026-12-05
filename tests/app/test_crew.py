"""The crew screen: everyone can see who's here and read the activity log."""

from gamehelpers import new_id
from tests.helpers import BOOT, register


def test_people_lists_users_and_player_names(alice, bob, course):
    game_id, holes, players, _ = course
    bob_id = bob.client.get("/api/account/me").json()["id"]
    alice.ok(game_id, type="player.put", player={"id": players[1], "name": "Seamus", "user_id": bob_id})
    other = new_id()
    alice.ok(other, type="game.create", title="Second night", players=[{"id": new_id(), "name": "murphy"}])

    data = bob.client.get("/api/crew/people").json()
    assert [(u["username"], u["games"], u["is_admin"]) for u in data["users"]] == [("alice", 0, False), ("bob", 1, False)]
    assert set(data["users"][0]) == {"id", "username", "display_name", "is_admin", "is_owner", "created_at", "games"}
    names = {n["name"].lower(): n for n in data["names"]}
    assert names["murphy"]["games"] == 2 and names["murphy"]["user_id"] is None  # same name, any capitals
    assert names["seamus"]["user_id"] == bob_id

    # Names from deleted games and removed players are not suggested.
    alice.ok(other, type="game.delete")
    alice.ok(game_id, type="player.delete", id=players[1])
    names = {n["name"].lower(): n for n in bob.client.get("/api/crew/people").json()["names"]}
    assert set(names) == {"murphy"} and names["murphy"]["games"] == 1


def test_any_user_reads_the_log_without_ip_addresses(make_client):
    c = make_client(ADMIN_BOOTSTRAP_PASSWORD=BOOT)
    register(c, "alice")
    r = c.get("/api/crew/log")
    assert r.status_code == 200
    events = r.json()["events"]
    assert events[0]["event"] == "registered" and events[0]["who"] == "alice"
    assert all("ip" not in e for e in events)
    assert c.get("/api/admin/logs").status_code == 403  # the admin view (with IPs) stays admin-only


def test_log_filters_and_paging(alice, bob, course):
    game_id, holes, players, _ = course
    other = new_id()
    alice.ok(other, type="game.create", title="Other night")
    for strokes in range(1, 6):
        bob.ok(game_id, type="score.set", player_id=players[0], hole_id=holes[0], strokes=strokes)
    log = lambda **q: alice.client.get("/api/crew/log", params=q).json()  # noqa: E731

    games = log(scope="games")["events"]
    assert {e["category"] for e in games} == {"game"}
    assert [e["detail"]["strokes"] for e in games[:5]] == [5, 4, 3, 2, 1] and games[0]["who"] == "bob"
    assert {e["event"] for e in log(scope="people")["events"]} == {"registered"}
    assert log(scope="system")["events"][-1]["event"] == "started"

    only = log(game_id=other)["events"]
    assert [e["event"] for e in only] == ["game_created"] and only[0]["detail"]["game"] == "Other night"

    first = log(scope="games", limit=3)
    assert len(first["events"]) == 3 and first["next_before_id"] == first["events"][-1]["id"]
    rest = log(scope="games", limit=100, before_id=first["next_before_id"])
    assert rest["next_before_id"] is None
    assert len(first["events"]) + len(rest["events"]) == len(games)
    assert alice.client.get("/api/crew/log", params={"scope": "nonsense"}).status_code == 422


def test_crew_requires_sign_in(client):
    assert client.get("/api/crew/people").status_code == 401
    assert client.get("/api/crew/log").status_code == 401
