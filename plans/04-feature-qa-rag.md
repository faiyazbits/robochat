# Plan: Feature Q&A over docs (RAG) with DeepSeek (issue 04)

## Context

Issue-01 shipped the walking skeleton: the typed SSE event protocol on both
sides (`apps/api/src/robochat_api/sse_events.py` Pydantic models mirror
`packages/shared-types/src/sse-events.ts`, kept honest by
`apps/api/tests/test_sse_contract_parity.py`). Issue-02 added a
JWT-authenticated `POST /chat` that echoed the message back as
`token`/`done` events, and issue-03 added the Angular bubble widget that
consumes that stream. The widget's SSE switch
(`apps/web/src/app/chat/chat-panel.component.ts:201-215`) only handles
`token`/`done`/`error`; every other event falls through to a `default: // ignored
in this slice` branch.

This slice ships the **first real intelligence**: a Feature-Q&A sub-agent that
answers Robogebra product questions grounded in `docs/*.pdf`. The transport is
unchanged (same `POST /chat`, same SSE protocol, same `current_user` seam) but
the body of the generator becomes:

1. Emit `agent_state{node=retrieve, state=retrieving}` so the widget can show a
   "Retrieving from docs…" indicator.
2. Embed the message with the existing `bge-m3` sidecar, retrieve top-k chunks
   from a Qdrant RAG collection (1024-dim, cosine, payload metadata
   `source_doc`/`feature`/`section`).
3. Emit `agent_state{node=generate, state=thinking}` and stream `token` frames
   from **DeepSeek `deepseek-chat`** (behind a swappable `LLMProvider`
   protocol).
4. Emit `done`. Any failure → `ErrorEvent(code="internal_error", ...)` (the
   existing `try/except` wrapper in `apps/api/src/robochat_api/chat.py:48-53`).

The graph is a **minimal LangGraph `StateGraph`** (`retrieve → generate →
END`) — the Supervisor from issue-07 wraps it without refactor. Langfuse v3
traces every request (top-level span + per-node child spans) with token counts
and latency. English-only outputs; multilingual embeddings retained for future
i18n per PRD.

## Decisions locked with the user (HITL)

- **LLM provider abstraction:** **LiteLLM** (not raw `httpx`, not LangChain).
  Adds `litellm>=1.50` runtime dep (pure-Python, uses `httpx` internally,
  does NOT pull in LangChain). The `LLMProvider` protocol is unchanged —
  `async stream_chat(messages) -> AsyncIterator[str]`. `DeepSeekProvider` is
  a ~25-LOC wrapper around `litellm.acompletion(stream=True,
  model="openai/deepseek-chat", api_base=..., api_key=...)`; SSE parsing,
  transient-error retry, and error handling are built into LiteLLM.
  `FakeProvider` (list-of-chunks) is unchanged for tests. The PRD's
  "fallback-swappable" requirement is served at the model-string level —
  `openai/deepseek-chat` → `gpt-4o` → `claude-sonnet-4-6` is a one-line
  change in `Settings.deepseek_model`; no new provider class to write.
- **Ingestion location:** `apps/api/src/robochat_api/rag/{ingest.py,chunker.py,retrieve.py}`.
  Run as `uv run python -m robochat_api.rag.ingest`. Matches the existing
  `robochat_api.*` package layout and reuses `Settings`. This *diverges* from
  `docs/robochat-plan.md`'s `ingest/` at repo root — the plan doc will be
  updated as a small follow-up.
- **Echo tests:** `tests/test_chat_sse.py` is **deleted** in this slice. The
  new `tests/test_chat_rag.py` is the canonical HTTP+SSE seam test. The
  parity test in `test_sse_contract_parity.py` stays untouched (no protocol
  changes).
- **LangGraph now:** compile the minimal sub-agent `StateGraph` in this slice.
  Issue-07's Supervisor wraps it. LangGraph `astream` gives us per-node
  callback hooks for Langfuse for free; the graph is invoked directly in
  `tests/test_graph_qa.py` with fake components (no FastAPI needed).
