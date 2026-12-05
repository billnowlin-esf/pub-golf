"""App-owned API routers. Each is mounted under the core API guard
(per-IP rate limit, same-origin check on writes, startup gate).

Put routes under /api/<feature>. /api/auth, /api/account, /api/admin,
/api/meta and /api/testing belong to the core.
"""

from app.example.routes import router as example_router

ROUTERS = [example_router]
