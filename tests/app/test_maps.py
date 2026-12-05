"""The map proxy (app/maps.py): Chicago-only tiles and Nominatim search, without real network."""

import json
import urllib.parse

import pytest

from app import maps
from app.version import VERSION
from core import identity
from tests.helpers import db_conn, register

PNG = maps.PNG_MAGIC + b"fake tile body"

# A tile inside the Chicago box: zoom 12 around the Loop.
Z, X, Y = 12, 1050, 1522


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    """Fresh caches, a fake clock, a recorded sleep, and no network unless a test provides it."""
    maps.reset_caches()
    clock = {"now": 1000.0, "slept": []}
    monkeypatch.setattr(maps, "_now", lambda: clock["now"])

    def fake_sleep(seconds):
        clock["slept"].append(seconds)
        clock["now"] += seconds

    monkeypatch.setattr(maps, "_sleep", fake_sleep)

    def no_network(url):
        raise AssertionError(f"unexpected upstream call: {url}")

    monkeypatch.setattr(maps, "_fetch", no_network)
    yield clock
    maps.reset_caches()


@pytest.fixture
def user_client(client):
    register(client, "mapper")
    return client


def fake_fetch(monkeypatch, response):
    calls = []

    def _fetch(url):
        calls.append(url)
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(maps, "_fetch", _fetch)
    return calls


def map_events(client):
    conn = db_conn(client)
    try:
        return conn.execute("SELECT * FROM event_log WHERE category = 'map'").fetchall()
    finally:
        conn.close()


# --- auth ---------------------------------------------------------------------------

def test_signed_in_user_required(client):
    assert client.get(f"/api/map/tiles/{Z}/{X}/{Y}.png").status_code == 401
    assert client.get("/api/map/search?q=delilahs").status_code == 401


# --- tiles --------------------------------------------------------------------------

def test_tile_range_covers_chicago():
    min_x, max_x, min_y, max_y = maps.tile_range(Z)
    assert min_x <= X <= max_x and min_y <= Y <= max_y
    # Zoom 9 is a handful of tiles; each zoom level doubles the span.
    z9 = maps.tile_range(9)
    assert z9[1] - z9[0] <= 2 and z9[3] - z9[2] <= 2
    z10 = maps.tile_range(10)
    assert z10[0] >= z9[0] * 2 and z10[1] <= z9[1] * 2 + 1


@pytest.mark.parametrize("path", [
    f"/api/map/tiles/8/{X >> 4}/{Y >> 4}.png",          # zoom too low
    f"/api/map/tiles/19/{X << 7}/{Y << 7}.png",         # zoom too high
    f"/api/map/tiles/{Z}/{X}/\u00b2.png",                # "²".isdigit() is true, int("²") raises
    f"/api/map/tiles/{Z}/0/0.png",                      # far outside Chicago
    f"/api/map/tiles/{Z}/{maps.tile_range(Z)[1] + 1}/{Y}.png",   # one tile east of the box
    f"/api/map/tiles/{Z}/{X}/{maps.tile_range(Z)[2] - 1}.png",   # one tile north of the box
    f"/api/map/tiles/{Z}/-1/{Y}.png",
    f"/api/map/tiles/{Z}/abc/{Y}.png",
    f"/api/map/tiles/{Z}/{X}/{Y}.jpg",
    f"/api/map/tiles/{Z}/{X}/99999999999.png",
])
def test_tiles_outside_chicago_are_404(user_client, monkeypatch, path):
    calls = fake_fetch(monkeypatch, PNG)
    assert user_client.get(path).status_code == 404
    assert calls == []


def test_tile_corners_of_the_box_are_served(user_client, monkeypatch):
    fake_fetch(monkeypatch, PNG)
    for z in (maps.MIN_ZOOM, 15, maps.MAX_ZOOM):
        min_x, max_x, min_y, max_y = maps.tile_range(z)
        for x, y in ((min_x, min_y), (max_x, max_y)):
            assert user_client.get(f"/api/map/tiles/{z}/{x}/{y}.png").status_code == 200, (z, x, y)