- **PDF parsing:** `pymupdf` (a.k.a. `fitz`). Fast, no system-Java dep, robust
  on the 9 small mixed-layout PDFs (4 one-pagers + 5 feature docs).
- **Semantic chunker:** hand-rolled, ~80 LOC, sentence-split → embed pairwise
  via the existing sidecar → merge adjacent sentences while cosine sim >
  threshold → break at the largest gap → cap each chunk at
  `RAG_CHUNK_TARGET_TOKENS` (default 400, `len(text)//4` heuristic). 9 docs is
  tiny; the dominant cost is one embed pass per sentence. No new dep.
- **Vector store:** `qdrant-client` Python SDK. Collection
  `robogebra_docs`: 1024-dim, `Distance.COSINE`, payload indexes on
  `source_doc`/`feature`/`section` (keyword) for filtered retrieval.
- **Langfuse:** v3 SDK, `from langfuse import get_client`. Wrap the
  per-request handler in a top-level span; per-node child spans via the
  LangGraph `CallbackHandler`. Tokens and latency come from the streaming SDK.
  Empty `ROBOCHAT_LANGFUSE_PUBLIC_KEY` → `get_client()` no-ops, so tests don't
  need Langfuse up.
- **Idempotency:** ingest *recreates* the collection on every run. Point ids
  are deterministic `sha1(source_doc|feature|section|chunk_index)[:16]`, so
  re-running produces the same points. Kept simple for the 9-doc corpus.

## Approach

**Ingestion (`rag/ingest.py`).** Walks `docs/*.pdf`, normalizes filenames
(strips trailing space, replaces spaces with `_`, drops `Robogebra - ` prefix,
drops `.pdf`), reads each page with `pymupdf`, segments into sentences
(regex-based), embeds each sentence via `POST {embeddings_url}/embed`, runs the
breakpoint chunker, batch-upserts to Qdrant with deterministic point ids.
Recreates the collection on every run (idempotent). Prints
`Indexed N chunks from M docs`.

**Retriever (`rag/retrieve.py`).** Lazy `QdrantClient` constructed from
`Settings`. `search(query, top_k)` embeds the query via the sidecar and calls
`qdrant_client.search(collection_name=..., query_vector=..., limit=top_k)`,
returning `list[RetrievedChunk(text, source_doc, feature, section, score)]`
where `RetrievedChunk` is a Pydantic model. `get_retriever()` is
`@lru_cache`d on the `Settings` instance.

**Provider (`llm/provider.py`).**
```python
class LLMProvider(Protocol):
    async def stream_chat(
        self, messages: list[ChatMessage], *,
        model: str | None = None, temperature: float = 0.2,
    ) -> AsyncIterator[str]: ...
```
`DeepSeekProvider(base_url, api_key, model)` is a ~25-LOC wrapper around
`litellm.acompletion(stream=True, model=f"openai/{model}", api_base=base_url,
api_key=api_key, messages=[m.model_dump() for m in messages], temperature=...)`.
We pass the message list as OpenAI-format dicts (`{"role": ...,
"content": ...}`); LiteLLM handles the SSE stream parsing, `delta["content"]`
extraction, and any transient-error retries internally. `FakeProvider(chunks:
list[str])` yields each chunk with a tiny `asyncio.sleep(0)` to simulate
streaming. `get_provider(settings)` is `@lru_cache`d; tests inject
`FakeProvider` via `app.dependency_overrides[get_provider_dep]`. The
fallback-swap requirement is satisfied at the model-string level.

