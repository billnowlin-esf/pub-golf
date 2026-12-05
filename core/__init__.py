"""Template-owned core of the PWA template.

Do not edit core/ inside an app repository. Make the change in the
pwa-template repository, bump TEMPLATE_VERSION, and merge the template into
each app (see docs/TEMPLATE.md). App code lives in app/.

The core expects these app-owned modules:
  app.version  VERSION, MIN_CLIENT_BUILD
  app.schema   TABLES, INDEXES, TRIGGERS, RESETTABLE_TABLES (may be empty)
  app.routes   ROUTERS: list of FastAPI routers, mounted under the API guard
"""
