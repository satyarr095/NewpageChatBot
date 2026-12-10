"""Stage A: the conversation window handed to condensing and generation."""

from __future__ import annotations

import re

from app.core.config import settings
from app.retrieval.models import ChatMessage

#: Citation markers are an artifact of our own formatting. Feeding "[2]" back
#: into the next turn invites the model to imitate the numbering against a
#: different source list, where it would point at the wrong document.
_CITATION = re.compile(r"\[\d+\]")


def strip_citations(text: str) -> str:
    return _CITATION.sub("", text).strip()


def build_history(messages: list[ChatMessage]) -> list[tuple[str, str]]:
    """Oldest-first (role, content) pairs within the character budget.

    Trimming drops from the *oldest* end: the turn immediately before the
    current question is what a follow-up refers to, so it is the last thing
    worth losing.
    """
    cleaned: list[tuple[str, str]] = [
        (m.role, strip_citations(m.content) if m.role == "assistant" else m.content)
        for m in messages[-settings.CHAT_HISTORY_TURNS :]
        if m.status == "complete"
    ]

    total = sum(len(content) for _, content in cleaned)
    while cleaned and total > settings.CHAT_HISTORY_MAX_CHARS:
        _, dropped = cleaned.pop(0)
        total -= len(dropped)
    return cleaned
