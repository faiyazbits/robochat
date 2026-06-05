# Plan: Infra + monorepo scaffold (issue 01)

## Context

`robochat` is currently a greenfield repo — only docs and `.scratch` planning
artifacts exist, no code. This issue is the **HITL walking-skeleton** that every later
slice builds on. It locks three things that are expensive to change later:

1. **Monorepo shape** — a polyglot repo where a **pnpm workspace** governs the Angular app
   (`apps/web`) and a shared TS contracts package (`packages/shared-types`), while the
   Python backend (`apps/api`) is managed by **uv**.
2. **Service topology** — `docker compose up` stands up the whole local backplane
   (MongoDB, Qdrant, MinIO, a `bge-m3` embeddings service, and self-hosted Langfuse v3 +
   its deps) with one command, all healthy.
3. **The typed SSE event protocol** — defined once and consumed by both the TS frontend
   and the Python backend, so streaming stays a single source of truth.

No product behavior ships here. We also record the architectural ADRs that are decided now
and promote the PRD/plan glossary into a root `CONTEXT.md`.

**Decisions locked with the user (HITL):**
- Langfuse: **v3 full stack** (Postgres + ClickHouse + Redis + MinIO bucket).
- SSE contract: **hand-author TS + Pydantic, kept in sync by a parity test** against one
  checked-in fixture (no codegen toolchain).
- Embeddings: **custom FastAPI service** wrapping `BAAI/bge-m3` via FlagEmbedding
  (CPU-friendly / Apple-Silicon-portable).
- Compose scope: **infra services only** this slice. `apps/web` and `apps/api` are
  scaffolded as workspace dirs but become compose services in issues 02/03. The embeddings
  service *is* infra, so it ships and runs in compose now.

## Toolchain versions (pin these)

- Node 22 LTS (`.nvmrc`), pnpm 9 (`packageManager` field in root `package.json`).
- Angular 19+ standalone (created via `pnpm dlx @angular/cli@latest new` into `apps/web`).
- Python 3.12, managed by **uv** (`apps/api/pyproject.toml` + `uv.lock`); FastAPI + Pydantic v2.
- `bge-m3` embedding dimension is **1024** (record in CONTEXT for downstream Qdrant config).

## Repository layout to create

```
robochat/
├─ package.json                 # workspace root: scripts, packageManager: pnpm@9
├─ pnpm-workspace.yaml          # packages: apps/*, packages/*
├─ tsconfig.base.json           # shared TS config, path alias @robochat/shared-types
├─ .nvmrc                       # 22
├─ .gitignore                   # node_modules, dist, .venv, __pycache__, .env, .DS_Store, etc.
├─ .env.example                 # all service creds/ports (documented, safe defaults)
├─ docker-compose.yml           # infra services (below)
├─ README.md                    # how to start everything locally
├─ CONTEXT.md                   # glossary promoted from PRD/plan
├─ docs/adr/                    # 0001..0004 (below)
├─ apps/
│  ├─ web/                      # Angular standalone skeleton; depends on shared-types
│  └─ api/                      # uv FastAPI skeleton + SSE Pydantic models + parity test
├─ packages/
│  └─ shared-types/             # @robochat/shared-types: SSE event contracts + fixture + tests
└─ services/
   └─ embeddings/               # custom FastAPI bge-m3 service + Dockerfile
```

## 1. pnpm workspace + shared-types package

- **`pnpm-workspace.yaml`**: `packages: [apps/*, packages/*]`.
- **Root `package.json`**: `"packageManager": "pnpm@9.x"`, private, scripts:
  `dev:up` (`docker compose up`), `build` (recurse `-r`), `test`, `typecheck`,
  `web` (proxy to `apps/web`).
- **`tsconfig.base.json`**: strict, ES2022, declares path `@robochat/shared-types` →
  `packages/shared-types/src/index.ts`.
