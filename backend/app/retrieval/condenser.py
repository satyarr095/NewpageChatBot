"""Stage B: turn a follow-up into a question that stands on its own."""

from __future__ import annotations

import structlog
from langchain_core.messages import HumanMessage, SystemMessage

from app.retrieval.llm import build_chat_model

log = structlog.get_logger(__name__)

_SYSTEM = (
    "Rewrite the user's latest message as a standalone search query, using the "
    "conversation only to resolve references such as 'it', 'that' or 'the second one'. "
    "Keep the user's own wording and specifics wherever you can. "
    "Return the query and nothing else: no preamble, no quotes, no explanation."
)


async def condense(question: str, history: list[tuple[str, str]]) -> str:
    """Return a self-contained query.

    With no history there is nothing to resolve, so the question already
    stands alone and the call is skipped entirely -- that is the common case
    and it should cost nothing.
    """
    if not history:
        return question

    transcript = "\n".join(f"{role}: {content}" for role, content in history)
    try:
        model = build_chat_model("utility", streaming=False)
        response = await model.ainvoke(
            [
                SystemMessage(content=_SYSTEM),
                HumanMessage(content=f"Conversation:\n{transcript}\n\nLatest message: {question}"),
            ]
        )
        text = response.text if isinstance(response.text, str) else ""
        condensed = text.strip()
        return condensed or question
    except Exception as exc:
        # A failed rewrite must not fail the question: the raw text is a
        # worse query, not a broken one.
        log.warning("condense_failed", error=str(exc)[:200])
        return question
