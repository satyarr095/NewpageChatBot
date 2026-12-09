"""Domain errors for retrieval and chat."""

from __future__ import annotations

from fastapi import status

from app.core.errors import AppError


class ChatUnavailable(AppError):
    """No API key configured, so no answer can be generated.

    Separate from a generic 500 so the transport can send a `chat_unavailable`
    frame and the UI can explain the cause instead of showing a crash.
    """

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "chat_unavailable"
    message = "Chat is not configured. Set OPENAI_API_KEY to enable answers."


class ChatSessionNotFound(AppError):
    """404 rather than 403 for a session owned by someone else.

    Same anti-enumeration reasoning as ProjectNotFound: distinguishing "exists
    but is not yours" from "does not exist" turns the endpoint into an oracle
    for session ids.
    """

    status_code = status.HTTP_404_NOT_FOUND
    code = "session_not_found"
    message = "Chat session not found."


class ChunkNotFound(AppError):
    status_code = status.HTTP_404_NOT_FOUND
    code = "chunk_not_found"
    message = "Source not found."


class InvalidQuestion(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "invalid_question"
    message = "The question is empty or too long."
