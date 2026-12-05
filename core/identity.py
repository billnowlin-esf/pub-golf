"""The app's identity, read from app.json at the repository root.

app.json is app-owned: it names the app, sets its colours, and lists the
app's own client scripts and styles. Everything user-visible that says which
app this is (page title, manifest, IndexedDB name, file names on the volume)
comes from here, so core code never names a specific app.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_JSON = ROOT / "app.json"

_SLUG = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_ASSET = re.compile(r"^/app/[A-Za-z0-9_./-]+\.(js|css)$")


@dataclass(frozen=True)
class Identity:
    name: str
    short_name: str
    slug: str
    description: str
    theme_color: str
    background_color: str
    is_template: bool
    scripts: tuple[str, ...]
    styles: tuple[str, ...]


def parse(data: dict) -> Identity:
    client = data.get("client", {})
    ident = Identity(
        name=str(data["name"]).strip(),
        short_name=str(data.get("short_name") or data["name"]).strip(),
        slug=str(data["slug"]),
        description=str(data.get("description", "")).strip(),
        theme_color=str(data["theme_color"]),
        background_color=str(data.get("background_color", "#ffffff")),
        is_template=bool(data.get("is_template", False)),
        scripts=tuple(client.get("scripts", [])),
        styles=tuple(client.get("styles", [])),
    )
    if not ident.name or len(ident.name) > 60:
        raise ValueError("app.json: name must be 1-60 characters")
    if not ident.short_name or len(ident.short_name) > 20:
        raise ValueError("app.json: short_name must be 1-20 characters")
    if not _SLUG.match(ident.slug):
        raise ValueError("app.json: slug must be lowercase letters, digits and hyphens (2-31 chars)")
    for key in ("theme_color", "background_color"):
        if not _COLOR.match(getattr(ident, key)):
            raise ValueError(f"app.json: {key} must look like #1a2b3c")
    for asset in ident.scripts + ident.styles:
        if not _ASSET.match(asset) or ".." in asset:
            raise ValueError(f"app.json: client asset {asset!r} must be a .js/.css path under /app/")
    return ident


@lru_cache(maxsize=1)
def load() -> Identity:
    return parse(json.loads(APP_JSON.read_text(encoding="utf-8")))
