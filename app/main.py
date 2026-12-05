"""ASGI entry point: `uvicorn app.main:app`. App-owned, but rarely edited.

The app is built by the template core; app routes come from app/routes.py.
"""

import logging
import os

from core.main import create_app

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
app = create_app()
