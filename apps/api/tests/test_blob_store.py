"""Blob-store port contract test.

A single ``_assert_blob_contract`` coroutine pins the behaviour every
:class:`~robochat_api.blobs.port.BlobStore` adapter must honour, parametrised
over the in-memory store and the real :class:`MinioBlobStore` driven by
``moto``'s mocked S3 (the boto3 analogue of how ``mongomock-motor`` backs the
Mongo CRM test) — same assertions, both deterministic, no server.
"""

from __future__ import annotations

import asyncio

import boto3
from moto import mock_aws

from robochat_api.blobs.memory import InMemoryBlobStore
from robochat_api.blobs.minio import MinioBlobStore

_BUCKET = "screenshots"


async def _assert_blob_contract(store, *, read_back) -> None:
    data = b"\x89PNG\r\n\x1a\nfake-image-bytes"
    blob = await store.put(
        data,
        content_type="image/png",
        filename="bug shot.png",
        user_id="u1",
    )

    # The key is returned, namespaced per user, and carries a safe filename.
    assert blob.key
    assert blob.key.startswith("screenshots/u1/")
    assert blob.key.endswith("-bug_shot.png")

    # The object is readable back from the store with the same bytes.
    assert read_back(blob.key) == data


def test_in_memory_store_honours_contract() -> None:
    store = InMemoryBlobStore()
    asyncio.run(_assert_blob_contract(store, read_back=store.get))


def test_minio_store_honours_contract() -> None:
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket=_BUCKET)
        store = MinioBlobStore(client, bucket=_BUCKET)

        def read_back(key: str) -> bytes:
            return client.get_object(Bucket=_BUCKET, Key=key)["Body"].read()

        asyncio.run(_assert_blob_contract(store, read_back=read_back))
