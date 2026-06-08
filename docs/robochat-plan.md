# Robochat — Robogebra Product-Support AI Assistant

## Context

Robogebra is a multilingual (Tamil/Hindi/English), textbook-based math-learning app:
step-by-step solutions, an **in-app math "AI Assistant"** for doubt-clearing, semantic
search over problems, study lists, edit-and-explore, reminders, notes. (See `docs/*.pdf`.)

This project builds **Robochat** — a *separate* **product-support assistant** delivered as
an embeddable bubble widget. It answers questions *about* Robogebra (features / benefits /
how-it-works), and runs guided flows to collect issues, feedback, and feature requests into
the CRM. It is **not** the in-app math tutor and must not solve math problems.

Intent: **production MVP** (real identity model, persistence, swappable integrations), built
in **phased vertical slices** that each run end-to-end locally via Docker.

## Glossary (to be promoted to `CONTEXT.md` during implementation)

- **Robochat** — the product-support assistant in this repo. _Avoid_: "the chatbot", "AI Assistant".
- **AI Assistant** — Robogebra's *existing in-app math* doubt-clearing feature. A different
  system; out of scope here. _Avoid_ using this name for Robochat.
- **Conversation** — a per-user support thread with lifecycle `open → awaiting_close → closed`.
  Closed conversations are read-only and appear in History.
- **Use case / flow** — one of: Feature Q&A, Issue Collection, Feedback Collection,
  Feature Request. Each is a LangGraph sub-agent with its own Pydantic tools.
- **Supervisor** — the router node that classifies intent and dispatches to a flow.
- **Guardrail** — the input gate that refuses anything off-topic (incl. math tutoring).
- **CRM port** — the typed interface the flows write tickets through (Mongo-backed stub now).

## Resolved decisions

| Area | Decision |
|---|---|
| Intent | Production MVP, phased vertical slices |
| Identity | Host app passes a **signed JWT** identity claim; standalone Angular test app fakes it from a typed username. Backend trusts the token, never the raw name. |
| Agent topology | **LangGraph** supervisor + per-use-case sub-agents; all tools defined with **Pydantic** |
| Primary model | **DeepSeek `deepseek-chat` (V3)** for supervisor/guardrail/agents (function calling + streaming). Behind an **LLM-provider abstraction** so a fallback provider is swappable. `deepseek-reasoner` not used (no tool calling). |
| Embeddings | **Local multilingual OSS** (`BAAI/bge-m3`) served as a Docker container. Used by RAG, semantic chunking, semantic cache. (Kept multilingual for future i18n even though responses are English-only now.) |
| Vector DB | **Qdrant** (Docker) — RAG collection + semantic-cache collection, payload filtering |
| Observability | **Langfuse self-hosted** (Docker) — traces every node/tool/token; also hosts eval datasets + LLM-as-judge |
| Stream transport | **SSE** — typed event stream (not Angular SSR) |
| CRM | **Port + swappable adapter**, Mongo-backed stub that persists real tickets |
| Lessons search | **Deferred** (out of scope this build) |
| Screenshots | **Stored as evidence + attached to ticket**; no vision (DeepSeek is text-only) |
| Blob storage | **MinIO** (S3-compatible, Docker); store object key on the ticket |
| Close flow | Agent proposes close on task-completion + no follow-up; explicit "yes" → `closed` → History. Manual close control too. |
| Topical scope | **Product support only**; guardrail refuses off-topic + math tutoring |
| Semantic cache | **Q&A path only**, **Qdrant-backed**, similarity-threshold + TTL, replayed as streamed tokens on hit. Collection/feedback/feature-request flows never cached. |
| Eval framework | **Langfuse datasets + RAGAS + pytest harness** + LLM-as-judge |
| Monorepo | **pnpm workspace (JS) + uv (Python)** in one repo, orchestrated by docker-compose |
| Languages | **English-only** responses for now (multilingual embeddings retained) |

## Architecture

```
Angular widget ──SSE──▶ FastAPI ──▶ LangGraph app
  (bubble, states,        │            ├─ Guardrail (relevance gate)
   history, uploads)      │            ├─ Supervisor (intent router)
        │ POST upload     │            ├─ Feature-Q&A flow ─▶ RAG retriever (Qdrant) + semantic cache (Qdrant)
        ▼                 │            ├─ Issue-Collection flow ─┐
      MinIO ◀─────────────┘            ├─ Feedback flow          ├─▶ CRM port ─▶ Mongo stub
                                       └─ Feature-Request flow ──┘
  Persistence: MongoDB  ──  LangGraph Mongo checkpointer (thread/agent state, resumable)
                            + `conversations` collection (status, use_case, user_id, msgs, ts) for History UI
  Embeddings: bge-m3 container   |   Tracing+evals: Langfuse
```