**Sub-agent graph (`graph/qa.py`).** `StateGraph(QAState)` (TypedDict:
`question: str`, `user_id: str`, `chunks: list[RetrievedChunk]`,
`answer_stream: AsyncIterator[str] | None`, `final_answer: str`). Two nodes:
`retrieve(state, deps)` (embeds query, calls `Retriever.search`, returns
`{"chunks": [...]}`) and `generate(state, deps, prompt)` (builds the grounded
prompt — system: "Answer using ONLY the provided context. Cite the source
doc. If insufficient, say so."; user: question + numbered chunks — invokes
`provider.stream_chat`, returns `{"answer_stream": <async iter>, "final_answer": ""}`).
Edges `START → retrieve → generate → END`. `build_qa_graph(deps) -> CompiledGraph`
takes a `GraphDeps(retriever, provider, prompt_template)` dataclass; a
module-level `qa_graph = build_qa_graph(default_deps())` is the production
singleton.

**Streaming bridge (`streaming/bridge.py`).**
`async def stream_qa_turn(message, *, user_id, graph=None, provider=None)
-> AsyncIterator[ServerSentEvent]`. Wraps the per-request handler in a
Langfuse span (no-op if `langfuse_public_key` empty), emits
`AgentStateEvent(node=retrieve, state=retrieving)`, calls
`graph.ainvoke({"question": message, "user_id": user_id},
config={"callbacks": [langfuse_handler]})`, emits
`AgentStateEvent(node=generate, state=thinking)`, iterates `answer_stream`
yielding one `TokenEvent` per chunk, then `DoneEvent()`. `try/finally` calls
`get_client().flush()`.

**Endpoint swap (`chat.py`).** `_echo_stream` is replaced by
`stream_qa_turn(request.message, user_id=user.user_id)`; the handler
signature, JWT dependency, CORS, and error-wrapper stay.

**Widget changes (`chat-panel.component.ts`).** Add a separate
`agentState = signal<AgentStateLabel | null>(null)` (orthogonal to
`ChatStatus` — a turn can be `streaming` *and* `agentState=retrieving`
simultaneously). New `case 'agent_state': this.agentState.set(event.state);`
in the SSE switch. Reset to `null` at the start of `send()` and on
`done`/`error`. In the template, render a chip ("Retrieving from docs…" for
`retrieving`, "Thinking…" for `thinking`/`routing`) above the assistant
bubble when `agentState()` is non-null AND no tokens received yet (track
`tokensReceived = signal(false)` flipped true in `appendToAssistant`).

## Files to create / modify (all under `apps/api/` unless noted)

- **`pyproject.toml`** (modify) — add runtime deps: `qdrant-client>=1.10`,
  `pymupdf>=1.24`, `langgraph>=0.2`, `langchain-core>=0.3` (transitive of
  `langgraph`; used for `BaseMessage` typing only), `langfuse>=3.0`,
  `litellm>=1.50`. No `tenacity` (LiteLLM has built-in retry). `httpx`
  stays a dev dep (LiteLLM bundles its own). Run `uv lock`.

- **`src/robochat_api/config.py`** (modify) — add fields (env prefix
  `ROBOCHAT_`): `qdrant_url="http://localhost:6333"`,
  `qdrant_rag_collection="robogebra_docs"`,
  `embeddings_url="http://localhost:8080"`, `llm_provider="deepseek"`,
  `deepseek_api_key=""`, `deepseek_base_url="https://api.deepseek.com"`,
  `deepseek_model="deepseek-chat"` (deliberately not `deepseek-reasoner` per
  AC), `langfuse_public_key=""`, `langfuse_secret_key=""`,
  `langfuse_host="http://localhost:3000"`, `rag_top_k=5`,
  `rag_chunk_target_tokens=400`, `rag_chunk_similarity_threshold=0.5`,
  `llm_temperature=0.2`.

- **`src/robochat_api/rag/__init__.py`** (new) — empty.

