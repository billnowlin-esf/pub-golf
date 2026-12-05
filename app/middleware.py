"""Pure-ASGI middleware: the startup gate and response headers."""

from __future__ import annotations

import json

from .version import MIN_CLIENT_BUILD, VERSION

NO_STORE_PREFIXES = ("/api/auth", "/api/account", "/api/admin", "/api/testing")


def _is_api(path: str) -> bool:
    return path == "/api" or path.startswith("/api/")


def _no_store(path: str) -> bool:
    return path.startswith("/health/") or any(
        path == p or path.startswith(p + "/") for p in NO_STORE_PREFIXES
    )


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
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)
