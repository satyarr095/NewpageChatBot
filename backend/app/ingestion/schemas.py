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
class ChunkTable:
    """One table, as both markup and a picture.

    The HTML is what the layout model inferred, and it is routinely wrong --
    for tables without ruling lines it comes back as a header with an empty
    body. The crop is the ground truth, so it is carried alongside and handed
    to the vision model, which can read the rows the parser lost.
    """

    html: str
    image: ChunkImage | None = None


@dataclass(frozen=True, slots=True)
class ChunkParts:
    """What a single chunk contains, separated by kind.

    Produced by separator.py from ``chunk.metadata.orig_elements``, which is
    the only place an image's bytes survive chunking.
    """

    text: str
    tables: list[ChunkTable] = field(default_factory=list)
    images: list[ChunkImage] = field(default_factory=list)
    page_numbers: list[int] = field(default_factory=list)
    element_types: list[str] = field(default_factory=list)

    @property
    def tables_html(self) -> list[str]:
        return [table.html for table in self.tables]

    @property
    def table_images(self) -> list[ChunkImage]:
        return [table.image for table in self.tables if table.image is not None]

    @property
    def has_table(self) -> bool:
        return bool(self.tables)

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
    #: Faithful table transcriptions from the vision model. Unlike
    #: ``embedding_text`` these are not embedded -- they are what the
    #: answering model reads, because prose about a table is no good for
    #: reading a number out of.
    tables_markdown: list[str] = field(default_factory=list)
