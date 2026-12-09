"""Stages C and D: embed the query, then run hybrid search."""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion import embedder
from app.retrieval.repository import RetrievalRepository
from app.retrieval.schemas import Candidate


async def retrieve(
    session: AsyncSession, *, project_id: uuid.UUID, standalone_query: str
) -> list[Candidate]:
    """The query vector must come from the same model that embedded the
    chunks; a second model would put the query in a different space and the
    distances would be meaningless rather than merely worse."""
    embeddings = embedder.build_embeddings()
    vector = await embeddings.aembed_query(standalone_query)

    repository = RetrievalRepository(session)
    return await repository.hybrid_search(
        project_id=project_id, query_text=standalone_query, query_vector=vector
    )