def test_tile_success_headers_and_cache(user_client, monkeypatch):
    calls = fake_fetch(monkeypatch, PNG)
    r = user_client.get(f"/api/map/tiles/{Z}/{X}/{Y}.png")
    assert r.status_code == 200
    assert r.content == PNG
    assert r.headers["content-type"] == "image/png"
    assert r.headers["cache-control"] == "public, max-age=604800"  # survives the core middleware
    assert calls == [f"https://tile.openstreetmap.org/{Z}/{X}/{Y}.png"]

    again = user_client.get(f"/api/map/tiles/{Z}/{X}/{Y}.png")
    assert again.status_code == 200 and again.content == PNG
    assert len(calls) == 1  # answered from the cache


def test_tile_cache_is_bounded(monkeypatch):
    cache = maps._LRU(3)
    for i in range(5):
        cache.put(i, i)
    assert len(cache) == 3 and cache.get(0) is None and cache.get(4) == 4
    cache.get(2)          # touch 2 so 3 is the oldest
    cache.put(5, 5)
    assert cache.get(3) is None and cache.get(2) == 2
    assert maps._tiles.size == maps.TILE_CACHE_SIZE


def test_tile_upstream_failure_pauses_then_tries_again(user_client, monkeypatch, isolated):
    calls = fake_fetch(monkeypatch, OSError("connection refused"))
    for _ in range(3):
        r = user_client.get(f"/api/map/tiles/{Z}/{X}/{Y}.png")
        assert r.status_code == 502
        assert r.headers["cache-control"] == "no-store"
        assert r.json() == {"detail": "map tiles are unavailable right now"}
    assert len(calls) == 1  # a dead upstream is asked once, then left alone for a while
    isolated["now"] += maps.PAUSE_SECONDS + 1
    assert user_client.get(f"/api/map/tiles/{Z}/{X}/{Y}.png").status_code == 502
    assert len(calls) == 2  # failures are not cached
    rows = map_events(user_client)
    assert len(rows) == 1  # throttled
    assert rows[0]["event"] == "map_upstream_failed" and rows[0]["level"] == "warning"
    assert json.loads(rows[0]["detail"]) == {"service": "tiles", "error": "OSError"}


def test_one_missing_tile_does_not_pause_the_rest(user_client, monkeypatch):
    missing = maps.urllib.error.HTTPError("https://tile.openstreetmap.org/x", 404, "Not Found", None, None)
    calls = fake_fetch(monkeypatch, missing)
    assert user_client.get(f"/api/map/tiles/{Z}/{X}/{Y}.png").status_code == 502
    fake = fake_fetch(monkeypatch, PNG)
    assert user_client.get(f"/api/map/tiles/{Z}/{X + 1}/{Y}.png").status_code == 200
    assert len(calls) == 1 and len(fake) == 1


def test_tile_fetches_are_limited_at_once_and_per_hour(user_client, monkeypatch):
    calls = fake_fetch(monkeypatch, PNG)
    # Every upstream slot is taken (a slow OpenStreetMap): answer "busy" quickly, not hang.
    monkeypatch.setattr(maps, "TILE_SLOT_WAIT_SECONDS", 0.01)
    for _ in range(maps.TILE_FETCHES_AT_ONCE):
        assert maps._tile_slots.acquire(blocking=False)
    try:
        r = user_client.get(f"/api/map/tiles/{Z}/{X}/{Y}.png")
        assert r.status_code == 503 and r.headers["cache-control"] == "no-store"
    finally:
        for _ in range(maps.TILE_FETCHES_AT_ONCE):
            maps._tile_slots.release()
    assert calls == []
    # The hourly budget: cached tiles stay free, new ones are refused once it is spent.
    monkeypatch.setattr(maps, "_tile_budget", maps._Budget(2, 3600))
    assert user_client.get(f"/api/map/tiles/{Z}/{X}/{Y}.png").status_code == 200
    assert user_client.get(f"/api/map/tiles/{Z}/{X + 1}/{Y}.png").status_code == 200
    assert user_client.get(f"/api/map/tiles/{Z}/{X}/{Y + 1}.png").status_code == 503
    assert user_client.get(f"/api/map/tiles/{Z}/{X}/{Y}.png").status_code == 200  # from the cache
    assert len(calls) == 2


