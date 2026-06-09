"""In-memory CRM adapter.

The deterministic test double for graph-seam tests (the CRM analogue of
``StubClassifier`` / ``FakeProvider``) and the default adapter when Mongo is not
configured. Dict-backed; generates ``id`` via :func:`uuid4` and stamps
``created_at``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from robochat_api.crm.models import (
    FeedbackDraft,
    FeedbackRecord,
    IssueDraft,
    IssueRecord,
)


class InMemoryCRMAdapter:
    """A process-local, dict-backed :class:`~robochat_api.crm.port.CRMPort`."""

    def __init__(self) -> None:
        self._issues: dict[str, IssueRecord] = {}
        self._feedback: dict[str, FeedbackRecord] = {}

    async def create_issue(
        self, draft: IssueDraft, *, user_id: str
    ) -> IssueRecord:
        record = IssueRecord(
            **draft.model_dump(),
            id=str(uuid4()),
            user_id=user_id,
            created_at=datetime.now(tz=timezone.utc),
        )
        self._issues[record.id] = record
        return record

    async def read_issue(self, issue_id: str) -> IssueRecord | None:
        return self._issues.get(issue_id)

    async def create_feedback(
        self, draft: FeedbackDraft, *, user_id: str
    ) -> FeedbackRecord:
        record = FeedbackRecord(
            **draft.model_dump(),
            id=str(uuid4()),
            user_id=user_id,
            created_at=datetime.now(tz=timezone.utc),
        )
        self._feedback[record.id] = record
        return record

    async def read_feedback(self, feedback_id: str) -> FeedbackRecord | None:
        return self._feedback.get(feedback_id)
