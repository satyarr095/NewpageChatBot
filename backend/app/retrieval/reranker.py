"""Stage E: a second opinion on what the hybrid search surfaced."""

from __future__ import annotations

import structlog
from langchain_core.messages import HumanMessage, SystemMessage

from app.core.config import settings
from app.retrieval.llm import build_chat_model
from app.retrieval.schemas import Candidate, RerankResult

log = structlog.get_logger(__name__)

#: Enough to judge relevance; a full chunk would multiply the cost of a call
#: whose only output is a number per candidate.
_CANDIDATE_CHARS = 800

_SYSTEM = (
    "You score how well each numbered passage answers the query. "
    "Score 0-10: 10 means the passage directly answers it, 0 means irrelevant. "
    "Judge only what the passage contains; do not use outside knowledge. "
    "Return a score for every passage you were given."
)


def _by_rrf(candidates: list[Candidate]) -> list[Candidate]:
    return sorted(candidates, key=lambda c: c.rrf, reverse=True)[: settings.RERANK_TOP_N]


async def rerank(query: str, candidates: list[Candidate]) -> list[Candidate]:
    """Keep the best RERANK_TOP_N candidates.

    Every failure path returns RRF order rather than raising. A reranker is an
    improvement on the ordering, so losing it should cost relevance and
    nothing else -- never the answer.
    """
    if not candidates or settings.RERANKER == "none":
        return _by_rrf(candidates)

    listing = "\n\n".join(
        f"[{i}] {c.rerank_text[:_CANDIDATE_CHARS]}" for i, c in enumerate(candidates)
    )

    try:
        model = build_chat_model("utility", streaming=False).with_structured_output(RerankResult)
        result = await model.ainvoke(
            [
                SystemMessage(content=_SYSTEM),
                HumanMessage(content=f"Query: {query}\n\nPassages:\n{listing}"),
            ]
        )
        if not isinstance(result, RerankResult):
            raise TypeError("reranker returned an unexpected shape")

        scored: list[Candidate] = []
        for item in result.items:
            if 0 <= item.index < len(candidates) and item.score >= settings.RERANK_MIN_SCORE:
                candidate = candidates[item.index]
                candidate.score = float(item.score)
                scored.append(candidate)

        scored.sort(key=lambda c: c.score or 0.0, reverse=True)
        kept = scored[: settings.RERANK_TOP_N]
        log.info("rerank_done", received=len(candidates), kept=len(kept))
        return kept
    except Exception as exc:
        log.warning("rerank_failed", error=str(exc)[:200])
        return _by_rrf(candidates)
