"""Map support: an OpenStreetMap tile proxy and a place search, both limited to Chicago.

The browser may only talk to this origin (the CSP's connect-src and img-src
are 'self'), so map tiles and place search go through these routes:

* GET /api/map/tiles/{z}/{x}/{y}.png  tiles from tile.openstreetmap.org, only
  for the Chicago box at zoom 9..19 (anything else is 404, so this is no open
  relay), kept in a small in-memory LRU cache.
* GET /api/map/search?q=...           Nominatim search inside the Chicago box,
  one upstream request at a time and at least 1.1 s apart (Nominatim's usage
  policy), with results cached in memory.

Both identify the app to OpenStreetMap with a User-Agent of "<slug>/<version>".
Upstream failures answer 502 and write one throttled warning to the event log.
The search text is never logged.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import threading
import time
import urllib.parse
import urllib.request
from collections import OrderedDict

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from app.version import VERSION
from core import identity
from core.deps import client_ip, current_user, get_state

router = APIRouter(prefix="/api/map", tags=["map"])

# The area the app serves: lat 41.55..42.15, lng -88.05..-87.40.
SOUTH, NORTH, WEST, EAST = 41.55, 42.15, -88.05, -87.40
MIN_ZOOM, MAX_ZOOM = 9, 19

TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
SEARCH_URL = "https://nominatim.openstreetmap.org/search"
TIMEOUT_SECONDS = 6
MAX_RESPONSE_BYTES = 2 * 1024 * 1024

TILE_CACHE_SIZE = 800
TILE_CACHE_CONTROL = "public, max-age=604800"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

SEARCH_CACHE_SIZE = 200
SEARCH_CACHE_SECONDS = 24 * 3600
SEARCH_SPACING_SECONDS = 1.1
SEARCH_LOCK_WAIT_SECONDS = 15
SEARCH_LIMIT = 6
QUERY_MIN, QUERY_MAX = 2, 80

# Indirections so tests can replace the clock, the sleep and the network.
_now = time.monotonic
_sleep = time.sleep


def user_agent() -> str:
    return f"{identity.load().slug}/{VERSION}"


def _fetch(url: str) -> bytes:
    """GET url with the app's User-Agent. Raises on network errors and non-2xx answers."""
    req = urllib.request.Request(url, headers={"User-Agent": user_agent()})
    with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
        body = resp.read(MAX_RESPONSE_BYTES + 1)
    if len(body) > MAX_RESPONSE_BYTES:
        raise ValueError("upstream response too large")
    return body


class _LRU:
    """A small thread-safe LRU cache with an optional time-to-live."""

    def __init__(self, size: int, ttl: float | None = None):
        self.size = size
        self.ttl = ttl
        self._items: OrderedDict = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            value, stored = item
            if self.ttl is not None and _now() - stored > self.ttl:
                del self._items[key]
                return None
            self._items.move_to_end(key)
            return value

    def put(self, key, value) -> None:
        with self._lock:
            self._items[key] = (value, _now())
            self._items.move_to_end(key)
            while len(self._items) > self.size:
                self._items.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)


_tiles = _LRU(TILE_CACHE_SIZE)
_searches = _LRU(SEARCH_CACHE_SIZE, ttl=SEARCH_CACHE_SECONDS)
_search_lock = threading.Lock()
_last_search_at: float | None = None


def reset_caches() -> None:
    """Forget cached tiles and searches (for tests)."""
    global _last_search_at
    _tiles.clear()
    _searches.clear()
    _last_search_at = None


# --- tiles ------------------------------------------------------------------------

def _tile_x(lng: float, z: int) -> int:
    return int(math.floor((lng + 180.0) / 360.0 * (1 << z)))


def _tile_y(lat: float, z: int) -> int:
    rad = math.radians(lat)
    return int(math.floor((1.0 - math.asinh(math.tan(rad)) / math.pi) / 2.0 * (1 << z)))


def tile_range(z: int) -> tuple[int, int, int, int]:
    """(min_x, max_x, min_y, max_y) of the tiles covering the Chicago box at zoom z."""
    return _tile_x(WEST, z), _tile_x(EAST, z), _tile_y(NORTH, z), _tile_y(SOUTH, z)


def _parse_tile(z: str, x: str, y: str) -> tuple[int, int, int] | None:
    if not (z.isdigit() and x.isdigit() and y.isdigit()) or max(len(z), len(x), len(y)) > 7:
        return None
    zi, xi, yi = int(z), int(x), int(y)
    if not MIN_ZOOM <= zi <= MAX_ZOOM:
        return None
    min_x, max_x, min_y, max_y = tile_range(zi)
    if not (min_x <= xi <= max_x and min_y <= yi <= max_y):
        return None
    return zi, xi, yi


def _report_failure(request: Request, user: sqlite3.Row, service: str, err: Exception) -> None:
    st = get_state(request)
    if st.limiter.should_report(f"map:upstream:{service}"):
        st.events.write("map_upstream_failed", category="map", level="warning", user_id=user["id"],
                        ip=client_ip(request), detail={"service": service, "error": type(err).__name__})


