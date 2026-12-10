"""Ingestion orchestration: one document at a time, each independent."""

from __future__ import annotations

import uuid

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.ingestion import chunker, embedder, enricher, parser, separator, storage
from app.ingestion.errors import NoFilesProvided, NotAPdf, TooManyFiles
from app.ingestion.models import ERROR_MAX_LENGTH, Document
from app.ingestion.repository import DocumentRepository
from app.ingestion.schemas import ChunkParts, PreparedChunk

log = structlog.get_logger(__name__)


#: A PDF always begins with these five bytes. The client controls the
#: extension and the declared content type, so neither is evidence of anything.
PDF_MAGIC = b"%PDF-"


class IngestionService:
    """Request-scoped operations. The background pipeline is run_ingestion()."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._documents = DocumentRepository(session)

    async def list_for_project(self, *, project_id: uuid.UUID) -> list[Document]:
        return list(await self._documents.list_for_project(project_id=project_id))

    async def create_from_uploads(
        self, *, project_id: uuid.UUID, uploads: list[tuple[str, bytes]]
    ) -> list[Document]:
        """Validate, persist to disk, then insert one pending row per file.

        The caller has already proved the project belongs to the user, and has
        already enforced the size ceiling while streaming. What is left is the
        content check, which has to happen on the bytes themselves.
        """
        if not uploads:
            raise NoFilesProvided
        if len(uploads) > settings.INGEST_MAX_FILES:
            raise TooManyFiles(limit=settings.INGEST_MAX_FILES, received=len(uploads))

        for filename, data in uploads:
            if not data.startswith(PDF_MAGIC):
                raise NotAPdf(filename=storage.sanitize_filename(filename))

        documents: list[Document] = []
        for filename, data in uploads:
            document_id = uuid.uuid4()
            # The path is built from UUIDs only; the client's name is kept for
            # display and never becomes a path component.
            relative = storage.write_document(project_id, document_id, data)
            documents.append(
                await self._documents.create(
                    project_id=project_id,
                    document_id=document_id,
                    filename=storage.sanitize_filename(filename),
                    storage_path=relative,
                    size_bytes=len(data),
                )
            )
        await self._session.commit()
        return documents


async def run_ingestion(
    sessionmaker: async_sessionmaker[AsyncSession], document_ids: list[uuid.UUID]
) -> None:
    """Process each document in its own transaction, in a fresh session.

    The request session is closed once the response is sent, so a background
    task must never borrow it -- doing so fails only under real traffic, which
    is the worst time to discover it. Each document is isolated so one bad PDF
    cannot take the rest of a batch down with it.
    """
    client = enricher.build_client()
    for document_id in document_ids:
        async with sessionmaker() as session:
            try:
                await _ingest_one(session, document_id, client)
            except Exception as exc:
                log.exception("ingestion_failed", document_id=str(document_id))
                await _fail(session, document_id, exc)


async def _ingest_one(session: AsyncSession, document_id: uuid.UUID, client: object) -> None:
    documents = DocumentRepository(session)
    document = await documents.get(document_id=document_id)
    if document is None:
        return

    await documents.set_status(document_id=document_id, status="processing")
    await session.commit()

    path = storage.upload_root() / document.storage_path
    elements = await parser.parse_pdf(str(path))
    chunks = chunker.chunk_elements(elements)

    parts_list: list[ChunkParts] = [separator.separate(chunk) for chunk in chunks]

    prepared: list[PreparedChunk] = []
    for index, parts in enumerate(parts_list):
        image_paths = storage.write_chunk_images(
            project_id=document.project_id,
            document_id=document_id,
            chunk_index=index,
            images=[(image.data, image.mime_type) for image in parts.images],
        )
        prepared.append(
            PreparedChunk(
                chunk_index=index,
                parts=parts,
                image_paths=image_paths,
                embedding_text="",
            )
        )

    enrichments = await enricher.enrich_all(client, parts_list)  # type: ignore[arg-type]
    for item, enrichment in zip(prepared, enrichments, strict=True):
        item.embedding_text = enrichment.description
        item.tables_markdown = enrichment.markdown_tables

    embeddings = embedder.build_embeddings()
    vectors = await embedder.embed_texts(embeddings, [item.embedding_text for item in prepared])

    rows = [
        {
            "chunk_index": item.chunk_index,
            "content": item.parts.text,
            "embedding_text": item.embedding_text,
            "content_types": item.parts.content_types,
            "has_table": item.parts.has_table,
            "has_image": item.parts.has_image,
            "page_numbers": item.parts.page_numbers,
            "meta": {
                "filename": document.filename,
                "element_types": item.parts.element_types,
                "tables_html": item.parts.tables_html,
                "tables_markdown": item.tables_markdown,
                "image_paths": item.image_paths,
                "image_pages": [
                    image.page_number for image in item.parts.images if image.page_number
                ],
            },
            "embedding": vector,
        }
        for item, vector in zip(prepared, vectors, strict=True)
    ]

    await documents.replace_chunks(
        document_id=document_id, project_id=document.project_id, rows=rows
    )
    await documents.set_status(
        document_id=document_id, status="done", total_chunks=len(rows), error=None
    )
    await session.commit()
    log.info("ingestion_done", document_id=str(document_id), chunks=len(rows))


async def _fail(session: AsyncSession, document_id: uuid.UUID, exc: Exception) -> None:
    """Record the failure on the row; never let this raise into the task."""
    try:
        await session.rollback()
        await DocumentRepository(session).set_status(
            document_id=document_id,
            status="failed",
            error=str(exc)[:ERROR_MAX_LENGTH],
        )
        await session.commit()
    except Exception:
        log.exception("ingestion_status_write_failed", document_id=str(document_id))
