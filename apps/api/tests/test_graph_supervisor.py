"""Compiled-graph tests for the supervisor router + Issue Collection flow.

Drives ``build_qa_graph`` end-to-end with stub dependencies (no Mongo, no LLM,
no FastAPI). Covers routing (Feature-Q&A vs. Issue Collection), tool-arg
extraction into the CRM, and the clarifying-question path. Async tests use
``asyncio.run`` directly, matching ``test_graph_qa.py``.
"""

from __future__ import annotations

import asyncio

from robochat_api.crm.memory import InMemoryCRMAdapter
from robochat_api.crm.models import IssueDraft
from robochat_api.graph.nodes import DefaultDeps
from robochat_api.graph.qa import build_qa_graph
from robochat_api.graph.state import Scope, UseCase
from robochat_api.llm.classifier import StubClassifier
from robochat_api.llm.provider import (
    FakeProvider,
    FakeToolCallingProvider,
    ProposedToolCall,
    ToolCallingTurn,
)
from robochat_api.llm.router import LLMIntentRouter, StubIntentRouter
from robochat_api.rag.cache import StubSemanticCache
from robochat_api.rag.retrieve import RetrievedChunk


class StubRetriever:
    """Returns a fixed list of chunks regardless of the query."""

    def __init__(self, chunks: list[RetrievedChunk]) -> None:
        self._chunks = chunks
        self.queries: list[str] = []

    async def search(self, query: str, *, top_k: int | None = None) -> list[RetrievedChunk]:
        self.queries.append(query)
        return self._chunks


def _chunk() -> RetrievedChunk:
    return RetrievedChunk(
        text="Edit and Explore lets you tweak a construction and watch it update live.",
        source_doc="Edit_and_Explore",
        feature="Edit and Explore",
        section="page-1",
        page=1,
        score=0.9,
    )


def _run_graph(
    graph, question: str, *, screenshot_keys: list[str] | None = None
) -> tuple[dict[str, object], str]:
    async def _run() -> tuple[dict[str, object], str]:
        state: dict[str, object] = {"question": question, "user_id": "u1"}
        if screenshot_keys is not None:
            state["screenshot_keys"] = screenshot_keys
        result = await graph.ainvoke(state)
        answer = "".join([piece async for piece in result["answer_stream"]])
        return result, answer

    return asyncio.run(_run())


def test_feature_qa_routing_runs_retrieve_generate() -> None:
    retriever = StubRetriever([_chunk()])
    provider = FakeProvider(["The Edit and Explore tool ", "updates live."])
    tool_provider = FakeToolCallingProvider([])  # must never be called
    deps = DefaultDeps(
        retriever=retriever,
        provider=provider,
        classifier=StubClassifier(Scope.IN_SCOPE),
        cache=StubSemanticCache(hit=None),
        router=StubIntentRouter(UseCase.FEATURE_QA),
        tool_provider=tool_provider,
        crm=InMemoryCRMAdapter(),
    )
    graph = build_qa_graph(deps)

    result, answer = _run_graph(graph, "How does Edit and Explore work?")

    # Feature-Q&A: retrieve+generate ran, the issue path was untouched.
    assert result["use_case"] == UseCase.FEATURE_QA
    assert retriever.queries == ["How does Edit and Explore work?"]
    assert answer == "The Edit and Explore tool updates live."
    assert tool_provider.calls == []
    assert "tool_invocations" not in result or not result["tool_invocations"]


def test_issue_collection_routing_skips_retrieval() -> None:
    retriever = StubRetriever([_chunk()])
    provider = FakeProvider(["should-not-be-used"])
    tool_provider = FakeToolCallingProvider(
        [
            ToolCallingTurn(
                tool_calls=[
                    ProposedToolCall(
                        name="file_issue",
                        arguments={
                            "title": "Search crashes",
                            "description": "Crashes when opening Search.",
                            "area": "Search",
                        },
                    )
                ]
            )
        ]
    )
    crm = InMemoryCRMAdapter()
    deps = DefaultDeps(
        retriever=retriever,
        provider=provider,
        classifier=StubClassifier(Scope.IN_SCOPE),
        cache=StubSemanticCache(hit=None),
        router=StubIntentRouter(UseCase.ISSUE_COLLECTION),
        tool_provider=tool_provider,
        crm=crm,
    )
    graph = build_qa_graph(deps)

    result, _answer = _run_graph(graph, "Search crashes when I open it")

    # Issue Collection: the retriever and Q&A provider were never touched.
    assert result["use_case"] == UseCase.ISSUE_COLLECTION
    assert retriever.queries == []
    assert provider.calls == []


