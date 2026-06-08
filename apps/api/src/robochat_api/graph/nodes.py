"""Pure node functions for the Feature-Q&A graph.

Nodes take the per-turn state plus a :class:`GraphDeps` injection, do their
work, and return a partial state update. They do *not* emit SSE frames; the
``streaming.bridge`` is the single place that maps graph progress to events.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Protocol

from robochat_api.graph.state import QAState
from robochat_api.llm.provider import ChatMessage, LLMProvider
from robochat_api.rag.retrieve import RetrievedChunk, Retriever

PromptBuilder = Callable[[str, list[RetrievedChunk]], list[ChatMessage]]


class GraphDeps(Protocol):
    """The minimal injection surface the QA graph nodes need.

    ``retriever`` produces chunks, ``provider`` produces a streamed answer,
    ``prompt`` turns (question, chunks) into the chat prompt the provider
    sees. Tests swap any of the three.
    """

    retriever: Retriever
    provider: LLMProvider
    prompt: PromptBuilder


def build_grounded_prompt(
    question: str, chunks: list[RetrievedChunk]
) -> list[ChatMessage]:
    """Assemble a grounded chat prompt: a system instruction that demands
    citations and a user turn that pastes the retrieved chunks verbatim.
    """
    if chunks:
        body = "\n\n".join(
            f"[{i + 1}] ({chunk.source_doc}, {chunk.section})\n{chunk.text}"
            for i, chunk in enumerate(chunks)
        )
    else:
        body = "(no context retrieved)"
    return [
        ChatMessage(
            role="system",
            content=(
                "You are a Robogebra product-support assistant. "
                "Answer using ONLY the provided context. Cite the source doc "
                "for every claim. If the context is insufficient, say so."
            ),
        ),
        ChatMessage(
            role="user",
            content=f"Context:\n{body}\n\nQuestion: {question}",
        ),
    ]


@dataclass
class DefaultDeps:
    """Production bindings for the graph dependencies."""

    retriever: Retriever
    provider: LLMProvider
    prompt: PromptBuilder = build_grounded_prompt


async def retrieve_node(state: QAState, *, deps: GraphDeps) -> dict[str, object]:
    """Embed the question and pull the top-k chunks from Qdrant."""
    question = state["question"]
    chunks = await deps.retriever.search(question)
    return {"chunks": chunks}


async def generate_node(
    state: QAState, *, deps: GraphDeps
) -> dict[str, object]:
    """Build the grounded prompt and ask the provider to stream an answer."""
    question = state["question"]
    chunks = state.get("chunks", [])
    messages = deps.prompt(question, chunks)
    stream: AsyncIterator[str] = deps.provider.stream_chat(messages)
    return {"answer_stream": stream, "final_answer": ""}
