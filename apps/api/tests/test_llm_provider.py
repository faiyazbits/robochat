"""Unit tests for the LLM provider seam.

``FakeProvider`` is exercised directly; ``DeepSeekProvider`` is tested up to the
LiteLLM boundary — we monkeypatch ``litellm.acompletion`` and assert the call
arguments (model string, ``api_base``, ``api_key``, ``messages``, ``stream``).
LiteLLM's own SSE parsing is not under test here.
"""

from __future__ import annotations

import asyncio

import pytest

from robochat_api.llm.provider import ChatMessage, DeepSeekProvider, FakeProvider


def test_fake_provider_streams_its_chunks() -> None:
    provider = FakeProvider(["a", "b", "c"])

    async def _run() -> list[str]:
        return [
            piece
            async for piece in provider.stream_chat(
                [ChatMessage(role="user", content="hi")]
            )
        ]

    assert asyncio.run(_run()) == ["a", "b", "c"]
    assert len(provider.calls) == 1


def test_deepseek_provider_calls_litellm_with_openai_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class _Choice:
        def __init__(self, content: str) -> None:
            self.delta = {"content": content}

    class _Chunk:
        def __init__(self, content: str) -> None:
            self.choices = [_Choice(content)]

    async def _fake_stream() -> object:
        for piece in ["Hi ", "there"]:
            yield _Chunk(piece)

    async def fake_acompletion(**kwargs: object) -> object:
        captured.update(kwargs)
        return _fake_stream()

    monkeypatch.setattr(
        "robochat_api.llm.provider.litellm.acompletion", fake_acompletion
    )

    provider = DeepSeekProvider(
        base_url="https://api.deepseek.com", api_key="sk-test", model="deepseek-chat"
    )

    async def _run() -> list[str]:
        return [
            piece
            async for piece in provider.stream_chat(
                [ChatMessage(role="user", content="hello")], temperature=0.2
            )
        ]

    assert asyncio.run(_run()) == ["Hi ", "there"]
    assert captured["model"] == "openai/deepseek-chat"
    assert captured["stream"] is True
    assert captured["api_base"] == "https://api.deepseek.com"
    assert captured["api_key"] == "sk-test"
    assert captured["messages"] == [{"role": "user", "content": "hello"}]


def test_deepseek_provider_without_key_raises() -> None:
    provider = DeepSeekProvider(base_url="https://api.deepseek.com", api_key="", model="deepseek-chat")

    async def _run() -> list[str]:
        return [
            piece
            async for piece in provider.stream_chat(
                [ChatMessage(role="user", content="hello")]
            )
        ]

    with pytest.raises(RuntimeError, match="DEEPSEEK_API_KEY"):
        asyncio.run(_run())
