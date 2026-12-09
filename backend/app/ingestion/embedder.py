"""Embedding via an OpenAI-compatible endpoint."""

from __future__ import annotations

import asyncio

import structlog
from langchain_openai import OpenAIEmbeddings

from app.core.config import settings
from app.ingestion.errors import EmbeddingUnavailable

log = structlog.get_logger(__name__)

_BATCH_SIZE = 64
_MAX_ATTEMPTS = 3
_BACKOFF_BASE_SECONDS = 1.0


def build_embeddings() -> OpenAIEmbeddings:
    """Raise early and clearly when embeddings are not configured.

    Embeddings go to OpenAI while enrichment goes to xAI: xAI publishes no
    embedding model, verified against the live API.
    """
    if not settings.EMBEDDING_MODEL:
        raise EmbeddingUnavailable(
            "No embedding model is configured. Set EMBEDDING_MODEL (and confirm "
            "EMBEDDING_DIM matches it) before ingesting documents."
        )
    if settings.OPENAI_API_KEY is None:
        raise EmbeddingUnavailable("OPENAI_API_KEY is not set; embeddings cannot be generated.")
    # openai_api_key is the declared field name; api_key is only its alias,
    # which the type checker does not see. No base_url override: this is
    # OpenAI proper, not an OpenAI-compatible endpoint.
    return OpenAIEmbeddings(
        model=settings.EMBEDDING_MODEL,
        openai_api_key=settings.OPENAI_API_KEY,
    )


async def embed_texts(embeddings: OpenAIEmbeddings, texts: list[str]) -> list[list[float]]:
    """Embed in batches, retrying transient provider failures."""
    vectors: list[list[float]] = []
    for start in range(0, len(texts), _BATCH_SIZE):
        batch = texts[start : start + _BATCH_SIZE]
        vectors.extend(await _embed_batch(embeddings, batch))
    return vectors


async def _embed_batch(embeddings: OpenAIEmbeddings, batch: list[str]) -> list[list[float]]:
    last: Exception | None = None
    for attempt in range(_MAX_ATTEMPTS):
        try:
            return await embeddings.aembed_documents(batch)
        except Exception as exc:
            last = exc
            if not _is_retryable(exc) or attempt == _MAX_ATTEMPTS - 1:
                break
            delay = _BACKOFF_BASE_SECONDS * (2**attempt)
            log.warning("embedding_retry", attempt=attempt + 1, delay=delay)
            await asyncio.sleep(delay)
    raise EmbeddingUnavailable(f"Embedding failed: {str(last)[:300]}")


def _is_retryable(exc: Exception) -> bool:
    """Rate limits and server errors are worth retrying; 4xx are not."""
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if isinstance(status, int):
        return status == 429 or 500 <= status < 600
    text = str(exc).lower()
    return "429" in text or "rate limit" in text or "timeout" in text or " 5" in text
