"""The users table."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    SmallInteger,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class User(Base):
    __tablename__ = "users"

    #: UUID rather than a serial integer: the id appears in the JWT `sub` and
    #: in URLs, where a sequential integer would leak the user count and invite
    #: enumeration. gen_random_uuid() is built into Postgres 13+, so no
    #: pgcrypto extension is needed.
    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )

    #: Stored already normalized (NFKC, trimmed, lowercased) by the schema
    #: layer, with a plain unique index. Chosen over `citext` (needs an
    #: extension, frozen upstream, surprising collation behavior) and over a
    #: functional `UNIQUE INDEX ON (lower(email))` -- the latter silently
    #: misses the index if any query forgets `lower()`, and one forgotten call
    #: means a duplicate account. The CHECK below turns a bug in the Python
    #: normalization into a database error instead of a shadow account.
    email: Mapped[str] = mapped_column(String(320), nullable=False)

    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)

    #: Which pepper produced `password_hash`. Rotating the pepper invalidates
    #: every stored password, so this column is the hook that lets a future
    #: rotation re-pepper lazily on next successful login instead of forcing a
    #: reset for everyone at once.
    password_pepper_version: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("1")
    )

    #: Soft disable. Login and /me both check it, so revoking access does not
    #: require deleting the row and losing the audit trail.
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))

    #: Reserved. There is no email-verification flow in phase 1 and NOTHING
    #: gates on this column -- it exists so adding verification later is not a
    #: migration against a populated table. Do not assume it means anything.
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))

    failed_login_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    #: Soft, short lockout. Permanent lockout would be a denial-of-service
    #: against any user whose email an attacker knows.
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    __table_args__ = (
        Index("uq_users_email", "email", unique=True),
        CheckConstraint("email = lower(email)", name="email_is_lowercase"),
        CheckConstraint("position('@' in email) > 1", name="email_has_at"),
        CheckConstraint("failed_login_count >= 0", name="failed_login_count_nonneg"),
    )

    def __repr__(self) -> str:
        # Deliberately excludes password_hash: reprs end up in logs.
        return f"<User id={self.id} email={self.email!r}>"
