"""Chat session and message tables."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal, get_args

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

MessageRole = Literal["user", "assistant"]
MessageStatus = Literal["complete", "partial", "error"]

MESSAGE_ROLES = get_args(MessageRole)
MESSAGE_STATUSES = get_args(MessageStatus)

TITLE_MAX_LENGTH = 200
#: How much of the first question becomes the session title.
TITLE_SOURCE_CHARS = 80


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    #: Carried on the session as well as the project so an owner check never
    #: needs a join -- the same reasoning as project_id on document_chunks.
    user_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )

    #: The first question, trimmed. Deliberately not model-generated: a title
    #: is not worth an API call, a wait, or a failure mode.
    title: Mapped[str] = mapped_column(String(TITLE_MAX_LENGTH), nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index(
            "ix_chat_sessions_project_id_user_id_updated_at",
            "project_id",
            "user_id",
            text("updated_at DESC"),
        ),
    )

    def __repr__(self) -> str:
        return f"ChatSession(id={self.id!r}, title={self.title!r})"


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False
    )

    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)

    #: The condensed, self-contained query actually sent to retrieval. Kept on
    #: the user row because it is the single most useful thing to look at when
    #: an answer is wrong: it shows whether the question or the search failed.
    standalone_query: Mapped[str | None] = mapped_column(Text, nullable=True)

    #: Assistant rows only. Shape is fixed by the transport contract so the
    #: same object serves the socket frame, this column and the REST reply.
    sources: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )

    #: `partial` means the user stopped the stream or the socket dropped; the
    #: text generated so far is kept rather than discarded.
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'complete'")
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')", name="role_valid"),
        CheckConstraint("status IN ('complete', 'partial', 'error')", name="status_valid"),
        Index("ix_chat_messages_session_id_created_at", "session_id", "created_at"),
    )

    def __repr__(self) -> str:
        return f"ChatMessage(id={self.id!r}, role={self.role!r}, status={self.status!r})"
