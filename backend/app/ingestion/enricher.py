"""Multi-representation indexing: describe table/image chunks for retrieval."""

from __future__ import annotations

import asyncio
import base64
from typing import Any

import structlog
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI

from app.core.config import settings
from app.ingestion.schemas import ChunkParts

log = structlog.get_logger(__name__)

_PROMPT = (
    "Write a dense, searchable description of this document section so that it "
    "can be retrieved by semantic search. Cover: the key facts and numbers in "
    "the text and any tables; the main topics; the questions this section "
    "answers; what any images or charts show; and alternative terms someone "
    "might search for. Write prose only -- no preamble, no markdown headings."
)


def build_client() -> ChatOpenAI | None:
    """One client per ingestion run, not one per chunk.

    Returns None when enrichment is off or no key is configured, which is the
    signal to fall back rather than an error.
    """
    if not settings.ENRICHMENT_ENABLED:
        return None
    if settings.XAI_API_KEY is None:
        return None
    return ChatOpenAI(
        model=settings.ENRICHMENT_MODEL,
        base_url=settings.XAI_BASE_URL,
        api_key=settings.XAI_API_KEY,
        temperature=0,
    )


def fallback_text(parts: ChunkParts) -> str:
    """What gets embedded when enrichment is off or fails.

    Still better than the bare text: the markers let a query mentioning a
    table or figure match a chunk that has one.
    """
    text = parts.text
    if parts.tables_html:
        text += f"\n[Contains {len(parts.tables_html)} table(s)]"
    if parts.images:
        text += f"\n[Contains {len(parts.images)} image(s)]"
    return text


def _message(parts: ChunkParts) -> HumanMessage:
    content: list[str | dict[Any, Any]] = [{"type": "text", "text": f"{_PROMPT}\n\n{parts.text}"}]
    for html in parts.tables_html:
        content.append({"type": "text", "text": f"\nTable (HTML):\n{html}"})
    for image in parts.images:
        encoded = base64.b64encode(image.data).decode("ascii")
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:{image.mime_type};base64,{encoded}"},
            }
        )
    return HumanMessage(content=content)


async def enrich_all(client: ChatOpenAI | None, chunks: list[ChunkParts]) -> list[str]:
    """Describe every table/image chunk concurrently; pass text-only through.

    A chunk with neither a table nor an image costs nothing: its own text is
    already the best thing to embed, so no call is made.
    """
    semaphore = asyncio.Semaphore(settings.ENRICHMENT_CONCURRENCY)

    async def one(parts: ChunkParts) -> str:
        if client is None or not (parts.has_table or parts.has_image):
            return fallback_text(parts)
        async with semaphore:
            try:
                response = await client.ainvoke([_message(parts)])
            except Exception as exc:
                # Enrichment is an enhancement. Losing it degrades retrieval
                # quality for one chunk; failing the document loses everything.
                log.warning("enrichment_failed", error=str(exc)[:200])
                return fallback_text(parts)
        # `.text` is a property in current langchain-core; calling it as a
        # method is deprecated, and this project runs pytest with
        # filterwarnings=error, so the deprecated form would fail the suite.
        text = response.text
        return text.strip() if isinstance(text, str) and text.strip() else fallback_text(parts)

    return list(await asyncio.gather(*(one(parts) for parts in chunks)))
