"""Ingestion schemas: the API response shape and the pipeline's internal types."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class DocumentRead(BaseModel):
    """The only document representation sent to a client.

    No ``storage_path`` and no ``project_id``: the path is server-side detail,
    and the caller already knows which project it asked about.
    """

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    filename: str
    size_bytes: int
    status: str
    total_chunks: int
    error: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ChunkImage:
    """One extracted image, still in memory. Written to disk by storage.py."""

    data: bytes
    mime_type: str
    page_number: int | None


@dataclass(frozen=True, slots=True)
class ChunkParts:
    """What a single chunk contains, separated by kind.

    Produced by separator.py from ``chunk.metadata.orig_elements``, which is
    the only place an image's bytes survive chunking.
    """

    text: str
    tables_html: list[str] = field(default_factory=list)
    images: list[ChunkImage] = field(default_factory=list)
    page_numbers: list[int] = field(default_factory=list)
    element_types: list[str] = field(default_factory=list)

    @property
    def has_table(self) -> bool:
        return bool(self.tables_html)

    @property
    def has_image(self) -> bool:
        return bool(self.images)

    @property
    def content_types(self) -> list[str]:
        types = ["text"]
        if self.has_table:
            types.append("table")
        if self.has_image:
            types.append("image")
        return types


@dataclass(slots=True)
class PreparedChunk:
    """A chunk ready to be embedded and stored."""

    chunk_index: int
    parts: ChunkParts
    image_paths: list[str]
    embedding_text: str
