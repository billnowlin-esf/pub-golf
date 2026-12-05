import pytest

from gamehelpers import Player, new_id
from tests.helpers import register, second_client


@pytest.fixture
def alice(client):
    register(client, "alice")
    return Player(client)


@pytest.fixture
def bob(client, alice):
    """A second signed-in user on another device, on the same running app."""
    other = second_client(client)
    register(other, "bob")
    return Player(other, device="device-bbbbbbbb")


@pytest.fixture
def course(alice):
    """A planned game with three holes, two players and one rule.
    Returns (game_id, [hole ids], [player ids], rule id)."""
    game_id, holes, players, rule = new_id(), [new_id() for _ in range(3)], [new_id(), new_id()], new_id()
    alice.ok(game_id, type="game.create", title="Murphy's 21st", play_date="2026-12-12",
             holes=[{"id": holes[0], "bar_name": "Mom's Place", "drink": "Miller Lite", "par": 3},
                    {"id": holes[1], "bar_name": "Celtic Crossings", "drink": "Guinness", "par": 4, "water": True},
                    {"id": holes[2], "bar_name": "The Lodge", "drink": "Tequila shot", "par": 1, "bunker": True}],
             players=[{"id": players[0], "name": "Murphy"}, {"id": players[1], "name": "Seamus"}],
             rules=[{"id": rule, "label": "Skip hole", "strokes": 4}])
    return game_id, holes, players, rule
