# Plan: Screenshot attachment for issues (MinIO)

Issue: `.scratch/robochat/issues/08-screenshot-attachment.md` (Type: AFK, blocked-by 07 ✓ done)

## Context

Issue-07 built the supervisor + Issue Collection flow: a `collect_issue_node` extracts a
well-formed `IssueDraft` via a `file_issue` tool and persists it through the swappable
`CRMPort`. `IssueDraft` already carries a `screenshot_keys: list[str]` field (placeholder
added in 07 with the comment "upload added later"), and the infra is already in place — the
docker-compose `minio` service plus a `minio-init` container that creates a `screenshots`
bucket (`MINIO_SCREENSHOTS_BUCKET`).

What's missing is the wiring: there is no upload endpoint, no blob-storage adapter, no way
for an uploaded object key to reach the persisted ticket, and no upload UI. This slice adds
all four. Screenshots are **evidence for human triage only** — no vision/OCR runs (DeepSeek
is text-only); the agent merely acknowledges them.

Two product decisions (confirmed with the user):
- **Upload UI**: an always-visible attach button in the composer (the frontend is single-turn
  and doesn't know the use-case until a turn runs; keys are only persisted when a turn actually
  files an issue).
- **Key plumbing**: the upload POST returns object keys; the widget holds them and includes
  them in the next `/chat` request body; the backend merges them server-side into the
  `IssueDraft` before `create_issue` (the LLM never supplies keys — they stay
  server-authoritative, mirroring how identity is token-only).

## Approach

### 1. Blob-storage port + adapters (mirror the CRM port pattern)

New package `apps/api/src/robochat_api/blobs/` mirroring `crm/`:

- **`port.py`** — `BlobStore` `Protocol` (like `crm/port.py`):
  ```python
  async def put(self, data: bytes, *, content_type: str, filename: str, user_id: str) -> StoredBlob: ...
  ```
  `StoredBlob` is a small Pydantic model `{ key: str, url: str | None }`. Key layout:
  `screenshots/{user_id}/{uuid4}-{safe_filename}` so objects are namespaced per user.
- **`memory.py`** — `InMemoryBlobStore`: dict-backed `{key: bytes}` test double + the default
  when MinIO isn't configured (the blob analogue of `InMemoryCRMAdapter`). Exposes a way for
  tests to assert an object exists (e.g. `get(key)` / `exists(key)`).
- **`minio.py`** — `MinioBlobStore`: an S3 adapter built on **boto3** (S3-compatible; matches
  the PRD goal of swapping to real S3). Constructed from a client + bucket; a `from_settings`
  factory opens the client lazily at call time (mirrors `crm/mongo.from_settings`). boto3 is
  sync, so wrap calls in `await asyncio.to_thread(...)` / `run_in_threadpool` to stay
  non-blocking. `put` calls `put_object(Bucket, Key, Body, ContentType)`.

### 2. Config (`config.py`)

Add a MinIO/blob block mirroring the CRM block, reading the existing `MINIO_*` compose values
through `ROBOCHAT_`-prefixed settings:

```python
# --- Blob storage / MinIO (issue 08) ---
blob_backend: Literal["memory", "minio"] = "memory"   # tests/local default to memory
minio_endpoint_url: str = "http://localhost:9000"
minio_access_key: str = "minioadmin"
minio_secret_key: str = "minioadmin"
minio_region: str = "auto"
minio_screenshots_bucket: str = "screenshots"
upload_max_bytes: int = 5 * 1024 * 1024               # per-file cap
upload_allowed_content_types: list[str] = ["image/png", "image/jpeg", "image/webp", "image/gif"]
```

Add the matching `ROBOCHAT_*` lines to `.env.example` near the existing MinIO section, and
pass them to the `api` service env when it's added to compose (the `api` service isn't defined
in `docker-compose.yml` yet — leave a noted gap, don't invent one here).

### 3. Upload endpoint (`uploads.py`, new router)

New `apps/api/src/robochat_api/uploads.py` — a normal multipart POST, **separate from the SSE
stream** (per the issue):

- `POST /uploads`, `files: list[UploadFile]`, authenticated by reusing the existing
  `current_user` dependency from `identity.py` (Bearer JWT — same as `/chat`).
- For each file: validate content-type against `upload_allowed_content_types` and size against
  `upload_max_bytes` (reject with 400/413), then `await store.put(...)`.
- Resolve the `BlobStore` via a small `get_blob_store` dependency that reads settings
  (`blob_backend`), defaulting to `InMemoryBlobStore`, building `MinioBlobStore.from_settings`
  when `minio` — overridable in tests via `app.dependency_overrides`.
- Response: `{ "files": [ { "key": ..., "url": ..., "filename": ..., "contentType": ... }, ... ] }`.
- Register the router in `main.py` (`app.include_router(uploads.router)`); CORS already allows
  the needed headers.

### 4. Thread keys onto the ticket (server-authoritative)

- **`chat.py`** — extend `ChatRequest` with `screenshot_keys: list[str] = []`. Pass it into
  `stream_qa_turn(...)`.
- **`streaming/bridge.py`** — accept `screenshot_keys` and put it in the initial graph state
  (`graph.ainvoke({"question", "user_id", "screenshot_keys"})`).
- **`graph/state.py`** — add `screenshot_keys: list[str]` to `QAState`.
- **`graph/nodes.py` `collect_issue_node`** — after `IssueDraft.model_validate(call.arguments)`,
  overwrite from state: `draft.screenshot_keys = state.get("screenshot_keys", [])`. This makes
  the keys server-authoritative regardless of what the model emits. Also **remove
  `screenshot_keys` from the `file_issue` tool surface** so the LLM never sees/fills it — build
  `ISSUE_TOOL_SPEC` from a schema that omits it (e.g. a thin tool-arg view of `IssueDraft`, or
  pass an exclude set to `ToolSpec.from_model` if it supports one; check `llm/provider.py`).
  Keep `IssueDraft` itself unchanged as the persisted/create model.
