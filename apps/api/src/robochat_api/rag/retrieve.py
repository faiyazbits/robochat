"""Retriever: embed the query via the bge-m3 sidecar, then top-k cosine search
in the Qdrant RAG collection.

The retriever is constructed lazily per ``Settings`` instance — the
``get_retriever()`` factory is ``@lru_cache``d so the Qdrant client and httpx
connection survive across requests inside one process.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache

import httpx
from pydantic import BaseModel
from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels

from robochat_api.config import Settings, get_settings


class RetrievedChunk(BaseModel):
    """A single chunk returned by retrieval, with its Qdrant score."""

    text: str
    source_doc: str
    feature: str
    section: str
    page: int
    score: float


# An embedder is just an async function: input text -> 1024-dim dense vector.
EmbedFn = Callable[[str], "list[float]"]


async def _sidecar_embed(text: str, *, url: str) -> list[float]:
    """Call the bge-m3 embeddings sidecar. Single string -> single vector."""
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(f"{url.rstrip('/')}/embed", json={"input": text})
        response.raise_for_status()
        payload = response.json()
    embeddings = payload["embeddings"]
    if not embeddings:
        raise RuntimeError("embeddings sidecar returned no vectors")
    return embeddings[0]


class Retriever:
    """Embed-and-search against the RAG Qdrant collection."""

    def __init__(
        self,
        *,
        settings: Settings,
        client: QdrantClient | None = None,
        embed: EmbedFn | None = None,
    ) -> None:
        self._settings = settings
        # The Qdrant client is built lazily on first search so that merely
        # constructing the retriever (e.g. when the QA graph singleton is built
        # at import time) never opens a network connection.
        self._client = client
        self._embed = embed or (lambda text: _sidecar_embed(text, url=settings.embeddings_url))

    @property
    def client(self) -> QdrantClient:
        if self._client is None:
            self._client = QdrantClient(url=self._settings.qdrant_url)
        return self._client

    async def search(self, query: str, *, top_k: int | None = None) -> list[RetrievedChunk]:
        """Return up to ``top_k`` chunks most similar to ``query``."""
        k = top_k if top_k is not None else self._settings.rag_top_k
        vector = await self._embed(query)
        hits = self.client.search(
            collection_name=self._settings.qdrant_rag_collection,
            query_vector=vector,
            limit=k,
            with_payload=True,
        )
        return [_hit_to_chunk(hit) for hit in hits]


def _hit_to_chunk(hit: qmodels.ScoredPoint) -> RetrievedChunk:
    payload = hit.payload or {}
    return RetrievedChunk(
        text=str(payload.get("text", "")),
        source_doc=str(payload.get("source_doc", "")),
        feature=str(payload.get("feature", "")),
        section=str(payload.get("section", "")),
        page=int(payload.get("page", 0)),
        score=float(hit.score or 0.0),
    )


@lru_cache
def get_retriever() -> Retriever:
    """FastAPI seam: returns the process-wide ``Retriever`` for the active
    settings (``get_settings`` is itself a cached singleton).

    Tests can ``app.dependency_overrides[get_retriever] = lambda: stub``.
    """
    return Retriever(settings=get_settings())
