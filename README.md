# Robochat

An embeddable product-support assistant for Robogebra. This repo is a polyglot
monorepo: a **pnpm** workspace for the Angular app and shared TS contracts, and
**uv**-managed Python for the backend and embeddings service. See
[`CONTEXT.md`](./CONTEXT.md) for the domain glossary and [`docs/adr/`](./docs/adr)
for architectural decisions.

## Prerequisites

- **Docker** (with Compose v2)
- **Node 22** (`nvm use`) + **pnpm 9** (`corepack enable`)
- **Python 3.12** + **uv** (https://docs.astral.sh/uv/)

## One-time setup

```bash
pnpm install            # installs the JS/TS workspace (apps/web, packages/shared-types)
cp .env.example .env    # local-only service credentials and ports
```

## Run the local backplane

```bash
docker compose up -d    # or: pnpm dev:up
docker compose ps       # all services should report (healthy)
```

`apps/api` and `apps/web` run locally for now (they join compose in issues 02/03):

```bash
cd apps/api && uv sync && uv run uvicorn robochat_api.main:app --reload --port 8000
pnpm --filter web start   # Angular dev server
```

## Local consoles

| Console            | URL                                   |
| ------------------ | ------------------------------------- |
| Langfuse           | http://localhost:3000                 |
| Qdrant dashboard   | http://localhost:6333/dashboard       |
| MinIO console      | http://localhost:9001                 |

## Services & ports

| Service            | Image                          | Port(s)      | Purpose                          |
| ------------------ | ------------------------------ | ------------ | -------------------------------- |
| mongo              | `mongo:7`                      | 27017        | Conversations, checkpointer, CRM |
| qdrant             | `qdrant/qdrant`                | 6333 / 6334  | Vector DB (1024-dim bge-m3)      |
| minio              | `minio/minio`                  | 9000 / 9001  | S3-compatible blob storage       |
| minio-init         | `minio/mc`                     | —            | Creates `screenshots`/`langfuse` buckets, then exits |
| embeddings         | `services/embeddings`          | 8080         | `BAAI/bge-m3` embeddings         |
| langfuse-web       | `langfuse/langfuse:3`          | 3000         | Observability UI                 |
| langfuse-worker    | `langfuse/langfuse-worker:3`   | —            | Async trace ingestion            |
| langfuse-postgres  | `postgres:16`                  | —            | Langfuse OLTP store              |
| clickhouse         | `clickhouse/clickhouse-server` | —            | Langfuse analytics store         |
| redis              | `redis:7`                      | —            | Langfuse queue / cache           |

## Tests

```bash
pnpm --filter @robochat/shared-types test   # SSE contract (Vitest)
cd apps/api && uv run pytest                 # SSE contract parity (Python)
```

Both assert against the single source of truth,
`packages/shared-types/sse-events.fixture.json`, so the TypeScript and Pydantic
event protocols cannot drift.

## First run notes

- The **embeddings** image downloads `BAAI/bge-m3` at build time, so the first
  `docker compose build` is slow; subsequent runs are fast.
- Open Langfuse at http://localhost:3000 and create the first user/project.
