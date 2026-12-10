"""Chat WebSocket transport.

A socket bypasses every HTTP dependency, so everything HTTP gets for free --
CORS, bearer parsing, the error envelope -- has to be done explicitly here.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections import deque
from typing import Any

import structlog
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import resolve_user_from_access_token
from app.core import security
from app.core.config import settings
from app.core.errors import AppError
from app.retrieval.errors import ChatUnavailable, InvalidQuestion
from app.retrieval.schemas import (
    AnswerDone,
    SessionStarted,
    SourcesReady,
    StageChanged,
    TokenDelta,
)
from app.retrieval.service import ChatService
from app.services.project import ProjectService

log = structlog.get_logger(__name__)

router = APIRouter(tags=["chat"])

# Close codes. 4xxx is the application-defined range; the reason string is
# deliberately left empty so a probe learns nothing from it.
CLOSE_FORBIDDEN_ORIGIN = 4403
CLOSE_AUTH_TIMEOUT = 4408
CLOSE_UNAUTHORIZED = 4401
CLOSE_NOT_FOUND = 4404


class _RateWindow:
    """A sliding window per connection.

    Per connection, not per user: this is a guard on one socket's behaviour,
    and it dies with the socket.
    """

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._hits: deque[float] = deque()

    def allow(self) -> bool:
        now = time.monotonic()
        while self._hits and now - self._hits[0] > 60.0:
            self._hits.popleft()
        if len(self._hits) >= self._limit:
            return False
        self._hits.append(now)
        return True


def _origin_allowed(websocket: WebSocket) -> bool:
    """CORS middleware does not run for WebSockets.

    Without this check any page on the internet could open a socket to this
    endpoint from a visitor's browser.
    """
    origin = websocket.headers.get("origin")
    return origin is not None and origin in settings.CORS_ORIGINS


async def _send(websocket: WebSocket, payload: dict[str, Any]) -> None:
    await websocket.send_json(payload)


async def _error(websocket: WebSocket, code: str, message: str, request_id: str | None) -> None:
    """An error ends the request, not the connection: the user can ask again."""
    body: dict[str, Any] = {"type": "error", "code": code, "message": message}
    if request_id is not None:
        body["request_id"] = request_id
    await _send(websocket, body)


@router.websocket("/projects/{project_id}/chat/ws")
async def chat_ws(websocket: WebSocket, project_id: uuid.UUID) -> None:
    if not _origin_allowed(websocket):
        await websocket.close(code=CLOSE_FORBIDDEN_ORIGIN)
        return

    await websocket.accept()

    # The token travels in the first frame, never in the URL: query strings
    # end up in access logs, proxies and browser history.
    try:
        first = await asyncio.wait_for(
            websocket.receive_json(), timeout=settings.CHAT_WS_AUTH_TIMEOUT_SECONDS
        )
    except (TimeoutError, WebSocketDisconnect, ValueError):
        await websocket.close(code=CLOSE_AUTH_TIMEOUT)
        return

    if not isinstance(first, dict) or first.get("type") != "auth":
        await websocket.close(code=CLOSE_AUTH_TIMEOUT)
        return

    token = first.get("token")
    if not isinstance(token, str):
        await websocket.close(code=CLOSE_UNAUTHORIZED)
        return

    maker: async_sessionmaker[AsyncSession] = websocket.app.state.sessionmaker

    try:
        async with maker() as session:
            user = await resolve_user_from_access_token(token, session)
            # Kept so a long-lived socket cannot outlive the credential that
            # opened it: checked again before every ask.
            expires_at = float(security.decode_token(token, expected_type="access")["exp"])
    except AppError:
        await websocket.close(code=CLOSE_UNAUTHORIZED)
        return

    try:
        async with maker() as session:
            await ProjectService(session).get_for_user(project_id=project_id, user_id=user.id)
    except AppError:
        # Same code for "not yours" and "does not exist".
        await websocket.close(code=CLOSE_NOT_FOUND)
        return

    await _send(websocket, {"type": "ready"})

    window = _RateWindow(settings.CHAT_RATE_LIMIT_PER_MINUTE)
    in_flight: asyncio.Task[None] | None = None
    current_request: str | None = None

    async def run_ask(request_id: str, session_id: uuid.UUID | None, content: str) -> None:
        """Each ask gets its own session: the one that opened the socket would
        be held for the life of the connection."""
        try:
            async with maker() as session:
                service = ChatService(session)
                async for event in service.ask(
                    project_id=project_id,
                    user_id=user.id,
                    session_id=session_id,
                    question=content,
                ):
                    await _emit(websocket, event, request_id)
        except asyncio.CancelledError:
            # The service has already persisted the partial answer.
            await _send(
                websocket,
                {"type": "done", "request_id": request_id, "status": "partial", "cited": []},
            )
            raise
        except AppError as exc:
            await _error(websocket, exc.code, exc.message, request_id)
        except Exception as exc:
            log.exception("chat_ask_failed", error=str(exc)[:200])
            await _error(websocket, "chat_failed", "The answer could not be generated.", request_id)

    try:
        while True:
            frame = await websocket.receive_json()
            if not isinstance(frame, dict):
                continue

            kind = frame.get("type")
            request_id = frame.get("request_id")
            request_id = request_id if isinstance(request_id, str) else None

            if kind == "cancel":
                if in_flight is not None and not in_flight.done():
                    if request_id is None or request_id == current_request:
                        in_flight.cancel()
                continue

            if kind != "ask":
                continue

            if time.time() >= expires_at:
                await websocket.close(code=CLOSE_UNAUTHORIZED)
                return

            if in_flight is not None and not in_flight.done():
                await _error(
                    websocket, "busy", "Wait for the current answer to finish.", request_id
                )
                continue

            if not window.allow():
                await _error(
                    websocket, "rate_limited", "Too many questions. Slow down.", request_id
                )
                continue

            content = frame.get("content")
            if not isinstance(content, str) or not content.strip():
                await _error(websocket, "invalid_question", InvalidQuestion.message, request_id)
                continue
            if len(content) > settings.CHAT_MAX_QUESTION_CHARS:
                await _error(websocket, "invalid_question", InvalidQuestion.message, request_id)
                continue

            if settings.OPENAI_API_KEY is None:
                await _error(websocket, ChatUnavailable.code, ChatUnavailable.message, request_id)
                continue

            raw_session = frame.get("session_id")
            try:
                session_id = uuid.UUID(raw_session) if raw_session else None
            except (ValueError, TypeError):
                await _error(websocket, "session_not_found", "Chat session not found.", request_id)
                continue

            current_request = request_id or str(uuid.uuid4())
            # The receive loop keeps running, so cancel frames arrive while
            # the answer is still streaming.
            in_flight = asyncio.create_task(run_ask(current_request, session_id, content))
    except WebSocketDisconnect:
        if in_flight is not None and not in_flight.done():
            in_flight.cancel()


async def _emit(websocket: WebSocket, event: object, request_id: str) -> None:
    if isinstance(event, SessionStarted):
        await _send(
            websocket,
            {
                "type": "session",
                "request_id": request_id,
                "session_id": str(event.session_id),
                "title": event.title,
            },
        )
    elif isinstance(event, StageChanged):
        await _send(websocket, {"type": "status", "request_id": request_id, "stage": event.stage})
    elif isinstance(event, SourcesReady):
        await _send(
            websocket,
            {
                "type": "sources",
                "request_id": request_id,
                "sources": [s.model_dump(mode="json") for s in event.sources],
            },
        )
    elif isinstance(event, TokenDelta):
        await _send(websocket, {"type": "token", "request_id": request_id, "delta": event.delta})
    elif isinstance(event, AnswerDone):
        await _send(
            websocket,
            {
                "type": "done",
                "request_id": request_id,
                "message_id": str(event.message_id),
                "status": event.status,
                "cited": event.cited,
            },
        )
