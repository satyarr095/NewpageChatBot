"""Rate limiting.

NOTE: the in-memory backend is per-process. With more than one worker the
effective limit multiplies, and every limit resets on deploy. That is fine for
local development and single-worker runs; production needs a shared backend
(``storage_uri="redis://..."``). This is a known, documented phase-1 gap.
"""

from __future__ import annotations

from slowapi import Limiter
from slowapi.util import get_remote_address

from app.core.config import settings

limiter = Limiter(
    key_func=get_remote_address,
    storage_uri="memory://",
    strategy="fixed-window",
    enabled=settings.RATE_LIMIT_ENABLED,
)
