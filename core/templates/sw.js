// Service worker, rendered by core/client.py. Template-owned.
//
// CACHE changes on every deploy that changes any client file (it includes a
// content hash), which makes the browser install this worker again.
//
//   app shell (precached)  cache first; a new deploy brings a new cache
//   navigations            the cached shell, so the app opens offline
//   API GETs               network first; on failure, the last cached copy
//                          (never responses marked no-store: auth, account, admin)
//   API writes             not handled here: the client outbox queues them
//   event streams          not handled here: they go straight to the network
const CACHE = "__CACHE_NAME__";
const API_CACHE = CACHE + "-api";
const PRECACHE = __PRECACHE__;

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) =>
      cache.addAll(PRECACHE.map((url) => new Request(url, { cache: "no-cache" }))))
  );
  // No skipWaiting here: the page shows "new version ready" and the user
  // decides when to reload (or the update-required screen forces it).
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const keep = new Set([CACHE, API_CACHE]);
    for (const name of await caches.keys()) {
      if (!keep.has(name)) await caches.delete(name);
    }
    await self.clients.claim();
  })());
});

self.addEventListener("message", (event) => {
  const type = event.data && event.data.type;
  if (type === "SKIP_WAITING") self.skipWaiting();
  if (type === "CLEAR_API_CACHE") event.waitUntil(caches.delete(API_CACHE));
});

function offlineResponse() {
  return new Response(JSON.stringify({ error: "offline", detail: "no network and no cached copy" }), {
    status: 503,
    headers: { "Content-Type": "application/json", "X-Served-By": "sw-offline" },
  });
}

async function apiGet(request) {
  try {
    const response = await fetch(request);
    const cacheControl = response.headers.get("Cache-Control") || "";
    if (response.ok && !cacheControl.includes("no-store")) {
      const cache = await caches.open(API_CACHE);
      await cache.put(request, response.clone());
    }
    return response;
  } catch (err) {
    const cached = await caches.match(request, { cacheName: API_CACHE });
    if (!cached) return offlineResponse();
    const headers = new Headers(cached.headers);
    headers.set("X-Served-By", "sw-cache");
    return new Response(await cached.blob(), { status: cached.status, headers });
  }
}

async function shellFirst(request) {
  const cached = await caches.match(request, { cacheName: CACHE });
  return cached || fetch(request);
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/health/") || url.pathname === "/sw.js") return;
  // A stream (server-sent events) answered here would keep this worker busy
  // for as long as it stays open, and a new version could not take over
  // until it closed. Leave it to the browser.
  if ((request.headers.get("Accept") || "").includes("text/event-stream")) return;
  if (url.pathname.startsWith("/api/")) {
    if (url.pathname.startsWith("/api/docs") || url.pathname === "/api/openapi.json") return;
    event.respondWith(apiGet(request));
    return;
  }
  if (request.mode === "navigate") {
    event.respondWith(caches.match("/", { cacheName: CACHE }).then((r) => r || fetch(request)));
    return;
  }
  event.respondWith(shellFirst(request));
});
