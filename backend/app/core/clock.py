"""Single source of time.

Every timestamp in the application goes through :func:`utc_now`. Mixing naive
``datetime.utcnow()`` with timezone-aware ``TIMESTAMPTZ`` values raises
``TypeError: can't compare offset-naive and offset-aware datetimes`` -- and in
this codebase that comparison happens inside token-expiry checks, i.e. on the
security-critical path. Ruff's ``DTZ`` rules enforce that nothing else is used.
"""

from __future__ import annotations

from datetime import UTC, datetime


def utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC datetime."""
    return datetime.now(UTC)
