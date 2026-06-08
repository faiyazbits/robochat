"""Compiled-graph test for the Feature-Q&A sub-agent.

Drives ``build_qa_graph`` end-to-end with stub dependencies (no Qdrant, no
LLM, no FastAPI, no Langfuse). Asserts the retrieve→generate wiring: chunks
flow from the retriever into the prompt, the provider is invoked, and the
answer stream replays the provider's chunks.

Async tests use ``asyncio.run`` directly so the suite doesn't depend on a
pytest-asyncio plugin or its configuration.
"""

from __future__ import annotations

import asyncio

from robochat_api.graph.nodes import (
    MATH_TUTORING_REFUSAL,
    OFF_TOPIC_REFUSAL,
    DefaultDeps,
)
from robochat_api.graph.qa import build_qa_graph
from robochat_api.graph.state import Scope, UseCase
from robochat_api.llm.classifier import StubClassifier
from robochat_api.llm.provider import FakeProvider
from robochat_api.llm.router import StubIntentRouter
from robochat_api.rag.cache import CacheHit, StubSemanticCache
from robochat_api.rag.retrieve import RetrievedChunk


class StubRetriever:
    """Returns a fixed list of chunks regardless of the query."""

    def __init__(self, chunks: list[RetrievedChunk]) -> None:
        self._chunks = chunks
        self.queries: list[str] = []

    async def search(self, query: str, *, top_k: int | None = None) -> list[RetrievedChunk]:
        self.queries.append(query)
        return self._chunks


def test_graph_retrieves_then_generates() -> None:
    chunk = RetrievedChunk(
        text="Edit and Explore lets you tweak a construction and watch it update live.",
        source_doc="Edit_and_Explore",
        feature="Edit and Explore",
        section="page-1",
        page=1,
        score=0.9,
    )
    retriever = StubRetriever([chunk])
    provider = FakeProvider(["The Edit and Explore tool ", "updates live."])
    # Inject an in-scope classifier so the shared-provider LLMClassifier doesn't
    # consume the FakeProvider's chunks (which would break the call-count
    # assertion below). The cache stub misses so retrieve+generate run; without
    # it DefaultDeps would default to QdrantSemanticCache and hit the network.
    cache = StubSemanticCache(hit=None)
    deps = DefaultDeps(
        retriever=retriever,
        provider=provider,
        classifier=StubClassifier(Scope.IN_SCOPE),
        cache=cache,
        router=StubIntentRouter(UseCase.FEATURE_QA),
    )
    graph = build_qa_graph(deps)

    async def _run() -> tuple[dict[str, object], str]:
        result = await graph.ainvoke(
            {"question": "How does Edit and Explore work?", "user_id": "u1"}
        )
        answer = "".join([piece async for piece in result["answer_stream"]])
        return result, answer

    result, answer = asyncio.run(_run())

    # retrieve node ran and pushed chunks into state.
    assert retriever.queries == ["How does Edit and Explore work?"]
    assert result["chunks"] == [chunk]

    # generate node built a grounded prompt and invoked the provider exactly
    # once; the retrieved chunk text is pasted into the user turn.
    assert len(provider.calls) == 1
    user_turn = provider.calls[0][-1]
    assert "Edit and Explore lets you tweak" in user_turn.content

    # The answer stream replays the provider chunks verbatim.
    assert answer == "The Edit and Explore tool updates live."

    # Write-through on a cache miss: the full answer was stored once.
    assert cache.stored == [
        ("How does Edit and Explore work?", "The Edit and Explore tool updates live.")
    ]


def _chunk() -> RetrievedChunk:
    return RetrievedChunk(
        text="Edit and Explore lets you tweak a construction and watch it update live.",
        source_doc="Edit_and_Explore",
        feature="Edit and Explore",
        section="page-1",
        page=1,
        score=0.9,
    )


def _run_graph(graph, question: str) -> tuple[dict[str, object], str]:
    async def _run() -> tuple[dict[str, object], str]:
        result = await graph.ainvoke({"question": question, "user_id": "u1"})
        answer = "".join([piece async for piece in result["answer_stream"]])
        return result, answer

    return asyncio.run(_run())


