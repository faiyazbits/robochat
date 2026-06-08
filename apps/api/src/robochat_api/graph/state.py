"""LangGraph state for the Feature-Q&A sub-agent."""

from __future__ import annotations

from collections.abc import AsyncIterator
from enum import Enum
from typing import TypedDict

from robochat_api.rag.retrieve import RetrievedChunk


class Scope(str, Enum):
    """The 3-way guardrail classification of an incoming message.

    Backed by ``str`` so it serialises to plain JSON and compares equal to the
    raw label strings the classifier emits.
    """

    IN_SCOPE = "in_scope"
    OFF_TOPIC = "off_topic"
    MATH_TUTORING = "math_tutoring"


class QAState(TypedDict, total=False):
    """The mutable per-turn state passed through the QA graph.

    Fields are deliberately optional (``total=False``) so nodes can return
    partial updates and the LangGraph reducer applies them in place.
    """

    question: str
    user_id: str
    scope: Scope
    chunks: list[RetrievedChunk]
    answer_stream: AsyncIterator[str] | None
    final_answer: str
    query_vector: list[float]
    cache_hit: dict[str, float] | None   # {"similarity": 0.97} on a hit, else absent/None
