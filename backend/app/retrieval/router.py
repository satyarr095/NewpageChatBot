"""Chat REST endpoints. Added in RUN 1B (§5.7)."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/projects/{project_id}/chat", tags=["chat"])
