"""The served PWA shell: rendered files, caching headers, the service worker,
and guards on the shared global scope of the classic scripts."""

import json
import re
from pathlib import Path

from app.version import MIN_CLIENT_BUILD, VERSION
from core import client as shell
from core import identity
from core.template_version import TEMPLATE_VERSION

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"


def test_index_renders_identity_and_scripts_in_order(client):
    r = client.get("/")
    assert r.status_code == 200
    ident = identity.load()
    assert f"<title>{ident.name}</title>" in r.text
    assert "{{" not in r.text
    scripts = re.findall(r'<script src="([^"]+)"', r.text)
    assert scripts[0] == "/build.js" and scripts[1] == "/core/core.js" and scripts[-1] == "/core/boot.js"
    assert scripts[-1 - len(ident.scripts):-1] == list(ident.scripts)
    assert client.get("/index.html").text == r.text


def test_every_referenced_asset_is_served(client):
    page = client.get("/").text
    for url in re.findall(r'(?:src|href)="(/[^"#]*)"', page):
        r = client.get(url)
        assert r.status_code == 200, url


def test_shell_headers(client):
    for url in ("/", "/build.js", "/theme.css", "/manifest.webmanifest", "/sw.js", "/core/core.js", "/app/app.css"):
        r = client.get(url)
        assert r.headers["cache-control"] == "no-cache", url
    csp = client.get("/").headers["content-security-policy"]
    assert "script-src 'self'" in csp and "'unsafe-inline'" not in csp and "frame-ancestors 'none'" in csp
    assert client.get("/build.js").headers["content-type"].startswith("text/javascript")
    assert client.get("/sw.js").headers["content-type"].startswith("text/javascript")


def test_build_js_matches_release(client):
    text = client.get("/build.js").text
    assert re.search(r'const CLIENT_BUILD = "([^"]+)";', text).group(1) == VERSION
    info = json.loads(re.search(r"Object\.freeze\((\{.*\})\)", text).group(1))
    assert info == {"name": identity.load().name, "shortName": identity.load().short_name,
                    "slug": identity.load().slug, "templateVersion": TEMPLATE_VERSION}


def test_manifest(client):
    r = client.get("/manifest.webmanifest")
    assert r.headers["content-type"].startswith("application/manifest+json")
    m = r.json()
    ident = identity.load()
    assert m["name"] == ident.name and m["theme_color"] == ident.theme_color
    assert m["display"] == "standalone" and m["start_url"] == "/"
    assert {"192x192", "512x512"} <= {i["sizes"] for i in m["icons"]}
    assert any(i.get("purpose") == "maskable" for i in m["icons"])
    for icon in m["icons"]:
        assert client.get(icon["src"]).status_code == 200


def test_service_worker_cache_name_and_precache(client):
    sw = client.get("/sw.js").text
    name = re.search(r'const CACHE = "([^"]+)";', sw).group(1)
    assert name == shell.cache_name()
    assert name.startswith(f"{identity.load().slug}-{VERSION}-")
    precache = json.loads(re.search(r"const PRECACHE = (\[.*?\]);", sw).group(1))
    assert precache == shell.precache_list()
    assert "/" in precache and "/build.js" in precache and "/core/core.js" in precache
    for url in precache:
        assert client.get(url).status_code == 200, url
    assert "__CACHE_NAME__" not in sw and "__PRECACHE__" not in sw


def test_service_worker_leaves_event_streams_alone(client):
    # A stream answered by the worker keeps it busy, so a new version can't
    # take over until the stream closes. The browser check exercises this too.
    sw = client.get("/sw.js").text
    handler = sw[sw.index('self.addEventListener("fetch"'):]
    assert handler.index('"text/event-stream"') < handler.index("event.respondWith")


def test_cache_name_changes_with_client_files(monkeypatch, tmp_path):
    before = shell.cache_name()
    extra = STATIC / "app" / "zz-cache-name-probe.txt"
    try:
        extra.write_text("probe")
        assert shell.cache_name() != before
    finally:
        extra.unlink()
    assert shell.cache_name() == before


def test_api_still_wins_over_the_shell(client):
    assert client.get("/api/meta/version").json()["version"] == VERSION
    assert client.get("/api/nope").status_code == 404


def test_outdated_client_writes_are_refused_reads_are_not(client):
    r = client.get("/api/meta/version", headers={"X-Client-Build": "0.0.0"})
    assert r.status_code == 200 and r.headers["x-min-client-build"] == MIN_CLIENT_BUILD
    old = client.post("/api/auth/login", json={"username": "x", "password": "y"}, headers={"X-Client-Build": "0.0.0"})
    assert old.status_code == 426
    current = client.post("/api/auth/login", json={"username": "x", "password": "y"},
                          headers={"X-Client-Build": VERSION})
    assert current.status_code == 401


def test_outdated_client_refusal(make_client, monkeypatch):
    import core.deps
    monkeypatch.setattr(core.deps, "MIN_CLIENT_BUILD", "9.0.0")
    client = make_client()
    r = client.post("/api/auth/register", json={"username": "old", "password": "long enough pw"},
                    headers={"X-Client-Build": VERSION})
    assert r.status_code == 426 and r.json()["detail"] == "update required"
    # Without the header (scripts, curl) nothing changes.
    assert client.post("/api/auth/register", json={"username": "old", "password": "long enough pw"}).status_code == 201


# --- the shared global scope ------------------------------------------------------

TOP_LEVEL = re.compile(r"^(?:const|let|var|function\*?|class|async\s+function)\s+([A-Za-z_$][\w$]*)", re.M)
ALLOWED_GLOBALS = {"Core": "static/core/core.js", "App": "static/core/core.js"}


def _client_scripts() -> list[Path]:
    return sorted(STATIC.rglob("*.js"))


def test_only_core_and_app_are_global():
    """Classic scripts share one global scope, so a stray top-level name in one
    file silently collides with another. Only Core and App may be declared;
    everything else lives inside an IIFE or on those objects."""
    seen = {}
    for path in _client_scripts():
        rel = path.relative_to(ROOT).as_posix()
        for name in TOP_LEVEL.findall(path.read_text(encoding="utf-8")):
            assert ALLOWED_GLOBALS.get(name) == rel, f"{rel} declares a global {name!r}; wrap it in an IIFE"
            assert name not in seen, f"{name} declared in {seen[name]} and {rel}"
            seen[name] = rel
    assert set(seen) == set(ALLOWED_GLOBALS)
    assert "CLIENT_BUILD" in shell.render_build_js() and "APP_INFO" in shell.render_build_js()


def _literal_ids(text: str) -> list[str]:
    return re.findall(r'\bid(?:=|:\s*)"([A-Za-z][\w-]*)"', text)


def test_element_ids_unique_and_prefixed():
    """Core IDs start with core- and appear once; app files never use core-."""
    owners = {}
    files = [shell.TEMPLATES / "index.html"] + _client_scripts()
    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        for element_id in _literal_ids(path.read_text(encoding="utf-8")):
            is_core = rel.startswith(("core/", "static/core/"))
            assert element_id.startswith("core-") == is_core, f"{rel}: id {element_id!r}"
            assert element_id not in owners or owners[element_id] == rel, \
                f"id {element_id!r} in {owners.get(element_id)} and {rel}"
            owners[element_id] = rel
    for required in ("core-nav", "core-status", "core-banner", "core-view", "core-toasts", "core-blocker"):
        assert owners.get(required) == "core/templates/index.html"


def test_scripts_listed_in_app_json_exist():
    for url in identity.load().scripts + identity.load().styles:
        assert (STATIC / url.lstrip("/")).is_file(), url
