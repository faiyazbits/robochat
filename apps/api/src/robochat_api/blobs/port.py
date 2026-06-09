"""The blob-storage port: the typed seam for persisting uploaded screenshots.

Mirrors the ``CRMPort`` Protocol style: a single ``async put`` that stores raw
bytes and returns the object key by which the persisted ticket references them.
The default is the in-memory adapter; MinIO/S3 is opted into via settings.
"""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel


class StoredBlob(BaseModel):
    """The result of a successful upload: the object key and an optional URL.

    ``key`` is the server-authoritative reference threaded onto the persisted
    issue. ``url`` is an optional convenience (e.g. a presigned/public link);
    adapters that don't expose one leave it ``None``.
    """

    key: str
    url: str | None = None


class BlobStore(Protocol):
    """The swappable contract for storing uploaded screenshot bytes."""

    async def put(
        self,
        data: bytes,
        *,
        content_type: str,
        filename: str,
        user_id: str,
    ) -> StoredBlob:
        ...
