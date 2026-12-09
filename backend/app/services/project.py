"""Project business rules.

Raises domain errors from ``app.core.errors``; it never raises
``HTTPException``, so it stays callable from outside an HTTP request.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ProjectNotFound, ValidationError
from app.models.project import Project
from app.repositories.project import ProjectRepository


class ProjectService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._projects = ProjectRepository(session)

    async def create(self, *, user_id: uuid.UUID, name: str, description: str | None) -> Project:
        # The schema already trimmed; this catches a blank that survived it
        # (or a future caller that bypasses the schema) before the database
        # CHECK turns it into a 500.
        if not name:
            raise ValidationError(
                "Project name is required.",
                details=[{"field": "name", "code": "required", "message": "Enter a project name."}],
            )
        project = await self._projects.create(user_id=user_id, name=name, description=description)
        await self._session.commit()
        return project

    async def list_for_user(self, *, user_id: uuid.UUID) -> Sequence[Project]:
        return await self._projects.list_for_user(user_id=user_id)

    async def get_for_user(self, *, project_id: uuid.UUID, user_id: uuid.UUID) -> Project:
        project = await self._projects.get_owned(project_id=project_id, user_id=user_id)
        if project is None:
            # Missing and not-yours are the same error on purpose; see
            # ProjectNotFound's docstring.
            raise ProjectNotFound
        return project