def _upstream_error(detail: str) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=502, headers={"Cache-Control": "no-store"})


@router.get("/tiles/{z}/{x}/{y}.png")
def tile(z: str, x: str, y: str, request: Request, user: sqlite3.Row = Depends(current_user)):
    key = _parse_tile(z, x, y)
    if key is None:
        raise HTTPException(status_code=404, detail="no such tile")
    body = _tiles.get(key)
    if body is None:
        try:
            body = _fetch(TILE_URL.format(z=key[0], x=key[1], y=key[2]))
            if not body.startswith(PNG_MAGIC):
                raise ValueError("upstream tile is not a PNG")
        except Exception as err:  # noqa: BLE001 - any upstream problem is a 502
            _report_failure(request, user, "tiles", err)
            return _upstream_error("map tiles are unavailable right now")
        _tiles.put(key, body)
    return Response(body, media_type="image/png", headers={"Cache-Control": TILE_CACHE_CONTROL})


# --- search -----------------------------------------------------------------------

_ABBREVIATIONS = {
    "avenue": "Ave", "street": "St", "boulevard": "Blvd", "road": "Rd", "drive": "Dr",
    "place": "Pl", "court": "Ct", "parkway": "Pkwy", "lane": "Ln", "terrace": "Ter",
    "highway": "Hwy", "square": "Sq", "plaza": "Plz", "expressway": "Expy",
}
_DIRECTIONS = {"north": "N", "south": "S", "east": "E", "west": "W"}


def short_road(road: str) -> str:
    """'North Lincoln Avenue' -> 'N Lincoln Ave'."""
    words = road.split()
    if len(words) > 1 and words[0].lower() in _DIRECTIONS:
        words[0] = _DIRECTIONS[words[0].lower()]
    if len(words) > 1 and words[-1].lower() in _ABBREVIATIONS:
        words[-1] = _ABBREVIATIONS[words[-1].lower()]
    return " ".join(words)


def _normalise(q: str) -> str:
    return re.sub(r"\s+", " ", q).strip().lower()


def _to_result(item: dict) -> dict | None:
    try:
        lat, lng = float(item["lat"]), float(item["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lng)):
        return None
    parts = [p.strip() for p in str(item.get("display_name") or "").split(",") if p.strip()]
    addr = item.get("address") if isinstance(item.get("address"), dict) else {}
    road = addr.get("road") or addr.get("pedestrian") or addr.get("footway")
    street = None
    if road:
        street = short_road(str(road))
        if addr.get("house_number"):
            street = f"{addr['house_number']} {street}"
    own_name = str(item.get("name") or "").strip()
    name = own_name or street or (parts[0] if parts else "")
    if street and street != name:
        address = street
    else:
        # The rest of display_name, without the parts the name already says.
        skip = {name, str(addr.get("house_number") or ""), str(road or "")}
        rest = list(parts)
        while rest and rest[0] in skip:
            rest.pop(0)
        address = ", ".join(rest[:3])
    if not name:
        return None
    return {"name": name[:120], "address": address[:160], "lat": lat, "lng": lng}


def _search_url(q: str) -> str:
    params = {
        "q": q, "format": "jsonv2", "addressdetails": 1, "limit": SEARCH_LIMIT,
        "countrycodes": "us", "viewbox": f"{WEST},{NORTH},{EAST},{SOUTH}", "bounded": 1,
    }
    return SEARCH_URL + "?" + urllib.parse.urlencode(params)


def _search_upstream(q: str) -> list[dict]:
    """One Nominatim request, serialised and spaced at least SEARCH_SPACING_SECONDS apart."""
    global _last_search_at
    if not _search_lock.acquire(timeout=SEARCH_LOCK_WAIT_SECONDS):
        raise TimeoutError("map search is busy")
    try:
        cached = _searches.get(_normalise(q))
        if cached is not None:  # another request fetched it while this one waited
            return cached
        if _last_search_at is not None:
            wait = SEARCH_SPACING_SECONDS - (_now() - _last_search_at)
            if wait > 0:
                _sleep(wait)
        try:
            raw = _fetch(_search_url(q))
        finally:
            _last_search_at = _now()
        data = json.loads(raw)
        if not isinstance(data, list):
            raise ValueError("unexpected search response")
        results = [r for r in (_to_result(i) for i in data if isinstance(i, dict)) if r]
        _searches.put(_normalise(q), results)
        return results
    finally:
        _search_lock.release()


@router.get("/search")
def search(request: Request, q: str = "", user: sqlite3.Row = Depends(current_user)):
    text = re.sub(r"\s+", " ", q).strip()
    if not QUERY_MIN <= len(text) <= QUERY_MAX:
        raise HTTPException(status_code=422, detail=f"search text must be {QUERY_MIN}-{QUERY_MAX} characters")
    results = _searches.get(_normalise(text))
    if results is None:
        try:
            results = _search_upstream(text)
        except Exception as err:  # noqa: BLE001 - any upstream problem is a 502
            _report_failure(request, user, "search", err)
            return _upstream_error("map search is unavailable right now")
    return JSONResponse({"results": results}, headers={"Cache-Control": "no-store"})
