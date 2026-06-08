"""LangGraph state for the Feature-Q&A sub-agent."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import TypedDict

from robochat_api.rag.retrieve import RetrievedChunk


class QAState(TypedDict, total=False):
    """The mutable per-turn state passed through the QA graph.

    Fields are deliberately optional (``total=False``) so nodes can return
    partial updates and the LangGraph reducer applies them in place.
    """

    question: str
    user_id: str
    chunks: list[RetrievedChunk]
    answer_stream: AsyncIterator[str] | None
    final_answer: str
