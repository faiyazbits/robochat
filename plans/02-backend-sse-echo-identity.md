# Plan: Backend SSE echo endpoint + JWT identity (issue 02)

## Context

Issue-01 shipped the walking skeleton: the typed SSE event protocol exists on both
sides (`apps/api/src/robochat_api/sse_events.py` Pydantic models mirror
`packages/shared-types/src/sse-events.ts`, kept honest by
`apps/api/tests/test_sse_contract_parity.py`), and the FastAPI app
(`apps/api/src/robochat_api/main.py`) currently exposes only `/health`.

This slice adds the first product behavior: a `POST /chat` endpoint that
**authenticates the caller via a signed JWT** and **streams the message back as
`token` events terminated by `done`**, over SSE, using the existing event models.
No LLM yet — pure echo — proving the end-to-end streaming + identity transport that
issue-03 (the Angular bubble widget) consumes. Per ADR-0004, the backend trusts the
`user_id` claim in the token and never reads identity from the request body.

**Decisions locked with the user (HITL):**
- **SSE mechanism:** `sse-starlette` (`EventSourceResponse`) — handles framing,
  keep-alive, and client-disconnect.
- **JWT validation:** verify HS256 signature, require the `user_id` claim, and reject
  expired tokens (honor `exp` when present). No issuer/audience checks for local.
- **Scope:** the API stays **local-only** (`uv run uvicorn`) this slice — no Dockerfile
  or `docker-compose` service yet.

## Approach

**Transport shape.** `POST /chat` with `Authorization: Bearer <jwt>` header and JSON
body `{ "message": "..." }`. POST + Bearer (rather than native `EventSource` GET) is
required because the token rides an `Authorization` header and the body carries the
message; issue-03 uses a fetch-based SSE reader, so this is fine. Identity is taken
**only** from the verified token — `ChatRequest` has no identity field.

**Auth boundary.** Token failures are rejected **before** the stream opens, returning a
plain HTTP **401** (JSON `{detail: ...}`). The SSE `error` *event* is reserved for
failures that occur **mid-stream** (none in echo, but the generator is wrapped so later
slices emit it) — this is the "and an `error` event where applicable" distinction.

**Echo tokenization.** Split the message into word-chunks preserving whitespace so that
concatenating every `token` value reproduces the original message exactly (the test
asserts `"".join(values) == message`). e.g. `re.findall(r"\S+\s*", message)`, each chunk
emitted as one `TokenEvent`, followed by a terminal `DoneEvent`. Fully deterministic.

## Files to create / modify (all under `apps/api/`)

- **`pyproject.toml`** — add runtime deps `pyjwt>=2.9`, `sse-starlette>=2.1`,
  `pydantic-settings>=2.5`; add dev dep `httpx>=0.27` (FastAPI `TestClient` needs it).
  Run `uv lock` to refresh `uv.lock`.

- **`src/robochat_api/config.py`** (new) — `Settings(BaseSettings)` with
  `jwt_secret`, `jwt_algorithm="HS256"`, `jwt_user_claim="user_id"`, and
  `cors_origins` (list, default `["http://localhost:4200"]`); env prefix `ROBOCHAT_`.
  Export `get_settings()` (lru-cached) used as a FastAPI dependency so tests override it
  via `app.dependency_overrides`.

- **`src/robochat_api/identity.py`** (new) — the JWT seam:
  - `AuthenticatedUser` (small model holding `user_id`).
  - `verify_token(token, settings) -> AuthenticatedUser` — `jwt.decode(...,
    algorithms=[settings.jwt_algorithm], options={"require": ["exp"]} `as appropriate);
    raises on bad signature / expired / missing `user_id`.
  - `current_user` FastAPI dependency using `fastapi.security.HTTPBearer(auto_error=False)`
    so missing/invalid credentials raise **`HTTPException(401)`** (not the default 403),
    with `WWW-Authenticate: Bearer`. Catches `jwt.InvalidTokenError`/`ExpiredSignatureError`
    → 401.

