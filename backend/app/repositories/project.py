"""Data access for projects. Queries only -- no business rules."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.project import Project


class ProjectRepository:
    """Every method takes ``user_id`` as a required keyword argument.

    This is the tenant-isolation boundary, and it is a signature choice rather
    than a convention: there is no method here that can read a project without
    being told whose it must be. The alternative -- fetch by id, then compare
    ``project.user_id`` in the service -- is one forgotten ``if`` away from
    serving one user another user's data, and that ``if`` is invisible in a
    diff. Here, an unscoped query would have to be added deliberately.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, *, user_id: uuid.UUID, name: str, description: str | None) -> Project:
        project = Project(user_id=user_id, name=name, description=description)
        self._session.add(project)
        await self._session.flush()
        return project

    async def list_for_user(self, *, user_id: uuid.UUID) -> Sequence[Project]:
        """Newest first -- matches ``ix_projects_user_id_created_at`` exactly."""
        result = await self._session.execute(
            select(Project)
            .where(Project.user_id == user_id)
            .order_by(Project.created_at.desc(), Project.id.desc())
        )
        return result.scalars().all()

    async def delete_owned(self, *, project_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        """Delete one project, scoped to its owner. True when a row went.

        Ownership comes from ``get_owned``, so this cannot reach a project
        that is not the caller's -- there is no second, unscoped lookup to
        forget. Documents, chunks, chat sessions and messages go with it:
        every foreign key in that tree is ``ON DELETE CASCADE``, so the
        database removes them and cannot leave half a project behind.
        """
        project = await self.get_owned(project_id=project_id, user_id=user_id)
        if project is None:
            return False
        await self._session.delete(project)
        return True

    async def get_owned(self, *, project_id: uuid.UUID, user_id: uuid.UUID) -> Project | None:
        """Ownership is part of the WHERE clause, not a later comparison."""
        result = await self._session.execute(
            select(Project).where(Project.id == project_id, Project.user_id == user_id)
        )
        return result.scalar_one_or_none()