def test_budget_forgets_old_takes(isolated):
    budget = maps._Budget(2, 60)
    assert budget.take() and budget.take() and not budget.take()
    isolated["now"] += 61
    assert budget.take()


def test_oversized_tile_is_refused(user_client, monkeypatch):
    fake_fetch(monkeypatch, PNG + b"\0" * maps.MAX_TILE_BYTES)
    assert user_client.get(f"/api/map/tiles/{Z}/{X}/{Y}.png").status_code == 502
    assert len(maps._tiles) == 0


def test_tile_that_is_not_a_png_is_refused(user_client, monkeypatch):
    fake_fetch(monkeypatch, b"<html>blocked</html>")
    r = user_client.get(f"/api/map/tiles/{Z}/{X}/{Y}.png")
    assert r.status_code == 502 and r.headers["cache-control"] == "no-store"
    assert len(maps._tiles) == 0


# --- search -------------------------------------------------------------------------

NOMINATIM = [
    {
        "lat": "41.9314", "lon": "-87.6835", "name": "Delilah's",
        "display_name": "Delilah's, 2771, North Lincoln Avenue, Lakeview, Chicago, Cook County, Illinois, 60614, United States",
        "address": {"amenity": "Delilah's", "house_number": "2771", "road": "North Lincoln Avenue",
                    "neighbourhood": "Lakeview", "city": "Chicago", "state": "Illinois", "postcode": "60614"},
    },
    {
        "lat": "41.9516", "lon": "-87.6794", "name": "",
        "display_name": "3855, North Lincoln Avenue, North Center, Chicago, Cook County, Illinois, 60613, United States",
        "address": {"house_number": "3855", "road": "North Lincoln Avenue", "city": "Chicago"},
    },
    {
        "lat": "41.8800", "lon": "-87.6300", "name": "",
        "display_name": "The Loop, Chicago, Cook County, Illinois, United States",
        "address": {"suburb": "The Loop", "city": "Chicago"},
    },
    {"lat": "not a number", "lon": "-87.6", "name": "Broken", "display_name": "Broken"},
]


def test_search_maps_nominatim_results(user_client, monkeypatch):
    calls = fake_fetch(monkeypatch, json.dumps(NOMINATIM).encode())
    r = user_client.get("/api/map/search", params={"q": "  Lincoln   Ave bars "})
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    assert r.json() == {"matched": "Lincoln Ave bars", "results": [
        {"name": "Delilah's", "address": "2771 N Lincoln Ave", "lat": 41.9314, "lng": -87.6835},
        {"name": "3855 N Lincoln Ave", "address": "North Center, Chicago, Cook County", "lat": 41.9516, "lng": -87.6794},
        {"name": "The Loop", "address": "Chicago, Cook County, Illinois", "lat": 41.88, "lng": -87.63},
    ]}
    assert len(calls) == 1
    url = urllib.parse.urlsplit(calls[0])
    assert f"{url.scheme}://{url.netloc}{url.path}" == "https://nominatim.openstreetmap.org/search"
    params = dict(urllib.parse.parse_qsl(url.query))
    assert params == {"q": "Lincoln Ave bars", "format": "jsonv2", "addressdetails": "1", "limit": "6",
                      "countrycodes": "us", "viewbox": "-88.05,42.15,-87.4,41.55", "bounded": "1"}


def test_short_road():
    assert maps.short_road("North Lincoln Avenue") == "N Lincoln Ave"
    assert maps.short_road("West Belmont Avenue") == "W Belmont Ave"
    assert maps.short_road("Broadway") == "Broadway"
    assert maps.short_road("North Avenue") == "N Ave"
    assert maps.short_road("South Lake Shore Drive") == "S Lake Shore Dr"


def test_search_is_cached_by_normalised_query(user_client, monkeypatch, isolated):
    calls = fake_fetch(monkeypatch, json.dumps(NOMINATIM[:1]).encode())
    assert user_client.get("/api/map/search", params={"q": "Delilahs"}).status_code == 200
    assert user_client.get("/api/map/search", params={"q": "  delilahs "}).json()["results"][0]["name"] == "Delilah's"
    assert len(calls) == 1
    # A day later the entry has expired.
    isolated["now"] += maps.SEARCH_CACHE_SECONDS + 1
    assert user_client.get("/api/map/search", params={"q": "delilahs"}).status_code == 200
    assert len(calls) == 2


