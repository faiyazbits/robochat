# Plan: Semantic cache for the Q&A path (issue-06)

## Context

Robochat is a Robogebra product-support assistant. Issue-04 shipped the Feature-Q&A LangGraph and
issue-05 added a topical guardrail in front of it, so the graph is now:

```
START -> guardrail -> { refuse -> END | retrieve -> generate -> END }
```

Per the PRD, repeated/paraphrased feature questions should feel **instant**. Issue-06 adds a
**semantic cache** that applies **only to the read-only Feature-Q&A path**: cache entries are keyed
by query-embedding similarity (threshold-gated, with a TTL), stored in a dedicated **Qdrant**
collection. On a hit the cached answer is **replayed as streamed tokens** (UX identical to a fresh
answer) and a `cache_hit` SSE event lets the widget show a cache-hit indicator. Stateful flows
(issue/feedback/feature-request) are never cached — they don't run through this graph at all, so
they're already excluded.

New graph shape on the in-scope branch:

```
START -> guardrail -> { refuse -> END
                      | cache -> { hit -> END
                                 | miss -> retrieve -> generate(write-through) -> END } }
```

**Key finding — no protocol change needed.** `CacheHitEvent{ type, similarity:number }` already
exists in both `packages/shared-types/src/sse-events.ts` and
`apps/api/src/robochat_api/sse_events.py`, and is already in `sse-events.fixture.json`. The
SSE parity test (`tests/test_sse_contract_parity.py`) needs **no changes**.

## Design decisions

- **Cache is a new dependency seam** (`SemanticCache` Protocol), independent of retriever, provider,
  and classifier — exactly mirroring how the guardrail classifier was added in issue-05. Tests stub
  it deterministically with `StubSemanticCache`; production uses `QdrantSemanticCache`.
- **Lookup lives in a new `cache` graph node** on the in-scope branch; routing short-circuits to
  `END` on a hit (skipping retrieve+generate) via a conditional edge.
- **Write-through happens in `generate_node`**: the answer is only fully known *after* the bridge
  drains the token stream, and the bridge holds only the opaque compiled graph (no deps), so the
  store must live in the graph layer. `generate_node` wraps the provider stream so that when the
  stream is fully drained, the complete answer is written to the cache. Generate is only reachable
  on a cache-miss in-scope turn, so "always store on completion" is correct. A client disconnect
  that leaves the stream undrained simply skips the store (we never cache partial answers).
- **One embed per cache turn.** `lookup` returns the computed query vector alongside the optional
  hit; the `cache` node stashes it in `state["query_vector"]`, and the write-through reuses it via
  `store(..., vector=...)` — so a miss embeds for the cache exactly once (the separate embed inside
  `retrieve_node` is pre-existing and out of scope).
- **Threshold + TTL enforced client-side in `lookup`** (top-1 search, then `score >= threshold` and
  `created_at >= now - ttl`), which keeps `QdrantSemanticCache` fully unit-testable against a fake
  client and independent of Qdrant server-side `score_threshold` semantics. A `created_at` range
  filter is *also* passed to Qdrant for production efficiency.
- **Bridge change is purely additive** (decision: "additive framing"). The two leading
  `agent_state` frames stay for every path; on a hit the bridge inserts a `cache_hit` frame right
  before the first token. Existing happy-path and refusal SSE tests stay green.
- **Cache-hit replay reuses the word-split streaming trick** from `refuse_node`, so the bridge
  streams a cached answer identically to a real one.

## Changes

### 1. `apps/api/src/robochat_api/config.py` — cache settings

Add under a new "Semantic cache (issue 06)" block:

```python
qdrant_cache_collection: str = "robogebra_qa_cache"
cache_similarity_threshold: float = 0.92
cache_ttl_seconds: int = 86_400          # 24h
cache_enabled: bool = True
```

### 2. `apps/api/src/robochat_api/rag/cache.py` — new file (the cache seam)

Mirrors the shape of `rag/retrieve.py` and reuses its `_sidecar_embed` for embedding.

- `CacheHit` (pydantic `BaseModel`): `answer: str`, `similarity: float`.
- `CacheLookup` (pydantic `BaseModel`): `hit: CacheHit | None`, `vector: list[float]` — returned by
  every lookup so the node can stash the vector regardless of hit/miss.
- `SemanticCache` Protocol:
  - `async lookup(self, question: str) -> CacheLookup`
  - `async store(self, question: str, answer: str, *, vector: list[float] | None = None) -> None`
