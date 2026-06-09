"""The ``POST /uploads`` multipart endpoint for screenshot attachments.

A plain multipart POST, deliberately **separate from the SSE stream**: the
widget uploads files here, gets back object keys, and includes those keys in its
next ``/chat`` request body. Authenticated with the same Bearer JWT as ``/chat``
(``current_user``); identity is token-only, never from the body. Screenshots are
evidence for human triage — no vision/OCR runs here.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from pydantic import BaseModel

from robochat_api.blobs.memory import InMemoryBlobStore
from robochat_api.blobs.port import BlobStore
from robochat_api.config import Settings, get_settings
from robochat_api.identity import AuthenticatedUser, current_user

router = APIRouter()


@lru_cache
def _default_blob_store() -> BlobStore:
    """Process-wide blob store for the active settings.

    Defaults to the in-memory store; builds a :class:`MinioBlobStore` lazily
    when ``blob_backend`` is ``minio``. Cached so MinIO's client is opened once.
    """
    settings = get_settings()
    if settings.blob_backend == "minio":
        from robochat_api.blobs.minio import from_settings

        return from_settings(settings)
    return InMemoryBlobStore()


def get_blob_store() -> BlobStore:
    """FastAPI dependency for the blob store; tests override this key."""
    return _default_blob_store()


class UploadedFile(BaseModel):
    """One stored object in the upload response."""

    key: str
    url: str | None = None
    filename: str
    contentType: str


class UploadResponse(BaseModel):
    """The ``POST /uploads`` response: the stored objects, in request order."""

    files: list[UploadedFile]


@router.post("/uploads")
async def upload(
    files: list[UploadFile],
    user: Annotated[AuthenticatedUser, Depends(current_user)],
    store: Annotated[BlobStore, Depends(get_blob_store)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> UploadResponse:
    stored: list[UploadedFile] = []
    for file in files:
        content_type = file.content_type or "application/octet-stream"
        if content_type not in settings.upload_allowed_content_types:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported content type: {content_type}",
            )
        data = await file.read()
        if len(data) > settings.upload_max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=(
                    f"{file.filename!r} exceeds the "
                    f"{settings.upload_max_bytes}-byte limit"
                ),
            )
        blob = await store.put(
            data,
            content_type=content_type,
            filename=file.filename or "upload",
            user_id=user.user_id,
        )
        stored.append(
            UploadedFile(
                key=blob.key,
                url=blob.url,
                filename=file.filename or "upload",
                contentType=content_type,
            )
        )
    return UploadResponse(files=stored)
