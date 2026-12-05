"""App-owned API routers. Each is mounted under the core API guard
(per-IP rate limit, same-origin check on writes, startup gate).

Put routes under /api/<feature>. /api/auth, /api/account, /api/admin,
/api/meta and /api/testing belong to the core. docs/TEMPLATE.md shows the
pattern for an offline-safe write (client id, fence, final refusals).
"""

from . import bars, crew, games, live, maps, settings

ROUTERS: list = [games.router, bars.router, crew.router, settings.router, live.router, maps.router]
