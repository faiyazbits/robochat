"""Supervisor intent router seam.

The :class:`IntentRouter` protocol sits after the topical guardrail: it maps an
in-scope message to exactly one :class:`UseCase` (e.g. Feature-Q&A vs. Issue
Collection). It mirrors the ``Classifier`` seam in :mod:`robochat_api.llm.classifier`
— a routing decision decoupled from the flows themselves, so graph-seam tests
can stub it deterministically with :class:`StubIntentRouter`.

The default :class:`LLMIntentRouter` reuses the existing :class:`LLMProvider`
at temperature 0 and coerces the response to a :class:`UseCase`, defaulting to
the safe, read-only ``FEATURE_QA`` path when ambiguous.
"""

from __future__ import annotations

from typing import Protocol

from robochat_api.graph.state import UseCase
from robochat_api.llm.provider import ChatMessage, LLMProvider

_SYSTEM_PROMPT = (
    "You are the supervisor for Robogebra's product-support assistant. The "
    "message is already known to be in scope. Classify it into exactly one "
    "label:\n"
    "- feature_qa: a question about how a Robogebra feature works, usage, or "
    "general product support.\n"
    "- issue_collection: the user is reporting a bug, problem, or something "
    "broken that should be filed as an issue.\n"
    "- feedback_collection: the user is giving feedback, praise, a suggestion, "
    "or a general opinion — not reporting a bug and not asking a question.\n"
    "Reply with ONLY the single label and nothing else."
)


class IntentRouter(Protocol):
    """The swappable contract: map an in-scope question to a :class:`UseCase`."""

    async def route(self, question: str) -> UseCase:
        ...


class LLMIntentRouter:
    """Route a message into a :class:`UseCase` using the shared provider.

    Drains a non-streamed (temperature 0) classification into a string and maps
    it via a fault-tolerant :meth:`_coerce`. An ambiguous response defaults to
    ``FEATURE_QA`` — the safe, read-only path — directly parallel to
    :class:`~robochat_api.llm.classifier.LLMClassifier`.
    """

    def __init__(self, provider: LLMProvider) -> None:
        self._provider = provider

    async def route(self, question: str) -> UseCase:
        messages = [
            ChatMessage(role="system", content=_SYSTEM_PROMPT),
            ChatMessage(role="user", content=question),
        ]
        pieces: list[str] = []
        async for piece in self._provider.stream_chat(messages, temperature=0.0):
            pieces.append(piece)
        return self._coerce("".join(pieces))

    @staticmethod
    def _coerce(raw: str) -> UseCase:
        """Map free-form router output to a :class:`UseCase`; ambiguous →
        ``FEATURE_QA`` (the safe, read-only default)."""
        text = raw.strip().lower()
        if UseCase.ISSUE_COLLECTION.value in text:
            return UseCase.ISSUE_COLLECTION
        if UseCase.FEEDBACK_COLLECTION.value in text:
            return UseCase.FEEDBACK_COLLECTION
        return UseCase.FEATURE_QA


class StubIntentRouter:
    """Deterministic test double: returns a fixed decision and records calls.

    Parallels :class:`robochat_api.llm.classifier.StubClassifier`.
    """

    def __init__(self, decision: UseCase) -> None:
        self._decision = decision
        self.calls: list[str] = []

    async def route(self, question: str) -> UseCase:
        self.calls.append(question)
        return self._decision
