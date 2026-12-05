#!/usr/bin/env python3
"""Print a fresh set of keys for ONE Railway environment.

Run once per environment (testing, staging, production) and paste each value
into that environment's service variables. Never reuse values across
environments and never commit them. Output goes to stdout only.
"""

import base64
import secrets

for name in ("SESSION_SIGNING_KEY", "FIELD_ENCRYPTION_KEY", "BACKUP_ENCRYPTION_KEY"):
    print(f"{name}={base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()}")
