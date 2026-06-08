"""LLM provider abstraction.

The :class:`LLMProvider` protocol is the swappable seam the PRD requires: a
single ``async stream_chat`` method that yields answer tokens. The default
implementation is :class:`DeepSeekProvider`, a thin wrapper over
``litellm.acompletion`` that points at DeepSeek's OpenAI-compatible endpoint.
Swapping to GPT-4o or Claude is a one-line model-string change in ``Settings``
— no new provider class required.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Literal, Protocol

import litellm
from pydantic import BaseModel, Field

from robochat_api.config import Settings, get_settings

ChatRole = Literal["system", "user", "assistant"]


class ChatMessage(BaseModel):
    """One turn in the chat, in OpenAI format."""

    role: ChatRole
    content: str = Field(min_length=0)


class LLMProvider(Protocol):
    """The swappable contract. ``stream_chat`` yields incremental answer
    tokens; the surrounding graph is responsible for the framing."""

    async def stream_chat(
        self,
        messages: list[ChatMessage],
        *,
        model: str | None = None,
        temperature: float | None = None,
    ) -> AsyncIterator[str]:
        ...


class DeepSeekProvider:
    """Stream completions from DeepSeek's OpenAI-compatible API via LiteLLM.

    LiteLLM owns SSE parsing, ``delta["content"]`` extraction, and transient
    retries; we just await the async generator and re-yield the text chunks.
    """

    def __init__(self, *, base_url: str, api_key: str, model: str) -> None:
        self._base_url = base_url
        self._api_key = api_key
        self._model = model

    async def stream_chat(
        self,
        messages: list[ChatMessage],
        *,
        model: str | None = None,
        temperature: float | None = None,
    ) -> AsyncIterator[str]:
        if not self._api_key:
            raise RuntimeError(
                "ROBOCHAT_DEEPSEEK_API_KEY is not set — cannot call the LLM"
            )
        resolved_model = model or self._model
        response = await litellm.acompletion(
            model=f"openai/{resolved_model}",
            api_base=self._base_url,
            api_key=self._api_key,
            messages=[m.model_dump() for m in messages],
            stream=True,
            temperature=temperature if temperature is not None else 0.2,
        )
        async for chunk in response:
            choices = getattr(chunk, "choices", None) or []
            for choice in choices:
                delta = getattr(choice, "delta", None) or {}
                content = delta.get("content") if isinstance(delta, dict) else getattr(delta, "content", None)
                if content:
                    yield content


class FakeProvider:
    """Deterministic provider for tests: yields a fixed list of chunks."""

    def __init__(self, chunks: list[str], *, delay: float = 0.0) -> None:
        self._chunks = chunks
        self._delay = delay
        self.calls: list[list[ChatMessage]] = []

    async def stream_chat(
        self,
        messages: list[ChatMessage],
        *,
        model: str | None = None,
        temperature: float | None = None,
    ) -> AsyncIterator[str]:
        self.calls.append(messages)
        for chunk in self._chunks:
            if self._delay:
                await asyncio.sleep(self._delay)
            yield chunk


def _build_provider(settings: Settings) -> LLMProvider:
    if settings.llm_provider == "deepseek":
        return DeepSeekProvider(
            base_url=settings.deepseek_base_url,
            api_key=settings.deepseek_api_key,
            model=settings.deepseek_model,
        )
    raise ValueError(f"Unknown llm_provider: {settings.llm_provider!r}")


@lru_cache
def get_provider() -> LLMProvider:
    """FastAPI seam: returns the process-wide provider for the active settings
    (``get_settings`` is itself a cached singleton).

    Tests override with ``app.dependency_overrides[get_provider_dep]``.
    """
    return _build_provider(get_settings())


def get_provider_dep() -> LLMProvider:
    """Named dependency used by the chat endpoint so tests can target the
    override key explicitly."""
    return get_provider()
