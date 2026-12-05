"""Process-wide runtime state, attached to the FastAPI app as app.state.core."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from .config import Settings
from .crypto import FieldCipher
from .db import WriterLock
from .eventlog import EventLog
from .ratelimit import RateLimiter


@dataclass
class AppState:
    settings: Settings
    limiter: RateLimiter = field(default_factory=RateLimiter)
    ready: bool = False
    startup_error: str | None = None
    last_backup_at: int | None = None
    last_backup_error: str | None = None
    tasks: list[asyncio.Task] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.lock = WriterLock(self.settings.lock_path)
        self.fields = FieldCipher(self.settings.field_encryption_key)
        self.events = EventLog(self.settings.db_path, self.fields)
