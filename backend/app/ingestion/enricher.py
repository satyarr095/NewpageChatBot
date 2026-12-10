"""Multi-representation indexing: describe table/image chunks for retrieval."""

from __future__ import annotations

import asyncio
import base64
import subprocess
from typing import Any

import structlog
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from app.core.config import settings
from app.ingestion.schemas import ChunkImage, ChunkParts

log = structlog.get_logger(__name__)

#: Tesseract is a fallback, not a dependency of the happy path; cap it so a
#: pathological crop cannot stall ingestion.
_OCR_TIMEOUT_SECONDS = 30

_PROMPT = (
    "Write a dense, searchable description of this document section so that it "
    "can be retrieved by semantic search. Cover: the key facts and numbers in "
    "the text and any tables; the main topics; the questions this section "
    "answers; what any images or charts show, including every value you can "
    "read off a chart; and alternative terms someone might search for. Write "
    "prose only -- no preamble, no markdown headings.\n\n"
    "Separately, transcribe every table you can see in the images as "
    "GitHub-flavoured Markdown, one entry per table. Reproduce every row and "
    "column exactly as shown, including all header labels. Any HTML supplied "
    "below is the parser's guess and is often missing rows -- trust the image "
    "over it. If there is no table in an image, return no transcriptions."
)


class Enrichment(BaseModel):
    """What one enrichment call produces.

    The description is what gets embedded; the transcriptions are what the
    answering model is shown. Keeping them apart matters: prose about a table
    is good for matching a question, and bad for reading a number out of.
    """

    description: str = Field(description="Dense searchable prose. No markdown headings.")
    markdown_tables: list[str] = Field(
        default_factory=list,
        description="One faithful GitHub-flavoured Markdown table per table seen.",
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

    The markers let a query mentioning a table or figure match a chunk that
    has one. On their own, though, they carry no searchable terms at all --
    an image-only chunk would embed as little more than "[Contains 1
    image(s)]" and become unreachable. So OCR runs here as the safety net.

    OCR is deliberately *only* the fallback. Measured against these documents
    it reads chart figures far worse than the vision model does (axis labels
    come back as reversed character soup), so it is worth having when the
    vision call is unavailable and not worth preferring when it is.
    """
    text = parts.text
    if parts.tables:
        text += f"\n[Contains {len(parts.tables)} table(s)]"
    if parts.images:
        text += f"\n[Contains {len(parts.images)} image(s)]"

    recovered = [ocr_image(image) for image in (*parts.images, *parts.table_images)]
    found = [line for line in recovered if line]
    if found:
        text += "\n" + "\n".join(found)
    return text


def ocr_image(image: ChunkImage) -> str:
    """Read what text we can out of one crop with tesseract.

    Returns "" on any failure, including tesseract not being installed. This
    is a fallback path, so it must never be the reason a document fails to
    ingest.
    """
    try:
        completed = subprocess.run(  # noqa: S603
            ["tesseract", "stdin", "stdout", "-l", "+".join(settings.OCR_LANGUAGES)],  # noqa: S607
            input=image.data,
            capture_output=True,
            timeout=_OCR_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("ocr_failed", error=str(exc)[:200])
        return ""
    if completed.returncode != 0:
        return ""
    return " ".join(completed.stdout.decode("utf-8", errors="replace").split())


def _message(parts: ChunkParts) -> HumanMessage:
    content: list[str | dict[Any, Any]] = [{"type": "text", "text": f"{_PROMPT}\n\n{parts.text}"}]
    for table in parts.tables:
        content.append({"type": "text", "text": f"\nTable (HTML, parser's guess):\n{table.html}"})
    # Table crops go in alongside the figures: the picture is the only place
    # the rows survived, so the model needs to see it to transcribe them.
    for image in (*parts.images, *parts.table_images):
        encoded = base64.b64encode(image.data).decode("ascii")
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:{image.mime_type};base64,{encoded}"},
            }
        )
    return HumanMessage(content=content)


async def enrich_all(client: ChatOpenAI | None, chunks: list[ChunkParts]) -> list[Enrichment]:
    """Describe every table/image chunk concurrently; pass text-only through.

    A chunk with neither a table nor an image costs nothing: its own text is
    already the best thing to embed, so no call is made.
    """
    semaphore = asyncio.Semaphore(settings.ENRICHMENT_CONCURRENCY)

    async def one(parts: ChunkParts) -> Enrichment:
        if client is None or not (parts.has_table or parts.has_image):
            return Enrichment(description=fallback_text(parts))
        async with semaphore:
            try:
                result = await client.with_structured_output(Enrichment).ainvoke([_message(parts)])
            except Exception as exc:
                # Enrichment is an enhancement. Losing it degrades retrieval
                # quality for one chunk; failing the document loses everything.
                # Structured output is the part most likely to be refused by a
                # provider, so fall back to plain prose before giving up on
                # the call altogether.
                log.warning("structured_enrichment_failed", error=str(exc)[:200])
                return await _plain(client, parts)
        if not isinstance(result, Enrichment) or not result.description.strip():
            return await _plain(client, parts)
        return Enrichment(
            description=result.description.strip(),
            markdown_tables=[table.strip() for table in result.markdown_tables if table.strip()],
        )

    return list(await asyncio.gather(*(one(parts) for parts in chunks)))


async def _plain(client: ChatOpenAI, parts: ChunkParts) -> Enrichment:
    """Describe without the response schema, for providers that refuse it.

    Yields no table transcription -- that is the price of dropping the schema
    -- but keeps the description, which is what retrieval depends on.
    """
    try:
        response = await client.ainvoke([_message(parts)])
    except Exception as exc:
        log.warning("enrichment_failed", error=str(exc)[:200])
        return Enrichment(description=fallback_text(parts))
    # `.text` is a property in current langchain-core; calling it as a
    # method is deprecated, and this project runs pytest with
    # filterwarnings=error, so the deprecated form would fail the suite.
    text = response.text
    if isinstance(text, str) and text.strip():
        return Enrichment(description=text.strip())
    return Enrichment(description=fallback_text(parts))