def test_off_topic_refuses_without_retrieving() -> None:
    retriever = StubRetriever([_chunk()])
    provider = FakeProvider(["should-not-be-used"])
    # Off-topic refuses before the cache node, so it's never consulted; pass a
    # stub for uniformity and assert it stayed untouched.
    cache = StubSemanticCache()
    deps = DefaultDeps(
        retriever=retriever,
        provider=provider,
        classifier=StubClassifier(Scope.OFF_TOPIC),
        cache=cache,
    )
    graph = build_qa_graph(deps)

    result, answer = _run_graph(graph, "What's the weather today?")

    assert answer == OFF_TOPIC_REFUSAL
    assert result["scope"] == Scope.OFF_TOPIC
    # RAG and the cache were bypassed entirely.
    assert retriever.queries == []
    assert provider.calls == []
    assert cache.lookups == []
    assert cache.stored == []


def test_math_tutoring_points_to_in_app_assistant() -> None:
    retriever = StubRetriever([_chunk()])
    provider = FakeProvider(["should-not-be-used"])
    cache = StubSemanticCache()
    deps = DefaultDeps(
        retriever=retriever,
        provider=provider,
        classifier=StubClassifier(Scope.MATH_TUTORING),
        cache=cache,
    )
    graph = build_qa_graph(deps)

    result, answer = _run_graph(graph, "Solve 2x + 3 = 7")

    assert answer == MATH_TUTORING_REFUSAL
    assert "AI Assistant" in answer
    assert result["scope"] == Scope.MATH_TUTORING
    # RAG and the cache were bypassed entirely.
    assert retriever.queries == []
    assert provider.calls == []
    assert cache.lookups == []
    assert cache.stored == []


def test_in_scope_passes_through_to_generate() -> None:
    chunk = _chunk()
    retriever = StubRetriever([chunk])
    provider = FakeProvider(["The Edit and Explore tool ", "updates live."])
    cache = StubSemanticCache(hit=None)
    deps = DefaultDeps(
        retriever=retriever,
        provider=provider,
        classifier=StubClassifier(Scope.IN_SCOPE),
        cache=cache,
        router=StubIntentRouter(UseCase.FEATURE_QA),
    )
    graph = build_qa_graph(deps)

    result, answer = _run_graph(graph, "How does Edit and Explore work?")

    assert result["scope"] == Scope.IN_SCOPE
    assert retriever.queries == ["How does Edit and Explore work?"]
    assert result["chunks"] == [chunk]
    assert len(provider.calls) == 1
    assert answer == "The Edit and Explore tool updates live."
    # Write-through on a cache miss.
    assert cache.stored == [
        ("How does Edit and Explore work?", "The Edit and Explore tool updates live.")
    ]


def test_cache_hit_replays_without_retrieving() -> None:
    retriever = StubRetriever([_chunk()])
    provider = FakeProvider(["should-not-be-used"])
    cache = StubSemanticCache(
        hit=CacheHit(answer="Cached answer about Edit and Explore.", similarity=0.97)
    )
    deps = DefaultDeps(
        retriever=retriever,
        provider=provider,
        classifier=StubClassifier(Scope.IN_SCOPE),
        cache=cache,
        router=StubIntentRouter(UseCase.FEATURE_QA),
    )
    graph = build_qa_graph(deps)

    result, answer = _run_graph(graph, "How does Edit and Explore work?")

    assert answer == "Cached answer about Edit and Explore."
    assert result["cache_hit"] == {"similarity": 0.97}
    # RAG and generation were bypassed; nothing fresh stored.
    assert retriever.queries == []
    assert provider.calls == []
    assert cache.stored == []


def test_cache_miss_generates_and_stores() -> None:
    chunk = _chunk()
    retriever = StubRetriever([chunk])
    provider = FakeProvider(["The Edit and Explore tool ", "updates live."])
    cache = StubSemanticCache(hit=None)
    deps = DefaultDeps(
        retriever=retriever,
        provider=provider,
        classifier=StubClassifier(Scope.IN_SCOPE),
        cache=cache,
        router=StubIntentRouter(UseCase.FEATURE_QA),
    )
    graph = build_qa_graph(deps)

    result, answer = _run_graph(graph, "How does Edit and Explore work?")

    assert result["chunks"] == [chunk]
    assert len(provider.calls) == 1
    assert answer == "The Edit and Explore tool updates live."
    assert cache.stored == [
        ("How does Edit and Explore work?", "The Edit and Explore tool updates live.")
    ]
