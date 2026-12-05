"""Pure-ASGI middleware: HTTPS, startup gate, response headers, temporary proxy-peer logging."""

from __future__ import annotations

import json
import logging

from .clientip import resolve_client_ip
from app.version import MIN_CLIENT_BUILD, VERSION

log = logging.getLogger("core.proxy")

NO_STORE_PREFIXES = ("/api/auth", "/api/account", "/api/admin", "/api/testing")

# Scripts, styles and requests only from this origin. The core never uses
# inline scripts, inline style attributes or eval, so apps mustn't either.
# /api/docs (Swagger UI, not in production) loads from a CDN, so it's exempt.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
    "connect-src 'self'; font-src 'self'; manifest-src 'self'; worker-src 'self'; "
    "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
).encode()


def _is_api(path: str) -> bool:
    return path == "/api" or path.startswith("/api/")


def _no_store(path: str) -> bool:
    return path.startswith("/health/") or any(
        path == p or path.startswith(p + "/") for p in NO_STORE_PREFIXES
    )


HSTS = b"max-age=31536000"  # one year; no includeSubDomains or preload: those affect other hosts


def _forwarded_proto(scope) -> str | None:
    for key, value in scope.get("headers", []):
        if key.lower() == b"x-forwarded-proto":
            return value.decode("latin-1").split(",")[0].strip().lower()
    return None


class HttpsMiddleware:
    """On deployed environments, keep browsers on HTTPS.

    Railway terminates TLS at its edge and forwards plain HTTP to the app with
    X-Forwarded-Proto set to the scheme the browser used.

    * A request that reached the edge over http is redirected (308, which keeps
      the method and body) to the same URL on https.
    * A response to a request that came over https carries
      Strict-Transport-Security, so the browser uses https from then on,
      even if someone types or links http://.
    * Requests without the header (Railway's health check, which talks to the
      container directly) and /health/* pass through untouched.

    The header is trusted without checking TRUSTED_PROXIES: forging it can only
    change the response to the forger's own request (skip the redirect, or get
    one), never anyone else's. Local environments (development, test) are
    left alone.
    """

    def __init__(self, app, enforce: bool):
        self.app = app
        self.enforce = enforce

    async def __call__(self, scope, receive, send):
        if not self.enforce or scope["type"] != "http" or scope["path"].startswith("/health/"):
            await self.app(scope, receive, send)
            return
        proto = _forwarded_proto(scope)
        if proto == "http":
            host = next((v.decode("latin-1") for k, v in scope.get("headers", []) if k.lower() == b"host"), "")
            target = "https://" + host + scope.get("raw_path", scope["path"].encode()).decode("latin-1")
            if scope.get("query_string"):
                target += "?" + scope["query_string"].decode("latin-1")
            await send({"type": "http.response.start", "status": 308,
                        "headers": [(b"location", target.encode("latin-1")), (b"content-length", b"0")]})
            await send({"type": "http.response.body", "body": b""})
            return

        async def send_with_hsts(message):
            if message["type"] == "http.response.start" and proto == "https":
                message = {**message, "headers": [*message.get("headers", []),
                                                  (b"strict-transport-security", HSTS)]}
            await send(message)

        await self.app(scope, receive, send_with_hsts)


class StartupGateMiddleware:
    """Answer /api/* with 503 until the database is ready. Everything else passes."""

    def __init__(self, app, state_getter):
        self.app = app
        self.state_getter = state_getter

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and _is_api(scope["path"]) and not self.state_getter().ready:
            body = json.dumps({"error": "starting", "detail": "server is starting, retry shortly"}).encode()
            await send({
                "type": "http.response.start",
                "status": 503,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"cache-control", b"no-store"),
                    (b"retry-after", b"5"),
                ],
            })
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send)


class HeadersMiddleware:
    """Cache-Control policy, version headers, and baseline security headers.

    * auth, account, admin, testing and health responses: no-store
    * other /api responses: version headers so clients learn MIN_CLIENT_BUILD
    * everything else (the app shell and static files): no-cache, so the
      browser always revalidates instead of answering from its HTTP cache
    * a Content-Security-Policy on everything except /api/docs
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"]

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"]
                existing = {k.lower(): v for k, v in message.get("headers", [])}
                if _no_store(path):
                    cache = b"no-store"
                elif _is_api(path):
                    cache = existing.get(b"cache-control", b"no-cache")
                else:
                    cache = b"no-cache"
                headers.append((b"cache-control", cache))
                if _is_api(path):
                    headers.append((b"x-app-version", VERSION.encode()))
                    headers.append((b"x-min-client-build", MIN_CLIENT_BUILD.encode()))
                headers.append((b"x-content-type-options", b"nosniff"))
                headers.append((b"referrer-policy", b"same-origin"))
                headers.append((b"x-frame-options", b"DENY"))
                if not path.startswith("/api/docs"):
                    headers.append((b"content-security-policy", CONTENT_SECURITY_POLICY))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)


class ProxyPeerLogMiddleware:
    """TEMPORARY, testing only (LOG_PROXY_PEERS=1): log the socket peer once per request.

    Used to find the address range Railway's edge proxy connects from, so that
    TRUSTED_PROXIES can be set. Config refuses LOG_PROXY_PEERS outside
    APP_ENV=testing, so this cannot run in production. Delete this class and
    the flag once TRUSTED_PROXIES is set on every environment.
    """

    def __init__(self, app, trusted_proxies):
        self.app = app
        self.trusted_proxies = trusted_proxies

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            peer = (scope.get("client") or (None,))[0]
            headers = {k.lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
            xff = headers.get(b"x-forwarded-for")
            log.info(
                "proxy-peer peer=%s x-forwarded-for=%r x-real-ip=%r resolved=%s",
                peer, xff, headers.get(b"x-real-ip"),
                resolve_client_ip(peer, xff, self.trusted_proxies),
            )
        await self.app(scope, receive, send)