- **SSE event protocol** (shared, typed): `token`, `agent_state`/`node`, `tool_started`,
  `tool_result`, `cache_hit`, `awaiting_close`, `done`, `error`. Pydantic models on the
  backend mirrored into `packages/shared-types` (TS) for the Angular client.
- **DeepSeek function-calling risk**: keep tool surfaces small per node, use Pydantic strict
  schemas + JSON-mode where needed; provider abstraction allows swapping a fallback if a node
  proves unreliable.

## Monorepo layout

```
robochat/
├─ docker-compose.yml            # mongo, qdrant, minio, embeddings, langfuse(+deps), api, web
├─ package.json / pnpm-workspace.yaml
├─ apps/
│  ├─ web/                       # Angular standalone + signals: bubble widget, SSE client,
│  │                            #   agent-state chips, history panel, screenshot upload,
│  │                            #   static suggested-questions per use case
│  └─ api/                       # FastAPI + LangGraph (uv-managed)
│     ├─ graph/                  # guardrail, supervisor, flow sub-agents
│     ├─ tools/                  # Pydantic-typed CRM tools per use case
│     ├─ rag/                    # semantic chunking ingest + retriever (run: python -m robochat_api.rag.ingest)
│     ├─ cache/                  # Qdrant semantic cache
│     ├─ crm/                    # port + Mongo-backed adapter
│     ├─ persistence/            # Mongo checkpointer + conversations repo
│     ├─ streaming/              # SSE event mapping from LangGraph astream
│     └─ identity/               # JWT verification
├─ packages/shared-types/        # TS mirror of SSE event + DTO contracts
│                                # (doc ingestion lives in apps/api/src/robochat_api/rag/,
│                                #  run as `python -m robochat_api.rag.ingest`)
├─ evals/                        # RAGAS + pytest suite + Langfuse dataset seeds
└─ docs/                         # existing feature PDFs (the KB) + adr/ (created lazily)
```

## Phased delivery (each phase runs end-to-end)

- **Phase 0 — Foundation**: monorepo skeleton; `docker-compose` (mongo, qdrant, minio,
  embeddings, langfuse); DeepSeek wired behind provider abstraction; FastAPI `/chat` SSE echo
  → Angular bubble renders streamed tokens. JWT identity (faked from username in web).
- **Phase 1 — Knowledge & Q&A**: `robochat_api.rag.ingest` semantic-chunks `docs/*.pdf` → Qdrant; Feature-Q&A
  flow with RAG; **guardrail** refusing off-topic/math; **Qdrant semantic cache** (threshold +
  TTL, replay-as-stream); Langfuse tracing on. Widget shows retrieval + cache-hit states.
- **Phase 2 — Collection flows**: LangGraph **supervisor** + Issue / Feedback / Feature-Request
  sub-agents with Pydantic CRM tools; **CRM port + Mongo stub**; screenshot upload → MinIO,
  attached to issue ticket. Widget shows tool_started/tool_result states.
- **Phase 3 — Conversations & history**: Mongo checkpointer + `conversations` collection;
  close lifecycle (`open→awaiting_close→closed`, agent-proposed + manual); History panel lists
  closed/active threads and renders read-only transcripts.
- **Phase 4 — Evaluation**: Langfuse datasets per use case; RAGAS (faithfulness / answer-
  relevance / context-precision) for Q&A; pytest assertions for routing, guardrail refusals,
  tool-arg extraction; LLM-as-judge for open-ended quality; scores logged to Langfuse.

## ADRs to record during implementation (in `docs/adr/`)

Polyglot pnpm+uv monorepo · DeepSeek primary + provider abstraction · Qdrant choice ·
LangGraph supervisor topology · semantic-cache scoped to Q&A only · MinIO for blobs ·
identity-by-trusted-token. (Also promote the Glossary above into `CONTEXT.md`.)

## Verification

- **Infra up**: `docker compose up` → all services healthy; Langfuse UI, Qdrant dashboard,
  MinIO console reachable locally.
- **Ingestion**: run `python -m robochat_api.rag.ingest` → Qdrant RAG collection populated; spot-check chunk boundaries.
- **Q&A + guardrail**: ask "How does Edit and Explore work?" → grounded streamed answer with a
  Langfuse trace; ask a math problem / off-topic question → polite refusal. Repeat a paraphrase
  → `cache_hit` event, near-instant streamed replay.
- **Collection flows**: file an issue with a screenshot → ticket persisted via CRM stub,
  object in MinIO, screenshot key on the ticket; agent proposes close → accept → thread shows
  in History as read-only.
- **Streaming UX**: confirm token-by-token render + agent-state chips (routing, tool running,
  tool succeeded, awaiting close) in the Angular widget.
- **Evals**: `evals/` suite runs green; RAGAS + routing/guardrail metrics logged to Langfuse.
- **Identity isolation**: a conversation created as user A is not visible to user B.
