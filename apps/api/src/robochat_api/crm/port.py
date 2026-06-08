"""The CRM port: the typed seam for persisting collected records.

Mirrors the ``Classifier`` / ``LLMProvider`` Protocol style elsewhere in the
codebase. This issue covers Issue only; Feedback / FeatureRequest are added by
their own later issues against the same seam.
"""

from __future__ import annotations

from typing import Protocol

from robochat_api.crm.models import IssueDraft, IssueRecord


class CRMPort(Protocol):
    """The swappable contract for persisting and reading issues."""

    async def create_issue(
        self, draft: IssueDraft, *, user_id: str
    ) -> IssueRecord:
        ...

    async def read_issue(self, issue_id: str) -> IssueRecord | None:
        ...
