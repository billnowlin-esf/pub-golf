"""The example feature (app/example): the offline-edit pattern end to end on the server."""

import uuid

import pytest

from tests.helpers import db_conn, register, second_client

DEVICE = "device-aaaaaaaa"


def put(client, item_id, seq, text="milk", done=False, device=DEVICE):
    return client.put(f"/api/example/items/{item_id}", json={"text": text, "done": done},
                      headers={"X-Device-Id": device, "X-Device-Seq": str(seq)})


def delete(client, item_id, seq, device=DEVICE):
    return client.delete(f"/api/example/items/{item_id}", headers={"X-Device-Id": device, "X-Device-Seq": str(seq)})


@pytest.fixture
def user(client):
    register(client, "alice")
    return client


def test_create_update_list(user):
    item = str(uuid.uuid4())
    r = put(user, item, 1)
    assert r.status_code == 200 and r.json()["status"] == "applied"
    assert put(user, item, 2, text="oat milk", done=True).json()["item"]["text"] == "oat milk"
    items = user.get("/api/example/items").json()["items"]
    assert items == [{"id": item, "text": "oat milk", "done": True, "created_by": "alice",
                      "updated_at": items[0]["updated_at"]}]


def test_retry_is_a_duplicate_not_a_second_write(user):
    item = str(uuid.uuid4())
    put(user, item, 1)
    again = put(user, item, 1, text="changed on retry?")
    assert again.status_code == 200 and again.json() == {"status": "duplicate"}
    assert user.get("/api/example/items").json()["items"][0]["text"] == "milk"


def test_older_edit_never_overwrites_newer(user):
    item = str(uuid.uuid4())
    put(user, item, 1)
    put(user, item, 3, text="newest")
    stale = put(user, item, 2, text="older, arrived late")
    assert stale.status_code == 409
    assert user.get("/api/example/items").json()["items"][0]["text"] == "newest"


def test_fences_are_per_device(user):
    item = str(uuid.uuid4())
    put(user, item, 5, device="device-aaaaaaaa")
    assert put(user, item, 1, text="from b", device="device-bbbbbbbb").status_code == 200


def test_edit_after_delete_is_gone(user):
    item = str(uuid.uuid4())
    put(user, item, 1)
    other = second_client(user)
    other.post("/api/auth/login", json={"username": "alice", "password": "long enough pw"})
    assert delete(other, item, 1, device="device-bbbbbbbb").json() == {"status": "applied"}
    late = put(user, item, 2, text="edited offline")
    assert late.status_code == 410
    assert user.get("/api/example/items").json()["items"] == []
    assert delete(user, str(uuid.uuid4()), 3).status_code == 404


def test_refusals_and_changes_visible_in_event_log(user):
    item = str(uuid.uuid4())
    put(user, item, 2)
    put(user, item, 1)
    rows = db_conn(user).execute(
        "SELECT event, detail FROM event_log WHERE category = 'example' ORDER BY id").fetchall()
    assert [r["event"] for r in rows] == ["item_created", "item_change_refused"]
    assert '"reason":"stale' in rows[1]["detail"]
    # The refused write rolled back: the fence still says 2.
    fence = db_conn(user).execute("SELECT last_seq FROM device_fences").fetchone()[0]
    assert fence == 2


@pytest.mark.parametrize("headers", [{}, {"X-Device-Id": "short", "X-Device-Seq": "1"},
                                     {"X-Device-Id": DEVICE, "X-Device-Seq": "0"}])
def test_fence_headers_required(user, headers):
    r = user.put(f"/api/example/items/{uuid.uuid4()}", json={"text": "x"}, headers=headers)
    assert r.status_code == 422


def test_requires_sign_in_and_valid_id(client):
    assert client.get("/api/example/items").status_code == 401
    register(client, "alice")
    assert put(client, "not-a-uuid", 1).status_code == 422


def test_reset_wipes_example_items(make_client):
    c = make_client(ENABLE_TEST_RESET="1")
    register(c, "alice")
    put(c, str(uuid.uuid4()), 1)
    assert "example_items" in c.post("/api/testing/reset").json()["tables"]
    assert db_conn(c).execute("SELECT COUNT(*) FROM example_items").fetchone()[0] == 0
