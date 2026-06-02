# Infra + monorepo scaffold

Status: ready-for-agent
Type: HITL

## Parent

`.scratch/robochat/PRD.md`

## What to build

The foundational walking-skeleton scaffold everything else builds on: a single repo with a
**pnpm workspace** governing the Angular app and a shared TypeScript contracts package, and a
**uv**-managed Python backend, all orchestrated by **docker-compose**. No product behavior yet —
this slice exists to lock the architecture, conventions, and the streaming contract.

Stand up the local infrastructure (MongoDB, Qdrant, MinIO, the `bge-m3` embeddings service, and
self-hosted Langfuse with its dependencies) so the whole system comes up with one command. Define
the **typed SSE event protocol** (`token`, `agent_state`/`node`, `tool_started`, `tool_result`,
`cache_hit`, `awaiting_close`, `done`, `error`) once in the shared contracts package so the
backend and Angular consume the same source of truth. This is HITL because it sets the monorepo
shape, service topology, and the event contract that the rest of the slices depend on.

Record the relevant ADRs (polyglot pnpm+uv monorepo; Qdrant; MinIO; identity-by-trusted-token)
and promote the PRD glossary into `CONTEXT.md`.

## Acceptance criteria

- [ ] `pnpm` workspace with `apps/web`, `apps/api`, and `packages/shared-types`; Python backend managed by `uv`
- [ ] `docker compose up` brings up mongo, qdrant, minio, embeddings (bge-m3), and langfuse (+deps) healthy
- [ ] Langfuse UI, Qdrant dashboard, and MinIO console are reachable locally
- [ ] The SSE event protocol is defined once in `packages/shared-types` and importable by both apps
- [ ] ADRs recorded in `docs/adr/` and glossary promoted to `CONTEXT.md`
- [ ] README documents how to start everything locally

## Blocked by

None - can start immediately