- **`src/robochat_api/rag/chunker.py`** (new) — pure functions:
  `split_sentences(text) -> list[str]`,
  `merge_by_similarity(sentences, embeddings, threshold) -> list[list[int]]`,
  `chunk_document(text, embeddings, target_tokens) -> list[Chunk]`. No I/O.
  `Chunk` is a Pydantic model: `text, source_doc, feature, section,
  chunk_index, page`.

- **`src/robochat_api/rag/retrieve.py`** (new) — `Retriever` class wrapping
  `QdrantClient` and an `embed_fn` (httpx call to `/embed`); exposes
  `search(query, top_k) -> list[RetrievedChunk]`. `get_retriever()` is
  `@lru_cache`d on `Settings`.

- **`src/robochat_api/rag/ingest.py`** (new) —
  `python -m robochat_api.rag.ingest` entry point. Builds `Settings`,
  constructs `QdrantClient`, recreates the RAG collection
  (`VectorParams(size=1024, distance=COSINE)`), creates payload indexes
  (`source_doc`, `feature`, `section` as keyword), walks `docs/*.pdf`,
  normalizes filenames, calls `fitz.open` per file, runs the chunker
  end-to-end (sentences → embeddings → breakpoint chunks → metadata),
  batch-upserts with deterministic point ids. Prints a one-line summary per
  doc.

- **`src/robochat_api/llm/__init__.py`** (new) — empty.

- **`src/robochat_api/llm/provider.py`** (new) — `LLMProvider` Protocol;
  `ChatMessage` Pydantic model (`role: "system" | "user" | "assistant"`,
  `content: str`); `DeepSeekProvider` (LiteLLM `acompletion(stream=True)`
  wrapper that yields `delta["content"]` per chunk); `FakeProvider(chunks)`
  (async gen); `get_provider(settings) -> LLMProvider` factory;
  `get_provider_dep()` thin FastAPI dependency wrapper used by `chat.py`
  and `app.dependency_overrides`.

- **`src/robochat_api/graph/__init__.py`** (new) — empty.

- **`src/robochat_api/graph/state.py`** (new) — `QAState(TypedDict)` with
  `question`, `user_id`, `chunks`, `answer_stream`, `final_answer`.

- **`src/robochat_api/graph/nodes.py`** (new) — `async def retrieve_node(state,
  deps) -> dict` and `async def generate_node(state, deps, prompt_template) -> dict`.
  Pure functions; take `deps` as the second arg so tests inject fakes.

- **`src/robochat_api/graph/qa.py`** (new) — `GraphDeps` dataclass
  (`retriever`, `provider`, `prompt_template`); `build_qa_graph(deps) ->
  CompiledGraph`; module-level `qa_graph = build_qa_graph(default_deps())`
  constructed lazily on first import.

- **`src/robochat_api/streaming/__init__.py`** (new) — empty.

- **`src/robochat_api/streaming/bridge.py`** (new) —
  `async def stream_qa_turn(message, *, user_id, graph=None, provider=None)
  -> AsyncIterator[ServerSentEvent]`. Langfuse span wrapping; the two
  injectable seams are the compiled graph and the LLM provider (defaults to
  module-level singletons).

- **`src/robochat_api/chat.py`** (modify) — replace `_echo_stream` body with
  a thin async generator that delegates to
  `stream_qa_turn(request.message, user_id=user.user_id)`. Keep the
  `try/except → ErrorEvent(code="internal_error")` wrapper. Remove
  `_tokenize` (unused after this slice).

- **`src/robochat_api/main.py`** (modify) — no functional change. (A
  `lifespan` warming the embeddings client is unnecessary; bge-m3 lives in
  a separate compose service that warms at its own startup.)

- **`tests/test_chat_sse.py`** (**delete**) — the echo contract is gone;
  `test_chat_rag.py` is the new happy-path test. The parity test
  (`test_sse_contract_parity.py`) is untouched.

