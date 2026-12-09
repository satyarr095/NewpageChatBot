"""Stage G: stream the answer."""

from __future__ import annotations

from collections.abc import AsyncIterator

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from app.retrieval.context import SYSTEM_PROMPT
from app.retrieval.llm import build_chat_model


def build_messages(
    *, prompt_block: str, history: list[tuple[str, str]], question: str
) -> list[BaseMessage]:
    """Sources ride with the question, not in the system prompt.

    Putting them in the final user turn keeps them next to the question they
    answer, and keeps the system prompt identical across turns so it stays
    cacheable.
    """
    messages: list[BaseMessage] = [SystemMessage(content=SYSTEM_PROMPT)]
    for role, content in history:
        messages.append(
            HumanMessage(content=content) if role == "user" else AIMessage(content=content)
        )

    sources = prompt_block or "(no sources were retrieved for this question)"
    messages.append(HumanMessage(content=f"Sources:\n{sources}\n\nQuestion: {question}"))
    return messages


async def stream_answer(messages: list[BaseMessage]) -> AsyncIterator[str]:
    model = build_chat_model("chat", streaming=True)
    async for chunk in model.astream(messages):
        text = chunk.text if isinstance(chunk.text, str) else ""
        if text:
            yield text
