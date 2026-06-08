"""Semantic cache for the read-only Feature-Q&A path.

Cache entries are keyed by query-embedding similarity (threshold-gated, with a
TTL) and stored in a dedicated Qdrant collection. This mirrors the shape of
``rag/retrieve.py`` and reuses its ``_sidecar_embed`` for embedding.

The :class:`SemanticCache` protocol is a dependency seam independent of the
retriever, provider, and classifier — exactly as the guardrail classifier was
added in issue-05. Tests stub it deterministically with
:class:`StubSemanticCache`; production uses :class:`QdrantSemanticCache`.
"""

from __future__ import annotations

import time
import uuid
from typing import Protocol

from pydantic import BaseModel
from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels

from robochat_api.config import Settings
from robochat_api.rag.retrieve import EmbedFn, _sidecar_embed


class CacheHit(BaseModel):
    """A cached answer recovered above the similarity threshold."""

    answer: str
    similarity: float


class CacheLookup(BaseModel):
    """The result of a lookup. ``vector`` is the computed query embedding,
    returned on every lookup so the node can stash it (and the write-through
    can reuse it) regardless of hit/miss."""

    hit: CacheHit | None
    vector: list[float]


class SemanticCache(Protocol):
    """The swappable contract: look up a cached answer, or store a fresh one."""

    async def lookup(self, question: str) -> CacheLookup:
        ...

    async def store(
        self, question: str, answer: str, *, vector: list[float] | None = None
    ) -> None:
        ...


class QdrantSemanticCache:
    """Embed-and-search semantic cache backed by a dedicated Qdrant collection.

    The Qdrant client is built lazily (like :class:`Retriever`) so merely
    constructing the cache never opens a network connection. Threshold and TTL
    are enforced client-side in :meth:`lookup` so the cache is fully
    unit-testable against a fake client; a ``created_at`` range filter is also
    passed to Qdrant for production efficiency.
    """

    def __init__(
        self,
        settings: Settings,
        client: QdrantClient | None = None,
        embed: EmbedFn | None = None,
    ) -> None:
        self._settings = settings
        self._client = client
        self._embed = embed or (
            lambda text: _sidecar_embed(text, url=settings.embeddings_url)
        )
        self._ensured = False

    @property
    def client(self) -> QdrantClient:
        if self._client is None:
            self._client = QdrantClient(url=self._settings.qdrant_url)
        return self._client

    def _ensure_collection(self) -> None:
        """Create the cache collection if missing (1024-dim cosine), with a
        ``created_at`` integer payload index for the TTL range filter. Called
        lazily on first lookup/store — the cache collection is *not* populated
        by ingest."""
        if self._ensured:
            return
        collection = self._settings.qdrant_cache_collection
        if not self.client.collection_exists(collection):
            self.client.create_collection(
                collection_name=collection,
                vectors_config=qmodels.VectorParams(
                    size=1024, distance=qmodels.Distance.COSINE
                ),
            )
            self.client.create_payload_index(
                collection_name=collection,
                field_name="created_at",
                field_schema=qmodels.PayloadSchemaType.INTEGER,
            )
        self._ensured = True

    async def lookup(self, question: str) -> CacheLookup:
        self._ensure_collection()
        vector = await self._embed(question)
        cutoff = int(time.time()) - self._settings.cache_ttl_seconds
        hits = self.client.search(
            collection_name=self._settings.qdrant_cache_collection,
            query_vector=vector,
            limit=1,
            with_payload=True,
            query_filter=qmodels.Filter(
                must=[
                    qmodels.FieldCondition(
                        key="created_at",
                        range=qmodels.Range(gte=cutoff),
                    )
                ]
            ),
        )
        threshold = self._settings.cache_similarity_threshold
        if hits and (hits[0].score or 0.0) >= threshold:
            top = hits[0]
            created_at = int((top.payload or {}).get("created_at", 0))
            if created_at >= cutoff:
                payload = top.payload or {}
                return CacheLookup(
                    hit=CacheHit(
                        answer=str(payload.get("answer", "")),
                        similarity=float(top.score or 0.0),
                    ),
                    vector=vector,
                )
        return CacheLookup(hit=None, vector=vector)

    async def store(
        self, question: str, answer: str, *, vector: list[float] | None = None
    ) -> None:
        self._ensure_collection()
        vec = vector if vector is not None else await self._embed(question)
        self.client.upsert(
            collection_name=self._settings.qdrant_cache_collection,
            points=[
                qmodels.PointStruct(
                    id=str(uuid.uuid4()),
                    vector=vec,
                    payload={
                        "question": question,
                        "answer": answer,
                        "created_at": int(time.time()),
                    },
                )
            ],
        )


class NullSemanticCache:
    """Disabled cache: lookup always misses, store is a no-op. Used when
    ``cache_enabled`` is False."""

    async def lookup(self, question: str) -> CacheLookup:
        return CacheLookup(hit=None, vector=[])

    async def store(
        self, question: str, answer: str, *, vector: list[float] | None = None
    ) -> None:
        return None


class StubSemanticCache:
    """Deterministic test double. Records ``.lookups`` and ``.stored``.

    Parallels :class:`robochat_api.llm.provider.FakeProvider` /
    :class:`robochat_api.llm.classifier.StubClassifier`.
    """

    def __init__(
        self, hit: CacheHit | None = None, vector: list[float] | None = None
    ) -> None:
        self._hit = hit
        self._vector = vector if vector is not None else [0.0]
        self.lookups: list[str] = []
        self.stored: list[tuple[str, str]] = []

    async def lookup(self, question: str) -> CacheLookup:
        self.lookups.append(question)
        return CacheLookup(hit=self._hit, vector=self._vector)

    async def store(
        self, question: str, answer: str, *, vector: list[float] | None = None
    ) -> None:
        self.stored.append((question, answer))
