"""The documents and document_chunks tables."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal, get_args

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.config import settings
from app.db.base import Base

DocumentStatus = Literal["pending", "processing", "done", "failed"]

#: Derived from the Literal so the CHECK constraint and the type cannot drift.
DOCUMENT_STATUSES: tuple[str, ...] = get_args(DocumentStatus)

FILENAME_MAX_LENGTH = 255
STORAGE_PATH_MAX_LENGTH = 1024
ERROR_MAX_LENGTH = 4000


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )

    #: The sanitized original name, shown to the user. It is never part of a
    #: path on disk: storage_path is derived from the document id, so a
    #: crafted filename cannot escape the upload directory.
    filename: Mapped[str] = mapped_column(String(FILENAME_MAX_LENGTH), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(STORAGE_PATH_MAX_LENGTH), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)

    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    total_chunks: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    error: Mapped[str | None] = mapped_column(String(ERROR_MAX_LENGTH), nullable=True)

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
        CheckConstraint("size_bytes > 0", name="size_bytes_positive"),
        CheckConstraint(
            "status IN ('pending', 'processing', 'done', 'failed')", name="status_valid"
        ),
        Index("ix_documents_project_id_created_at", "project_id", text("created_at DESC")),
    )

    def __repr__(self) -> str:
        return f"Document(id={self.id!r}, filename={self.filename!r}, status={self.status!r})"


class DocumentChunk(Base):
    __tablename__ = "document_chunks"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
    )

    #: Denormalized from documents so retrieval can filter by project without
    #: joining -- the vector search runs with this in the WHERE clause.
    project_id: Mapped[uuid.UUID] = mapped_column(PgUUID(as_uuid=True), nullable=False)

    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)

    #: What the model answers from.
    content: Mapped[str] = mapped_column(Text, nullable=False)

    #: What was actually embedded: the enriched description for table/image
    #: chunks, the raw text otherwise. Keeping both is the point of
    #: multi-representation indexing -- you search the description and answer
    #: from the original.
    embedding_text: Mapped[str] = mapped_column(Text, nullable=False)

    content_types: Mapped[list[str]] = mapped_column(ARRAY(String(16)), nullable=False)
    has_table: Mapped[bool] = mapped_column(nullable=False, server_default=text("false"))
    has_image: Mapped[bool] = mapped_column(nullable=False, server_default=text("false"))
    page_numbers: Mapped[list[int]] = mapped_column(
        ARRAY(Integer), nullable=False, server_default=text("'{}'")
    )

    #: Named `meta` because `metadata` is reserved on a declarative class --
    #: it is the MetaData object. The column itself is still "metadata".
    meta: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, nullable=False)

    #: Dimension must match EMBEDDING_DIM in the migration, which is a literal
    #: there on purpose; a migration that reads env vars is not reproducible.
    embedding: Mapped[list[float]] = mapped_column(Vector(settings.EMBEDDING_DIM), nullable=False)

    #: The lexical leg of hybrid search, maintained by Postgres rather than by
    #: application code, so it can never drift from the row it describes.
    #: For a table or image chunk the weights are swapped: ``content`` there is
    #: a flattened table or the OCR of a chart's axis labels, while
    #: ``embedding_text`` holds the accurate description -- so the description
    #: is what keyword search should match first. Keep this expression
    #: byte-identical to the one in the migration, or autogenerate reports a
    #: spurious diff. ``deferred``: a large tsvector no Python code reads.
    search_tsv: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed(
            "CASE WHEN has_table OR has_image "
            "THEN setweight(to_tsvector('english', coalesce(embedding_text, '')), 'A') || "
            "setweight(to_tsvector('english', coalesce(content, '')), 'B') "
            "ELSE setweight(to_tsvector('english', coalesce(content, '')), 'A') || "
            "setweight(to_tsvector('english', coalesce(embedding_text, '')), 'B') END",
            persisted=True,
        ),
        nullable=False,
        deferred=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "document_id", "chunk_index", name="uq_document_chunks_document_id_chunk_index"
        ),
        Index("ix_document_chunks_project_id", "project_id"),
        Index("ix_document_chunks_document_id", "document_id"),
        Index(
            "ix_document_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_document_chunks_search_tsv", "search_tsv", postgresql_using="gin"),
    )

    def __repr__(self) -> str:
        return f"DocumentChunk(document_id={self.document_id!r}, chunk_index={self.chunk_index!r})"
