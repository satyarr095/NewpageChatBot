"""Data access for documents and chunks. Queries only -- no business rules."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.models import Document, DocumentChunk

if TYPE_CHECKING:
    from sqlalchemy.engine import CursorResult


class DocumentRepository:
    """``project_id`` is a required keyword on every owner-scoped method.

    Same reasoning as ProjectRepository: tenant isolation is enforced by the
    signature, so an unscoped query has to be written deliberately rather than
    arrived at by forgetting a comparison.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        *,
        project_id: uuid.UUID,
        document_id: uuid.UUID,
        filename: str,
        storage_path: str,
        size_bytes: int,
    ) -> Document:
        document = Document(
            id=document_id,
            project_id=project_id,
            filename=filename,
            storage_path=storage_path,
            size_bytes=size_bytes,
            status="pending",
        )
        self._session.add(document)
        await self._session.flush()
        return document

    async def list_for_project(self, *, project_id: uuid.UUID) -> Sequence[Document]:
        result = await self._session.execute(
            select(Document)
            .where(Document.project_id == project_id)
            .order_by(Document.created_at.desc(), Document.id.desc())
        )
        return result.scalars().all()

    async def get_owned(self, *, document_id: uuid.UUID, project_id: uuid.UUID) -> Document | None:
        result = await self._session.execute(
            select(Document).where(Document.id == document_id, Document.project_id == project_id)
        )
        return result.scalar_one_or_none()

    async def get(self, *, document_id: uuid.UUID) -> Document | None:
        """Unscoped by design: only the background worker uses it, with an id
        it was handed after the ownership check at upload time."""
        return await self._session.get(Document, document_id)

    async def set_status(
        self,
        *,
        document_id: uuid.UUID,
        status: str,
        total_chunks: int | None = None,
        error: str | None = None,
    ) -> None:
        values: dict[str, Any] = {"status": status, "error": error}
        if total_chunks is not None:
            values["total_chunks"] = total_chunks
        await self._session.execute(
            update(Document).where(Document.id == document_id).values(**values)
        )

    async def mark_interrupted(self) -> int:
        """Fail anything left mid-flight by a restart.

        A background task does not survive the process, so a row left in
        pending/processing would otherwise sit there forever claiming to be
        working.
        """
        result = await self._session.execute(
            update(Document)
            .where(Document.status.in_(("pending", "processing")))
            .values(status="failed", error="Interrupted by server restart")
        )
        return cast("CursorResult[Any]", result).rowcount or 0

    async def replace_chunks(
        self, *, document_id: uuid.UUID, project_id: uuid.UUID, rows: list[dict[str, Any]]
    ) -> None:
        """Delete then insert, in one transaction, so a re-run is idempotent
        rather than doubling every chunk."""
        await self._session.execute(
            delete(DocumentChunk).where(DocumentChunk.document_id == document_id)
        )
        if not rows:
            return
        self._session.add_all(
            [DocumentChunk(document_id=document_id, project_id=project_id, **row) for row in rows]
        )
