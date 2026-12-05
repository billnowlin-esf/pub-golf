"""Shared by the app's tests: a signed-in client that posts game ops the way
the client outbox does (X-Device-Id and X-Device-Seq on every write)."""

import itertools
import uuid

DEVICE = "device-aaaaaaaa"


def new_id() -> str:
    return str(uuid.uuid4())


class Player:
    def __init__(self, client, device=DEVICE):
        self.client = client
        self.device = device
        self._seq = itertools.count(1)

    def headers(self, seq=None):
        return {"X-Device-Id": self.device, "X-Device-Seq": str(seq if seq is not None else next(self._seq))}

    def op(self, game_id, seq=None, **op):
        """POST one op. The sequence number counts up across everything this
        device changes, which every fence accepts (it must only rise per entity)."""
        return self.client.post(f"/api/games/{game_id}/ops", json=op, headers=self.headers(seq))

    def ok(self, game_id, **op):
        r = self.op(game_id, **op)
        assert r.status_code == 200, r.text
        return r.json()

    def game(self, game_id):
        r = self.client.get(f"/api/games/{game_id}")
        assert r.status_code == 200, r.text
        return r.json()["game"]

    def put_bar(self, bar_id, seq=None, **body):
        return self.client.put(f"/api/bars/{bar_id}", json=body, headers=self.headers(seq))

    def delete_bar(self, bar_id, seq=None):
        return self.client.delete(f"/api/bars/{bar_id}", headers=self.headers(seq))
