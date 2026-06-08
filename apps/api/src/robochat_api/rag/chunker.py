"""Semantic chunker: sentence-split → embed pairwise → break at the largest
similarity gap → cap each chunk by token count.

Pure functions, no I/O. Embeddings are L2-normalized (bge-m3 default) so cosine
similarity reduces to the dot product of the two vectors.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from math import isfinite

from pydantic import BaseModel

# A run of non-terminator chars, then one terminator (or end of text). Cheap and
# good enough for the small Robogebra knowledge base; the chunker is the only
# place that splits raw text into atomic units.
_SENTENCE_RE = re.compile(r"[^.!?\n]+[.!?]?\s*", re.MULTILINE)


class Chunk(BaseModel):
    """A single retrievable chunk of a Robogebra doc, with provenance."""

    text: str
    source_doc: str
    feature: str
    section: str
    chunk_index: int
    page: int


def split_sentences(text: str) -> list[str]:
    """Split ``text`` into sentence-shaped strings.

    Empty/whitespace-only sentences are dropped. Whitespace is preserved on the
    trailing side so the chunks can be rejoined by simple concatenation.
    """
    return [s for s in (match.group(0) for match in _SENTENCE_RE.finditer(text)) if s.strip()]


def merge_by_similarity(
    sentences: Sequence[str],
    embeddings: Sequence[Sequence[float]],
    threshold: float,
) -> list[list[int]]:
    """Group sentence indices into chunks based on adjacent cosine similarity.

    Adjacent sentences with similarity > ``threshold`` are kept in the same
    chunk; a similarity at or below the threshold opens a new chunk. A single
    sentence with no neighbours still produces its own chunk.
    """
    if len(sentences) != len(embeddings):
        raise ValueError("sentences and embeddings must have the same length")
    if not sentences:
        return []

    groups: list[list[int]] = [[0]]
    for i in range(1, len(sentences)):
        sim = _dot(embeddings[i - 1], embeddings[i])
        if isfinite(sim) and sim > threshold:
            groups[-1].append(i)
        else:
            groups.append([i])
    return groups


def chunk_document(
    text: str,
    embeddings: Sequence[Sequence[float]],
    *,
    target_tokens: int,
    source_doc: str,
    feature: str,
    section: str,
    page: int,
) -> list[Chunk]:
    """Chunk one page/section of a doc into ``Chunk`` records.

    The breakpoint groups from :func:`merge_by_similarity` are merged forward
    (preserving order) until joining the next group would exceed
    ``target_tokens``; we then flush the buffer and start a new chunk, capping
    at the target.
    """
    sentences = split_sentences(text)
    if not sentences:
        return []

    if len(sentences) != len(embeddings):
        raise ValueError("sentences and embeddings must have the same length")

    groups = merge_by_similarity(sentences, embeddings, threshold=0.0)
    chunks: list[Chunk] = []
    buffer: list[str] = []
    buffer_tokens = 0
    chunk_index = 0

    def flush() -> None:
        nonlocal buffer, buffer_tokens, chunk_index
        if not buffer:
            return
        chunks.append(
            Chunk(
                text="".join(buffer).strip(),
                source_doc=source_doc,
                feature=feature,
                section=section,
                chunk_index=chunk_index,
                page=page,
            )
        )
        chunk_index += 1
        buffer = []
        buffer_tokens = 0

    for group in groups:
        group_text = "".join(sentences[i] for i in group)
        group_tokens = _approx_tokens(group_text)
        # Single group that already exceeds the target still goes out as its
        # own chunk — we never *split* sentences, we only merge them.
        if buffer and (buffer_tokens + group_tokens) > target_tokens:
            flush()
        buffer.append(group_text)
        buffer_tokens += group_tokens
    flush()
    return chunks


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    """Dot product of two equal-length sequences.

    Returns NaN if any component is non-finite so the caller can guard with
    :func:`math.isfinite`.
    """
    if len(a) != len(b):
        raise ValueError("embedding vectors must have the same length")
    total = 0.0
    for x, y in zip(a, b):
        if not (isfinite(x) and isfinite(y)):
            return float("nan")
        total += x * y
    return total


def _approx_tokens(text: str) -> int:
    """Rough token count heuristic — ``len(text) // 4`` is good enough for the
    cap; we are not implementing a tokenizer here."""
    return max(1, len(text) // 4)
