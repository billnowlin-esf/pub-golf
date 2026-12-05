"""Map support: an OpenStreetMap tile proxy and a place search, both limited to Chicago.

The browser may only talk to this origin (the CSP's connect-src and img-src
are 'self'), so map tiles and place search go through these routes:

* GET /api/map/tiles/{z}/{x}/{y}.png  tiles from tile.openstreetmap.org, only
  for the Chicago box at zoom 9..18 (anything else is 404, so this is no open
  relay), kept in a small in-memory LRU cache.
* GET /api/map/search?q=...           Nominatim search inside the Chicago box,
  one upstream request at a time and at least 1.1 s apart (Nominatim's usage
  policy), with results cached in memory. Nominatim matches a place's exact
  name, so a search that finds nothing is tried again in a few simpler forms
  (see _simpler), and the answer says which form matched.

Both identify the app to OpenStreetMap with a User-Agent of "<slug>/<version>".
Upstream failures answer 502 and write one throttled warning to the event log.
The search text is never logged.

These routes run in the same thread pool as scoring, so a slow or dead
OpenStreetMap must never hold many threads: only a few upstream requests run
at once, the rest wait briefly and then answer 503, and after a failure the
proxy stops asking for a short while. An hourly budget keeps the app within
OpenStreetMap's "no bulk downloading" rule whatever a client does.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict, deque

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from app.version import VERSION
from core import identity
from core.deps import client_ip, current_user, get_state

router = APIRouter(prefix="/api/map", tags=["map"])

# The area the app serves: lat 41.55..42.15, lng -88.05..-87.40.
SOUTH, NORTH, WEST, EAST = 41.55, 42.15, -88.05, -87.40
MIN_ZOOM, MAX_ZOOM = 9, 18

TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
SEARCH_URL = "https://nominatim.openstreetmap.org/search"
TIMEOUT_SECONDS = 6            # per socket operation
TOTAL_SECONDS = 10             # for one whole download
MAX_RESPONSE_BYTES = 1024 * 1024
PAUSE_SECONDS = 15             # after an upstream failure, don't ask again for this long

TILE_CACHE_SIZE = 800
MAX_TILE_BYTES = 256 * 1024    # real tiles are a few tens of KB
TILE_FETCHES_AT_ONCE = 6
TILE_SLOT_WAIT_SECONDS = 2
TILE_BUDGET, TILE_BUDGET_SECONDS = 4000, 3600   # upstream tile fetches, everyone together
TILE_CACHE_CONTROL = "public, max-age=604800"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

SEARCH_CACHE_SIZE = 200
SEARCH_CACHE_SECONDS = 24 * 3600
SEARCH_SPACING_SECONDS = 1.1
SEARCH_LOCK_WAIT_SECONDS = 4
SEARCH_WAITERS = 3             # searches that may queue for the upstream at once
SEARCH_LIMIT = 6
QUERY_MIN, QUERY_MAX = 2, 80
SEARCH_FALLBACKS = 3           # simpler forms of a search to try when it finds nothing
FALLBACK_MIN = 3               # the shortest simpler form worth sending

# Words that say what kind of place it is rather than name it. OpenStreetMap
# often has the place under a name without them: "Landmark Movie Theater" is
# "Landmark Century Cinema" there.
KIND_WORDS = frozenset(
    "the a an and of at in on bar bars pub tavern taproom saloon lounge club grill "
    "restaurant cafe inn movie movies theater theatre cinema chicago".split())

# Indirections so tests can replace the clock, the sleep and the network.
_now = time.monotonic
_sleep = time.sleep


def user_agent() -> str:
    return f"{identity.load().slug}/{VERSION}"


def _fetch(url: str) -> bytes:
    """GET url with the app's User-Agent. Raises on network errors, non-2xx
    answers, and a body that is too large or takes too long."""
    req = urllib.request.Request(url, headers={"User-Agent": user_agent()})
    deadline = time.monotonic() + TOTAL_SECONDS
    chunks, size = [], 0
    with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
        while True:
            chunk = resp.read(64 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_RESPONSE_BYTES:
                raise ValueError("upstream response too large")
            if time.monotonic() > deadline:
                raise TimeoutError("upstream response too slow")
            chunks.append(chunk)
    return b"".join(chunks)


class _Busy(Exception):
    """Too many requests are already waiting on OpenStreetMap."""


def _worth_a_pause(err: Exception) -> bool:
    """True for failures that say the upstream is down or wants us to slow
    down, not that one request was wrong."""
    if isinstance(err, urllib.error.HTTPError):
        return err.code == 429 or err.code >= 500
    return isinstance(err, (OSError, TimeoutError))  # URLError is an OSError


class _Budget:
    """At most `limit` takes in any `seconds`."""

    def __init__(self, limit: int, seconds: float):
        self.limit, self.seconds = limit, seconds
        self._taken: deque = deque()
        self._lock = threading.Lock()

    def take(self) -> bool:
        with self._lock:
            now = _now()
            while self._taken and now - self._taken[0] >= self.seconds:
                self._taken.popleft()
            if len(self._taken) >= self.limit:
                return False
            self._taken.append(now)
            return True

    def clear(self) -> None:
        with self._lock:
            self._taken.clear()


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
_tile_slots = threading.BoundedSemaphore(TILE_FETCHES_AT_ONCE)
_tile_budget = _Budget(TILE_BUDGET, TILE_BUDGET_SECONDS)
_searches = _LRU(SEARCH_CACHE_SIZE, ttl=SEARCH_CACHE_SECONDS)
_search_lock = threading.Lock()
_search_waiters = threading.BoundedSemaphore(SEARCH_WAITERS)
_last_search_at: float | None = None
_paused_until = {"tiles": 0.0, "search": 0.0}


def reset_caches() -> None:
    """Forget cached tiles and searches, pauses and the budget (for tests)."""
    global _last_search_at
    _tiles.clear()
    _searches.clear()
    _tile_budget.clear()
    _last_search_at = None
    _paused_until.update(tiles=0.0, search=0.0)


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
    # isascii: "²".isdigit() is true, and int("²") raises.
    if not all(part.isascii() and part.isdigit() and len(part) <= 7 for part in (z, x, y)):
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


def _upstream_error(detail: str, status: int = 502) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status, headers={"Cache-Control": "no-store"})


def _failed(request: Request, user: sqlite3.Row, service: str, err: Exception) -> None:
    if _worth_a_pause(err):
        _paused_until[service] = _now() + PAUSE_SECONDS
    _report_failure(request, user, service, err)


@router.get("/tiles/{z}/{x}/{y}.png")
def tile(z: str, x: str, y: str, request: Request, user: sqlite3.Row = Depends(current_user)):
    key = _parse_tile(z, x, y)
    if key is None:
        raise HTTPException(status_code=404, detail="no such tile")
    body = _tiles.get(key)
    if body is None:
        if _now() < _paused_until["tiles"]:
            return _upstream_error("map tiles are unavailable right now")
        if not _tile_slots.acquire(timeout=TILE_SLOT_WAIT_SECONDS):
            return _upstream_error("the map is busy; try again in a moment", 503)
        try:
            body = _tiles.get(key)  # another request may have fetched it while this one waited
            if body is None:
                if not _tile_budget.take():
                    return _upstream_error("the map has loaded a lot lately; try again later", 503)
                try:
                    body = _fetch(TILE_URL.format(z=key[0], x=key[1], y=key[2]))
                    if not body.startswith(PNG_MAGIC):
                        raise ValueError("upstream tile is not a PNG")
                    if len(body) > MAX_TILE_BYTES:
                        raise ValueError("upstream tile is too large")
                except Exception as err:  # noqa: BLE001 - any upstream problem is a 502
                    _failed(request, user, "tiles", err)
                    return _upstream_error("map tiles are unavailable right now")
                _tiles.put(key, body)
        finally:
            _tile_slots.release()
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


def _simpler(text: str) -> list[str]:
    """Simpler searches to try, in order, when `text` finds nothing.

    "Name, address" becomes the address, then the name: an address is found
    even when the name is unknown. A name loses the words that only say what
    kind of place it is, then its last words one at a time, so "Landmark
    Movie Theater" becomes "Landmark" and "Red line slammer" becomes
    "Red line".
    """
    seen = {_normalise(text)}
    out: list[str] = []

    def names(words: list[str]) -> list[str]:
        return [w for w in words if re.sub(r"\W", "", w).lower() not in KIND_WORDS]

    def add(candidate: str) -> None:
        candidate = candidate.strip(" ,")
        key = _normalise(candidate)
        # A form with nothing but kind words left ("the bar") would match half the city.
        if len(candidate) >= FALLBACK_MIN and key not in seen and names(candidate.split()):
            seen.add(key)
            out.append(candidate)

    name, _, rest = text.partition(",")
    if rest.strip():
        add(rest)
        add(name)
    words = name.split()
    named = names(words)
    if len(named) < len(words):
        add(" ".join(named))
    base = named or words
    for n in range(len(base) - 1, 0, -1):
        add(" ".join(base[:n]))
    return out[:SEARCH_FALLBACKS]


def _search_url(q: str) -> str:
    params = {
        "q": q, "format": "jsonv2", "addressdetails": 1, "limit": SEARCH_LIMIT,
        "countrycodes": "us", "viewbox": f"{WEST},{NORTH},{EAST},{SOUTH}", "bounded": 1,
    }
    return SEARCH_URL + "?" + urllib.parse.urlencode(params)


def _search_upstream(q: str) -> list[dict]:
    """One Nominatim request, serialised and spaced at least SEARCH_SPACING_SECONDS apart."""
    global _last_search_at
    if not _search_waiters.acquire(blocking=False):
        raise _Busy()
    try:
        if not _search_lock.acquire(timeout=SEARCH_LOCK_WAIT_SECONDS):
            raise _Busy()
    finally:
        _search_waiters.release()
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
    # "matched" is the form of the search that found the results: the text
    # itself, or one of its simpler forms when the text found nothing.
    matched, results = text, []
    for attempt in [text, *_simpler(text)]:
        results = _searches.get(_normalise(attempt))
        if results is None:
            if _now() < _paused_until["search"]:
                return _upstream_error("map search is unavailable right now")
            try:
                results = _search_upstream(attempt)
            except _Busy:
                return _upstream_error("map search is busy; try again in a moment", 503)
            except Exception as err:  # noqa: BLE001 - any upstream problem is a 502
                _failed(request, user, "search", err)
                return _upstream_error("map search is unavailable right now")
        if results:
            matched = attempt
            break
    return JSONResponse({"results": results, "matched": matched}, headers={"Cache-Control": "no-store"})
