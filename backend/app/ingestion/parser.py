"""PDF parsing via unstructured."""

from __future__ import annotations

import asyncio
from typing import Any

from unstructured.partition.pdf import partition_pdf

from app.core.config import settings


async def parse_pdf(path: str) -> list[Any]:
    """Partition a PDF into unstructured elements, off the event loop.

    ``partition_pdf`` under ``hi_res`` runs a layout model and OCR and takes
    seconds to minutes of pure CPU; calling it directly in an async function
    would stall every other request on the worker.
    """
    return await asyncio.to_thread(_partition, path)


def _partition(path: str) -> list[Any]:
    elements: list[Any] = partition_pdf(
        filename=path,
        # hi_res is what produces Table and Image elements at all -- "fast" is
        # text-only, which would make table/image enrichment dead code.
        strategy=settings.UNSTRUCTURED_STRATEGY,
        # Populates Table.metadata.text_as_html; without it a table arrives as
        # flattened text and its row/column structure is unrecoverable.
        infer_table_structure=True,
        # Crop images only. Tables stay as HTML, which embeds far better than
        # a picture of a table.
        extract_image_block_types=["Image"],
        # Puts bytes in Image.metadata.image_base64 rather than writing files
        # unstructured would own; storage.py decides where they live.
        extract_image_block_to_payload=True,
    )
    return elements