- **`tests/test_chat_rag.py`** (new) — endpoint test. Overrides
  `app.dependency_overrides[get_provider_dep]` to a `FakeProvider(["Hello ",
  "world", "!"])`; monkey-patches the `qa_graph` module attribute to a fake
  graph that yields a single retrieved chunk and a single token stream.
  Mints a JWT via PyJWT using the same `_test_settings` override pattern as
  the deleted `test_chat_sse.py`. Asserts: status 200, content-type
  `text/event-stream`, parsed events are exactly
  `[agent_state(retrieve, retrieving), agent_state(generate, thinking), token×3, done]`
  in order; the joined tokens equal `"Hello world!"`; the *first* event is
  `agent_state{state=retrieving}`. Reuses the `_parse_sse` helper pattern
  from the deleted file (inlined).

- **`tests/test_rag_ingest.py`** (new) — unit test for the chunker
  (synthetic two-topic page, fake 1024-dim orthogonal embeddings simulating
  a similarity drop, assert breakpoint lands on expected boundary) and the
  Qdrant upsert path (`QdrantClient(location=':memory:')` — supported by
  `qdrant-client`; avoids needing a running Qdrant for unit tests).
  Asserts collection is created with `VectorParams(size=1024,
  distance=COSINE)` and the three payload indexes are present; upsert is
  called with the deterministic point ids.

- **`tests/test_graph_qa.py`** (new) — compiled-graph test. Builds
  `GraphDeps(retriever=StubRetriever([Chunk("...Edit and Explore lets you...",
  source="Robogebra_-_Edit_and_Explore", feature="Edit and Explore",
  section="Overview", score=0.9)]), provider=FakeProvider(["The Edit and
  Explore tool ..."]))`, calls
  `build_qa_graph(deps).ainvoke({"question": "How does Edit and Explore work?",
  "user_id": "u1"})`, asserts `chunks` is non-empty, the provider was
  invoked, and `final_answer` contains the expected substring. No Langfuse
  (empty `langfuse_public_key`).

- **`tests/test_llm_provider.py`** (new, small) — `FakeProvider` smoke
  test; `respx`-mocked `DeepSeekProvider` test that asserts it calls
  `litellm.acompletion` with the right `model` string (e.g.
  `"openai/deepseek-chat"`), `messages`, `stream=True`, `api_base`, and
  `api_key`. LiteLLM's own internal SSE parsing is not exercised here —
  the test stops at the LiteLLM boundary.

- **`.env.example`** (modify, repo root) — append a
  `# --- Feature Q&A RAG ---` block: `ROBOCHAT_QDRANT_URL`,
  `ROBOCHAT_QDRANT_RAG_COLLECTION`, `ROBOCHAT_EMBEDDINGS_URL`,
  `ROBOCHAT_LLM_PROVIDER=deepseek`, `ROBOCHAT_DEEPSEEK_API_KEY=`,
  `ROBOCHAT_DEEPSEEK_BASE_URL=https://api.deepseek.com`,
  `ROBOCHAT_DEEPSEEK_MODEL=deepseek-chat`, `ROBOCHAT_LANGFUSE_PUBLIC_KEY=`,
  `ROBOCHAT_LANGFUSE_SECRET_KEY=`, `ROBOCHAT_LANGFUSE_HOST=http://localhost:3000`,
  `ROBOCHAT_RAG_TOP_K=5`. Note `ROBOCHAT_DEEPSEEK_API_KEY` is *intentionally*
  empty by default — the provider raises a clear error on first call if
  unset, and tests never hit the real API.

- **`apps/api/README.md`** (modify) — update the "POST /chat" section: no
  longer echo; it answers feature questions. Add a "Re-index the corpus"
  subsection showing `uv run python -m robochat_api.rag.ingest`. Document
  the new env vars.

- **`apps/web/src/app/chat/chat.types.ts`** (modify) — import and re-export
  `AgentStateLabel` from `@robochat/shared-types`. No new `ChatStatus`
  variant — agent state is orthogonal to the streaming lifecycle.

