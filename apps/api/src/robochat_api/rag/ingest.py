"""One-shot ingestion: ``docs/*.pdf`` -> semantic chunks -> Qdrant RAG collection.

Run as a module from ``apps/api``:

    uv run python -m robochat_api.rag.ingest

Idempotent: the RAG collection is recreated on every run. Point ids are a
``sha1`` of the chunk provenance, so re-running produces the same points
(the ``upsert`` is a no-op on unchanged data).

Chunking is two-phase:
  1. Each page is sentence-split, each sentence is embedded via the bge-m3
     sidecar, and adjacent-sentence cosine similarities drive the breakpoint
     detection (chunker.merge_by_similarity).
  2. The resulting chunk texts are then re-embedded wholesale and upserted
     into Qdrant as the 1024-dim vector the retriever will cosine-compare the
     query against.
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path

import httpx
import pymupdf
from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels

from robochat_api.config import Settings, get_settings
from robochat_api.rag.chunker import Chunk, chunk_document, split_sentences

REPO_ROOT = Path(__file__).resolve().parents[5]  # apps/api/src/robochat_api/rag/ingest.py -> repo root
DEFAULT_DOCS_DIR = REPO_ROOT / "docs"

# Robust filename normaliser:
#   "Robogebra - Edit and Explore .pdf" -> "Edit_and_Explore"
#   "Robogebra_-_Search.pdf"             -> "Search"
_FILENAME_RE = re.compile(r"^Robogebra[_\-]+(.*?)\s*\.pdf$", re.IGNORECASE)


def normalize_source_name(path: Path) -> str:
    """Drop the ``Robogebra`` prefix and ``.pdf`` suffix, normalise separators.

    Trailing whitespace and the ``-`` / ``_`` separators between ``Robogebra``
    and the feature name are stripped; internal whitespace inside the feature
    name is collapsed to ``_``.
    """
    match = _FILENAME_RE.match(path.name)
    if match is None:
        # Fall back to the stem if a future file doesn't follow the convention.
        return path.stem.replace(" ", "_")
    feature = match.group(1).strip().replace(" ", "_")
    return feature


def humanize(source_doc: str) -> str:
    """Inverse of :func:`normalize_source_name`: ``Edit_and_Explore`` ->
    ``Edit and Explore`` for the ``feature`` payload field."""
    return source_doc.replace("_", " ")


# A fixed namespace so chunk ids are reproducible across runs and processes.
_POINT_NAMESPACE = uuid.UUID("6f9619ff-8b86-d011-b42d-00c04fc964ff")


def deterministic_id(*parts: str) -> str:
    """Stable Qdrant point id for a chunk.

    Qdrant requires point ids to be unsigned ints or UUID strings, so we derive
    a deterministic UUIDv5 from the chunk provenance — re-running ingest yields
    the same id (and therefore an idempotent upsert) for unchanged chunks.
    """
    return str(uuid.uuid5(_POINT_NAMESPACE, "|".join(parts)))


def embed_texts(texts: list[str], *, embeddings_url: str) -> list[list[float]]:
    """One batched call to the bge-m3 sidecar."""
    if not texts:
        return []
    with httpx.Client(timeout=60.0) as client:
        response = client.post(
            f"{embeddings_url.rstrip('/')}/embed", json={"input": texts}
        )
        response.raise_for_status()
        return response.json()["embeddings"]


def build_collection(client: QdrantClient, name: str) -> None:
    """Recreate the RAG collection with the 1024-dim cosine schema and the
    three payload indexes needed for filtered retrieval."""
    client.recreate_collection(
        collection_name=name,
        vectors_config=qmodels.VectorParams(size=1024, distance=qmodels.Distance.COSINE),
    )
    for field in ("source_doc", "feature", "section"):
        client.create_payload_index(
            collection_name=name,
            field_name=field,
            field_schema=qmodels.PayloadSchemaType.KEYWORD,
        )


def chunk_pdf(
    path: Path,
    *,
    settings: Settings,
) -> list[Chunk]:
    """Extract page-level sections from one PDF, embed their sentences, and
    chunk.

    Each page becomes one ``section``; the chunker merges adjacent sentences
    that exceed the configured similarity threshold and caps at the target
    token count.
    """
    source_doc = normalize_source_name(path)
    feature = humanize(source_doc)
    doc = pymupdf.open(path)
    chunks: list[Chunk] = []
    try:
        for page_index, page in enumerate(doc, start=1):
            text = page.get_text("text") or ""
            if not text.strip():
                continue
            sentences = split_sentences(text)
            if not sentences:
                continue
            sentence_embeddings = embed_texts(
                sentences, embeddings_url=settings.embeddings_url
            )
            page_chunks = chunk_document(
                text,
                sentence_embeddings,
                target_tokens=settings.rag_chunk_target_tokens,
                source_doc=source_doc,
                feature=feature,
                section=f"page-{page_index}",
                page=page_index,
            )
            chunks.extend(page_chunks)
    finally:
        doc.close()
    return chunks


def upsert_chunks(
    client: QdrantClient,
    collection: str,
    chunks: list[Chunk],
    *,
    embeddings_url: str,
) -> None:
    """Embed each chunk and batch-upsert with deterministic point ids."""
    if not chunks:
        return
    vectors = embed_texts([c.text for c in chunks], embeddings_url=embeddings_url)
    points = [
        qmodels.PointStruct(
            id=deterministic_id(c.source_doc, c.feature, c.section, str(c.chunk_index)),
            vector=vec,
            payload={
                "text": c.text,
                "source_doc": c.source_doc,
                "feature": c.feature,
                "section": c.section,
                "page": c.page,
                "chunk_index": c.chunk_index,
            },
        )
        for c, vec in zip(chunks, vectors)
    ]
    client.upsert(collection_name=collection, points=points, wait=True)


def main() -> None:
    settings = get_settings()
    docs_dir = DEFAULT_DOCS_DIR
    pdfs = sorted(docs_dir.glob("*.pdf"))
    if not pdfs:
        raise SystemExit(f"no PDFs found under {docs_dir}")

    client = QdrantClient(url=settings.qdrant_url)
    build_collection(client, settings.qdrant_rag_collection)

    total_chunks = 0
    for pdf in pdfs:
        chunks = chunk_pdf(pdf, settings=settings)
        upsert_chunks(
            client,
            settings.qdrant_rag_collection,
            chunks,
            embeddings_url=settings.embeddings_url,
        )
        source_doc = normalize_source_name(pdf)
        print(f"{source_doc}: {len(chunks)} chunks")
        total_chunks += len(chunks)

    print(f"Indexed {total_chunks} chunks from {len(pdfs)} docs")


if __name__ == "__main__":
    main()
