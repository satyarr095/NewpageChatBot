"""Liveness and readiness probes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Response, status
from sqlalchemy import text

from app.api.deps import DbSession
from app.core.config import settings

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict[str, str]:
    """Liveness: is the process up? Deliberately does not touch the database.

    Conflating this with readiness means a brief database blip gets the
    container killed and restarted instead of merely pulled from the pool.
    """
    return {"status": "ok", "version": settings.VERSION}


@router.get("/health/ready")
async def ready(session: DbSession, response: Response) -> dict[str, Any]:
    """Readiness: should this instance receive traffic?"""
    try:
        await session.execute(text("SELECT 1"))
    except Exception:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "degraded", "database": "unreachable"}
    return {"status": "ok", "database": "ok"}
