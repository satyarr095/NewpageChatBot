"""Data access for retrieval and chat. Queries only -- no business rules."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.ingestion.models import Document, DocumentChunk
from app.retrieval.models import ChatMessage, ChatSession
from app.retrieval.schemas import Candidate

#: Cached per process: the version cannot change under a running server, and
#: asking once per search would add a round-trip to every question.
_vector_version: tuple[int, int] | None = None


def _lexical_cte() -> str:
    """The lexical leg, isolated so a BM25 extension can replace just this.

    Two decisions worth stating, because both are easy to get wrong:

    ``websearch_to_tsquery`` and ``plainto_tsquery`` AND their terms together.
    On a natural question ("what was revenue in EMEA last quarter?") that
    demands every stemmed word appear in one chunk, and recall collapses to
    almost nothing. Rebuilding the query as ``a | b | c`` restores OR
    semantics, which is what a ranked lexical leg actually wants.

    ``NULLIF(..., '')`` handles a stopword-only question. Postgres 14 does
    not error on ``to_tsquery('english', '')`` -- it logs
    ``text-search query doesn't contain lexemes`` and returns an empty query,
    so the fallback to vector-only fusion would happen either way. The NULLIF
    is still worth keeping: ``to_tsquery`` is strict, so NULL short-circuits
    the whole leg, which states the intent and avoids a NOTICE on every such
    query. The behaviour under test is the fallback, not this guard.
    """
    return """
    lex AS (
        SELECT c.id,
               ROW_NUMBER() OVER (
                   ORDER BY ts_rank_cd(c.search_tsv, q.tsq, 32) DESC, c.id
               ) AS rank
        FROM document_chunks c, q
        WHERE c.project_id = :pid
          AND q.tsq IS NOT NULL
          AND c.search_tsv @@ q.tsq
        ORDER BY ts_rank_cd(c.search_tsv, q.tsq, 32) DESC, c.id
        LIMIT :lex_k
    )
    """


# S608 flags f-string SQL, and is right to in general. The only interpolation
# here is `_lexical_cte()`, a module-level function returning a fixed string
# with no caller input in it; every value -- including the query text and the
# vector -- is a bound parameter below.
_HYBRID_SQL = f"""
WITH q AS (
    SELECT to_tsquery(
        'english',
        NULLIF(
            array_to_string(
                tsvector_to_array(to_tsvector('english', :qtext)), ' | '
            ),
            ''
        )
    ) AS tsq
),
vec AS (
    SELECT c.id,
           ROW_NUMBER() OVER (ORDER BY c.embedding <=> CAST(:qvec AS vector), c.id) AS rank
    FROM document_chunks c
    WHERE c.project_id = :pid
    ORDER BY c.embedding <=> CAST(:qvec AS vector), c.id
    LIMIT :vec_k
),
{_lexical_cte()},
fused AS (
    SELECT COALESCE(vec.id, lex.id) AS id,
           COALESCE(1.0 / (:rrf_k + vec.rank), 0)
         + COALESCE(1.0 / (:rrf_k + lex.rank), 0) AS rrf,
           vec.rank AS vec_rank,
           lex.rank AS lex_rank
    FROM vec FULL OUTER JOIN lex ON vec.id = lex.id
)
SELECT c.id              AS chunk_id,
       c.document_id     AS document_id,
       d.filename        AS filename,
       c.page_numbers    AS page_numbers,
       c.content         AS content,
       c.embedding_text  AS embedding_text,
       c.metadata        AS meta,
       c.has_table       AS has_table,
       c.has_image       AS has_image,
       f.rrf             AS rrf,
       f.vec_rank        AS vec_rank,
       f.lex_rank        AS lex_rank
