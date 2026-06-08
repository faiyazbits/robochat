# Plan: Supervisor router + Issue Collection flow + CRM port (issue 07)

## Context

Issue `07-supervisor-issue-collection-crm.md` introduces the **Supervisor** intent
router (after the existing topical guardrail) and ships the first use-case sub-agent:
**Issue Collection**. Today the compiled graph is Q&A-only:
`START → guardrail → {refuse | cache → retrieve → generate}` (see `graph/qa.py`).
This issue establishes the reusable shape `guardrail → supervisor → flow` and the
**CRM port** contract that later collection flows (feedback, feature request) will reuse.

The Issue sub-agent uses **Pydantic-typed tools** to gather a well-formed issue, asks a
clarifying question when the message is incomplete, and persists the issue through a typed
**CRM port** whose first adapter writes to MongoDB. Tool invocations surface as
`tool_started` / `tool_result` SSE events (already defined in the protocol but currently
unused) and the Angular widget shows tool state plus a filed-confirmation.

**Confirmed scope decisions:** (1) tool-calling is done by **extending the existing
`LLMProvider` seam** with a `complete_with_tools()` method, not LangGraph-native
`bind_tools`/`ToolNode` — this keeps the PRD's provider abstraction and the deterministic
`FakeProvider`-style test pattern. (2) Collection is **single-turn**: file when the message
has enough info, else ask one clarifying question and end the turn (cross-turn memory waits
for the checkpointer in a later phase; endpoint/frontend contract is unchanged). (3) The CRM
port covers **Issue only**; Feedback/FeatureRequest are added by their own later issues.

The whole feature must stay deterministically testable: nodes are pure and never emit SSE
frames — the `streaming.bridge` is the single place that maps graph progress to events
(`graph/nodes.py` docstring, `streaming/bridge.py`).

---

## Backend changes

### 1. CRM port + records + adapters — new package `apps/api/src/robochat_api/crm/`

**`crm/models.py`** — Pydantic records:
- `IssueDraft(BaseModel)` — the `file_issue` tool's argument schema and the create input:
  `title: str`, `description: str`, `area: str` (which Robogebra feature/part, e.g. Search,
  Study List), `steps_to_reproduce: str | None = None`,
  `severity: Literal["low","medium","high"] = "medium"`,
  `screenshot_keys: list[str] = []` (placeholder for the later upload integration).
  Required fields (`title`, `description`, `area`) are what make an issue "well-formed";
  the model's JSON schema drives both validation and the tool definition.
- `IssueRecord(IssueDraft)` — adds `id: str`, `user_id: str`, `status: str = "open"`,
  `created_at: datetime`.

**`crm/port.py`** — the typed seam (mirrors the `Classifier`/`LLMProvider` Protocol style):
```python
class CRMPort(Protocol):
    async def create_issue(self, draft: IssueDraft, *, user_id: str) -> IssueRecord: ...
    async def read_issue(self, issue_id: str) -> IssueRecord | None: ...
```

**`crm/memory.py`** — `InMemoryCRMAdapter`: dict-backed, generates `id` via `uuid4`, sets
`created_at`. This is the deterministic test double used by graph-seam tests (the CRM
analogue of `StubClassifier`/`FakeProvider`) and the default when Mongo is not configured.

**`crm/mongo.py`** — `MongoCRMAdapter`: async, backed by `motor` (`AsyncIOMotorClient`).
Constructor takes a motor database handle + collection name (default from settings). `create_issue`
inserts a `model_dump()` doc (storing `id` as the document `_id`), `read_issue` finds by `_id`
and re-validates to `IssueRecord`. Built lazily from settings so importing the module never
opens a connection (mirror the lazy Qdrant/retriever pattern).

### 2. Tool-calling extension on the LLM provider seam — `llm/provider.py`

Add tool-calling types and a second protocol so existing `stream_chat`-only consumers are
unaffected:
- `ToolSpec(BaseModel)`: `name: str`, `description: str`, `parameters: dict` with a
  `@classmethod from_model(name, description, model: type[BaseModel])` that uses
  `model.model_json_schema()` — this is where Pydantic schemas become tool definitions.
- `ProposedToolCall(BaseModel)`: `name: str`, `arguments: dict[str, object]`.
- `ToolCallingTurn(BaseModel)`: `text: str | None = None`, `tool_calls: list[ProposedToolCall] = []`.
- `class ToolCallingProvider(Protocol)`: `async def complete_with_tools(self, messages, *, tools, temperature=None) -> ToolCallingTurn`.
- Implement `complete_with_tools` on `DeepSeekProvider` via `litellm.acompletion(..., tools=[...],
  tool_choice="auto", stream=False)`, parsing `response.choices[0].message` into text +
  `tool_calls` (JSON-decode each `function.arguments`). DeepSeek `deepseek-chat` supports
  function calling.
- Add `FakeToolCallingProvider` (next to `FakeProvider`): constructed with a scripted list of
  `ToolCallingTurn`s, returns them in order, records `.calls`. This makes tool-arg extraction
  and clarifying-question paths deterministic in tests.

### 3. Supervisor intent router — new `llm/router.py` (mirrors `llm/classifier.py`)

