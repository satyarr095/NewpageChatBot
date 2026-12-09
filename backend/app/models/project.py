"""The projects table -- the first user-owned resource."""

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
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

#: Kept in one place so the schema layer and the column definition cannot drift
#: apart. A mismatch would mean Pydantic accepts a value the database rejects,
#: turning a 422 into a 500.
NAME_MAX_LENGTH = 120
DESCRIPTION_MAX_LENGTH = 2000


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )

    #: The ownership edge, and the only thing standing between one user's
    #: projects and another's. Every query filters on it; see
    #: ``ProjectRepository``, where it is a required keyword argument so that
    #: writing an unscoped query takes deliberate effort.
    #:
    #: ON DELETE CASCADE: a deleted user must not leave orphaned rows pointing
    #: at a vanished id. Deletion is not exposed yet, but the constraint is
    #: cheaper to add now than to backfill against a populated table.
    user_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    #: Stored already trimmed by the schema layer. The CHECK below is the
    #: backstop: it makes a blank name impossible even if a future code path
    #: writes to this table without going through ``ProjectCreate``.
    name: Mapped[str] = mapped_column(String(NAME_MAX_LENGTH), nullable=False)

    #: Optional. The schema layer collapses "" to NULL so the column holds one
    #: representation of "no description" rather than two.
    description: Mapped[str | None] = mapped_column(String(DESCRIPTION_MAX_LENGTH), nullable=True)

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
        CheckConstraint("length(btrim(name)) > 0", name="name_not_blank"),
        #: Composite and in this order: the list query is
        #: ``WHERE user_id = ? ORDER BY created_at DESC``, which this satisfies
        #: as an index scan. A plain index on user_id alone would still need a
        #: sort for every dashboard load.
        Index("ix_projects_user_id_created_at", "user_id", text("created_at DESC")),
    )

    def __repr__(self) -> str:
        return f"Project(id={self.id!r}, user_id={self.user_id!r}, name={self.name!r})"
