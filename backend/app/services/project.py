"""Project business rules.

Raises domain errors from ``app.core.errors``; it never raises
``HTTPException``, so it stays callable from outside an HTTP request.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ProjectNotFound, ValidationError
from app.ingestion import storage
from app.models.project import Project
from app.repositories.project import ProjectRepository

log = structlog.get_logger(__name__)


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

    async def delete_for_user(self, *, project_id: uuid.UUID, user_id: uuid.UUID) -> None:
        """Delete a project and everything it owns, rows and files alike.

        The database row goes first and is committed before any file is
        touched. The orders are not equivalent: deleting files first and
        failing the commit would leave rows pointing at documents that no
        longer exist, which breaks retrieval for a project the user still
        sees. This way the worst case is unreferenced bytes on disk, which
        nothing reads and a later delete can still clear.
        """
        deleted = await self._projects.delete_owned(project_id=project_id, user_id=user_id)
        if not deleted:
            # Missing and not-yours are the same error on purpose; see
            # ProjectNotFound's docstring.
            raise ProjectNotFound
        await self._session.commit()

        try:
            storage.delete_project_files(project_id)
        except OSError as exc:
            # The project is already gone as far as the user is concerned.
            # Failing here would report an error for a delete that happened.
            log.warning(
                "project_files_not_removed", project_id=str(project_id), error=str(exc)[:200]
            )

    async def get_for_user(self, *, project_id: uuid.UUID, user_id: uuid.UUID) -> Project:
        project = await self._projects.get_owned(project_id=project_id, user_id=user_id)
        if project is None:
            # Missing and not-yours are the same error on purpose; see
            # ProjectNotFound's docstring.
            raise ProjectNotFound
        return project
