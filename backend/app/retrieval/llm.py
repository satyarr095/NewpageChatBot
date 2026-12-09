"""The single place model parameters are decided.

Reasoning and non-reasoning models take mutually exclusive knobs: sending a
temperature to a reasoning model is an API error, not an ignored field. Every
stage builds its model here so that rule exists once.
"""

from __future__ import annotations

from typing import Any, Literal

from langchain_openai import ChatOpenAI

from app.core.config import settings
from app.retrieval.errors import ChatUnavailable

Role = Literal["chat", "utility"]


def is_reasoning_model(name: str) -> bool:
    """True for the gpt-5 family and the o-series."""
    lowered = name.lower()
    return lowered.startswith("gpt-5") or lowered.startswith("o")


def build_chat_model(role: Role, *, streaming: bool) -> ChatOpenAI:
    if settings.OPENAI_API_KEY is None:
        raise ChatUnavailable

    model = settings.OPENAI_CHAT_MODEL if role == "chat" else settings.OPENAI_UTILITY_MODEL

    kwargs: dict[str, Any] = {
        "model": model,
        "streaming": streaming,
        # LangChain maps this to max_completion_tokens for reasoning models.
        "max_tokens": settings.CHAT_MAX_ANSWER_TOKENS,
        "openai_api_key": settings.OPENAI_API_KEY,
    }

    if is_reasoning_model(model):
        kwargs["reasoning_effort"] = (
            settings.OPENAI_CHAT_REASONING_EFFORT
            if role == "chat"
            else settings.OPENAI_UTILITY_REASONING_EFFORT
        )
    else:
        # Utility work is extraction and ranking: it wants determinism, not
        # the chat model's small amount of variation.
        kwargs["temperature"] = settings.CHAT_TEMPERATURE if role == "chat" else 0.0

    return ChatOpenAI(**kwargs)