- **Acknowledge attachments**: when `draft.screenshot_keys` is non-empty on a successful file,
  extend the confirmation copy to note them (e.g. "…with 2 screenshot(s) attached") — a plain
  acknowledgement, no interpretation. The clarifying-question path is unchanged.

### 5. Frontend (Angular widget)

- **`upload.service.ts`** (new, mirror `chat-stream.service.ts`): `upload(files: File[])` POSTs
  multipart to `${apiBaseUrl}/uploads` with the `Authorization: Bearer` token from
  `IdentityService`, returns the parsed `{ key, ... }[]`. Use the injected `FETCH` token so
  tests can stub it like `ChatStreamService` does.
- **`chat-panel.component.ts`**:
  - Add a `pendingAttachments` signal: `{ name, status: 'uploading'|'done'|'failed', key? }[]`.
  - Add an attach button + hidden `<input type="file" accept="image/*" multiple>` in the
    `.composer`. On change, push entries as `uploading`, call `UploadService.upload`, then flip
    each to `done` (storing its `key`) or `failed`. Render a chip per file showing per-file
    state (the AC's "per-file upload state") with a remove (×) control.
  - In `send(text)`, include the `done` attachments' keys: pass them to
    `ChatStreamService.stream(text, screenshotKeys)`, and clear `pendingAttachments` after the
    turn starts. `ChatStreamService.stream` gains a `screenshotKeys: string[] = []` param and
    adds it to the JSON body (`{ message, screenshot_keys }`).

### 6. Tests (the AC's required test + contract coverage)

- **Blob-store contract test** `tests/test_blob_store.py` (mirror `test_crm_port.py`): one
  `_assert_blob_contract` parametrised over `InMemoryBlobStore` and a `MinioBlobStore` driven by
  **`moto`**'s mocked S3 (the boto3 analogue of how `mongomock-motor` backs the Mongo CRM test —
  no real server). Asserts `put` returns a key and the object is readable back from the store.
- **End-to-end seam test** `tests/test_uploads.py` (FastAPI `TestClient`, the AC's primary
  assertion — "an uploaded file lands in object storage and its reference is attached to the
  persisted issue"):
  1. Override `get_settings` (memory backends) + `get_blob_store` with a shared
     `InMemoryBlobStore`; mint a valid JWT (reuse the helper pattern from existing endpoint
     tests).
  2. `POST /uploads` with an image part → assert 200, capture the returned `key`, and assert
     the object exists in the in-memory store.
  3. Drive an issue-filing turn carrying that `key` (either `POST /chat` with
     `screenshot_keys=[key]` against a fake tool-calling provider, or invoke the graph directly
     as `test_graph_supervisor.py` does) and read the persisted `IssueRecord` back from the CRM —
     assert `record.screenshot_keys == [key]`.
  - Also add a rejection case (disallowed content-type or oversize → 4xx).
- **Graph unit** (extend `test_graph_supervisor.py`): a `screenshot_keys` in the initial state is
  merged onto the persisted draft even though the tool args omit it.
- **Shared-types / parity**: no new SSE event types are needed (upload is a plain POST, not SSE),
  so `sse-events.ts` / the parity test are untouched. The `screenshot_keys` chat-request field is
  request-body only.

### 7. Dependencies

Add to `apps/api/pyproject.toml`:
- runtime: `boto3` (S3 client), `python-multipart` (FastAPI `UploadFile`/`Form` support).
- dev: `moto[s3]` (mocked S3 for the contract test).
Run `uv sync` (or `uv lock`) in `apps/api`.

## Critical files

- New: `apps/api/src/robochat_api/blobs/{__init__,port,memory,minio}.py`,
  `apps/api/src/robochat_api/uploads.py`,
  `apps/web/src/app/chat/upload.service.ts`,
  `apps/api/tests/test_blob_store.py`, `apps/api/tests/test_uploads.py`.
- Edit: `config.py`, `main.py`, `chat.py`, `streaming/bridge.py`, `graph/state.py`,
  `graph/nodes.py`, `crm/models.py` (only if a tool-arg view is split out),
  `apps/web/src/app/chat/{chat-panel.component.ts,chat-stream.service.ts}`,
  `apps/api/pyproject.toml`, `.env.example`.

## Verification

- **Backend tests** (deterministic, no servers): `cd apps/api && uv run pytest` — the new
  blob-store contract test, the upload→persist seam test, and the rejection case all pass; the
  existing CRM/graph/SSE suites stay green.
- **Frontend tests**: `pnpm --filter web test` — the upload-service + per-file chip state tests
  pass; existing chat-panel tests stay green.
- **End-to-end (manual, optional)**: `docker compose up minio minio-init`, set
  `ROBOCHAT_BLOB_BACKEND=minio`, run the API, `POST /uploads` an image with a valid Bearer token,
  confirm the object appears in the MinIO console (`localhost:9001`, `screenshots` bucket), then
  file an issue referencing it and confirm `screenshot_keys` on the stored ticket. In the widget,
  attach an image in the composer, watch the per-file chip go uploading→done, send an
  issue-report message, and confirm the agent's confirmation acknowledges the attachment.

## Notes / non-goals

- No vision/OCR — keys are stored as opaque evidence; the agent acknowledges without interpreting.
- No new SSE events; the upload path is a plain POST decoupled from the stream.
- The `api` service isn't yet defined in `docker-compose.yml`; this plan adds the settings and
  `.env.example` entries but doesn't fabricate that service block.
