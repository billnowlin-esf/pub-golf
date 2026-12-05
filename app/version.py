"""This app's release version. App-owned.

Rules (enforced by .githooks/pre-commit and CI via scripts/check_version.py):
  * In an app repository, every change to shipped files (core/, app/,
    static/, requirements, deploy config) bumps at least the patch number.
  * static/app/changelog.json has an entry for VERSION, newest first.
  * The client's CLIENT_BUILD is served from this value (/build.js), so it
    always matches the release.

MIN_CLIENT_BUILD is published to clients. A client whose CLIENT_BUILD is older
shows a blocking "update required" screen. Raise it only when old clients can
no longer talk to this server safely (for example, an API contract change).

In the pwa-template repository itself this stays at 0.1.0: template releases
are versioned by core/template_version.py instead, so merging the template
into an app never conflicts here.
"""

VERSION = "0.2.3"
MIN_CLIENT_BUILD = "0.1.0"


def parse(version: str) -> tuple[int, int, int]:
    """Parse "MAJOR.MINOR.PATCH" into a comparable tuple."""
    parts = version.strip().split(".")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        raise ValueError(f"not a MAJOR.MINOR.PATCH version: {version!r}")
    major, minor, patch = (int(p) for p in parts)
    return major, minor, patch