def test_tool_call_extracts_draft_and_files_issue() -> None:
    args = {
        "title": "Search crashes",
        "description": "The app crashes when I open Search from Study List.",
        "area": "Search",
        "severity": "high",
    }
    tool_provider = FakeToolCallingProvider(
        [ToolCallingTurn(tool_calls=[ProposedToolCall(name="file_issue", arguments=args)])]
    )
    crm = InMemoryCRMAdapter()
    deps = DefaultDeps(
        retriever=StubRetriever([]),
        provider=FakeProvider(["unused"]),
        classifier=StubClassifier(Scope.IN_SCOPE),
        cache=StubSemanticCache(hit=None),
        router=StubIntentRouter(UseCase.ISSUE_COLLECTION),
        tool_provider=tool_provider,
        crm=crm,
    )
    graph = build_qa_graph(deps)

    result, answer = _run_graph(graph, "Search crashes from Study List, urgent")

    # Exactly one ok=True invocation was recorded.
    invocations = result["tool_invocations"]
    assert len(invocations) == 1
    assert invocations[0].tool == "file_issue"
    assert invocations[0].ok is True

    # The CRM received a validated IssueDraft matching the tool args.
    summary = invocations[0].summary or ""
    issue_id = summary.removeprefix("Filed issue ").strip()

    async def _read():
        return await crm.read_issue(issue_id)

    stored = asyncio.run(_read())
    assert stored is not None
    assert stored.title == "Search crashes"
    assert stored.area == "Search"
    assert stored.severity == "high"
    assert stored.user_id == "u1"
    assert IssueDraft.model_validate(args).title == stored.title

    # The streamed answer is the filed-confirmation carrying the ref.
    assert "filed your issue" in answer.lower()
    assert issue_id in answer


def test_screenshot_keys_from_state_merge_onto_persisted_draft() -> None:
    # The tool args deliberately omit screenshot_keys (the field is excluded
    # from the tool surface); the keys arrive on the state instead.
    args = {
        "title": "Search crashes",
        "description": "The app crashes when I open Search.",
        "area": "Search",
    }
    tool_provider = FakeToolCallingProvider(
        [ToolCallingTurn(tool_calls=[ProposedToolCall(name="file_issue", arguments=args)])]
    )
    crm = InMemoryCRMAdapter()
    deps = DefaultDeps(
        retriever=StubRetriever([]),
        provider=FakeProvider(["unused"]),
        classifier=StubClassifier(Scope.IN_SCOPE),
        cache=StubSemanticCache(hit=None),
        router=StubIntentRouter(UseCase.ISSUE_COLLECTION),
        tool_provider=tool_provider,
        crm=crm,
    )
    graph = build_qa_graph(deps)

    keys = ["screenshots/u1/abc-shot.png", "screenshots/u1/def-shot2.png"]
    result, answer = _run_graph(
        graph, "Search crashes from Study List", screenshot_keys=keys
    )

    # The tool never saw screenshot_keys in its argument schema...
    _messages, tools = tool_provider.calls[0]
    assert "screenshot_keys" not in tools[0].parameters["properties"]

    # ...yet the persisted record carries the server-authoritative keys.
    issue_id = (result["tool_invocations"][0].summary or "").removeprefix(
        "Filed issue "
    ).strip()
    stored = asyncio.run(crm.read_issue(issue_id))
    assert stored is not None
    assert stored.screenshot_keys == keys
    # The confirmation acknowledges the attachments.
    assert "2 screenshots attached" in answer


def test_missing_field_asks_clarifying_question_without_filing() -> None:
    clarify = "Which feature is affected, and what exactly goes wrong?"
    tool_provider = FakeToolCallingProvider([ToolCallingTurn(text=clarify)])
    crm = InMemoryCRMAdapter()
    deps = DefaultDeps(
        retriever=StubRetriever([]),
        provider=FakeProvider(["unused"]),
        classifier=StubClassifier(Scope.IN_SCOPE),
        cache=StubSemanticCache(hit=None),
        router=StubIntentRouter(UseCase.ISSUE_COLLECTION),
        tool_provider=tool_provider,
        crm=crm,
    )
    graph = build_qa_graph(deps)

    result, answer = _run_graph(graph, "Something is broken")

    # No CRM write, no successful invocation, and the clarifying question is
    # streamed back verbatim.
    assert result["tool_invocations"] == []
    assert answer == clarify


