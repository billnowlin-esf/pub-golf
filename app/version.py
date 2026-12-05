"""Single source of truth for the release version.

Rules (enforced by .githooks/pre-commit via scripts/check_version.py):
  * Every code change bumps at least the patch number of VERSION.
  * static/js/version.js CLIENT_BUILD must equal VERSION.
  * static/changelog.json must have an entry for VERSION, newest first.

MIN_CLIENT_BUILD is published to clients. A client whose CLIENT_BUILD is older
shows a blocking "update required" screen. Raise it only when old clients can
no longer talk to this server safely (for example, an API contract change).
"""

VERSION = "0.1.1"
MIN_CLIENT_BUILD = "0.1.0"


def parse(version: str) -> tuple[int, int, int]:
    """Parse "MAJOR.MINOR.PATCH" into a comparable tuple."""
    parts = version.strip().split(".")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        raise ValueError(f"not a MAJOR.MINOR.PATCH version: {version!r}")
    major, minor, patch = (int(p) for p in parts)
    return major, minor, patch
