"""Orchestration for one question, stage by stage."""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator, Sequence

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.retrieval import condenser, context, generator, history, reranker, retriever
from app.retrieval.errors import ChatSessionNotFound, ChunkNotFound, InvalidQuestion
from app.retrieval.models import TITLE_SOURCE_CHARS, ChatMessage, ChatSession
from app.retrieval.repository import ChatRepository, RetrievalRepository
from app.retrieval.schemas import (
    AnswerDone,
    AskEvent,
    BuiltContext,
    ChunkRead,
    SessionStarted,
    SourcesReady,
    StageChanged,
    TokenDelta,
)

log = structlog.get_logger(__name__)


def make_title(question: str) -> str:
    """The first question, trimmed. No model call: a title is not worth a
    round-trip, a cost, or another thing that can fail."""
    collapsed = " ".join(question.split())
    if len(collapsed) <= TITLE_SOURCE_CHARS:
        return collapsed or "New chat"
    return collapsed[:TITLE_SOURCE_CHARS].rstrip() + "…"


class ChatService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._chat = ChatRepository(session)
        self._retrieval = RetrievalRepository(session)

    # -- reads ---------------------------------------------------------------

    async def list_sessions(
        self, *, project_id: uuid.UUID, user_id: uuid.UUID
    ) -> Sequence[ChatSession]:
        return await self._chat.list_sessions(project_id=project_id, user_id=user_id)

    async def _owned_session(
        self, *, session_id: uuid.UUID, project_id: uuid.UUID, user_id: uuid.UUID
    ) -> ChatSession:
        found = await self._chat.get_owned_session(
            session_id=session_id, project_id=project_id, user_id=user_id
        )
        if found is None:
            raise ChatSessionNotFound
        return found

    async def list_messages(
        self, *, session_id: uuid.UUID, project_id: uuid.UUID, user_id: uuid.UUID
    ) -> Sequence[ChatMessage]:
        await self._owned_session(session_id=session_id, project_id=project_id, user_id=user_id)
        return await self._chat.list_messages(session_id=session_id)

    async def delete_session(
        self, *, session_id: uuid.UUID, project_id: uuid.UUID, user_id: uuid.UUID
    ) -> None:
        await self._owned_session(session_id=session_id, project_id=project_id, user_id=user_id)
        await self._chat.delete_session(session_id=session_id)
        await self._session.commit()

    async def get_chunk(self, *, project_id: uuid.UUID, chunk_id: uuid.UUID) -> ChunkRead:
        found = await self._retrieval.get_chunk(project_id=project_id, chunk_id=chunk_id)
        if found is None:
            raise ChunkNotFound
        chunk, filename = found
        return ChunkRead(
            chunk_id=chunk.id,
            filename=filename,
            page_numbers=list(chunk.page_numbers or []),
            content=chunk.content,
            tables_html=list((chunk.meta or {}).get("tables_html") or []),
            tables_markdown=list((chunk.meta or {}).get("tables_markdown") or []),
        )

    async def has_ready_document(self, *, project_id: uuid.UUID) -> bool:
        return await self._retrieval.has_ready_document(project_id=project_id)

    # -- the ask -------------------------------------------------------------

    async def ask(
        self,
        *,
        project_id: uuid.UUID,
        user_id: uuid.UUID,
        session_id: uuid.UUID | None,
        question: str,
    ) -> AsyncIterator[AskEvent]:
        """Run stages 0 and A-H, yielding as each becomes available.

        The user's question is persisted before any model call, so a failure
        anywhere downstream still leaves a record of what was asked.
        """
        text = question.strip()
        if not text or len(text) > settings.CHAT_MAX_QUESTION_CHARS:
            raise InvalidQuestion

        timings: dict[str, int] = {}
        started = time.perf_counter()

        def mark(stage: str) -> None:
            timings[stage] = int((time.perf_counter() - started) * 1000)

        # STAGE 0 -- persist the question.
        if session_id is None:
            chat_session = await self._chat.create_session(
                project_id=project_id, user_id=user_id, title=make_title(text)
            )
            yield SessionStarted(session_id=chat_session.id, title=chat_session.title)
        else:
            chat_session = await self._owned_session(
                session_id=session_id, project_id=project_id, user_id=user_id
            )

        prior = await self._chat.recent_messages(
            session_id=chat_session.id, limit=settings.CHAT_HISTORY_TURNS
        )
        user_message = await self._chat.add_message(
            session_id=chat_session.id, role="user", content=text
        )
        await self._session.commit()

        # STAGE A/B -- history, then condense.
        yield StageChanged(stage="condensing")
        window = history.build_history(list(prior))
        standalone = await condenser.condense(text, window)
        mark("condense_ms")
        if standalone != text:
            await self._chat.set_standalone_query(message_id=user_message.id, query=standalone)
            await self._session.commit()

        # STAGE C/D -- embed and search.
        yield StageChanged(stage="searching")
        candidates = await retriever.retrieve(
            self._session, project_id=project_id, standalone_query=standalone
        )
        mark("search_ms")
        vec_hits = sum(1 for c in candidates if c.vec_rank is not None)
        lex_hits = sum(1 for c in candidates if c.lex_rank is not None)

        # STAGE E -- rerank.
        yield StageChanged(stage="reranking")
        ranked = await reranker.rerank(standalone, candidates)
        mark("rerank_ms")

        # STAGE F -- context.
        built = context.build_context(ranked)
        yield SourcesReady(sources=built.sources)

        # STAGE G -- generate.
        yield StageChanged(stage="generating")
        messages = generator.build_messages(
            prompt_block=built.prompt_block, history=window, question=text
        )

        parts: list[str] = []
        status = "complete"
        try:
            async for delta in generator.stream_answer(messages):
                parts.append(delta)
                yield TokenDelta(delta=delta)
        except BaseException:
            # Covers cancellation (the user pressed Stop, or the socket went
            # away) as well as provider failures. Whatever arrived is kept:
            # a truncated answer is more use than an empty one.
            status = "partial" if parts else "error"
            await self._finalise(chat_session, built, parts, status)
            raise
        mark("generate_ms")

        # STAGE H -- finalise.
        message_id, cited = await self._finalise(chat_session, built, parts, status)
        log.info(
            "chat_ask",
            session_id=str(chat_session.id),
            candidates=len(candidates),
            vec_hits=vec_hits,
            lex_hits=lex_hits,
            reranked_kept=len(ranked),
            reranked_dropped=len(candidates) - len(ranked),
            sources=len(built.sources),
            cited=len(cited),
            answer_chars=sum(len(p) for p in parts),
            **timings,
        )
        yield AnswerDone(message_id=message_id, status="complete", cited=sorted(cited))

    async def _finalise(
        self,
        chat_session: ChatSession,
        built: BuiltContext,
        parts: list[str],
        status: str,
    ) -> tuple[uuid.UUID, set[int]]:
        answer = "".join(parts)
        cited = context.cited_numbers(answer, max_n=len(built.sources))
        for source in built.sources:
            source.cited = source.n in cited

        message = await self._chat.add_message(
            session_id=chat_session.id,
            role="assistant",
            content=answer,
            sources=[s.model_dump(mode="json") for s in built.sources],
            status=status,
        )
        await self._chat.touch_session(session_id=chat_session.id)
        await self._session.commit()
        return message.id, cited
