"""Shared FastAPI dependencies."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import InvalidToken
from app.ingestion.service import IngestionService
from app.models.user import User
from app.retrieval.service import ChatService
from app.services.auth import AuthService
from app.services.project import ProjectService

#: auto_error=False so a missing header raises our own InvalidToken through the
#: shared error envelope, rather than FastAPI's differently-shaped 403.
_bearer = HTTPBearer(auto_error=False)


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    maker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with maker() as session:
        yield session


DbSession = Annotated[AsyncSession, Depends(get_db)]


async def get_auth_service(session: DbSession) -> AuthService:
    return AuthService(session)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


async def get_project_service(session: DbSession) -> ProjectService:
    return ProjectService(session)


ProjectServiceDep = Annotated[ProjectService, Depends(get_project_service)]


async def get_document_service(session: DbSession) -> IngestionService:
    return IngestionService(session)


DocumentServiceDep = Annotated[IngestionService, Depends(get_document_service)]


async def get_chat_service(session: DbSession) -> ChatService:
    return ChatService(session)


ChatServiceDep = Annotated[ChatService, Depends(get_chat_service)]


async def resolve_user_from_access_token(token: str, session: AsyncSession) -> User:
    """The one place an access token becomes a user.

    WebSockets never run HTTP dependencies, so without a shared function the
    socket would need its own copy of this -- and a copy is exactly where a
    check like the `typ` claim or the is_active test quietly goes missing.
    """
    if not token:
        raise InvalidToken
    return await AuthService(session).user_from_access_token(token)


async def get_current_user(
    session: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    """HTTP's entry to the same resolver the WebSocket uses."""
    if credentials is None or not credentials.credentials:
        raise InvalidToken
    if credentials.scheme.lower() != "bearer":
        raise InvalidToken
    return await resolve_user_from_access_token(credentials.credentials, session)


__all__ = [
    "AuthServiceDep",
    "ChatServiceDep",
    "CurrentUser",
    "DbSession",
    "DocumentServiceDep",
    "ProjectServiceDep",
    "get_current_user",
    "get_db",
    "resolve_user_from_access_token",
]


CurrentUser = Annotated[User, Depends(get_current_user)]
