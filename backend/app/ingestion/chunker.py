"""Chunking via unstructured's by-title strategy."""

from __future__ import annotations

from typing import Any

from unstructured.chunking.title import chunk_by_title

from app.core.config import settings


def chunk_elements(elements: list[Any]) -> list[Any]:
    """Group elements into chunks on title boundaries.

    ``include_orig_elements`` is left at its default of True deliberately:
    image base64 survives chunking *only* inside
    ``chunk.metadata.orig_elements``. Turning it off produces chunks with no
    images and no error, which is the kind of bug that is found months later.
    """
    chunks: list[Any] = chunk_by_title(
        elements,
        max_characters=settings.CHUNK_MAX_CHARACTERS,
        new_after_n_chars=settings.CHUNK_NEW_AFTER_N_CHARS,
        combine_text_under_n_chars=settings.CHUNK_COMBINE_TEXT_UNDER_N_CHARS,
    )
    return chunks