- `class UseCase(str, Enum)` in `graph/state.py`: `FEATURE_QA = "feature_qa"`,
  `ISSUE_COLLECTION = "issue_collection"` (feedback/feature-request added later).
- `class IntentRouter(Protocol)`: `async def route(self, question: str) -> UseCase`.
- `LLMIntentRouter` — reuses `LLMProvider` at temperature 0 with a system prompt that
  classifies an in-scope message into exactly one `UseCase` label; fault-tolerant `_coerce`
  defaults to `FEATURE_QA` (the safe, read-only path) — directly parallel to `LLMClassifier`.
- `StubIntentRouter(decision)` — deterministic double recording `.calls`.

### 4. Graph state — `graph/state.py`

Add optional fields to `QAState` (kept `total=False`; name retained to minimise churn — a
later rename to a neutral `GraphState` is noted but out of scope):
- `use_case: UseCase`
- `tool_invocations: list[IssueToolInvocation]` — structured records the bridge turns into
  events. Define `IssueToolInvocation(BaseModel)`: `tool: str`, `args: dict[str, object]`,
  `ok: bool`, `summary: str | None`.

### 5. Supervisor + Issue node — `graph/nodes.py`

- Extend the `GraphDeps` Protocol and `DefaultDeps` dataclass with: `router: IntentRouter`,
  `tool_provider: ToolCallingProvider`, `crm: CRMPort`. Give `DefaultDeps.__post_init__`
  sensible defaults (router → `LLMIntentRouter(provider)`; tool_provider → the same provider
  when it implements `complete_with_tools`; crm → `InMemoryCRMAdapter()` unless Mongo
  configured), matching how `classifier`/`cache` already default there.
- `supervisor_node(state, *, deps)` → `{"use_case": await deps.router.route(state["question"])}`.
  (Pure; sets routing only — parallels `guardrail_node`.)
- `collect_issue_node(state, *, deps)`:
  1. Build messages: a system prompt instructing the agent to file an issue via the
     `file_issue` tool, asking for any missing **required** field first; plus the user message.
  2. `turn = await deps.tool_provider.complete_with_tools(messages, tools=[ISSUE_TOOL_SPEC])`
     where `ISSUE_TOOL_SPEC = ToolSpec.from_model("file_issue", ..., IssueDraft)`.
  3. **No tool call** → clarifying question: return `use_case`, `answer_stream =
     _token_stream(turn.text or default_clarify)`, `tool_invocations: []`. No CRM write.
  4. **`file_issue` call** → `draft = IssueDraft.model_validate(call.arguments)` (Pydantic
     validation; on `ValidationError` record an `ok=False` invocation + ask the user to retry),
     `record = await deps.crm.create_issue(draft, user_id=state["user_id"])`, then return
     `use_case`, one `IssueToolInvocation(tool="file_issue", args=call.arguments, ok=True,
     summary=f"Filed issue {record.id}")`, and `answer_stream` = a streamed confirmation
     ("I've filed your issue '<title>' (ref <id>) …"). Reuse the existing `_token_stream` helper.

### 6. Graph wiring — `graph/qa.py`

- `_route_on_scope` now returns `"supervisor"` (instead of `"cache"`) for in-scope, `"refuse"`
  otherwise.
- New `_route_on_use_case(state)` → `"collect_issue"` for `UseCase.ISSUE_COLLECTION`, else
  `"cache"` (the existing Feature-Q&A path is untouched).
- Add nodes `supervisor` and `collect_issue`; edges:
  `guardrail →(scope) {supervisor | refuse}`; `supervisor →(use_case) {cache | collect_issue}`;
  `collect_issue → END`. The `cache → retrieve → generate → END` subpath is unchanged.
- `default_deps()` builds the production CRM adapter from settings (Mongo when configured,
  else in-memory) and the `LLMIntentRouter`.

### 7. Streaming bridge — `streaming/bridge.py`

The bridge stays the only emitter of events. After `graph.ainvoke(...)`:
- Emit `AgentStateEvent(node="supervisor", state="routing")` (using the existing
  `routing` label) once the graph result is in hand.
- If `result.get("tool_invocations")`: emit `AgentStateEvent(node="collect_issue",
  state="running_tool")`, then for each invocation emit `ToolStartedEvent(tool, args)`
  followed by `ToolResultEvent(tool, ok, summary)` — preserving protocol order
  (started → result → confirmation tokens). Import `ToolStartedEvent`/`ToolResultEvent`
  from `sse_events` (already defined).
- Then stream `answer_stream` tokens (confirmation or clarifying question) and `DoneEvent()`
  exactly as today. The Q&A path is unaffected (no `tool_invocations`).

Note: because nodes run to completion before the bridge sees state, `tool_started`/`tool_result`
are emitted after the fact but in the correct order — acceptable for the SSE contract and the
widget, and it preserves the "nodes never emit events" invariant.

### 8. Config — `config.py`

