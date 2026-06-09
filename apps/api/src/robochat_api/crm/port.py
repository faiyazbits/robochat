"""The CRM port: the typed seam for persisting collected records.

Mirrors the ``Classifier`` / ``LLMProvider`` Protocol style elsewhere in the
codebase. Covers Issue and Feedback; FeatureRequest is added by its own later
issue against the same seam.
"""

from __future__ import annotations

from typing import Protocol

from robochat_api.crm.models import (
    FeedbackDraft,
    FeedbackRecord,
    IssueDraft,
    IssueRecord,
)


class CRMPort(Protocol):
    """The swappable contract for persisting and reading issues and feedback."""

    async def create_issue(
        self, draft: IssueDraft, *, user_id: str
    ) -> IssueRecord:
        ...

    async def read_issue(self, issue_id: str) -> IssueRecord | None:
        ...

    async def create_feedback(
        self, draft: FeedbackDraft, *, user_id: str
    ) -> FeedbackRecord:
        ...

    async def read_feedback(self, feedback_id: str) -> FeedbackRecord | None:
        ...
