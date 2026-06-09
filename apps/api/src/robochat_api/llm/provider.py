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
import json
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


class ToolSpec(BaseModel):
    """A tool definition handed to the provider.

    :meth:`from_model` is where Pydantic schemas become tool definitions: it
    derives ``parameters`` straight from a model's JSON schema, so the model's
    required/optional fields *are* the tool's argument contract.
    """

    name: str
    description: str
    parameters: dict

    @classmethod
    def from_model(
        cls,
        name: str,
        description: str,
        model: type[BaseModel],
        *,
        exclude: set[str] | None = None,
    ) -> "ToolSpec":
        """Derive a tool spec from a model's JSON schema.

        ``exclude`` drops fields from the tool surface (properties + required)
        so the model never sees them — e.g. server-authoritative fields like
        ``screenshot_keys`` that we fill ourselves after the call.
        """
        parameters = model.model_json_schema()
        if exclude:
            properties = parameters.get("properties", {})
            for field in exclude:
                properties.pop(field, None)
            required = parameters.get("required")
            if required:
                parameters["required"] = [r for r in required if r not in exclude]
        return cls(
            name=name,
            description=description,
            parameters=parameters,
        )

    def to_openai_tool(self) -> dict:
        """Render as the OpenAI/LiteLLM ``tools`` entry."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ProposedToolCall(BaseModel):
    """A tool call the model wants to make, before we validate/execute it."""

    name: str
    arguments: dict[str, object]


class ToolCallingTurn(BaseModel):
    """One non-streamed tool-calling turn: assistant text and/or tool calls."""

    text: str | None = None
    tool_calls: list[ProposedToolCall] = []


class ToolCallingProvider(Protocol):
    """The tool-calling seam, kept separate from ``stream_chat`` so existing
    streaming-only consumers are unaffected."""

    async def complete_with_tools(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolSpec],
        temperature: float | None = None,
    ) -> ToolCallingTurn:
        ...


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

    async def complete_with_tools(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolSpec],
        temperature: float | None = None,
    ) -> ToolCallingTurn:
        """One non-streamed completion with ``tool_choice="auto"``.

        Parses ``response.choices[0].message`` into assistant text plus any
        proposed tool calls (JSON-decoding each ``function.arguments``).
        DeepSeek ``deepseek-chat`` supports OpenAI-style function calling.
        """
        if not self._api_key:
            raise RuntimeError(
                "ROBOCHAT_DEEPSEEK_API_KEY is not set — cannot call the LLM"
            )
        response = await litellm.acompletion(
            model=f"openai/{self._model}",
            api_base=self._base_url,
            api_key=self._api_key,
            messages=[m.model_dump() for m in messages],
            tools=[t.to_openai_tool() for t in tools],
            tool_choice="auto",
            stream=False,
            temperature=temperature if temperature is not None else 0.0,
        )
        message = response.choices[0].message
        text = getattr(message, "content", None) or None
        proposed: list[ProposedToolCall] = []
        for call in getattr(message, "tool_calls", None) or []:
            function = call.function
            raw_args = function.arguments or "{}"
            try:
                arguments = json.loads(raw_args)
            except (json.JSONDecodeError, TypeError):
                arguments = {}
            proposed.append(
                ProposedToolCall(name=function.name, arguments=arguments)
            )
        return ToolCallingTurn(text=text, tool_calls=proposed)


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


class FakeToolCallingProvider:
    """Deterministic tool-calling provider for tests.

    Constructed with a scripted list of :class:`ToolCallingTurn`s returned in
    order; records each call's messages/tools on ``.calls``. Makes tool-arg
    extraction and clarifying-question paths fully deterministic.
    """

    def __init__(self, turns: list[ToolCallingTurn]) -> None:
        self._turns = list(turns)
        self._index = 0
        self.calls: list[tuple[list[ChatMessage], list[ToolSpec]]] = []

    async def complete_with_tools(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolSpec],
        temperature: float | None = None,
    ) -> ToolCallingTurn:
        self.calls.append((messages, tools))
        turn = self._turns[self._index]
        self._index += 1
        return turn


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
