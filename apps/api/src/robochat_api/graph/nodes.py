"""Pure node functions for the Feature-Q&A graph.

Nodes take the per-turn state plus a :class:`GraphDeps` injection, do their
work, and return a partial state update. They do *not* emit SSE frames; the
``streaming.bridge`` is the single place that maps graph progress to events.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Protocol

from robochat_api.graph.state import QAState, Scope
from robochat_api.llm.classifier import Classifier, LLMClassifier
from robochat_api.llm.provider import ChatMessage, LLMProvider
from robochat_api.rag.cache import (
    NullSemanticCache,
    QdrantSemanticCache,
    SemanticCache,
)
from robochat_api.rag.retrieve import RetrievedChunk, Retriever

PromptBuilder = Callable[[str, list[RetrievedChunk]], list[ChatMessage]]

# Canned refusals streamed verbatim (per-word) so the bridge consumes them
# exactly like a real answer. The math copy points the user to Robogebra's
# separate in-app AI Assistant.
OFF_TOPIC_REFUSAL = (
    "I'm Robogebra's product-support assistant, so I can only help with "
    "questions about Robogebra's features and how to use them. I can't help "
    "with that one, but I'm happy to answer anything about the product."
)
MATH_TUTORING_REFUSAL = (
    "I'm Robogebra's product-support assistant, so I help with questions about "
    "the product itself rather than solving math problems. For math tutoring, "
    "please use the in-app AI Assistant inside Robogebra — it's built for that. "
    "I'm here if you have any questions about how the product works."
)


class GraphDeps(Protocol):
    """The minimal injection surface the QA graph nodes need.

    ``retriever`` produces chunks, ``provider`` produces a streamed answer,
    ``prompt`` turns (question, chunks) into the chat prompt the provider
    sees, ``classifier`` decides the guardrail scope. Tests swap any of them.
    """

    retriever: Retriever
    provider: LLMProvider
    prompt: PromptBuilder
    classifier: Classifier
    cache: SemanticCache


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
    classifier: Classifier = field(default=None)  # type: ignore[assignment]
    cache: SemanticCache = field(default=None)  # type: ignore[assignment]

    def __post_init__(self) -> None:
        # Default the classifier to one backed by the same provider, so callers
        # passing only retriever/provider keep working.
        if self.classifier is None:
            self.classifier = LLMClassifier(self.provider)
        # Default the cache the same way: a Qdrant-backed cache when enabled,
        # a no-op cache otherwise.
        if self.cache is None:
            from robochat_api.config import get_settings

            settings = get_settings()
            self.cache = (
                QdrantSemanticCache(settings)
                if settings.cache_enabled
                else NullSemanticCache()
            )


def _token_stream(text: str) -> AsyncIterator[str]:
    """Replay ``text`` as word-split token-like pieces, so the bridge consumes
    a canned/cached answer exactly like a real provider stream."""

    async def _stream() -> AsyncIterator[str]:
        words = text.split(" ")
        for i, word in enumerate(words):
            yield word if i == len(words) - 1 else f"{word} "

    return _stream()


async def retrieve_node(state: QAState, *, deps: GraphDeps) -> dict[str, object]:
    """Embed the question and pull the top-k chunks from Qdrant."""
    question = state["question"]
    chunks = await deps.retriever.search(question)
    return {"chunks": chunks}


async def generate_node(
    state: QAState, *, deps: GraphDeps
) -> dict[str, object]:
    """Build the grounded prompt and ask the provider to stream an answer.

    Wraps the provider stream with write-through: when the stream is fully
    drained the complete answer is written to the semantic cache. Generate is
    only reachable on a cache-miss in-scope turn, so "always store on
    completion" is correct. A client disconnect that leaves the stream
    undrained simply skips the store (we never cache partial answers).
    """
    question = state["question"]
    chunks = state.get("chunks", [])
    messages = deps.prompt(question, chunks)
    inner = deps.provider.stream_chat(messages)
    vector = state.get("query_vector")

    async def _store_on_complete() -> AsyncIterator[str]:
        pieces: list[str] = []
        async for piece in inner:
            pieces.append(piece)
            yield piece
        await deps.cache.store(question, "".join(pieces), vector=vector)

    return {"answer_stream": _store_on_complete(), "final_answer": ""}


async def cache_node(state: QAState, *, deps: GraphDeps) -> dict[str, object]:
    """Look up the question in the semantic cache.

    On a miss only the computed query vector is stashed (so the write-through
    in :func:`generate_node` reuses it — one embed per cache turn). On a hit the
    cached answer is replayed as a token stream and retrieve+generate are
    short-circuited by the routing.
    """
    lookup = await deps.cache.lookup(state["question"])
    if lookup.hit is None:
        return {"query_vector": lookup.vector}
    return {
        "query_vector": lookup.vector,
        "cache_hit": {"similarity": lookup.hit.similarity},
        "answer_stream": _token_stream(lookup.hit.answer),
        "final_answer": "",
        "chunks": [],
    }


async def guardrail_node(state: QAState, *, deps: GraphDeps) -> dict[str, object]:
    """Classify the message into a :class:`Scope`; routing reads it downstream."""
    scope = await deps.classifier.classify(state["question"])
    return {"scope": scope}


async def refuse_node(state: QAState, *, deps: GraphDeps) -> dict[str, object]:
    """Stream a canned refusal for an off-topic or math-tutoring message.

    Mirrors :func:`generate_node`'s shape (an ``answer_stream`` of token-like
    pieces) so the bridge streams it identically to a real answer.
    """
    message = (
        MATH_TUTORING_REFUSAL
        if state.get("scope") == Scope.MATH_TUTORING
        else OFF_TOPIC_REFUSAL
    )
    return {"answer_stream": _token_stream(message), "final_answer": "", "chunks": []}
