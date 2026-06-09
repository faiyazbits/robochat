"""MinIO blob store, backed by ``boto3`` (S3-compatible).

Built lazily from settings so importing the module never opens a client
(mirrors :func:`robochat_api.crm.mongo.from_settings`). MinIO speaks the S3 API,
so the same adapter swaps to real S3 by pointing ``minio_endpoint_url`` at AWS.
``boto3`` is synchronous, so each call is offloaded to a thread to stay
non-blocking under the async server.
"""

from __future__ import annotations

import asyncio
from typing import Any

from robochat_api.blobs.memory import _build_key
from robochat_api.blobs.port import StoredBlob


class MinioBlobStore:
    """A ``boto3``-backed :class:`~robochat_api.blobs.port.BlobStore`.

    The constructor takes an S3 client plus a bucket name; it never opens a
    connection on its own. :func:`from_settings` builds the client lazily.
    """

    def __init__(self, client: Any, *, bucket: str) -> None:
        self._client = client
        self._bucket = bucket

    async def put(
        self,
        data: bytes,
        *,
        content_type: str,
        filename: str,
        user_id: str,
    ) -> StoredBlob:
        key = _build_key(user_id, filename)
        await asyncio.to_thread(
            self._client.put_object,
            Bucket=self._bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
        )
        return StoredBlob(key=key, url=None)


def from_settings(settings: Any) -> MinioBlobStore:
    """Build a :class:`MinioBlobStore` from settings, opening the boto3 S3
    client lazily at call time (not at import)."""
    import boto3

    client = boto3.client(
        "s3",
        endpoint_url=settings.minio_endpoint_url,
        aws_access_key_id=settings.minio_access_key,
        aws_secret_access_key=settings.minio_secret_key,
        region_name=settings.minio_region,
    )
    return MinioBlobStore(client, bucket=settings.minio_screenshots_bucket)