- `QdrantSemanticCache(settings, client=None, embed=None)` — lazy Qdrant client (like `Retriever`);
  `embed` defaults to `lambda t: _sidecar_embed(t, url=settings.embeddings_url)`.
  - `_ensure_collection()`: create the cache collection if missing (`client.collection_exists`),
    1024-dim cosine, with a `created_at` integer payload index for the TTL range filter. Called
    lazily on first lookup/store (the cache collection is **not** populated by ingest).
  - `lookup`: embed → top-1 `client.search` (with a `created_at >= cutoff` range filter) →
    return `CacheLookup(hit=CacheHit(...), vector=...)` when `hits and hits[0].score >= threshold`,
    else `CacheLookup(hit=None, vector=...)`.
  - `store`: embed (or reuse `vector`) → `client.upsert` one point, `vector=vec`,
    `payload={"question", "answer", "created_at": int(time.time())}`, id = `uuid.uuid4()` (distinct
    paraphrases coexist; an exact repeat just adds a fresher near-duplicate that wins on recency).
- `NullSemanticCache`: lookup always misses, store is a no-op — used when `cache_enabled` is False.
- `StubSemanticCache(hit: CacheHit | None = None, vector=...)`: deterministic test double; records
  `.lookups: list[str]` and `.stored: list[tuple[str, str]]`. Parallels `FakeProvider` /
  `StubClassifier`.

### 3. `apps/api/src/robochat_api/graph/state.py` — two state fields

Add to `QAState` (still `total=False`):

```python
query_vector: list[float]
cache_hit: dict[str, float] | None   # {"similarity": 0.97} on a hit, else absent/None
```

### 4. `apps/api/src/robochat_api/graph/nodes.py` — cache node, write-through, deps

- Extend `GraphDeps` Protocol and `DefaultDeps` dataclass with `cache: SemanticCache`. In
  `DefaultDeps.__post_init__`, default `cache` to `QdrantSemanticCache(...)` (or `NullSemanticCache`
  when disabled) when not supplied — same pattern used for `classifier`. **Existing graph tests must
  now inject `cache=StubSemanticCache(...)`** (see Tests), exactly as issue-05 required injecting a
  `StubClassifier`.
- `cache_node(state, *, deps)`:
  ```python
  lookup = await deps.cache.lookup(state["question"])
  if lookup.hit is None:
      return {"query_vector": lookup.vector}
  return {
      "query_vector": lookup.vector,
      "cache_hit": {"similarity": lookup.hit.similarity},
      "answer_stream": _replay(lookup.hit.answer),   # word-split async gen, like refuse_node
      "final_answer": "",
      "chunks": [],
  }
  ```
- `generate_node`: wrap the provider stream so the full answer is stored on completion:
  ```python
  inner = deps.provider.stream_chat(messages)
  async def _store_on_complete():
      pieces = []
      async for piece in inner:
          pieces.append(piece)
          yield piece
      await deps.cache.store(question, "".join(pieces), vector=state.get("query_vector"))
  return {"answer_stream": _store_on_complete(), "final_answer": ""}
  ```
- Factor the word-split replay generator used by both `refuse_node` and `cache_node` into a small
  shared `_token_stream(text)` helper (DRY the existing `refuse_node._stream`).

### 5. `apps/api/src/robochat_api/graph/qa.py` — rewire the graph

- Change `_route_on_scope` to route in-scope traffic to the cache node:
  `return "cache" if state.get("scope") == Scope.IN_SCOPE else "refuse"`.
- Add `_route_on_cache(state) -> "end" if state.get("cache_hit") else "retrieve"`.
- In `build_qa_graph`: add the `cache` node; map guardrail's conditional edges to
  `{"cache": "cache", "refuse": "refuse"}`; add
  `add_conditional_edges("cache", _route_on_cache, {"retrieve": "retrieve", "end": END})`; keep
  `retrieve -> generate -> END` and `refuse -> END`.
- `default_deps()`: build the cache (`QdrantSemanticCache(get_settings())` or `NullSemanticCache`
  per `cache_enabled`) and pass it into `DefaultDeps`.

**LangGraph gotchas:** every conditional-selector return string must be a key in its path map; map a
key to the `END` constant for the hit branch (`{"end": END}`); the `cache` node sets `cache_hit`,
the selector only reads it.

### 6. `apps/api/src/robochat_api/streaming/bridge.py` — additive cache_hit emit

After the existing `yield AgentStateEvent(node="generate", state="thinking")` and before draining
the answer stream:

```python
cache_hit = result.get("cache_hit")
if cache_hit:
    from robochat_api.sse_events import CacheHitEvent
    yield CacheHitEvent(similarity=float(cache_hit["similarity"]))
```

No other bridge changes — the cached `answer_stream` is drained by the existing token loop, and
`done`/`error`/Langfuse framing is unchanged.

