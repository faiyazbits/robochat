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

from robochat_api.graph.nodes import DefaultDeps
from robochat_api.graph.qa import build_qa_graph
from robochat_api.llm.provider import FakeProvider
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
    deps = DefaultDeps(retriever=retriever, provider=provider)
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
