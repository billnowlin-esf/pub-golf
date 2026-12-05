#!/usr/bin/env python3
"""Check that the version, client build, changelog and cache name agree.

  python3 scripts/check_version.py           check the working tree (tests and CI use this)
  python3 scripts/check_version.py --staged  check what is about to be committed (pre-commit hook)

With --staged, if any shipped file changed (app/, static/, requirements.txt,
deploy config), VERSION must also be higher than in HEAD.
Standard library only, so the hook works without the virtualenv.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE = "app/version.py"
CLIENT_FILE = "static/js/version.js"
CHANGELOG_FILE = "static/changelog.json"
SW_FILE = "static/sw.js"
SHIPPED_PREFIXES = ("app/", "static/")
SHIPPED_FILES = {"requirements.txt", "Procfile", "railway.json", ".python-version"}

VERSION_RE = re.compile(r'^VERSION\s*=\s*"([^"]+)"', re.M)
MIN_CLIENT_RE = re.compile(r'^MIN_CLIENT_BUILD\s*=\s*"([^"]+)"', re.M)
CLIENT_RE = re.compile(r'^const CLIENT_BUILD\s*=\s*"([^"]+)";', re.M)
SW_CACHE_RE = re.compile(r'^const CACHE\s*=\s*"([^"]+)";', re.M)


def parse(version: str) -> tuple[int, ...]:
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError(f"not a MAJOR.MINOR.PATCH version: {version!r}")
    return tuple(int(p) for p in version.split("."))


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def read_tree(path: str) -> str | None:
    p = ROOT / path
    return p.read_text(encoding="utf-8") if p.exists() else None


def read_index(path: str) -> str | None:
    r = git("show", f":{path}")
    return r.stdout if r.returncode == 0 else None


def read_head(path: str) -> str | None:
    r = git("show", f"HEAD:{path}")
    return r.stdout if r.returncode == 0 else None


def check(read) -> tuple[str | None, list[str]]:
    errors: list[str] = []
    src = read(VERSION_FILE)
    m = VERSION_RE.search(src or "")
    if not m:
        return None, [f"{VERSION_FILE}: VERSION not found"]
    version = m.group(1)
    try:
        parse(version)
    except ValueError as exc:
        return None, [f"{VERSION_FILE}: {exc}"]

    mc = MIN_CLIENT_RE.search(src)
    if not mc:
        errors.append(f"{VERSION_FILE}: MIN_CLIENT_BUILD not found")
    elif parse(mc.group(1)) > parse(version):
        errors.append(f"MIN_CLIENT_BUILD {mc.group(1)} is newer than VERSION {version}")

    cm = CLIENT_RE.search(read(CLIENT_FILE) or "")
    if not cm:
        errors.append(f"{CLIENT_FILE}: CLIENT_BUILD not found")
    elif cm.group(1) != version:
        errors.append(f"{CLIENT_FILE}: CLIENT_BUILD is {cm.group(1)}, VERSION is {version}")

    try:
        entries = json.loads(read(CHANGELOG_FILE) or "null")
        versions = [e["version"] for e in entries]
        if not versions or versions[0] != version:
            errors.append(f"{CHANGELOG_FILE}: first entry must be version {version}")
        if len(set(versions)) != len(versions):
            errors.append(f"{CHANGELOG_FILE}: duplicate versions")
        if [parse(v) for v in versions] != sorted((parse(v) for v in versions), reverse=True):
            errors.append(f"{CHANGELOG_FILE}: entries must be newest first")
        if any(not e.get("changes") for e in entries):
            errors.append(f"{CHANGELOG_FILE}: every entry needs a non-empty 'changes' list")
    except (TypeError, KeyError, ValueError) as exc:
        errors.append(f"{CHANGELOG_FILE}: invalid ({exc})")

    sw = read(SW_FILE)
    if sw is not None:
        sm = SW_CACHE_RE.search(sw)
        if not sm or not sm.group(1).endswith(version):
            errors.append(f"{SW_FILE}: CACHE must end with the version ({version}) so clients refresh")
    return version, errors


def staged_shipped_files() -> list[str]:
    r = git("diff", "--cached", "--name-only", "--diff-filter=ACMRD")
    return [f for f in r.stdout.splitlines()
            if f.startswith(SHIPPED_PREFIXES) or f in SHIPPED_FILES]


def main(argv: list[str]) -> int:
    staged = "--staged" in argv
    version, errors = check(read_index if staged else read_tree)

    if staged and version and not errors:
        shipped = staged_shipped_files()
        head_src = read_head(VERSION_FILE)
        head_match = VERSION_RE.search(head_src or "")
        if shipped and head_match and parse(version) <= parse(head_match.group(1)):
            errors.append(
                f"shipped files changed ({', '.join(shipped[:5])}{'...' if len(shipped) > 5 else ''}) "
                f"but VERSION is still {version} (HEAD has {head_match.group(1)}). "
                f"Bump the patch version in {VERSION_FILE} and {CLIENT_FILE}, and add a "
                f"{CHANGELOG_FILE} entry."
            )

    for e in errors:
        print(f"version check: {e}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
