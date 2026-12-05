"""Testing-environment reset. Mounted only when ENABLE_TEST_RESET is set.

Config refuses to start if ENABLE_TEST_RESET is set with any APP_ENV other
than testing, so this router cannot exist in staging or production. Set the
variable on the Railway testing environment only.
"""

import sqlite3

from fastapi import APIRouter, Depends, Request

from .. import db, schema
from ..deps import client_ip, enforce, get_db, get_state
from ..ratelimit import TEST_RESET_PER_IP

router = APIRouter(prefix="/api/testing", tags=["testing"])


@router.post("/reset")
def reset(request: Request, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    enforce(request, f"reset:ip:{client_ip(request)}", TEST_RESET_PER_IP)
    st = get_state(request)
    with db.transaction(conn):
        # The owner triggers would block deleting the owner. Lift them for this
        # transaction only; ensure_triggers restores them before COMMIT.
        db.drop_triggers(conn)
        for table in schema.RESETTABLE_TABLES:
            conn.execute(f"DELETE FROM {table}")
        db.ensure_triggers(conn)
        st.events.record(conn, "database_reset", category="testing", level="warning", ip=client_ip(request),
                         detail={"tables": list(schema.RESETTABLE_TABLES)})
    st.limiter.reset()
    return {"status": "reset", "tables": list(schema.RESETTABLE_TABLES)}