FROM fused f
JOIN document_chunks c ON c.id = f.id
JOIN documents d       ON d.id = c.document_id
ORDER BY f.rrf DESC, c.id
LIMIT :fusion_k
"""  # noqa: S608


class RetrievalRepository:
    """``project_id`` is a required keyword on every search method.

    It appears in the WHERE clause of *both* legs of the hybrid query. That is
    the entire tenant boundary for retrieval: a chunk belonging to another
    project can never enter the candidate set, so it can never be cited.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _vector_extension_version(self) -> tuple[int, int]:
        global _vector_version
        if _vector_version is None:
            raw = (
                await self._session.execute(
                    text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
                )
            ).scalar_one_or_none()
            parts = (raw or "0.0").split(".")
            _vector_version = (int(parts[0]), int(parts[1]) if len(parts) > 1 else 0)
        return _vector_version

    async def hybrid_search(
        self, *, project_id: uuid.UUID, query_text: str, query_vector: list[float]
    ) -> list[Candidate]:
        """Both legs plus RRF fusion in one statement, inside one transaction.

        The SET LOCALs have to be sent separately -- asyncpg refuses multiple
        statements in one prepared query -- but they share this transaction,
        so they apply to the search and expire with it.
        """
        await self._session.execute(text("SET LOCAL hnsw.ef_search = 100"))

        # Without iterative scan, a filtered HNSW search can return fewer rows
        # than requested once the project filter rejects most of the index.
        major, minor = await self._vector_extension_version()
        if (major, minor) >= (0, 8):
            await self._session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))

        rows = (
            await self._session.execute(
                text(_HYBRID_SQL),
                {
                    "pid": project_id,
                    "qtext": query_text,
                    "qvec": str(query_vector),
                    "vec_k": settings.RETRIEVAL_VECTOR_TOP_K,
                    "lex_k": settings.RETRIEVAL_LEXICAL_TOP_K,
                    "rrf_k": settings.RETRIEVAL_RRF_K,
                    "fusion_k": settings.RETRIEVAL_FUSION_TOP_K,
                },
            )
        ).mappings()

        return [
            Candidate(
                chunk_id=row["chunk_id"],
                document_id=row["document_id"],
                filename=row["filename"],
                page_numbers=list(row["page_numbers"] or []),
                content=row["content"],
                embedding_text=row["embedding_text"],
                tables_html=list((row["meta"] or {}).get("tables_html") or []),
                tables_markdown=list((row["meta"] or {}).get("tables_markdown") or []),
                has_table=row["has_table"],
                has_image=row["has_image"],
                rrf=float(row["rrf"]),
                vec_rank=row["vec_rank"],
                lex_rank=row["lex_rank"],
            )
            for row in rows
        ]

    async def get_chunk(
        self, *, project_id: uuid.UUID, chunk_id: uuid.UUID
    ) -> tuple[DocumentChunk, str] | None:
        result = await self._session.execute(
            select(DocumentChunk, Document.filename)
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(DocumentChunk.id == chunk_id, DocumentChunk.project_id == project_id)
        )
        row = result.first()
        return (row[0], row[1]) if row is not None else None

    async def has_ready_document(self, *, project_id: uuid.UUID) -> bool:
        return bool(
            await self._session.scalar(
                select(
                    select(Document.id)
                    .where(Document.project_id == project_id, Document.status == "done")
                    .exists()
                )
            )
        )


class ChatRepository:
    """Every method is scoped by the owning user, project or session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_session(
        self, *, project_id: uuid.UUID, user_id: uuid.UUID, title: str
    ) -> ChatSession:
        chat_session = ChatSession(project_id=project_id, user_id=user_id, title=title)
        self._session.add(chat_session)
        await self._session.flush()
        return chat_session

    async def get_owned_session(
        self, *, session_id: uuid.UUID, project_id: uuid.UUID, user_id: uuid.UUID
    ) -> ChatSession | None:
        return await self._session.scalar(
            select(ChatSession).where(
                ChatSession.id == session_id,
                ChatSession.project_id == project_id,
                ChatSession.user_id == user_id,
            )
        )

    async def list_sessions(
        self, *, project_id: uuid.UUID, user_id: uuid.UUID
    ) -> Sequence[ChatSession]:
        result = await self._session.execute(
            select(ChatSession)
            .where(ChatSession.project_id == project_id, ChatSession.user_id == user_id)
            .order_by(ChatSession.updated_at.desc())
        )
        return result.scalars().all()

    async def delete_session(self, *, session_id: uuid.UUID) -> None:
        await self._session.execute(delete(ChatSession).where(ChatSession.id == session_id))

    async def list_messages(self, *, session_id: uuid.UUID) -> Sequence[ChatMessage]:
        result = await self._session.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.created_at, ChatMessage.id)
        )
        return result.scalars().all()

    async def recent_messages(self, *, session_id: uuid.UUID, limit: int) -> list[ChatMessage]:
        """The newest `limit` complete messages, returned oldest first."""
        if limit <= 0:
            return []
        result = await self._session.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id, ChatMessage.status == "complete")
            .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
            .limit(limit)
        )
        return list(reversed(result.scalars().all()))

    async def add_message(
        self,
        *,
        session_id: uuid.UUID,
        role: str,
        content: str,
        standalone_query: str | None = None,
        sources: list[dict[str, Any]] | None = None,
        status: str = "complete",
    ) -> ChatMessage:
        message = ChatMessage(
            session_id=session_id,
            role=role,
            content=content,
            standalone_query=standalone_query,
            sources=sources or [],
            status=status,
        )
        self._session.add(message)
        await self._session.flush()
        return message

    async def set_standalone_query(self, *, message_id: uuid.UUID, query: str) -> None:
        await self._session.execute(
            update(ChatMessage).where(ChatMessage.id == message_id).values(standalone_query=query)
        )

    async def touch_session(self, *, session_id: uuid.UUID) -> None:
        await self._session.execute(
            update(ChatSession).where(ChatSession.id == session_id).values(updated_at=func.now())
        )
