"""Project endpoints. HTTP concerns only."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request, status

from app.api.deps import CurrentUser, ProjectServiceDep
from app.core.config import settings
from app.core.rate_limit import limiter
from app.schemas.project import ProjectCreate, ProjectRead

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post(
    "",
    response_model=ProjectRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a project",
)
@limiter.limit(settings.RATE_LIMIT_PROJECT_CREATE)
async def create_project(
    request: Request,
    body: ProjectCreate,
    user: CurrentUser,
    service: ProjectServiceDep,
) -> ProjectRead:
    """The owner comes from ``user.id`` -- the access token -- not the body."""
    project = await service.create(user_id=user.id, name=body.name, description=body.description)
    return ProjectRead.model_validate(project)


@router.get("", response_model=list[ProjectRead], summary="List your projects")
async def list_projects(user: CurrentUser, service: ProjectServiceDep) -> list[ProjectRead]:
    projects = await service.list_for_user(user_id=user.id)
    return [ProjectRead.model_validate(p) for p in projects]


@router.get("/{project_id}", response_model=ProjectRead, summary="Get one project")
async def get_project(
    project_id: uuid.UUID, user: CurrentUser, service: ProjectServiceDep
) -> ProjectRead:
    """404 for both "missing" and "someone else's" -- see ProjectNotFound."""
    project = await service.get_for_user(project_id=project_id, user_id=user.id)
    return ProjectRead.model_validate(project)


@router.delete(
    "/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a project and everything in it",
)
async def delete_project(
    project_id: uuid.UUID, user: CurrentUser, service: ProjectServiceDep
) -> None:
    """Permanent, and takes the project's documents, chunks and chats with it.

    404 for both "missing" and "someone else's" -- see ProjectNotFound.
    """
    await service.delete_for_user(project_id=project_id, user_id=user.id)
