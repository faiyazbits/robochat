# PRD: Robochat — Robogebra Product-Support AI Assistant

Status: ready-for-agent

## Problem Statement

Robogebra users who run into trouble, have feedback, or want to understand a feature have
no fast, in-product way to get help. They must leave the app, hunt through documentation,
or file support tickets blind — and there is no guided way to capture a well-formed issue,
piece of feedback, or feature request. Robogebra's existing in-app math "AI Assistant" only
explains solution steps; it does not help with the *product itself*. Support and product
teams, in turn, receive low-quality, incomplete reports that are slow to action.

## Solution

A separate **product-support assistant ("Robochat")**, delivered as an embeddable chat-bubble
widget in the bottom-right corner of the app. When opened, it offers pre-populated starter
questions and lets the user type freely. Robochat:

- Answers questions *about* Robogebra (features, benefits, how-it-works) grounded in the
  product documentation, streaming the answer token-by-token.
- Runs guided flows to collect a well-formed **issue** (optionally with screenshots),
  **feedback**, or **feature request**, and files each into the CRM.
- Refuses anything off-topic — including math tutoring, which belongs to the separate in-app
  AI Assistant.
- Shows live agent state (thinking, routing, retrieving, running a tool, tool succeeded,
  awaiting close) so the user always knows what is happening.
- Keeps a per-user **history** of conversations. At the natural end of a task it asks whether
  it may close the conversation; on the user's acceptance the conversation is closed and moved
  to read-only history.

Robochat is a production MVP: identity comes from a trusted token passed by the host app,
conversations and tickets are persisted, and integrations (CRM, blob storage) sit behind
swappable adapters. It runs locally end-to-end via Docker.

## User Stories

1. As a Robogebra user, I want a chat bubble in the bottom-right corner, so that I can get help without leaving the app.
2. As a Robogebra user, I want to click the bubble to open a chat window, so that I can start a conversation.
3. As a Robogebra user, I want a list of pre-populated starter questions, so that I know what Robochat can help me with.
4. As a Robogebra user, I want to type my own question, so that I can ask anything about the product.
5. As a Robogebra user, I want answers about Robogebra features (e.g. Search, Study List, Edit and Explore), so that I understand how to use them.
6. As a Robogebra user, I want answers grounded in the official documentation, so that I can trust the information is accurate.
7. As a Robogebra user, I want the answer to stream token-by-token, so that I see progress immediately instead of waiting for a full response.
8. As a Robogebra user, I want Robochat to refuse off-topic questions politely, so that it stays a focused, trustworthy product assistant.
9. As a Robogebra user, I want Robochat to decline to solve math problems and point me to the in-app AI Assistant, so that I use the right tool for the job.
10. As a Robogebra user, I want to report an issue through a guided flow, so that I provide all the details support needs without guessing.
11. As a Robogebra user, I want to attach one or more screenshots when reporting an issue, so that I can show the problem visually.
12. As a Robogebra user, I want confirmation that my issue was filed, so that I know it was received.
13. As a Robogebra user, I want to give feedback through the assistant, so that my opinion reaches the team.
14. As a Robogebra user, I want to suggest a feature or improvement, so that the product can evolve toward my needs.
15. As a Robogebra user, I want Robochat to ask clarifying questions when my report is incomplete, so that the captured ticket is high-quality.
16. As a Robogebra user, I want to see when Robochat is thinking, retrieving information, or running a tool, so that I understand what is happening behind the scenes.
17. As a Robogebra user, I want to see when a tool call (e.g. filing an issue) succeeds, so that I have confidence the action completed.
18. As a Robogebra user, I want to see a clear error state when something fails, so that I know to retry rather than wait indefinitely.
19. As a Robogebra user, I want Robochat to ask whether it can close the conversation when my task is done, so that I stay in control of when it ends.
20. As a Robogebra user, I want to accept (or decline) closing the conversation, so that I can keep going if I have a follow-up.
21. As a Robogebra user, I want to manually close a conversation at any time, so that I am not forced to wait for a prompt.
22. As a Robogebra user, I want closed conversations to move into history, so that I can revisit them later.
23. As a Robogebra user, I want to browse my past conversations, so that I can recall what I asked and what was filed.
24. As a Robogebra user, I want to read a closed conversation as a read-only transcript, so that the record stays intact.
25. As a Robogebra user, I want to resume an open conversation where I left off, so that I do not lose context.
26. As a Robogebra user, I want only my own conversations to be visible to me, so that my reports and history stay private.
27. As a returning Robogebra user, I want repeated/similar feature questions to be answered instantly, so that common questions feel fast.
28. As the host Robogebra app, I want to pass a signed identity token to Robochat, so that the user is authenticated without a separate login.
29. As a developer, I want a standalone Angular test app that fakes the identity token from a typed username, so that I can test Robochat without the full host app.
30. As a support agent, I want issues captured with structured fields and screenshots, so that I can action them quickly.
31. As a product manager, I want feedback and feature requests captured as structured records, so that I can prioritize them.
32. As an operator, I want every conversation, routing decision, tool call, and token traced, so that I can debug and observe the agent locally.
33. As an operator, I want all infrastructure (Mongo, vector DB, blob storage, embeddings, observability) to run via Docker, so that I can stand up the whole system locally.
34. As a developer, I want the CRM behind a swappable port, so that the Mongo-backed stub can later be replaced by the real CRM without rewriting flows.
35. As a developer, I want screenshots stored in S3-compatible object storage, so that blobs stay out of the operational database and the store can swap to real S3.
36. As a developer, I want an evaluation suite covering routing, guardrail refusals, RAG quality, and tool-argument extraction, so that I can catch regressions.
37. As a developer, I want tool definitions specified with Pydantic, so that tool inputs are validated and self-documenting.
38. As a Robogebra user, I want the assistant to respond in English for now, so that responses are consistent (multilingual support can come later).

