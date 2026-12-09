"""Refresh-cookie policy, in one place.

Clearing a cookie only works if every attribute matches the one that set it, so
setting and clearing must share this module or the browser silently keeps the
old cookie and "logout does nothing".
"""

from __future__ import annotations

from fastapi import Response

from app.core.config import settings


def set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=settings.REFRESH_COOKIE_NAME,
        value=token,
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
        path=settings.refresh_cookie_path,
        # httponly is the entire point: JavaScript cannot read this value, so
        # an XSS bug cannot steal a long-lived session.
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
    )


def clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=settings.REFRESH_COOKIE_NAME,
        path=settings.refresh_cookie_path,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
    )
