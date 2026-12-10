"""Chat REST endpoints. HTTP concerns only."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, status

from app.api.deps import ChatServiceDep, CurrentUser, ProjectServiceDep
from app.retrieval.schemas import ChatMessageRead, ChatSessionRead, ChunkRead

router = APIRouter(prefix="/projects/{project_id}", tags=["chat"])


@router.get("/chat/sessions", response_model=list[ChatSessionRead])
async def list_sessions(
    project_id: uuid.UUID,
    user: CurrentUser,
    projects: ProjectServiceDep,
    chat: ChatServiceDep,
) -> list[ChatSessionRead]:
    await projects.get_for_user(project_id=project_id, user_id=user.id)
    rows = await chat.list_sessions(project_id=project_id, user_id=user.id)
    return [ChatSessionRead.model_validate(row) for row in rows]


@router.get("/chat/sessions/{session_id}/messages", response_model=list[ChatMessageRead])
async def list_messages(
    project_id: uuid.UUID,
    session_id: uuid.UUID,
    user: CurrentUser,
    projects: ProjectServiceDep,
    chat: ChatServiceDep,
) -> list[ChatMessageRead]:
    await projects.get_for_user(project_id=project_id, user_id=user.id)
    rows = await chat.list_messages(session_id=session_id, project_id=project_id, user_id=user.id)
    return [ChatMessageRead.model_validate(row) for row in rows]


@router.delete("/chat/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session(
    project_id: uuid.UUID,
    session_id: uuid.UUID,
    user: CurrentUser,
    projects: ProjectServiceDep,
    chat: ChatServiceDep,
) -> None:
    await projects.get_for_user(project_id=project_id, user_id=user.id)
    await chat.delete_session(session_id=session_id, project_id=project_id, user_id=user.id)


@router.get("/chunks/{chunk_id}", response_model=ChunkRead)
async def get_chunk(
    project_id: uuid.UUID,
    chunk_id: uuid.UUID,
    user: CurrentUser,
    projects: ProjectServiceDep,
    chat: ChatServiceDep,
) -> ChunkRead:
    """The source drawer. ChunkRead carries no storage_path or image_paths."""
    await projects.get_for_user(project_id=project_id, user_id=user.id)
    return await chat.get_chunk(project_id=project_id, chunk_id=chunk_id)