- **`src/robochat_api/chat.py`** (new) — `APIRouter` with:
  - `ChatRequest(BaseModel)`: `message: str` (no identity field — by design).
  - `POST /chat` depending on `current_user`; returns `EventSourceResponse` over an async
    generator that yields `{"data": ev.model_dump_json()}` for each
    `TokenEvent` then `DoneEvent` (reusing the models in
    `robochat_api/sse_events.py`). Generator body wrapped in `try/except` that yields an
    `ErrorEvent(code="internal_error", ...)` frame on failure. `done` omits
    `conversationId` (no conversation entity until issue-11).

- **`src/robochat_api/main.py`** (modify) — add `CORSMiddleware` (origins from
  `Settings.cors_origins`, allow the `Authorization` header) and `app.include_router(chat.router)`.
  Keep `/health`.

- **`tests/test_chat_sse.py`** (new) — the primary HTTP+SSE seam test, deterministic, no
  LLM. Helpers: mint a JWT with `PyJWT` using a known test secret; override `get_settings`
  to that secret. Cases:
  - **Happy path:** POST a valid token + `{"message": "Hello world"}`; status 200,
    `content-type: text/event-stream`; parse SSE frames; assert the ordered stream is
    `token`×N then a single `done`; `"".join(values) == "Hello world"`.
  - **Missing token → 401**, **bad signature → 401**, **expired token → 401**.
  - **Identity from token, not body:** a direct `verify_token` unit assertion that the
    returned `user_id` equals the token claim (identity is never sourced from the body —
    `ChatRequest` structurally cannot carry it).

- **`.env.example`** (modify, repo root) — add a `# --- Robochat API (JWT identity) ---`
  block: `ROBOCHAT_JWT_SECRET=local-dev-jwt-secret-change-me`,
  `ROBOCHAT_JWT_ALGORITHM=HS256`, `ROBOCHAT_JWT_USER_CLAIM=user_id`,
  `ROBOCHAT_CORS_ORIGINS=http://localhost:4200`. Note the web test app (issue-03) must mint
  tokens with the **same** secret.

- **`apps/api/README.md`** (modify) — replace the "arrives in issue 02" line with: the
  `/chat` endpoint shape, required `Authorization: Bearer` header, the `ROBOCHAT_*` env
  vars, and a one-liner to mint a dev token.

## Reused existing code

- SSE event models — `apps/api/src/robochat_api/sse_events.py` (`TokenEvent`, `DoneEvent`,
  `ErrorEvent`). The endpoint emits these directly; no new event shapes, so the parity test
  and shared-types contract stay untouched.
- ADR-0004 (`docs/adr/0004-identity-by-trusted-token.md`) defines the trusted-token model
  this implements (`user_id` claim, host-app signing key).

## Verification (end-to-end)

1. `cd apps/api && uv sync` resolves the new deps; `uv run pytest` passes (new
   `test_chat_sse.py` + existing parity test). Temporarily break the token-chunking to
   confirm the join assertion fails, then revert.
2. Manual smoke: `cp .env.example .env` (repo root), then
   `cd apps/api && uv run uvicorn robochat_api.main:app --reload --port 8000`.
   - Mint a dev token:
     `uv run python -c "import jwt;print(jwt.encode({'user_id':'u1'}, 'local-dev-jwt-secret-change-me', algorithm='HS256'))"`
   - `curl -N -H "Authorization: Bearer <token>" -H 'Content-Type: application/json' \
     -d '{"message":"Hello world"}' http://localhost:8000/chat`
     → streamed `data: {"type":"token",...}` frames ending in `data: {"type":"done"}`.
   - `curl -i ... /chat` with **no** Authorization header → **401**.
3. Confirms the streaming + identity transport issue-03's widget will consume.

## Out of scope (later slices)

- Angular widget + fake-token minting → issue 03.
- Adding `api` to docker-compose (Dockerfile) → deferred per HITL decision.
- LangGraph graph, DeepSeek provider, RAG, guardrail, CRM, conversations/persistence,
  `conversationId` on `done`, and the non-echo SSE events (`agent_state`, `tool_*`,
  `cache_hit`, `awaiting_close`) → their respective later slices.
