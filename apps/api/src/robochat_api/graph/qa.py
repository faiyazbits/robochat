"""The compiled Feature-Q&A LangGraph: ``START -> retrieve -> generate -> END``.

The compiled graph is exposed as a module-level singleton ``qa_graph`` built
from the production defaults. Tests build their own graph with
:func:`build_qa_graph` and a stub :class:`GraphDeps`.
"""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from robochat_api.graph.nodes import (
    DefaultDeps,
    GraphDeps,
    generate_node,
    retrieve_node,
)
from robochat_api.graph.state import QAState
from robochat_api.llm.provider import get_provider as _default_get_provider
from robochat_api.rag.retrieve import get_retriever as _default_get_retriever


def build_qa_graph(deps: GraphDeps):
    """Compile a minimal QA graph against an explicit dependency bundle."""

    async def _retrieve(state: QAState) -> dict[str, object]:
        return await retrieve_node(state, deps=deps)

    async def _generate(state: QAState) -> dict[str, object]:
        return await generate_node(state, deps=deps)

    builder = StateGraph(QAState)
    builder.add_node("retrieve", _retrieve)
    builder.add_node("generate", _generate)
    builder.add_edge(START, "retrieve")
    builder.add_edge("retrieve", "generate")
    builder.add_edge("generate", END)
    return builder.compile()


def default_deps() -> DefaultDeps:
    """The production dependency bundle: cached retriever + cached provider."""
    return DefaultDeps(retriever=_default_get_retriever(), provider=_default_get_provider())


# Module-level singleton; the streaming bridge invokes this in production.
qa_graph = build_qa_graph(default_deps())