- **`apps/web/src/app/chat/chat-panel.component.ts`** (modify):
  - Add `protected readonly agentState = signal<AgentStateLabel | null>(null)`
    and `private readonly tokensReceived = signal(false)`.
  - In `send()`, reset both signals alongside the existing state setup.
  - In the SSE `switch`, add `case 'agent_state': this.agentState.set(event.state);
    break;` *before* the `case 'token'`.
  - In `appendToAssistant`, set `tokensReceived.set(true)`.
  - On `case 'done'` and `case 'error'`, also reset `agentState.set(null)`.
  - In the template, add an inline chip above the assistant bubble:
    ```html
    @if (agentState() && !tokensReceived()) {
      <div class="agent-state" role="status">
        {{ agentState() === 'retrieving' ? 'Retrieving from docs…' : 'Thinking…' }}
      </div>
    }
    ```
  - Add a `.agent-state` style (subtle italic, e.g. `color: #777;
    font-style: italic;`).

- **`apps/web/src/app/chat/chat-panel.component.spec.ts`** (modify) — add
  one test: feed `agent_state{state=retrieving}` then `token` then `done`;
  assert the chip element is present after the first frame and absent after
  the first `token`. Feed `agent_state{state=retrieving}` then `done` (no
  tokens); assert the chip is briefly present and the turn ends cleanly
  (no crash).

- **`docs/robochat-plan.md`** (modify, small follow-up) — update the
  monorepo layout to reflect that ingest lives under
  `apps/api/src/robochat_api/rag/`, not at repo root.

## Reused existing code

- SSE event models — `apps/api/src/robochat_api/sse_events.py`. The
  `AgentStateEvent(node, state: AgentStateLabel)` shape and
  `AgentStateLabel` union (`"thinking" | "routing" | "retrieving" |
  "running_tool" | "awaiting_close"`) are already in the protocol. The
  parity test fixture already covers them; adding code that emits them
  cannot break the parity test.
- Typed mirror — `packages/shared-types/src/sse-events.ts` already exports
  `AgentStateEvent` and `AgentStateLabel`. The widget's `parseSse` already
  passes these through typed; no parser change.
- `Settings` + `get_settings` — `apps/api/src/robochat_api/config.py`. The
  `lru_cache` + `app.dependency_overrides` pattern carries over to
  `get_provider_dep`.
- `current_user` — `apps/api/src/robochat_api/identity.py`. Unchanged; we
  only consume `user.user_id` deeper in the stack and pass it into the
  Langfuse trace as metadata.
- Embeddings sidecar — `services/embeddings/app.py` exposes
  `POST /embed` with `input: str | list[str]` returning 1024-dim dense
  vectors. Both the chunker (sentence embeddings) and the retriever
  (query embedding) call it.
- Qdrant image — `docker-compose.yml` runs `qdrant/qdrant:latest` on
  `localhost:6333`; ADR-0002 confirms 1024-dim.
- Langfuse v3 — `docker-compose.yml` runs `langfuse/langfuse:3` + worker +
  clickhouse + redis + minio init. Project `robochat` is auto-created. The
  Python SDK v3 connects with public/secret/host.
- bge-m3 cosine math — the embedding service's `encode` returns
  L2-normalized dense vectors (FlagEmbedding default for `BGEM3FlagModel`),
  so cosine sim reduces to dot product.
- `_parse_sse` pattern — re-implemented in `test_chat_rag.py` (the helper
  is small enough to inline; we don't need a shared test util for one
  file).

## Verification (end-to-end)

1. **Backplane up**: `docker compose up -d`. Confirm Qdrant, embeddings,
   and Langfuse are healthy: `docker compose ps` (all `(healthy)`).
2. **Env**: `cp .env.example .env` and set `ROBOCHAT_DEEPSEEK_API_KEY=sk-...`
   and (optionally) `ROBOCHAT_LANGFUSE_PUBLIC_KEY` / `_SECRET_KEY` from
   the Langfuse UI at `http://localhost:3000`.