def test_search_requests_are_spaced(user_client, monkeypatch, isolated):
    calls = fake_fetch(monkeypatch, b"[]")
    for q in ("first", "second", "third"):   # one word has no simpler form to try
        assert user_client.get("/api/map/search", params={"q": q}).json() == {"results": [], "matched": q}
    assert len(calls) == 3
    assert len(isolated["slept"]) == 2
    assert all(s == pytest.approx(maps.SEARCH_SPACING_SECONDS) for s in isolated["slept"])
    # Enough time has passed: no wait.
    isolated["now"] += 5
    user_client.get("/api/map/search", params={"q": "fourth"})
    assert len(isolated["slept"]) == 2


def answers(monkeypatch, found):
    """A fake Nominatim: `found` maps a search (lower case) to its results; anything else finds nothing."""
    asked = []

    def _fetch(url):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))["q"]
        asked.append(q)
        return json.dumps(found.get(q.lower(), [])).encode()

    monkeypatch.setattr(maps, "_fetch", _fetch)
    return asked


CINEMA = {"lat": "41.9334", "lon": "-87.6459", "name": "Landmark Century Cinema",
          "display_name": "Landmark Century Cinema, 2828, North Clark Street, Chicago",
          "address": {"house_number": "2828", "road": "North Clark Street", "city": "Chicago"}}
STATION = {"lat": "41.9399", "lon": "-87.6532", "name": "Belmont Red/Brown/Purple Line Station",
           "display_name": "Belmont Red/Brown/Purple Line Station, West Belmont Avenue, Chicago",
           "address": {"road": "West Belmont Avenue", "city": "Chicago"}}


def test_simpler_forms_of_a_search():
    # Kind-of-place words go first, then the last words one at a time.
    assert maps._simpler("Landmark Movie Theater") == ["Landmark"]
    assert maps._simpler("Red line slammer") == ["Red line", "Red"]
    # "Name, address": the address, then the name, then the name made simpler.
    assert maps._simpler("Landmark Movie Theater, 2828 N Clark St") == [
        "2828 N Clark St", "Landmark Movie Theater", "Landmark"]
    # Nothing simpler to try, or only words that would match half the city.
    assert maps._simpler("Hopsmith") == []
    assert maps._simpler("The Bar") == []
    assert maps._simpler("Burwood Tap, Chicago") == ["Burwood Tap", "Burwood"]
    # Never more than SEARCH_FALLBACKS.
    assert len(maps._simpler("one two three four five six seven")) == maps.SEARCH_FALLBACKS


def test_search_that_finds_nothing_tries_simpler_forms(user_client, monkeypatch, isolated):
    # OpenStreetMap has the cinema under another name, and no "slammer" at all.
    asked = answers(monkeypatch, {"landmark": [CINEMA], "red line": [STATION]})
    r = user_client.get("/api/map/search", params={"q": "Landmark Movie Theater"})
    assert r.status_code == 200
    assert r.json()["matched"] == "Landmark"
    assert [p["name"] for p in r.json()["results"]] == ["Landmark Century Cinema"]
    assert asked == ["Landmark Movie Theater", "Landmark"]
    # The second request waited its turn like any other.
    assert isolated["slept"] == [pytest.approx(maps.SEARCH_SPACING_SECONDS)]

    r = user_client.get("/api/map/search", params={"q": "Red line slammer"})
    assert r.json()["matched"] == "Red line" and r.json()["results"][0]["name"].startswith("Belmont")
    assert asked[2:] == ["Red line slammer", "Red line"]

    # Asked again, every step comes from the cache.
    again = user_client.get("/api/map/search", params={"q": "landmark  movie theater"}).json()
    assert again["matched"] == "landmark" and again["results"][0]["name"] == "Landmark Century Cinema"
    assert len(asked) == 4


