"""Split one chunk into its text, tables and images."""

from __future__ import annotations

import base64
import binascii
from typing import Any

from app.ingestion.schemas import ChunkImage, ChunkParts, ChunkTable

_DEFAULT_IMAGE_MIME = "image/jpeg"


def _metadata(element: Any) -> Any:
    return getattr(element, "metadata", None)


def _image_of(element_meta: Any, page: Any) -> ChunkImage | None:
    """Decode an element's cropped image, or None when there isn't a usable one.

    Shared by the table and image branches so a crop is read the same way for
    both -- a table's picture is no less an image than a figure's.
    """
    payload = getattr(element_meta, "image_base64", None)
    if not payload:
        return None
    try:
        data = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        return None
    return ChunkImage(
        data=data,
        mime_type=getattr(element_meta, "image_mime_type", None) or _DEFAULT_IMAGE_MIME,
        page_number=page if isinstance(page, int) else None,
    )


def separate(chunk: Any) -> ChunkParts:
    """Walk ``chunk.metadata.orig_elements`` and sort what it holds by kind.

    The chunk's own ``.text`` already carries the narrative text, so the walk
    exists for the two things flattening loses: a table's HTML structure and
    an image's bytes.
    """
    text = getattr(chunk, "text", "") or ""
    meta = _metadata(chunk)
    originals: list[Any] = list(getattr(meta, "orig_elements", None) or [])

    tables: list[ChunkTable] = []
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
            tables.append(
                ChunkTable(
                    html=html or getattr(element, "text", "") or "",
                    # The crop matters more than the markup here: table
                    # structure inference loses every data row on tables
                    # without ruling lines, and the picture still has them.
                    image=_image_of(element_meta, page),
                )
            )
            continue

        if category == "Image":
            image = _image_of(element_meta, page)
            if image is None:
                # An Image element without a payload means extraction was off
                # or failed for that crop; there is nothing to enrich from.
                continue
            images.append(image)

    return ChunkParts(
        text=text,
        tables=tables,
        images=images,
        page_numbers=sorted(pages),
        element_types=element_types,
    )
