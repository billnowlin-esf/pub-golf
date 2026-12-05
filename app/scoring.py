"""Pub golf arithmetic, shared by the game list and tests.

The client (static/app/store.js) does the same sums for the live scorecard,
including changes that haven't reached the server yet. Keep the two in step.

  strokes   sips or gulps a player took to finish the hole's drink
  to par    strokes minus the hole's par, summed over the holes played,
            plus every penalty (a reward is a negative penalty)
  total     all strokes plus all penalties

The lowest score wins. Players who haven't started sort last; ties share a
rank.
"""

from __future__ import annotations


def standings(holes: list[dict], players: list[dict], scores: list[dict], penalties: list[dict]) -> list[dict]:
    par = {h["id"]: h["par"] for h in holes}
    rows = {p["id"]: {"player_id": p["id"], "name": p["name"], "strokes": 0, "penalties": 0,
                      "to_par": 0, "total": 0, "played": 0} for p in players}
    for s in scores:
        row = rows.get(s["player_id"])
        if row is None or s["strokes"] is None or s["hole_id"] not in par:
            continue
        row["strokes"] += s["strokes"]
        row["to_par"] += s["strokes"] - par[s["hole_id"]]
        row["played"] += 1
    for pen in penalties:
        row = rows.get(pen["player_id"])
        # A penalty on a hole that was removed from the course no longer counts.
        if row is None or (pen["hole_id"] is not None and pen["hole_id"] not in par):
            continue
        row["penalties"] += pen["strokes"]
        row["to_par"] += pen["strokes"]
    for row in rows.values():
        row["total"] = row["strokes"] + row["penalties"]
        row["started"] = row["played"] > 0 or row["penalties"] != 0
    ordered = sorted(rows.values(), key=lambda r: (not r["started"], r["to_par"], -r["played"], r["name"].lower()))
    rank = 0
    for index, row in enumerate(ordered):
        if not row["started"]:
            row["rank"] = None
            continue
        if index == 0 or ordered[index - 1]["to_par"] != row["to_par"] or not ordered[index - 1]["started"]:
            rank = index + 1
        row["rank"] = rank
    return ordered
