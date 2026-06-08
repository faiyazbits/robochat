"""Unit tests for the semantic chunker and the Qdrant upsert path.

The chunker is tested with synthetic orthogonal embeddings that simulate a
topic shift, so the breakpoint detector has an unambiguous boundary to find.
The upsert path runs against an in-memory Qdrant (``location=':memory:'``) so no
running Qdrant is needed, and the sidecar embedding call is monkeypatched.
"""

from __future__ import annotations

import pytest
from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels

from robochat_api.rag import ingest
from robochat_api.rag.chunker import (
    Chunk,
    chunk_document,
    merge_by_similarity,
    split_sentences,
)

# Two "topics" as orthogonal unit vectors in a tiny space (the dot product of
# adjacent same-topic vectors is 1.0; across the topic boundary it is 0.0).
TOPIC_A = [1.0, 0.0, 0.0]
TOPIC_B = [0.0, 1.0, 0.0]


def test_split_sentences_drops_blanks() -> None:
    out = split_sentences("First sentence. Second one!  \n  Third?")
    assert [s.strip() for s in out] == ["First sentence.", "Second one!", "Third?"]


def test_merge_by_similarity_breaks_at_topic_shift() -> None:
    sentences = ["a", "b", "c", "d"]
    embeddings = [TOPIC_A, TOPIC_A, TOPIC_B, TOPIC_B]

    groups = merge_by_similarity(sentences, embeddings, threshold=0.5)

    # Sentences 0–1 share topic A (sim 1.0 > 0.5 → merged); the 1→2 boundary
    # drops to 0.0 (≤ 0.5 → break); 2–3 share topic B.
    assert groups == [[0, 1], [2, 3]]


def test_merge_by_similarity_high_threshold_isolates_every_sentence() -> None:
    sentences = ["a", "b", "c"]
    embeddings = [TOPIC_A, TOPIC_A, TOPIC_A]

    # A threshold above any achievable similarity means nothing ever merges —
    # this is the "break the chunker" guard from the plan's verification step.
    groups = merge_by_similarity(sentences, embeddings, threshold=1.1)
    assert groups == [[0], [1], [2]]


def test_chunk_document_splits_topics_under_a_small_cap() -> None:
    text = "Alpha one. Alpha two. Beta one. Beta two."
    sentences = split_sentences(text)
    embeddings = [TOPIC_A, TOPIC_A, TOPIC_B, TOPIC_B]

    # A tiny token cap forces each similarity group out as its own chunk.
    chunks = chunk_document(
        text,
        embeddings,
        target_tokens=1,
        source_doc="Sample",
        feature="Sample",
        section="page-1",
        page=1,
    )

    assert len(chunks) == 2
    assert [c.chunk_index for c in chunks] == [0, 1]
    assert chunks[0].text.startswith("Alpha")
    assert chunks[1].text.startswith("Beta")
    assert all(c.source_doc == "Sample" and c.page == 1 for c in chunks)


def test_deterministic_id_is_stable() -> None:
    import uuid

    a = ingest.deterministic_id("Sample", "Sample", "page-1", "0")
    b = ingest.deterministic_id("Sample", "Sample", "page-1", "0")
    c = ingest.deterministic_id("Sample", "Sample", "page-1", "1")
    assert a == b
    assert a != c
    # Must be a valid UUID string — Qdrant rejects arbitrary id strings.
    assert uuid.UUID(a)


def test_build_collection_and_upsert_into_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    client = QdrantClient(location=":memory:")
    collection = "test_docs"

    ingest.build_collection(client, collection)

    info = client.get_collection(collection)
    assert info.config.params.vectors.size == 1024
    assert info.config.params.vectors.distance == qmodels.Distance.COSINE

    chunks = [
        Chunk(
            text="chunk zero",
            source_doc="Sample",
            feature="Sample",
            section="page-1",
            chunk_index=0,
            page=1,
        ),
        Chunk(
            text="chunk one",
            source_doc="Sample",
            feature="Sample",
            section="page-1",
            chunk_index=1,
            page=1,
        ),
    ]

    # Avoid hitting the real embeddings sidecar: return a distinct 1024-dim
    # vector per chunk.
    def fake_embed(texts: list[str], *, embeddings_url: str) -> list[list[float]]:
        return [[float(i)] * 1024 for i, _ in enumerate(texts)]

    monkeypatch.setattr(ingest, "embed_texts", fake_embed)

    ingest.upsert_chunks(client, collection, chunks, embeddings_url="http://unused")

    assert client.count(collection).count == 2

    expected_id = ingest.deterministic_id("Sample", "Sample", "page-1", "0")
    stored = client.retrieve(collection, ids=[expected_id], with_payload=True)
    assert len(stored) == 1
    assert stored[0].payload["text"] == "chunk zero"
    assert stored[0].payload["source_doc"] == "Sample"