## Implementation Decisions

- **Two distinct systems.** Robochat (this product-support assistant) is separate from
  Robogebra's existing in-app math "AI Assistant". The glossary distinction is canonical and
  will be promoted into `CONTEXT.md`.
- **Agent topology.** A LangGraph application with: a **Guardrail** node (relevance gate that
  refuses off-topic + math-tutoring requests), a **Supervisor** node (intent router), and four
  use-case **sub-agents**: Feature Q&A, Issue Collection, Feedback Collection, Feature Request.
  The legacy AgentExecutor is not used.
- **Primary model.** DeepSeek `deepseek-chat` (V3) for supervisor/guardrail/sub-agents
  (function calling + streaming), accessed through an **LLM-provider abstraction** so a fallback
  provider can be swapped in. `deepseek-reasoner` is not used (no tool calling).
- **Tools.** All tool definitions use **Pydantic** schemas. CRM tools (create issue, submit
  feedback, log feature request, attach screenshot reference) write through a typed **CRM port**.
- **CRM port + adapter.** The port exposes typed operations over `Issue`, `Feedback`, and
  `FeatureRequest` records; the initial adapter persists to **MongoDB**. Real CRM integration
  is a later drop-in implementing the same port.
- **Knowledge base / RAG.** The product feature docs (`docs/*.pdf`) are the knowledge base. An
  ingestion step performs **semantic chunking** (embedding-breakpoint based) and indexes chunks
  with metadata (source doc, feature, section) into **Qdrant**. The Feature-Q&A sub-agent
  retrieves from this collection.
- **Embeddings.** A **local multilingual OSS model** (`BAAI/bge-m3`) served as a Docker
  container, used for RAG, semantic chunking, and the semantic cache. Multilingual model is
  retained even though responses are English-only, so future i18n is config-only.
- **Semantic cache.** Applies **only to the read-only Feature-Q&A path**. Keyed by query-
  embedding similarity (threshold-gated, with TTL), stored in a dedicated **Qdrant** collection.
  On a hit, the cached answer is **replayed as streamed tokens** so the UX is identical.
  Stateful flows (issue/feedback/feature-request) are never cached.
- **Identity.** The host app passes a **signed JWT** carrying the user identity claim; the
  backend trusts the token, never a raw username. The standalone Angular test app fakes the
  token from a typed username.
- **Conversation persistence.** A **LangGraph MongoDB checkpointer** stores thread/agent state
  (enabling resume), plus an application-level `conversations` collection (status, use_case,
  user_id, messages, timestamps) powers the History UI and enforces per-user isolation.
- **Conversation lifecycle.** States `open → awaiting_close → closed`. The agent proposes
  closing on task completion when the user has no follow-up; explicit acceptance closes it and
  moves it to read-only history. A manual close control is also available.
- **Screenshots.** Uploaded via a normal POST (separate from the SSE stream), stored in
  **MinIO** (S3-compatible); only the object key/URL is recorded on the issue ticket. No vision
  model — screenshots are evidence for human triage (DeepSeek is text-only).
