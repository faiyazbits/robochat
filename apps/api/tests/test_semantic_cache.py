"""Unit tests for ``QdrantSemanticCache`` driven by a fake Qdrant client.

The fake client records ``search``/``upsert`` kwargs and returns canned
``ScoredPoint``s, and a fake embed returns a fixed vector — so the cache is
exercised with no Qdrant server and no embeddings sidecar.
"""

from __future__ import annotations

import asyncio
import time

from qdrant_client.http import models as qmodels

from robochat_api.config import Settings
from robochat_api.rag.cache import QdrantSemanticCache

_VEC = [0.1] * 1024


class FakeQdrant:
    """Records search/upsert calls; returns canned hits."""

    def __init__(self, hits: list[qmodels.ScoredPoint] | None = None) -> None:
        self._hits = hits or []
        self.searches: list[dict[str, object]] = []
        self.upserts: list[dict[str, object]] = []
        self.created: list[str] = []
        self.indexed: list[tuple[str, str]] = []
        self._existing: set[str] = set()

    def collection_exists(self, collection_name: str) -> bool:
        return collection_name in self._existing

    def create_collection(self, *, collection_name: str, vectors_config: object) -> None:
        self.created.append(collection_name)
        self._existing.add(collection_name)

    def create_payload_index(
        self, *, collection_name: str, field_name: str, field_schema: object
    ) -> None:
        self.indexed.append((collection_name, field_name))

    def search(self, **kwargs: object) -> list[qmodels.ScoredPoint]:
        self.searches.append(kwargs)
        return self._hits

    def upsert(self, **kwargs: object) -> None:
        self.upserts.append(kwargs)


class CountingEmbed:
    def __init__(self, vector: list[float]) -> None:
        self._vector = vector
        self.calls = 0

    async def __call__(self, text: str) -> list[float]:
        self.calls += 1
        return self._vector


def _settings(**over: object) -> Settings:
    return Settings(
        cache_similarity_threshold=0.92,
        cache_ttl_seconds=86_400,
        **over,
    )


def _point(score: float, *, answer: str, created_at: int) -> qmodels.ScoredPoint:
    return qmodels.ScoredPoint(
        id=1,
        version=0,
        score=score,
        payload={"answer": answer, "created_at": created_at},
    )


def test_hit_above_threshold_returns_cache_hit() -> None:
    now = int(time.time())
    client = FakeQdrant([_point(0.97, answer="Cached answer.", created_at=now)])
    embed = CountingEmbed(_VEC)
    cache = QdrantSemanticCache(_settings(), client=client, embed=embed)

    lookup = asyncio.run(cache.lookup("How does Edit and Explore work?"))

    assert lookup.hit is not None
    assert lookup.hit.answer == "Cached answer."
    assert lookup.hit.similarity == 0.97
    assert lookup.vector == _VEC


def test_below_threshold_is_miss() -> None:
    now = int(time.time())
    client = FakeQdrant([_point(0.80, answer="Cached answer.", created_at=now)])
    cache = QdrantSemanticCache(_settings(), client=client, embed=CountingEmbed(_VEC))

    lookup = asyncio.run(cache.lookup("How does Edit and Explore work?"))

    assert lookup.hit is None
    assert lookup.vector == _VEC


def test_stale_entry_past_ttl_is_miss() -> None:
    stale = int(time.time()) - 200_000  # older than the 24h TTL
    client = FakeQdrant([_point(0.99, answer="Old answer.", created_at=stale)])
    cache = QdrantSemanticCache(_settings(), client=client, embed=CountingEmbed(_VEC))

    lookup = asyncio.run(cache.lookup("How does Edit and Explore work?"))

    # The created_at >= cutoff range filter is built for Qdrant…
    qfilter = client.searches[0]["query_filter"]
    condition = qfilter.must[0]
    assert condition.key == "created_at"
    assert condition.range.gte == int(time.time()) - 86_400
    # …and the client-side recency check rejects the stale point.
    assert lookup.hit is None


def test_store_upserts_embedded_vector_and_payload() -> None:
    client = FakeQdrant()
    embed = CountingEmbed(_VEC)
    cache = QdrantSemanticCache(_settings(), client=client, embed=embed)

    asyncio.run(cache.store("the question", "the answer"))

    assert len(client.upserts) == 1
    point = client.upserts[0]["points"][0]
    assert point.vector == _VEC
    assert point.payload["question"] == "the question"
    assert point.payload["answer"] == "the answer"
    assert isinstance(point.payload["created_at"], int)


def test_store_with_vector_skips_reembedding() -> None:
    client = FakeQdrant()
    embed = CountingEmbed(_VEC)
    cache = QdrantSemanticCache(_settings(), client=client, embed=embed)

    asyncio.run(cache.store("the question", "the answer", vector=_VEC))

    assert embed.calls == 0
    assert client.upserts[0]["points"][0].vector == _VEC


def test_ensure_collection_creates_only_when_missing() -> None:
    client = FakeQdrant()
    cache = QdrantSemanticCache(_settings(), client=client, embed=CountingEmbed(_VEC))

    asyncio.run(cache.store("q", "a"))

    assert client.created == ["robogebra_qa_cache"]
    assert client.indexed == [("robogebra_qa_cache", "created_at")]

    # A second op does not re-create the collection.
    asyncio.run(cache.store("q2", "a2"))
    assert client.created == ["robogebra_qa_cache"]
