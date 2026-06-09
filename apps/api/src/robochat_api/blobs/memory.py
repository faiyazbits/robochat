"""In-memory blob store.

The deterministic test double for upload-seam tests (the blob analogue of
``InMemoryCRMAdapter``) and the default adapter when MinIO is not configured.
Dict-backed ``{key: bytes}``; key layout matches the MinIO adapter so tests can
assert the same namespaced shape.
"""

from __future__ import annotations

import re
from uuid import uuid4

from robochat_api.blobs.port import StoredBlob


def _build_key(user_id: str, filename: str) -> str:
    """Namespace objects per user: ``screenshots/{user_id}/{uuid4}-{safe}``."""
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", filename) or "upload"
    return f"screenshots/{user_id}/{uuid4()}-{safe}"


class InMemoryBlobStore:
    """A process-local, dict-backed :class:`~robochat_api.blobs.port.BlobStore`."""

    def __init__(self) -> None:
        self._objects: dict[str, bytes] = {}

    async def put(
        self,
        data: bytes,
        *,
        content_type: str,
        filename: str,
        user_id: str,
    ) -> StoredBlob:
        key = _build_key(user_id, filename)
        self._objects[key] = data
        return StoredBlob(key=key, url=None)

    def get(self, key: str) -> bytes | None:
        """Read an object back — the test seam for asserting an upload landed."""
        return self._objects.get(key)

    def exists(self, key: str) -> bool:
        return key in self._objects