### 7. `packages/shared-types` & `sse_events.py` — no change

`CacheHitEvent` and the fixture already exist on both sides; parity test is untouched.

## Tests

### `apps/api/tests/test_semantic_cache.py` (new) — unit-test `QdrantSemanticCache`

Drive it with a fake Qdrant client (records `search`/`upsert` kwargs, returns canned
`ScoredPoint`s) and a fake embed (returns a fixed vector):
- **hit above threshold** → `lookup` returns `CacheHit(answer, similarity)` and the right `vector`.
- **below threshold** → `lookup.hit is None` (miss).
- **stale entry past TTL** → miss (assert the `created_at >= cutoff` filter is built, and/or
  client-side recency check rejects it).
- **store** → `upsert` called once with the embedded vector, `created_at` epoch, answer payload;
  and `store(..., vector=v)` skips re-embedding (embed call count stays 0).
- **`_ensure_collection`** creates the collection only when missing.

### `apps/api/tests/test_graph_qa.py` — inject the cache stub + two new cases

- **Update the two in-scope tests** (`test_graph_retrieves_then_generates`,
  `test_in_scope_passes_through_to_generate`): add `cache=StubSemanticCache(hit=None)` to
  `DefaultDeps`, and after draining assert `cache.stored == [(question, full_answer)]`
  (write-through on miss). Load-bearing — without the stub, `DefaultDeps` defaults to
  `QdrantSemanticCache` and the cache node would hit the network.
- The off-topic / math tests refuse before the cache node, so the cache is never consulted; pass a
  `StubSemanticCache()` anyway for uniformity and assert `cache.lookups == []`, `cache.stored == []`.
- **Add** `test_cache_hit_replays_without_retrieving`: `cache=StubSemanticCache(hit=CacheHit(
  answer="Cached answer about Edit and Explore.", similarity=0.97))`. Assert the replayed answer
  equals the cached text, `result["cache_hit"] == {"similarity": 0.97}`, and RAG/gen are bypassed
  (`retriever.queries == []`, `provider.calls == []`, `cache.stored == []`).
- **Add** `test_cache_miss_generates_and_stores`: `StubSemanticCache(hit=None)` → retrieve+generate
  run; after draining the stream assert `cache.stored == [(question, "<full answer>")]`.

### `apps/api/tests/test_chat_rag.py` — end-to-end cache-hit SSE frame

Add a `_CacheHitGraph` (returns `{answer_stream: <replay>, cache_hit: {"similarity": 0.97},
chunks: [], final_answer: ""}`), monkeypatch `bridge._default_qa_graph`, POST `/chat`, and assert
the frame `types` are `[agent_state, agent_state, cache_hit, token..., done]`, that the `cache_hit`
frame carries `similarity == 0.97`, and that the joined tokens equal the cached answer. The existing
happy-path and refusal tests are unchanged.

## Verification

1. `cd apps/api && uv run pytest` — full suite green, including the new cache unit tests, the two new
   graph cases, the updated in-scope graph tests, and the new SSE cache-hit case.
2. Targeted: `uv run pytest tests/test_semantic_cache.py tests/test_graph_qa.py tests/test_chat_rag.py tests/test_sse_contract_parity.py -v`.
3. Optional manual end-to-end (Docker stack up: qdrant + embeddings sidecar, real DeepSeek key,
   ingest run once):
   - POST `/chat` "How does Edit and Explore work?" → fresh grounded answer (cache miss, write-through).
   - POST the same/paraphrased question again → a `cache_hit{similarity}` frame, then the answer
     replayed as tokens, **no** fresh LLM generation (watch Langfuse / provider logs go quiet).
   - A clearly different question → below threshold → miss → fresh generation.
   - Confirm a math/off-topic message still refuses *before* the cache node (cache never consulted).

## Critical files

- `apps/api/src/robochat_api/config.py`
- `apps/api/src/robochat_api/rag/cache.py` (new)
- `apps/api/src/robochat_api/graph/state.py`
- `apps/api/src/robochat_api/graph/nodes.py`
- `apps/api/src/robochat_api/graph/qa.py`
- `apps/api/src/robochat_api/streaming/bridge.py`
- `apps/api/tests/test_semantic_cache.py` (new)
- `apps/api/tests/test_graph_qa.py`
- `apps/api/tests/test_chat_rag.py`

## Out of scope

- No changes to the SSE protocol / shared-types (already present).
- No stale-entry eviction/compaction (TTL is enforced at read time; stale points are ignored).
- Caching of stateful collection flows (issue/feedback/feature-request) — excluded by design.
- The pre-existing duplicate embed inside `retrieve_node` is left as-is.