def test_router_coerce_maps_labels() -> None:
    # The distinct substrings ("issue_collection" vs "feedback_collection")
    # keep the substring-ordering in _coerce safe.
    assert (
        LLMIntentRouter._coerce("feedback_collection")
        == UseCase.FEEDBACK_COLLECTION
    )
    assert (
        LLMIntentRouter._coerce("issue_collection")
        == UseCase.ISSUE_COLLECTION
    )
    assert LLMIntentRouter._coerce("feature_qa") == UseCase.FEATURE_QA
    # Ambiguous output falls back to the safe, read-only Feature-Q&A path.
    assert LLMIntentRouter._coerce("who knows") == UseCase.FEATURE_QA


def test_feedback_collection_routing_skips_retrieval() -> None:
    retriever = StubRetriever([_chunk()])
    provider = FakeProvider(["should-not-be-used"])
    tool_provider = FakeToolCallingProvider(
        [
            ToolCallingTurn(
                tool_calls=[
                    ProposedToolCall(
                        name="submit_feedback",
                        arguments={"message": "Love the new Study List!"},
                    )
                ]
            )
        ]
    )
    crm = InMemoryCRMAdapter()
    deps = DefaultDeps(
        retriever=retriever,
        provider=provider,
        classifier=StubClassifier(Scope.IN_SCOPE),
        cache=StubSemanticCache(hit=None),
        router=StubIntentRouter(UseCase.FEEDBACK_COLLECTION),
        tool_provider=tool_provider,
        crm=crm,
    )
    graph = build_qa_graph(deps)

    result, _answer = _run_graph(graph, "I love the new Study List")

    # Feedback Collection: the retriever and Q&A provider were never touched.
    assert result["use_case"] == UseCase.FEEDBACK_COLLECTION
    assert retriever.queries == []
    assert provider.calls == []


def test_tool_call_persists_feedback() -> None:
    args = {
        "message": "I love the new Study List, but search feels slow.",
        "sentiment": "positive",
        "category": "suggestion",
        "area": "Search",
    }
    tool_provider = FakeToolCallingProvider(
        [
            ToolCallingTurn(
                tool_calls=[
                    ProposedToolCall(name="submit_feedback", arguments=args)
                ]
            )
        ]
    )
    crm = InMemoryCRMAdapter()
    deps = DefaultDeps(
        retriever=StubRetriever([]),
        provider=FakeProvider(["unused"]),
        classifier=StubClassifier(Scope.IN_SCOPE),
        cache=StubSemanticCache(hit=None),
        router=StubIntentRouter(UseCase.FEEDBACK_COLLECTION),
        tool_provider=tool_provider,
        crm=crm,
    )
    graph = build_qa_graph(deps)

    result, answer = _run_graph(
        graph, "I love the new Study List, but search feels slow"
    )

    # Exactly one ok=True invocation was recorded.
    invocations = result["tool_invocations"]
    assert len(invocations) == 1
    assert invocations[0].tool == "submit_feedback"
    assert invocations[0].ok is True

    # The CRM received a validated FeedbackDraft matching the tool args.
    summary = invocations[0].summary or ""
    feedback_id = summary.removeprefix("Logged feedback ").strip()

    async def _read():
        return await crm.read_feedback(feedback_id)

    stored = asyncio.run(_read())
    assert stored is not None
    assert stored.message == "I love the new Study List, but search feels slow."
    assert stored.sentiment == "positive"
    assert stored.category == "suggestion"
    assert stored.user_id == "u1"

    # The streamed confirmation carries the ref.
    assert "logged it" in answer.lower()
    assert feedback_id in answer


def test_feedback_missing_message_asks_clarifying_question() -> None:
    clarify = "What would you like to share about your experience?"
    tool_provider = FakeToolCallingProvider([ToolCallingTurn(text=clarify)])
    crm = InMemoryCRMAdapter()
    deps = DefaultDeps(
        retriever=StubRetriever([]),
        provider=FakeProvider(["unused"]),
        classifier=StubClassifier(Scope.IN_SCOPE),
        cache=StubSemanticCache(hit=None),
        router=StubIntentRouter(UseCase.FEEDBACK_COLLECTION),
        tool_provider=tool_provider,
        crm=crm,
    )
    graph = build_qa_graph(deps)

    result, answer = _run_graph(graph, "I have some thoughts")

    # No CRM write, no successful invocation, and the clarifying question is
    # streamed back verbatim.
    assert result["tool_invocations"] == []
    assert answer == clarify