def test_search_with_an_address_falls_back_to_the_address(user_client, monkeypatch):
    address = {"lat": "41.9333", "lon": "-87.6451", "name": "",
               "display_name": "2828, North Clark Street, Chicago",
               "address": {"house_number": "2828", "road": "North Clark Street", "city": "Chicago"}}
    asked = answers(monkeypatch, {"2828 n clark st": [address]})
    r = user_client.get("/api/map/search", params={"q": "Landmark Movie Theater, 2828 N Clark St"})
    assert r.json()["matched"] == "2828 N Clark St"
    assert r.json()["results"][0]["name"] == "2828 N Clark St"
    assert asked == ["Landmark Movie Theater, 2828 N Clark St", "2828 N Clark St"]


def test_search_gives_up_after_a_few_simpler_forms(user_client, monkeypatch):
    asked = answers(monkeypatch, {})
    r = user_client.get("/api/map/search", params={"q": "one two three four five six seven"})
    assert r.json() == {"results": [], "matched": "one two three four five six seven"}
    assert len(asked) == 1 + maps.SEARCH_FALLBACKS


def test_a_search_that_finds_something_is_not_made_simpler(user_client, monkeypatch):
    asked = answers(monkeypatch, {"landmark movie theater": [CINEMA], "landmark": [STATION]})
    r = user_client.get("/api/map/search", params={"q": "Landmark Movie Theater"})
    assert r.json()["matched"] == "Landmark Movie Theater" and len(r.json()["results"]) == 1
    assert asked == ["Landmark Movie Theater"]


@pytest.mark.parametrize("q", ["", " ", "a", "  b  ", "x" * 81])
def test_search_input_validation(user_client, monkeypatch, q):
    calls = fake_fetch(monkeypatch, b"[]")
    assert user_client.get("/api/map/search", params={"q": q}).status_code == 422
    assert calls == []


def test_search_answers_busy_instead_of_queueing(user_client, monkeypatch):
    calls = fake_fetch(monkeypatch, b"[]")
    for _ in range(maps.SEARCH_WAITERS):
        assert maps._search_waiters.acquire(blocking=False)
    try:
        r = user_client.get("/api/map/search", params={"q": "busy bar"})
        assert r.status_code == 503 and r.headers["cache-control"] == "no-store"
    finally:
        for _ in range(maps.SEARCH_WAITERS):
            maps._search_waiters.release()
    assert calls == [] and map_events(user_client) == []
    assert user_client.get("/api/map/search", params={"q": "busy bar"}).status_code == 200


def test_search_upstream_failure(user_client, monkeypatch, isolated):
    fake_fetch(monkeypatch, TimeoutError("timed out"))
    r = user_client.get("/api/map/search", params={"q": "secret pub name"})
    assert r.status_code == 502
    assert r.headers["cache-control"] == "no-store"
    assert r.json() == {"detail": "map search is unavailable right now"}
    late = fake_fetch(monkeypatch, b"not json")
    assert user_client.get("/api/map/search", params={"q": "secret pub name"}).status_code == 502
    assert late == []  # still paused after the timeout: the upstream is left alone
    isolated["now"] += maps.PAUSE_SECONDS + 1
    assert user_client.get("/api/map/search", params={"q": "secret pub name"}).status_code == 502
    assert len(late) == 1
    rows = map_events(user_client)
    assert len(rows) == 1
    assert json.loads(rows[0]["detail"]) == {"service": "search", "error": "TimeoutError"}
    assert "secret" not in rows[0]["detail"]


# --- the User-Agent -------------------------------------------------------------------

def test_user_agent_names_the_app_and_version(monkeypatch):
    monkeypatch.undo()  # the real _fetch, with urlopen replaced below
    seen = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, n):
            self.reads = getattr(self, "reads", 0) + 1
            return PNG if self.reads == 1 else b""

    def fake_urlopen(req, timeout):
        seen["ua"] = req.get_header("User-agent")
        seen["url"] = req.full_url
        seen["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(maps.urllib.request, "urlopen", fake_urlopen)
    assert maps._fetch("https://tile.openstreetmap.org/12/1050/1522.png") == PNG
    assert seen["ua"] == f"{identity.load().slug}/{VERSION}"
    assert seen["timeout"] == maps.TIMEOUT_SECONDS
