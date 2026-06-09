"""LangGraph state for the Feature-Q&A sub-agent."""

from __future__ import annotations

from collections.abc import AsyncIterator
from enum import Enum
from typing import TypedDict

from pydantic import BaseModel

from robochat_api.rag.retrieve import RetrievedChunk


class Scope(str, Enum):
    """The 3-way guardrail classification of an incoming message.

    Backed by ``str`` so it serialises to plain JSON and compares equal to the
    raw label strings the classifier emits.
    """

    IN_SCOPE = "in_scope"
    OFF_TOPIC = "off_topic"
    MATH_TUTORING = "math_tutoring"


class UseCase(str, Enum):
    """The supervisor's intent routing of an in-scope message.

    Backed by ``str`` so it serialises to plain JSON and compares equal to the
    raw label strings the router emits. Feature-request is added by its own
    later issue.
    """

    FEATURE_QA = "feature_qa"
    ISSUE_COLLECTION = "issue_collection"
    FEEDBACK_COLLECTION = "feedback_collection"


class IssueToolInvocation(BaseModel):
    """A structured record of one tool invocation the bridge turns into
    ``tool_started`` / ``tool_result`` events. Nodes never emit events
    themselves; they leave these on the state instead."""

    tool: str
    args: dict[str, object]
    ok: bool
    summary: str | None = None


class QAState(TypedDict, total=False):
    """The mutable per-turn state passed through the QA graph.

    Fields are deliberately optional (``total=False``) so nodes can return
    partial updates and the LangGraph reducer applies them in place.
    """

    question: str
    user_id: str
    screenshot_keys: list[str]
    scope: Scope
    use_case: UseCase
    chunks: list[RetrievedChunk]
    answer_stream: AsyncIterator[str] | None
    final_answer: str
    query_vector: list[float]
    cache_hit: dict[str, float] | None   # {"similarity": 0.97} on a hit, else absent/None
    tool_invocations: list[IssueToolInvocation]
