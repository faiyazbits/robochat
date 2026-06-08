"""Topical-guardrail classifier seam.

The :class:`Classifier` protocol is a dependency seam independent of the
generation provider: it maps an incoming message to a 3-way :class:`Scope`
(``in_scope`` / ``off_topic`` / ``math_tutoring``). Keeping the routing
decision decoupled from answer generation lets graph-seam tests stub it
deterministically with :class:`StubClassifier`.

The default :class:`LLMClassifier` reuses the existing :class:`LLMProvider`:
it drains a non-streamed classification into a string and coerces it to a
:class:`Scope`.
"""

from __future__ import annotations

from typing import Protocol

from robochat_api.graph.state import Scope
from robochat_api.llm.provider import ChatMessage, LLMProvider

_SYSTEM_PROMPT = (
    "You are a topical guardrail for Robogebra's product-support assistant. "
    "Classify the user's message into exactly one label:\n"
    "- in_scope: a question about Robogebra product features, usage, or support.\n"
    "- math_tutoring: a request to solve, explain, or tutor a math problem "
    "(this belongs to Robogebra's separate in-app AI Assistant, not support).\n"
    "- off_topic: anything else unrelated to Robogebra product support.\n"
    "Reply with ONLY the single label and nothing else."
)


class Classifier(Protocol):
    """The swappable contract: map a question to a :class:`Scope`."""

    async def classify(self, question: str) -> Scope:
        ...


class LLMClassifier:
    """Classify a message into a :class:`Scope` using the shared provider.

    Drains a non-streamed (temperature 0) classification into a string and maps
    it via a fault-tolerant :meth:`_coerce`. An ambiguous response defaults to
    ``IN_SCOPE`` so a flaky classifier never blocks a legitimate support
    question.
    """

    def __init__(self, provider: LLMProvider) -> None:
        self._provider = provider

    async def classify(self, question: str) -> Scope:
        messages = [
            ChatMessage(role="system", content=_SYSTEM_PROMPT),
            ChatMessage(role="user", content=question),
        ]
        pieces: list[str] = []
        async for piece in self._provider.stream_chat(messages, temperature=0.0):
            pieces.append(piece)
        return self._coerce("".join(pieces))

    @staticmethod
    def _coerce(raw: str) -> Scope:
        """Map free-form classifier output to a :class:`Scope`.

        Substring match against the known labels; ambiguous → ``IN_SCOPE``.
        ``math_tutoring`` and ``off_topic`` are checked before ``in_scope``
        because the latter is the permissive default.
        """
        text = raw.strip().lower()
        if Scope.MATH_TUTORING.value in text:
            return Scope.MATH_TUTORING
        if Scope.OFF_TOPIC.value in text:
            return Scope.OFF_TOPIC
        return Scope.IN_SCOPE


class StubClassifier:
    """Deterministic test double: returns a fixed decision and records calls.

    Parallels :class:`robochat_api.llm.provider.FakeProvider`.
    """

    def __init__(self, decision: Scope) -> None:
        self._decision = decision
        self.calls: list[str] = []

    async def classify(self, question: str) -> Scope:
        self.calls.append(question)
        return self._decision