Add a CRM section: `mongo_url: str = "mongodb://robochat:robochat@localhost:27017"`,
`mongo_db: str = "robochat"`, `crm_issues_collection: str = "issues"`,
`crm_backend: Literal["memory","mongo"] = "memory"` (so tests/local default to the in-memory
adapter and Docker/prod opt into Mongo). Reuse the docker-compose Mongo credentials.

### 9. Dependencies — `apps/api/pyproject.toml`

- Add runtime dep `motor` (async MongoDB driver).
- Add dev dep `mongomock-motor` so the CRM contract test exercises the real `MongoCRMAdapter`
  code against an in-memory async Mongo with no server.

---

## Frontend changes (`apps/web`)

The SSE protocol already contains `tool_started`/`tool_result` in
`packages/shared-types/src/sse-events.ts` and `sse_events.py`, so **no contract change** is
needed. The widget currently drops these in the `default` switch case
(`chat/chat-panel.component.ts` event loop).

- **`chat-panel.component.ts`**: add a `toolState` signal (e.g. `{ tool, status: 'running' |
  'ok' | 'failed', summary }` or `null`). In the `for await` switch:
  - `tool_started` → set `toolState` to running (and set `agentState` to `running_tool`);
  - `tool_result` → update `toolState` to ok/failed with `summary`.
  Render a tool chip following the existing `.agent-state` chip pattern: a "Filing your
  issue…" pending indicator that resolves to a success/failure "Issue filed" confirmation.
  The streamed confirmation text already lands in the assistant message via `token` events.
  Clear `toolState` on the next `send()`.
- Add `.tool-state` / `.tool-result` styles in the component's inline `styles` block, matching
  the existing BEM-lite palette (success/`#1a73e8`, error `#c5221f`).

---

## Tests

Follow the established deterministic, stub-injected style (no network, `asyncio.run`, DI of
`DefaultDeps`).

- **`tests/test_crm_port.py`** — CRM port contract. A shared `_assert_crm_contract(adapter)`
  coroutine asserts: `create_issue(draft)` returns an `IssueRecord` with an id/timestamp;
  `read_issue(id)` returns an equal record; `read_issue("missing")` returns `None`.
  Parametrize over `InMemoryCRMAdapter()` and `MongoCRMAdapter` built on a `mongomock_motor`
  client — same assertions, both deterministic.
- **`tests/test_graph_supervisor.py`** (or extend `test_graph_qa.py`):
  - **Routing**: `StubIntentRouter(UseCase.FEATURE_QA)` → retrieve/generate runs (assert
    retriever queried); `StubIntentRouter(UseCase.ISSUE_COLLECTION)` → `collect_issue` runs,
    retriever untouched.
  - **Tool-arg extraction**: `FakeToolCallingProvider` scripted to return a `file_issue`
    call with known args → assert the `InMemoryCRMAdapter` received an `IssueDraft` matching
    those args, `result["tool_invocations"]` has one `ok=True` record, and the streamed
    answer is the confirmation.
  - **Clarifying question**: `FakeToolCallingProvider` returns text only → assert no CRM
    write and `answer_stream` is the clarifying question.
- **`tests/test_chat_*` (SSE seam)**: drive `POST /chat` with an issue-intent message (fake
  graph / `DefaultDeps` via `dependency_overrides`) and assert the ordered event stream
  contains `agent_state(routing)`, `tool_started`, `tool_result`, `token`(s), `done` — the
  primary HTTP+SSE contract test from the PRD's Testing Decisions.
- **SSE parity**: `tests/test_sse_contract_parity.py` already covers the tool events; just
  confirm it still passes.
- **Frontend** (`chat-panel.component.spec.ts`): extend the `FakeStream` test to push
  `tool_started` → `tool_result` → confirmation `token`s → `done`; assert the tool chip
  renders running then resolves to the filed-confirmation.

---

## Verification (end-to-end)

1. **Backend tests**: `cd apps/api && uv run pytest` — all green, including the new CRM
   contract, supervisor routing, tool-arg extraction, and SSE tool-event tests.
2. **Frontend tests**: `pnpm --filter web test` (and `pnpm --filter @robochat/shared-types
   test` for parity).
3. **Manual loop** (needs `ROBOCHAT_DEEPSEEK_API_KEY` + `docker compose up -d` for Mongo):
   - Start API (`uv run uvicorn robochat_api.main:app --reload --port 8000`) and web
     (`pnpm --filter web start`).
   - In the widget: ask a feature question → routes to Q&A (unchanged). Then "I want to
     report a bug: search crashes when I open Study List" → supervisor routes to Issue
     Collection; if a required field is missing the agent asks one clarifying question; once
     complete, the widget shows the tool chip (running → filed) and a confirmation with the
     issue ref.
   - Confirm persistence: the new issue appears in Mongo (`crm_issues_collection`); set
     `ROBOCHAT_CRM_BACKEND=mongo`.
4. **Lint/type** per existing project conventions (ruff/mypy if configured in pyproject).

---

## Out of scope (deferred to later issues, per PRD phasing)

Cross-turn conversation memory / LangGraph checkpointer; screenshot upload to MinIO (only the
`screenshot_keys` field placeholder is added); Feedback and Feature-Request flows; the
close/awaiting_close lifecycle; the offline RAG/eval suite.