- **Streaming transport.** **SSE** carries a typed event protocol: `token`, `agent_state`/
  `node`, `tool_started`, `tool_result`, `cache_hit`, `awaiting_close`, `done`, `error`. The
  backend Pydantic event models are mirrored into a shared TS package consumed by Angular.
- **Observability.** **Langfuse self-hosted** (Docker) traces every node, tool call, token,
  latency, and cost, and also hosts eval datasets and LLM-as-judge scoring.
- **Frontend.** Angular standalone components with signals: bubble launcher, chat panel,
  streamed message rendering, agent-state chips, per-use-case static suggested questions,
  screenshot upload, and a history panel with read-only transcripts.
- **Monorepo.** One repo: a **pnpm workspace** governs the Angular app (`apps/web`) and a shared
  TS contracts package (`packages/shared-types`); the Python backend (`apps/api`) is managed by
  **uv**. `docker-compose` orchestrates all services (api, web, mongo, qdrant, minio, embeddings,
  langfuse + its dependencies).
- **Topical scope guardrail.** In-scope: features/benefits/how-it-works (RAG), issue, feedback,
  feature request. Out-of-scope: math problem solving / doubt clearing, and anything unrelated
  to Robogebra — the Guardrail node returns a polite refusal.
- **Language.** English-only responses for the MVP.
- **ADRs to record** (in `docs/adr/`): polyglot pnpm+uv monorepo; DeepSeek primary + provider
  abstraction; Qdrant choice; LangGraph supervisor topology; semantic cache scoped to Q&A;
  MinIO for blobs; identity-by-trusted-token.

## Testing Decisions

Good tests assert **external behavior** at the highest practical seam, not internal node wiring.
A deterministic **fake LLM** (and stubbed retriever/CRM) is injected so behavior is reproducible;
RAG *quality* is measured separately by an offline eval suite, not by unit tests. Greenfield repo,
so these establish the foundational seams and prior art.

- **HTTP + SSE endpoint seam (primary).** Drive the chat endpoint with a message and assert the
  **ordered typed SSE event stream** (`token`, `tool_started`, `tool_result`, `cache_hit`,
  `awaiting_close`, `done`, `error`) under a deterministic fake LLM and stubbed CRM/retriever.
  Covers streaming UX contract, guardrail refusals end-to-end, and tool-event surfacing.
- **Compiled-LangGraph seam.** Invoke the compiled graph directly to assert **intent routing**,
  **guardrail refusals** (off-topic + math), **tool-argument extraction** for collection flows,
  and **close-lifecycle transitions** (`open → awaiting_close → closed`).
- **CRM port contract tests.** Verify the Mongo-backed adapter satisfies the CRM port contract
  (create/read of `Issue`/`Feedback`/`FeatureRequest`, screenshot-reference attachment).
- **RAG quality (offline eval, not unit tests).** RAGAS faithfulness / answer-relevance /
  context-precision over a curated dataset, plus deterministic assertions for routing and
  guardrail precision/recall; scores logged to Langfuse to track regressions.
- **Frontend component tests.** Angular tests around the SSE client and state rendering driven by
  a **mock event stream** — assert token rendering, agent-state chips, tool-success/error states,
  and history read-only transcripts.
- **Identity isolation test.** A conversation created as user A is not retrievable as user B.

## Out of Scope

- **Lesson search** over Robogebra lesson content (deferred; no lesson dataset available yet).
- **Multilingual responses** (Tamil/Hindi/bilingual) — embeddings are multilingual but responses
  are English-only for the MVP.
- **Vision/OCR** analysis of screenshots — stored as evidence only.
- **Solving math problems / doubt clearing** — owned by Robogebra's separate in-app AI Assistant.
- **Real CRM integration** — only the Mongo-backed stub adapter; the real CRM is a later drop-in.
- **Inactivity-timeout auto-close**, rate limiting, and abuse protection.
- **The host Robogebra app itself** — only the standalone Angular test harness is built here.

## Further Notes

- **DeepSeek function-calling risk:** keep per-node tool surfaces small, use strict Pydantic
  schemas (JSON mode where needed); the provider abstraction allows swapping a fallback if a node
  proves unreliable.
- **Delivery is phased vertical slices**, each runnable end-to-end: (0) infra + monorepo + SSE
  echo; (1) RAG Q&A + guardrail + semantic cache; (2) supervisor + collection flows + CRM stub +
  uploads; (3) conversations + close lifecycle + history; (4) evaluation suite.
- Full design rationale and the decision log live in `docs/robochat-plan.md`.
