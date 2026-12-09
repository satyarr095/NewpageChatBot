"""Shapes passed between retrieval stages and out over the wire."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SNIPPET_MAX_CHARS = 300


@dataclass(slots=True)
class Candidate:
    """One chunk returned by hybrid search, before reranking."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    filename: str
    page_numbers: list[int]
    content: str
    embedding_text: str
    tables_html: list[str]
    #: Vision-model transcriptions of this chunk's tables. Preferred over
    #: ``tables_html`` at answer time: structure inference routinely returns a
    #: header with an empty body, and a table with no rows answers nothing.
    tables_markdown: list[str]
    has_table: bool
    has_image: bool
    rrf: float
    #: None when the chunk was found by only one leg -- which leg found it is
    #: the most useful signal when a retrieval result looks wrong.
    vec_rank: int | None
    lex_rank: int | None

    #: Set by the reranker; None when reranking was skipped or failed.
    score: float | None = None

    @property
    def description(self) -> str | None:
        """The model's reading of a figure or table, when there is one to show.

        Returns None for a text-only chunk, and for one whose enrichment fell
        back: a fallback is the chunk's own content plus a marker, so showing
        it would print the same text twice in one source block.
        """
        if not (self.has_table or self.has_image):
            return None
        text = self.embedding_text.strip()
        content = self.content.strip()
        if not text or (content and text.startswith(content[:200])):
            return None
        return text

    @property
    def rerank_text(self) -> str:
        """What the reranker judges: the enriched description for table and
        image chunks, whose raw content is a caption at best."""
        return self.embedding_text if (self.has_table or self.has_image) else self.content


class Source(BaseModel):
    """The citation object. One shape for the socket frame, the JSONB column
    and the REST reply, so the three can never disagree."""

    model_config = ConfigDict(from_attributes=True)

    n: int
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    filename: str
    page_numbers: list[int]
    snippet: str
    has_table: bool
    has_image: bool
    score: float | None = None
    cited: bool = False


@dataclass(slots=True)
class BuiltContext:
    """Stage F output."""

    prompt_block: str
    sources: list[Source]
    candidates: list[Candidate] = field(default_factory=list)


class RerankItem(BaseModel):
    index: int = Field(description="The candidate's number, as shown in the list.")
    score: int = Field(ge=0, le=10, description="Relevance to the query, 0-10.")


class RerankResult(BaseModel):
    """Structured output schema for the rerank call."""

    items: list[RerankItem]


class ChatSessionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    updated_at: datetime


class ChatMessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    sources: list[dict[str, Any]]
    status: Literal["complete", "partial", "error"]
    created_at: datetime


class ChunkRead(BaseModel):
    """The source drawer's payload. Deliberately omits storage_path and
    image_paths: those are server-side locations the client never needs."""

    chunk_id: uuid.UUID
    filename: str
    page_numbers: list[int]
    content: str
    tables_html: list[str]
    #: Vision transcriptions of this chunk's tables. Preferred over
    #: ``tables_html`` for display: structure inference routinely returns a
    #: header with an empty body, which renders as a table with no rows.
    tables_markdown: list[str] = []


# -- Stage events ------------------------------------------------------------
# The service yields these; the transport renders them as frames. Keeping them
# transport-agnostic means the pipeline can be tested without a socket.

Stage = Literal["condensing", "searching", "reranking", "generating"]


@dataclass(slots=True)
class SessionStarted:
    session_id: uuid.UUID
    title: str


@dataclass(slots=True)
class StageChanged:
    stage: Stage


@dataclass(slots=True)
class SourcesReady:
    sources: list[Source]


@dataclass(slots=True)
class TokenDelta:
    delta: str


@dataclass(slots=True)
class AnswerDone:
    message_id: uuid.UUID
    status: Literal["complete", "partial"]
    cited: list[int]


AskEvent = SessionStarted | StageChanged | SourcesReady | TokenDelta | AnswerDone