- **`packages/shared-types/`**:
  - `package.json` — name `@robochat/shared-types`, `main`/`types` → `dist`, build script `tsc -p .`.
  - `src/sse-events.ts` — the canonical typed SSE protocol as a **discriminated union** on
    `type`, plus per-variant interfaces and a `ServerSentEvent` union export. Variants:
    - `token` → `{ type: 'token'; value: string }`
    - `agent_state` → `{ type: 'agent_state'; node: string; state: AgentStateLabel }`
      (`AgentStateLabel = 'thinking' | 'routing' | 'retrieving' | 'running_tool' | 'awaiting_close'`)
    - `tool_started` → `{ type: 'tool_started'; tool: string; args?: Record<string, unknown> }`
    - `tool_result` → `{ type: 'tool_result'; tool: string; ok: boolean; summary?: string }`
    - `cache_hit` → `{ type: 'cache_hit'; similarity: number }`
    - `awaiting_close` → `{ type: 'awaiting_close' }`
    - `done` → `{ type: 'done'; conversationId?: string }`
    - `error` → `{ type: 'error'; code: string; message: string }`
  - `src/index.ts` — re-export.
  - `sse-events.fixture.json` — **the single source-of-truth fixture**: a list of each event
    `type` discriminant with its field names and JSON-ish types. Both the TS test and the
    Python parity test assert against this exact file.
  - `src/sse-events.test.ts` — asserts the TS side covers exactly the event `type`s and
    field names in the fixture (Vitest).

## 2. Python backend skeleton (`apps/api`, uv-managed)

- `pyproject.toml` — project `robochat-api`, Python 3.12, deps: `fastapi`, `uvicorn`,
  `pydantic>=2`, dev deps `pytest`. (LangGraph/DeepSeek/etc. are added in later slices.)
  Generate `uv.lock` via `uv lock`.
- `src/robochat_api/sse_events.py` — **hand-mirrored Pydantic v2 models** of the same
  discriminated union (`Literal` `type` discriminant per model, a `ServerSentEvent`
  `Annotated[Union[...], Field(discriminator="type")]`). This is the backend's typed source.
- `src/robochat_api/main.py` — minimal FastAPI app with a `/health` route (no chat endpoint
  yet — that's issue 02). Lets `apps/api` import cleanly and be testable.
- `tests/test_sse_contract_parity.py` — loads `packages/shared-types/sse-events.fixture.json`
  (relative path up to repo root) and asserts every Pydantic event model's `type` literal and
  field names match the fixture exactly. **This is the cross-language guard** that keeps TS
  and Pydantic from drifting.

## 3. Angular app skeleton (`apps/web`)

- Create via Angular CLI as a standalone app (no NgModules), routing minimal, into `apps/web`.
- Add a workspace dependency on `@robochat/shared-types` (verify it resolves and a sample
  import of `ServerSentEvent` typechecks). Default `ng test`/`ng build` left working.
- No widget yet (issue 03). Keep the generated skeleton minimal; prune default boilerplate
  copy but keep it buildable.

## 4. Embeddings service (`services/embeddings`)

- `app.py` — small FastAPI service exposing `POST /embed` (`{ "input": string | string[] }`
  → `{ "embeddings": number[][], "model": "BAAI/bge-m3", "dim": 1024 }`) and `GET /health`.
  Loads `BAAI/bge-m3` via `FlagEmbedding` (or `sentence-transformers`), CPU.
- `requirements.txt` (or `pyproject.toml`) + `Dockerfile` (python:3.12-slim, install deps,
  pre-warm/download model at build or first run). Exposes port 8080.
- Healthcheck hits `/health` (returns ready only once the model is loaded).

## 5. docker-compose (infra only)

Services, each with a **healthcheck** and named volumes; ports surfaced via `.env`:

- **mongo** — `mongo:7`, port 27017, healthcheck `mongosh --eval "db.adminCommand('ping')"`.
- **qdrant** — `qdrant/qdrant:latest`, 6333 (HTTP, dashboard at `/dashboard`) + 6334 (gRPC),
  healthcheck on `/readyz` (or TCP).
- **minio** — `minio/minio`, 9000 (API) + 9001 (console), healthcheck `/minio/health/live`.
- **minio-init** — short-lived `minio/mc` container that creates buckets:
  `screenshots` (for issue uploads later) and `langfuse` (Langfuse blob store). Exits 0.
- **embeddings** — `build: ./services/embeddings`, port 8080, healthcheck `/health`.
- **Langfuse v3 stack**:
  - `langfuse-postgres` (`postgres:16`) — Langfuse OLTP store.
  - `clickhouse` (`clickhouse/clickhouse-server`) — Langfuse analytics store.
  - `redis` (`redis:7` / valkey) — Langfuse queue/cache.
  - `langfuse-web` (`langfuse/langfuse:3`) — UI on port 3000; wired to postgres, clickhouse,
    redis, and the `langfuse` MinIO bucket via env.
  - `langfuse-worker` (`langfuse/langfuse-worker:3`) — async ingestion worker.
  Use the env keys from Langfuse's official self-host compose (DATABASE_URL, CLICKHOUSE_*,
  REDIS_*, LANGFUSE_S3_* pointed at MinIO, NEXTAUTH_*, SALT, ENCRYPTION_KEY). All values come
  from `.env` / `.env.example`.

