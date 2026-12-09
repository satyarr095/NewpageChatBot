"""Split one chunk into its text, tables and images."""

from __future__ import annotations

import base64
import binascii
from typing import Any

from app.ingestion.schemas import ChunkImage, ChunkParts

_DEFAULT_IMAGE_MIME = "image/jpeg"


def _metadata(element: Any) -> Any:
    return getattr(element, "metadata", None)


def separate(chunk: Any) -> ChunkParts:
    """Walk ``chunk.metadata.orig_elements`` and sort what it holds by kind.

    The chunk's own ``.text`` already carries the narrative text, so the walk
    exists for the two things flattening loses: a table's HTML structure and
    an image's bytes.
    """
    text = getattr(chunk, "text", "") or ""
    meta = _metadata(chunk)
    originals: list[Any] = list(getattr(meta, "orig_elements", None) or [])

    tables_html: list[str] = []
    images: list[ChunkImage] = []
    pages: set[int] = set()
    element_types: list[str] = []

    for element in originals:
        category = getattr(element, "category", None) or type(element).__name__
        if category not in element_types:
            element_types.append(category)

        element_meta = _metadata(element)
        page = getattr(element_meta, "page_number", None)
        if isinstance(page, int):
            pages.add(page)

        if category == "Table":
            html = getattr(element_meta, "text_as_html", None)
            tables_html.append(html or getattr(element, "text", "") or "")
            continue

        if category == "Image":
            payload = getattr(element_meta, "image_base64", None)
            if not payload:
                # An Image element without a payload means extraction was off
                # or failed for that crop; there is nothing to enrich from.
                continue
            try:
                data = base64.b64decode(payload, validate=True)
            except (binascii.Error, ValueError):
                continue
            images.append(
                ChunkImage(
                    data=data,
                    mime_type=getattr(element_meta, "image_mime_type", None) or _DEFAULT_IMAGE_MIME,
                    page_number=page if isinstance(page, int) else None,
                )
            )

    return ChunkParts(
        text=text,
        tables_html=tables_html,
        images=images,
        page_numbers=sorted(pages),
        element_types=element_types,
    )
