"""Refresh-token sessions, supporting rotation and reuse detection."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import INET
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

#: Reasons a session row may be revoked. A VARCHAR + CHECK rather than a
#: Postgres ENUM: adding a value to an ENUM requires ALTER TYPE, which is
#: awkward inside a migration transaction, whereas a CHECK is trivial to alter.
REVOKE_REASONS = (
    "rotated",
    "logout",
    "logout_all",
    "reuse_detected",
    "user_disabled",
)


class UserSession(Base):
    __tablename__ = "user_sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    #: Only a keyed digest of the refresh token is ever stored, never the token
    #: itself, so a database leak yields no usable sessions.
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    #: Groups one rotation chain. Reuse detection revokes the whole family in a
    #: single UPDATE, which is the standard OAuth 2.1 response to a replayed
    #: refresh token: either the attacker or the legitimate client replays a
    #: rotated token, proving the chain is compromised.
    family_id: Mapped[uuid.UUID] = mapped_column(PgUUID(as_uuid=True), nullable=False)
    #: Preserves the chain for forensics -- which rotation was replayed.
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("user_sessions.id", ondelete="SET NULL")
    )

    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_reason: Mapped[str | None] = mapped_column(String(32))

    #: Audit trail. Note this is PII: see the README for the retention note.
    user_agent: Mapped[str | None] = mapped_column(String(512))
    ip_address: Mapped[str | None] = mapped_column(INET)

    __table_args__ = (
        Index("uq_user_sessions_token_hash", "token_hash", unique=True),
        Index("ix_user_sessions_user_id_expires_at", "user_id", "expires_at"),
        Index("ix_user_sessions_family_id", "family_id"),
        Index(
            "ix_user_sessions_active",
            "user_id",
            postgresql_where=text("revoked_at IS NULL"),
        ),
        CheckConstraint("expires_at > issued_at", name="expiry_after_issue"),
        CheckConstraint(
            "revoked_reason IS NULL OR revoked_reason IN "
            "('rotated','logout','logout_all','reuse_detected','user_disabled')",
            name="revoked_reason_valid",
        ),
    )

    def __repr__(self) -> str:
        revoked = self.revoked_at is not None
        return f"<UserSession id={self.id} user_id={self.user_id} revoked={revoked}>"
