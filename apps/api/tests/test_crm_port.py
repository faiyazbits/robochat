"""CRM port contract test.

A single ``_assert_crm_contract`` coroutine pins the behaviour every
:class:`~robochat_api.crm.port.CRMPort` adapter must honour, parametrised over
the in-memory adapter and the real :class:`MongoCRMAdapter` driven by an
in-memory ``mongomock_motor`` client — same assertions, both deterministic, no
server.
"""

from __future__ import annotations

import asyncio

import pytest
from mongomock_motor import AsyncMongoMockClient

from robochat_api.crm.memory import InMemoryCRMAdapter
from robochat_api.crm.models import (
    FeedbackDraft,
    FeedbackRecord,
    IssueDraft,
    IssueRecord,
)
from robochat_api.crm.mongo import MongoCRMAdapter


async def _assert_crm_contract(adapter) -> None:
    draft = IssueDraft(
        title="Search crashes",
        description="The app crashes when I open Search from Study List.",
        area="Search",
        severity="high",
    )

    record = await adapter.create_issue(draft, user_id="u1")
    assert isinstance(record, IssueRecord)
    assert record.id
    assert record.user_id == "u1"
    assert record.status == "open"
    assert record.created_at is not None
    assert record.title == "Search crashes"
    assert record.area == "Search"
    assert record.severity == "high"

    fetched = await adapter.read_issue(record.id)
    assert fetched == record

    assert await adapter.read_issue("missing") is None


async def _assert_feedback_contract(adapter) -> None:
    draft = FeedbackDraft(
        message="I love the new Study List, but search feels slow.",
        sentiment="positive",
        category="suggestion",
        area="Search",
    )

    record = await adapter.create_feedback(draft, user_id="u1")
    assert isinstance(record, FeedbackRecord)
    assert record.id
    assert record.user_id == "u1"
    assert record.status == "open"
    assert record.created_at is not None
    assert record.message == "I love the new Study List, but search feels slow."
    assert record.sentiment == "positive"
    assert record.category == "suggestion"
    assert record.area == "Search"

    fetched = await adapter.read_feedback(record.id)
    assert fetched == record

    assert await adapter.read_feedback("missing") is None


def test_in_memory_adapter_honours_contract() -> None:
    async def _run() -> None:
        adapter = InMemoryCRMAdapter()
        await _assert_crm_contract(adapter)
        await _assert_feedback_contract(adapter)

    asyncio.run(_run())


def test_mongo_adapter_honours_contract() -> None:
    async def _run() -> None:
        client = AsyncMongoMockClient(tz_aware=True)
        adapter = MongoCRMAdapter(client["robochat"], collection="issues")
        await _assert_crm_contract(adapter)
        await _assert_feedback_contract(adapter)

    asyncio.run(_run())
