"""MongoDB CRM adapter, backed by ``motor`` (async).

Built lazily from settings so importing the module never opens a connection
(mirrors the lazy Qdrant/retriever pattern). The issue ``id`` is stored as the
document ``_id``; reads find by ``_id`` and re-validate to :class:`IssueRecord`.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from robochat_api.crm.models import (
    FeedbackDraft,
    FeedbackRecord,
    IssueDraft,
    IssueRecord,
)


class MongoCRMAdapter:
    """A ``motor``-backed :class:`~robochat_api.crm.port.CRMPort`.

    The constructor takes an :class:`AsyncIOMotorDatabase` handle plus collection
    names (issues and feedback live in separate collections); it never connects
    on its own. :func:`from_settings` builds the client lazily.
    """

    def __init__(
        self,
        database: Any,
        *,
        collection: str = "issues",
        feedback_collection: str = "feedback",
    ) -> None:
        self._collection = database[collection]
        self._feedback_collection = database[feedback_collection]

    async def create_issue(
        self, draft: IssueDraft, *, user_id: str
    ) -> IssueRecord:
        # Mongo (and mongomock) store datetimes at millisecond precision, so
        # truncate here and use a tz-aware client (see :func:`from_settings`)
        # so the returned record round-trips equal to a subsequent read.
        now = datetime.now(tz=timezone.utc)
        now = now.replace(microsecond=(now.microsecond // 1000) * 1000)
        record = IssueRecord(
            **draft.model_dump(),
            id=str(uuid4()),
            user_id=user_id,
            created_at=now,
        )
        doc = record.model_dump()
        doc["_id"] = doc.pop("id")
        await self._collection.insert_one(doc)
        return record

    async def read_issue(self, issue_id: str) -> IssueRecord | None:
        doc = await self._collection.find_one({"_id": issue_id})
        if doc is None:
            return None
        doc = dict(doc)
        doc["id"] = doc.pop("_id")
        return IssueRecord.model_validate(doc)

    async def create_feedback(
        self, draft: FeedbackDraft, *, user_id: str
    ) -> FeedbackRecord:
        # Same millisecond-truncation + tz-aware pattern as create_issue so the
        # returned record round-trips equal to a subsequent read.
        now = datetime.now(tz=timezone.utc)
        now = now.replace(microsecond=(now.microsecond // 1000) * 1000)
        record = FeedbackRecord(
            **draft.model_dump(),
            id=str(uuid4()),
            user_id=user_id,
            created_at=now,
        )
        doc = record.model_dump()
        doc["_id"] = doc.pop("id")
        await self._feedback_collection.insert_one(doc)
        return record

    async def read_feedback(self, feedback_id: str) -> FeedbackRecord | None:
        doc = await self._feedback_collection.find_one({"_id": feedback_id})
        if doc is None:
            return None
        doc = dict(doc)
        doc["id"] = doc.pop("_id")
        return FeedbackRecord.model_validate(doc)


def from_settings(settings: Any) -> MongoCRMAdapter:
    """Build a :class:`MongoCRMAdapter` from settings, opening the motor client
    lazily at call time (not at import)."""
    from motor.motor_asyncio import AsyncIOMotorClient

    # tz_aware so stored ``created_at`` reads back as a tz-aware UTC datetime.
    client = AsyncIOMotorClient(settings.mongo_url, tz_aware=True)
    database = client[settings.mongo_db]
    return MongoCRMAdapter(
        database,
        collection=settings.crm_issues_collection,
        feedback_collection=settings.crm_feedback_collection,
    )
