"""The compiled Feature-Q&A LangGraph with a topical guardrail at the front:
``START -> guardrail -> { refuse -> END | retrieve -> generate -> END }``.

The compiled graph is exposed as a module-level singleton ``qa_graph`` built
from the production defaults. Tests build their own graph with
:func:`build_qa_graph` and a stub :class:`GraphDeps`.
"""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from robochat_api.config import get_settings
from robochat_api.graph.nodes import (
    DefaultDeps,
    GraphDeps,
    cache_node,
    collect_feedback_node,
    collect_issue_node,
    generate_node,
    guardrail_node,
    refuse_node,
    retrieve_node,
    supervisor_node,
)
from robochat_api.graph.state import QAState, Scope, UseCase
from robochat_api.llm.classifier import LLMClassifier
from robochat_api.llm.provider import get_provider as _default_get_provider
from robochat_api.llm.router import LLMIntentRouter
from robochat_api.rag.cache import NullSemanticCache, QdrantSemanticCache
from robochat_api.rag.retrieve import get_retriever as _default_get_retriever


def _route_on_scope(state: QAState) -> str:
    """Conditional-edge selector: in-scope messages go to the supervisor, the
    rest refuse.

    Reads ``scope`` only — the guardrail node is what sets it. The return value
    must be a key in the path map passed to ``add_conditional_edges``.
    """
    return "supervisor" if state.get("scope") == Scope.IN_SCOPE else "refuse"


def _route_on_use_case(state: QAState) -> str:
    """Conditional-edge selector: issue-collection runs the collect_issue flow,
    feedback-collection runs collect_feedback; everything else falls through to
    the Feature-Q&A cache path (which is untouched)."""
    use_case = state.get("use_case")
    if use_case == UseCase.ISSUE_COLLECTION:
        return "collect_issue"
    if use_case == UseCase.FEEDBACK_COLLECTION:
        return "collect_feedback"
    return "cache"


def _route_on_cache(state: QAState) -> str:
    """Conditional-edge selector: a cache hit short-circuits to END, a miss
    falls through to retrieve."""
    return "end" if state.get("cache_hit") else "retrieve"


def build_qa_graph(deps: GraphDeps):
    """Compile the guardrailed QA graph against an explicit dependency bundle."""

    async def _guardrail(state: QAState) -> dict[str, object]:
        return await guardrail_node(state, deps=deps)

    async def _supervisor(state: QAState) -> dict[str, object]:
        return await supervisor_node(state, deps=deps)

    async def _refuse(state: QAState) -> dict[str, object]:
        return await refuse_node(state, deps=deps)

    async def _cache(state: QAState) -> dict[str, object]:
        return await cache_node(state, deps=deps)

    async def _retrieve(state: QAState) -> dict[str, object]:
        return await retrieve_node(state, deps=deps)

    async def _generate(state: QAState) -> dict[str, object]:
        return await generate_node(state, deps=deps)

    async def _collect_issue(state: QAState) -> dict[str, object]:
        return await collect_issue_node(state, deps=deps)

    async def _collect_feedback(state: QAState) -> dict[str, object]:
        return await collect_feedback_node(state, deps=deps)

    builder = StateGraph(QAState)
    builder.add_node("guardrail", _guardrail)
    builder.add_node("supervisor", _supervisor)
    builder.add_node("refuse", _refuse)
    builder.add_node("cache", _cache)
    builder.add_node("retrieve", _retrieve)
    builder.add_node("generate", _generate)
    builder.add_node("collect_issue", _collect_issue)
    builder.add_node("collect_feedback", _collect_feedback)
    builder.add_edge(START, "guardrail")
    builder.add_conditional_edges(
        "guardrail",
        _route_on_scope,
        {"supervisor": "supervisor", "refuse": "refuse"},
    )
    builder.add_conditional_edges(
        "supervisor",
        _route_on_use_case,
        {
            "cache": "cache",
            "collect_issue": "collect_issue",
            "collect_feedback": "collect_feedback",
        },
    )
    builder.add_conditional_edges(
        "cache",
        _route_on_cache,
        {"retrieve": "retrieve", "end": END},
    )
    builder.add_edge("refuse", END)
    builder.add_edge("retrieve", "generate")
    builder.add_edge("generate", END)
    builder.add_edge("collect_issue", END)
    builder.add_edge("collect_feedback", END)
    return builder.compile()


def default_deps() -> DefaultDeps:
    """The production dependency bundle: cached retriever + cached provider,
    with a classifier and supervisor router backed by the same provider, and a
    CRM adapter (Mongo when configured, else in-memory)."""
    provider = _default_get_provider()
    settings = get_settings()
    cache = (
        QdrantSemanticCache(settings)
        if settings.cache_enabled
        else NullSemanticCache()
    )
    if settings.crm_backend == "mongo":
        from robochat_api.crm.mongo import from_settings as _crm_from_settings

        crm = _crm_from_settings(settings)
    else:
        from robochat_api.crm.memory import InMemoryCRMAdapter

        crm = InMemoryCRMAdapter()
    return DefaultDeps(
        retriever=_default_get_retriever(),
        provider=provider,
        classifier=LLMClassifier(provider),
        cache=cache,
        router=LLMIntentRouter(provider),
        crm=crm,
    )


# Module-level singleton; the streaming bridge invokes this in production.
qa_graph = build_qa_graph(default_deps())
