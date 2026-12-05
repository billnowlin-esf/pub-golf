#!/usr/bin/env python3
"""Turn a fresh copy of the PWA template into a new app.

  python3 scripts/new_app.py --name "Pub Golf" --slug pubgolf --theme "#1f6f43" \\
      [--short-name "Pub Golf"] [--description "..."] [--background "#ffffff"] \\
      [--version 0.1.0] [--keep-changelog --note "..."] [--drop-example]

What it changes (all app-owned files, so later template merges don't touch them):
  app.json                    identity; is_template becomes false
  app/version.py              VERSION (and MIN_CLIENT_BUILD if it was higher)
  static/app/changelog.json   a fresh changelog, or a new entry on top with --keep-changelog
  static/app/icons/*          placeholder icons in the theme colour (scripts/make_icons.py)
  README.md                   a short README for the app
  --drop-example              removes the example feature: app/example, static/app/example,
                              tests/app/test_example.py, its table, routes and home-screen link

Run it once, in a clone of pwa-template, then commit. docs/TEMPLATE.md has the
whole procedure, including the git remotes for pulling template updates.
Standard library only.
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.identity import parse as parse_identity  # noqa: E402
from core.template_version import TEMPLATE_VERSION  # noqa: E402

EXAMPLE_SCRIPT = "/app/example/list.js"
VERSION_RE = re.compile(r'^(VERSION\s*=\s*)"[^"]+"', re.M)
MIN_RE = re.compile(r'^(MIN_CLIENT_BUILD\s*=\s*)"([^"]+)"', re.M)

ROUTES_PY = '''"""App-owned API routers. Each is mounted under the core API guard
(per-IP rate limit, same-origin check on writes, startup gate).

Put routes under /api/<feature>. /api/auth, /api/account, /api/admin,
/api/meta and /api/testing belong to the core. docs/TEMPLATE.md shows the
pattern for an offline-safe write (client id, fence, final refusals).
"""

ROUTERS: list = []
'''

SCHEMA_PY = '''"""App-owned tables. Startup migration merges these with the core tables.

Same rules as core/schema.py: additive only, new columns nullable or NOT NULL
with a constant DEFAULT, never rename or drop. Table, index and trigger
names must not collide with core ones (startup refuses if they do).

A foreign key to users(id) should say ON DELETE SET NULL or CASCADE, because
users can delete their accounts.
"""

TABLES: dict[str, list[tuple[str, str]]] = {}

INDEXES: dict[str, tuple[bool, str]] = {}

TRIGGERS: dict[str, str] = {}

# Wiped by the testing reset, before the core tables.
RESETTABLE_TABLES: tuple[str, ...] = ()
'''

HOME_JS = '''// The home screen. App-owned: replace it with your app's own.
(() => {
  const { h, ui } = Core;

  Core.router.add("/", {
    title: "Home",
    access: "user",
    nav: { label: "Home", order: 0 },
    render(view) {
      const user = Core.session.user;
      view.append(ui.section(`Hello, ${user.display_name || user.username}`,
        h("p", {}, `Welcome to ${APP_INFO.name}.`)));
    },
  });
})();
'''

README = '''# {name}

{description}

Built on the [PWA template](docs/TEMPLATE.md) (template {template_version}):
a FastAPI backend with SQLite on a Railway volume and a no-build vanilla JS
client that works offline.

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
scripts/install-hooks.sh        # once per clone
.venv/bin/uvicorn app.main:app --no-proxy-headers --port 8080 --reload
.venv/bin/python -m pytest
```

- [docs/TEMPLATE.md](docs/TEMPLATE.md): how the app is laid out, where your code goes, the
  rules for every change, and how to pull template updates.
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md): setting up Railway.
'''


def run(*args: str) -> None:
    subprocess.run(args, cwd=ROOT, check=True)


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--name", required=True)
    p.add_argument("--slug", required=True, help="lowercase letters, digits, hyphens; names the database file")
    p.add_argument("--theme", required=True, help="theme colour, like #1f6f43")
    p.add_argument("--short-name")
    p.add_argument("--description", default="")
    p.add_argument("--background", default="#ffffff")
    p.add_argument("--version", default="0.1.0")
    p.add_argument("--keep-changelog", action="store_true",
                   help="keep static/app/changelog.json and add an entry on top (for an existing app)")
    p.add_argument("--note", help="the changelog entry's text")
    p.add_argument("--drop-example", action="store_true")
    args = p.parse_args(argv)

    app_json_path = ROOT / "app.json"
    data = json.loads(app_json_path.read_text())
    if not data.get("is_template"):
        print("app.json says this is already an app (is_template is false). Nothing changed.", file=sys.stderr)
        return 2
    if not re.fullmatch(r"\d+\.\d+\.\d+", args.version):
        print("--version must look like 1.2.3", file=sys.stderr)
        return 2

    scripts = [s for s in data["client"]["scripts"] if not (args.drop_example and s == EXAMPLE_SCRIPT)]
    data.update({
        "name": args.name, "short_name": args.short_name or args.name[:20], "slug": args.slug,
        "description": args.description, "theme_color": args.theme, "background_color": args.background,
        "is_template": False, "client": {**data["client"], "scripts": scripts},
    })
    parse_identity(data)  # refuse bad values before changing anything
    app_json_path.write_text(json.dumps(data, indent=2) + "\n")

    version_path = ROOT / "app" / "version.py"
    src = VERSION_RE.sub(rf'\g<1>"{args.version}"', version_path.read_text())
    min_build = MIN_RE.search(src).group(2)
    if tuple(map(int, min_build.split("."))) > tuple(map(int, args.version.split("."))):
        src = MIN_RE.sub(rf'\g<1>"{args.version}"', src)
    version_path.write_text(src)

    changelog_path = ROOT / "static" / "app" / "changelog.json"
    entry = {"version": args.version, "date": datetime.date.today().isoformat(),
             "changes": [args.note or f"Started {args.name} from the PWA template {TEMPLATE_VERSION}."]}
    history = json.loads(changelog_path.read_text()) if args.keep_changelog else []
    history = [e for e in history if e.get("version") != args.version]
    changelog_path.write_text(json.dumps([entry, *history], indent=2) + "\n")

    if args.drop_example:
        for path in ("app/example", "static/app/example", "tests/app/test_example.py"):
            target = ROOT / path
            if target.is_dir():
                shutil.rmtree(target)
            elif target.exists():
                target.unlink()
        (ROOT / "app" / "routes.py").write_text(ROUTES_PY)
        (ROOT / "app" / "schema.py").write_text(SCHEMA_PY)
        (ROOT / "static" / "app" / "home.js").write_text(HOME_JS)
        css = ROOT / "static" / "app" / "app.css"
        css.write_text("/* App styles. App-owned: core styles are in /core/core.css. */\n")

    (ROOT / "README.md").write_text(README.format(
        name=args.name, description=args.description or f"{args.name}, a progressive web app.",
        template_version=TEMPLATE_VERSION))
    run(sys.executable, "scripts/make_icons.py")

    print(f"\n{args.name} is set up (version {args.version}, slug {args.slug}).")
    print("Next: scripts/install-hooks.sh, run the tests, commit. Then see docs/TEMPLATE.md "
          "for the git remotes that bring in template updates.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