3. **Install**: `cd apps/api && uv sync` resolves `qdrant-client`,
   `pymupdf`, `langgraph`, `langchain-core`, `langfuse`, `litellm`. `uv.lock`
   is refreshed.
4. **Ingest**: `uv run python -m robochat_api.rag.ingest` — prints
   `Indexed N chunks from 9 docs` (expect ~150-300 chunks for 9 docs).
   Re-run is idempotent: same point count.
5. **API up**: `uv run uvicorn robochat_api.main:app --reload --port 8000`.
   `curl http://localhost:8000/health` returns `{"status":"ok"}`.
6. **Smoke SSE**:
   ```bash
   T=$(uv run python -c "import jwt;print(jwt.encode({'user_id':'u1'},
     'local-dev-jwt-secret-change-me', algorithm='HS256'))")
   curl -N -H "Authorization: Bearer $T" -H 'Content-Type: application/json' \
     -d '{"message":"How does Edit and Explore work?"}' http://localhost:8000/chat
   ```
   Expect the stream:
   `agent_state{node=retrieve, state=retrieving}` →
   `agent_state{node=generate, state=thinking}` → `token*` → `done`.
   Latency: ~200-600 ms for retrieval + first token. Joined tokens are a
   grounded, citable answer about Edit and Explore (not a generic
   hallucination).
7. **Langfuse**: visit `http://localhost:3000`, log in (default project
   `robochat`), open the `feature_qa` trace from the request above, confirm
   two child spans (`retrieve`, `generate`) with token counts and latency.
8. **Tests**: `uv run pytest` — `test_chat_rag.py`, `test_rag_ingest.py`,
   `test_graph_qa.py`, `test_llm_provider.py`, and the unchanged
   `test_sse_contract_parity.py` all pass. **Temporarily break the
   chunker** (e.g. set threshold to `1.1` so no chunks merge) to confirm
   `test_rag_ingest.py` actually asserts the chunking boundary, then
   revert.
9. **Web smoke**: `pnpm --filter web start`, open
   `http://localhost:4200`, type a username, click the bubble, ask a
   question. Watch the "Retrieving from docs…" chip appear, then the
   answer stream in, then the chip disappear. Click a starter question
   and observe the same.
10. **Web tests**: `pnpm --filter web test` — the new
    `agent_state`-handling test in `chat-panel.component.spec.ts` passes;
    the existing `token`/`error` tests still pass.
11. **Negative path**: unset `ROBOCHAT_DEEPSEEK_API_KEY`, restart the API,
    and post a question. Confirm the stream terminates with an `error`
    event (code `internal_error`, message hints at the missing key) — not
    a 500. Widget shows the red error banner.
12. **SSE parity still green**: `uv run pytest tests/test_sse_contract_parity.py`
    — no protocol change, must pass without modification.

## Out of scope (later slices)

- Topical guardrail / math-tutor refusal → issue 05.
- Semantic cache → issue 06.
- Supervisor + 3 other sub-agents (issue / feedback / feature-request) →
  issue 07.
- Conversation persistence (Mongo checkpointer, `conversations` repo,
  `conversationId` on `done`) → issue 11.
- Screenshot attachment → issue 08.
- History panel → issue 12.
- Evaluation suite (RAGAS, LLM-as-judge, golden Q&A set) → issue 13.
- Per-user cache keying, retrieval result diversification, re-ranking,
  hybrid BM25+dense, multi-doc context expansion, paged ingest, ingest
  progress bar.
- Streaming cancellation mid-LLM (we honor client-disconnect, but
  issue 04 only yields what the provider has produced).
- `deepseek-reasoner` — explicitly excluded per AC.
- RAG quality scoring (chunk-size / threshold tuning) — deferred to
  issue 13's evaluation suite.
