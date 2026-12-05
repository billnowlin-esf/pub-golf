#!/usr/bin/env python3
"""Check versions and changelogs, and that every release-worthy change bumps one.

  python3 scripts/check_version.py              check the working tree (tests use this)
  python3 scripts/check_version.py --staged     check what is about to be committed (git hooks)
  python3 scripts/check_version.py --base REF   check HEAD against REF (CI: the PR base or the previous push)

Two version numbers, so template updates never conflict with an app's own:

  app/version.py           VERSION, MIN_CLIENT_BUILD   app release; static/app/changelog.json
  core/template_version.py TEMPLATE_VERSION           template release; core/changelog.json

Which one a change must bump depends on app.json's "is_template":

  * In the pwa-template repository (is_template true): a change to shipped
    files or template tooling bumps TEMPLATE_VERSION. VERSION stays put.
  * In an app (is_template false): a change to shipped files bumps VERSION,
    including a merge that brings in a template update. The commit that turns
    the template into an app (scripts/new_app.py) needs no bump.

Standard library only, so the hooks work without the virtualenv.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

APP_JSON = "app.json"
VERSION_FILE = "app/version.py"
CHANGELOG_FILE = "static/app/changelog.json"
TEMPLATE_VERSION_FILE = "core/template_version.py"
TEMPLATE_CHANGELOG_FILE = "core/changelog.json"

# Files that change what's deployed.
SHIPPED_PREFIXES = ("core/", "app/", "static/")
SHIPPED_FILES = {APP_JSON, "requirements.txt", "Procfile", "railway.json", ".python-version"}
# Also delivered to apps by template merges, so a template release covers them too.
TOOLING_PREFIXES = ("scripts/", ".githooks/", ".github/")

VERSION_RE = re.compile(r'^VERSION\s*=\s*"([^"]+)"', re.M)
MIN_CLIENT_RE = re.compile(r'^MIN_CLIENT_BUILD\s*=\s*"([^"]+)"', re.M)
TEMPLATE_RE = re.compile(r'^TEMPLATE_VERSION\s*=\s*"([^"]+)"', re.M)


def parse(version: str) -> tuple[int, ...]:
    if not re.fullmatch(r"\d+\.\d+\.\d+", version or ""):
        raise ValueError(f"not a MAJOR.MINOR.PATCH version: {version!r}")
    return tuple(int(p) for p in version.split("."))


class Repo:
    def __init__(self, root: Path):
        self.root = root

    def git(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True)

    def reader(self, where: str):
        """where: "tree" (working tree), "index" (staged), or a git ref."""
        def read(path: str) -> str | None:
            if where == "tree":
                p = self.root / path
                return p.read_text(encoding="utf-8") if p.exists() else None
            spec = f":{path}" if where == "index" else f"{where}:{path}"
            r = self.git("show", spec)
            return r.stdout if r.returncode == 0 else None
        return read

    def changed(self, where: str, base: str) -> list[str]:
        if where == "index":
            r = self.git("diff", "--cached", "--name-only", base)
        else:
            r = self.git("diff", "--name-only", f"{base}...HEAD")
        if r.returncode != 0:
            raise SystemExit(f"version check: git diff against {base} failed: {r.stderr.strip()}")
        return r.stdout.split()


def _match(regex: re.Pattern, text: str | None) -> str | None:
    m = regex.search(text or "")
    return m.group(1) if m else None


def _is_template(read) -> bool | None:
    raw = read(APP_JSON)
    if raw is None:
        return None
    try:
        return bool(json.loads(raw).get("is_template", False))
    except ValueError:
        return None


def check_changelog(read, path: str, version: str) -> list[str]:
    try:
        entries = json.loads(read(path) or "null")
        versions = [e["version"] for e in entries]
        errors = []
        if not versions or versions[0] != version:
            errors.append(f"{path}: the first entry must be version {version}")
        if len(set(versions)) != len(versions):
            errors.append(f"{path}: duplicate versions")
        if [parse(v) for v in versions] != sorted((parse(v) for v in versions), reverse=True):
            errors.append(f"{path}: entries must be newest first")
        if any(not e.get("changes") for e in entries):
            errors.append(f"{path}: every entry needs a non-empty 'changes' list")
        return errors
    except (TypeError, KeyError, ValueError) as exc:
        return [f"{path}: invalid ({exc})"]


def check_files(read) -> tuple[dict, list[str]]:
    """Versions are valid and each changelog starts with its version."""
    errors: list[str] = []
    found = {"version": _match(VERSION_RE, read(VERSION_FILE)),
             "min_client": _match(MIN_CLIENT_RE, read(VERSION_FILE)),
             "template": _match(TEMPLATE_RE, read(TEMPLATE_VERSION_FILE)),
             "is_template": _is_template(read)}
    if found["is_template"] is None:
        errors.append(f"{APP_JSON}: missing or not valid JSON")
    for key, path, changelog in (("version", VERSION_FILE, CHANGELOG_FILE),
                                 ("template", TEMPLATE_VERSION_FILE, TEMPLATE_CHANGELOG_FILE)):
        try:
            parse(found[key])
        except ValueError as exc:
            errors.append(f"{path}: {exc}")
            found[key] = None
            continue
        errors += check_changelog(read, changelog, found[key])
    try:
        if found["version"] and parse(found["min_client"]) > parse(found["version"]):
            errors.append(f"{VERSION_FILE}: MIN_CLIENT_BUILD {found['min_client']} is newer than VERSION {found['version']}")
    except ValueError as exc:
        errors.append(f"{VERSION_FILE}: MIN_CLIENT_BUILD: {exc}")
    return found, errors


def check_bump(now: dict, before: dict, changed: list[str]) -> list[str]:
    """The rule for the change from `before` to `now` (see the module docstring)."""
    shipped = [f for f in changed if f.startswith(SHIPPED_PREFIXES) or f in SHIPPED_FILES]
    tooling = [f for f in changed if f.startswith(TOOLING_PREFIXES)]

    def listing(files: list[str]) -> str:
        return ", ".join(files[:5]) + (", ..." if len(files) > 5 else "")

    if now["is_template"]:
        relevant = shipped + tooling
        if relevant and before["template"] and parse(now["template"]) <= parse(before["template"]):
            return [f"template files changed ({listing(relevant)}) but TEMPLATE_VERSION is still "
                    f"{now['template']}. Bump it in {TEMPLATE_VERSION_FILE} and add an entry to "
                    f"{TEMPLATE_CHANGELOG_FILE}."]
        return []
    if before["is_template"]:
        return []  # this change turns the template into an app
    if shipped and before["version"] and parse(now["version"]) <= parse(before["version"]):
        return [f"shipped files changed ({listing(shipped)}) but VERSION is still {now['version']}. "
                f"Bump at least the patch number in {VERSION_FILE} and add an entry to {CHANGELOG_FILE}."]
    return []


def main(argv: list[str], root: Path = ROOT) -> int:
    repo = Repo(root)
    if "--staged" in argv:
        where, base = "index", "HEAD"
    elif "--base" in argv:
        where, base = "tree", argv[argv.index("--base") + 1]
    else:
        where, base = "tree", None

    now, errors = check_files(repo.reader(where))
    if base and not errors and repo.git("rev-parse", "--verify", "--quiet", base + "^{commit}").returncode == 0:
        before, _ = check_files(repo.reader(base))
        errors += check_bump(now, before, repo.changed(where, base))

    for e in errors:
        print(f"version check: {e}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
