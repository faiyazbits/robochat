"""CRM records for the Issue Collection flow.

:class:`IssueDraft` is dual-purpose: it is the ``file_issue`` tool's argument
schema *and* the create input. Its JSON schema (``model_json_schema``) drives
both Pydantic validation and the tool definition the LLM sees, so the required
fields (``title``, ``description``, ``area``) are exactly what make an issue
"well-formed". :class:`IssueRecord` is the persisted shape returned by the
:class:`~robochat_api.crm.port.CRMPort` adapters.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class IssueDraft(BaseModel):
    """The well-formed issue the agent gathers before filing.

    Required fields (``title``, ``description``, ``area``) gate what counts as
    complete; everything else is optional. Used both as the ``file_issue`` tool
    schema and as the create input to the CRM port.
    """

    title: str = Field(description="A short, descriptive summary of the issue.")
    description: str = Field(
        description="A detailed description of what went wrong or what is needed."
    )
    area: str = Field(
        description=(
            "Which Robogebra feature or part the issue is about "
            "(e.g. Search, Study List, Edit and Explore)."
        )
    )
    steps_to_reproduce: str | None = Field(
        default=None,
        description="Optional step-by-step reproduction of the problem.",
    )
    severity: Literal["low", "medium", "high"] = Field(
        default="medium", description="How severe the issue is."
    )
    screenshot_keys: list[str] = Field(
        default_factory=list,
        description="Storage keys for attached screenshots (upload added later).",
    )


class IssueRecord(IssueDraft):
    """A persisted issue: an :class:`IssueDraft` plus identity and lifecycle."""

    id: str
    user_id: str
    status: str = "open"
    created_at: datetime