`.env.example` documents every port, credential, bucket name, and Langfuse secret with
local-only defaults. README instructs `cp .env.example .env` before `docker compose up`.

**Reachability targets (acceptance criteria):** Langfuse UI at `http://localhost:3000`,
Qdrant dashboard at `http://localhost:6333/dashboard`, MinIO console at `http://localhost:9001`.

## 6. ADRs (`docs/adr/`) and CONTEXT.md

Create `docs/adr/` lazily and write the four decisions **locked by this slice** (the issue
names exactly these), each 1–3 sentences per the repo's ADR-FORMAT:

- `0001-polyglot-pnpm-uv-monorepo.md`
- `0002-qdrant-vector-db.md`
- `0003-minio-blob-storage.md`
- `0004-identity-by-trusted-token.md`

> Note: the PRD lists three more ADRs (DeepSeek + provider abstraction, LangGraph supervisor
> topology, semantic-cache scoped to Q&A). Those decisions are realized in later slices
> (02/04/06); I'll record them there rather than pre-committing ADRs for unbuilt code, and
> mention this deferral in the slice summary.

**`CONTEXT.md`** (single root context — the issue says "promote glossary into `CONTEXT.md`";
no `CONTEXT-MAP.md` since this is one product context) following CONTEXT-FORMAT: a one-line
context description + a `## Language` section promoting the PRD/plan glossary
(Robochat, AI Assistant [the avoid-term], Conversation, Use case/flow, Supervisor, Guardrail,
CRM port) with `_Avoid_` lines. Keep it to project-specific terms only.

## 7. README + housekeeping

- `README.md` — prerequisites (Docker, Node 22 + pnpm 9, Python 3.12 + uv), one-time setup
  (`pnpm install`, `cp .env.example .env`), `docker compose up`, the three local URLs, and a
  table of services/ports. Note `apps/api`/`apps/web` run locally (added to compose in 02/03).
- `.gitignore` — covers `node_modules/`, `dist/`, `.venv/`, `__pycache__/`, `.env`,
  `.DS_Store`, Angular `.angular/` cache, model caches. (Also removes the stray tracked
  `docs/.DS_Store` noise.)

## Critical files

- `pnpm-workspace.yaml`, root `package.json`, `tsconfig.base.json`
- `packages/shared-types/src/sse-events.ts`, `packages/shared-types/sse-events.fixture.json`
- `apps/api/src/robochat_api/sse_events.py`, `apps/api/tests/test_sse_contract_parity.py`
- `services/embeddings/app.py` + `Dockerfile`
- `docker-compose.yml`, `.env.example`
- `docs/adr/0001..0004`, `CONTEXT.md`, `README.md`

## Verification (end-to-end)

1. **Workspace installs**: `pnpm install` succeeds; `pnpm -r build` builds `shared-types`;
   Angular app typechecks an import of `ServerSentEvent` from `@robochat/shared-types`.
2. **Contract parity**: `pnpm --filter @robochat/shared-types test` (Vitest) and
   `cd apps/api && uv run pytest tests/test_sse_contract_parity.py` both pass — proving the TS
   and Pydantic event protocols match the shared fixture. (Deliberately break one field name
   to confirm the parity test fails, then revert.)
3. **Infra up**: `cp .env.example .env && docker compose up -d` → `docker compose ps` shows
   mongo, qdrant, minio, minio-init (completed), embeddings, langfuse-web, langfuse-worker,
   langfuse-postgres, clickhouse, redis all **healthy**.
4. **Consoles reachable**: open `http://localhost:3000` (Langfuse UI / sign-up screen),
   `http://localhost:6333/dashboard` (Qdrant), `http://localhost:9001` (MinIO console; verify
   `screenshots` + `langfuse` buckets exist).
5. **Embeddings smoke test**: `curl -X POST localhost:8080/embed -d '{"input":"hello"}'`
   returns a 1024-dim vector.
6. **Docs**: `docs/adr/0001..0004` and `CONTEXT.md` exist and read cleanly; README walks a
   newcomer from clone → all services up.

## Out of scope for this slice (handed to later issues)

- The `/chat` SSE echo endpoint + JWT verification → **issue 02**.
- The Angular bubble widget + SSE client → **issue 03**.
- Adding `api`/`web` as compose services, RAG/ingest, CRM, cache, LangGraph graph, DeepSeek
  provider abstraction, and the remaining three ADRs → their respective later slices.
