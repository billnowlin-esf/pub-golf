"""Example feature: a shared list. Removable (scripts/new_app.py drops it).

It exists to show the full path of an offline edit, as a pattern to copy:

  client                          server (routes.py)
  ------                          ------------------
  Core.outbox.enqueue(...)  --->  require_fence: X-Device-Id / X-Device-Seq headers
  (IndexedDB, survives            check_and_advance() inside the write transaction
   offline and timeouts)          APPLIED   -> write, record event, 200
                                  DUPLICATE -> 200, nothing written (a retry)
                                  STALE     -> FinalRefusal 409, event recorded
                                  deleted   -> FinalRefusal 410, event recorded
  2xx: drop from outbox
  409/410/404/422: drop + log locally (final)
  timeout/5xx/429/503: keep, retry later

Item ids are generated on the client (UUIDs), so a create that is retried
after a timeout can't make a duplicate row. Every change is visible in
Admin > Logs under the "example" category.
"""
