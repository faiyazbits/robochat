# Plan — Issue 09: Feedback Collection flow

## Context

Issue `09-feedback-flow.md` adds a **Feedback Collection** sub-agent reachable via the supervisor.
It collects free-form user feedback (asking light clarifying questions when useful) and persists it
as a structured `Feedback` record through the existing CRM port / Mongo adapter. The Issue
Collection flow (issues 07/08) already established every seam this needs — a `CRMPort` Protocol
(its docstring explicitly says "Feedback / FeatureRequest are added by their own later issues
against the same seam"), a single-turn collect node, a generic tool-event protocol, and
deterministic stubbed graph tests. This work is a **horizontal copy of that pattern**, not new
architecture.

**Decisions (confirmed with user):**
- `FeedbackDraft` fields: `message` (required, free-form), `sentiment` (`positive|neutral|negative`,
  default `neutral`), `category` (`praise|suggestion|complaint|other`, default `other`),
  `area: str | None` (optional). Only `message` is required → gates "well-formed".
- **No screenshots** for feedback (text-only; do not thread `screenshot_keys` into the node).

## Acceptance criteria → where satisfied

1. Supervisor routes feedback intent → `UseCase.FEEDBACK_COLLECTION` + router prompt/coerce + graph edge.
2. Feedback sub-agent collects & persists `Feedback` via CRM port → `collect_feedback_node` + `create_feedback`.
3. Tool-state events + widget confirmation → reuse existing `tool_started`/`tool_result`; frontend chip branches on tool.
4. Graph test (deterministic) + CRM contract covers `Feedback` → `test_graph_supervisor.py` + `test_crm_port.py`.

---

## Backend changes

### 1. CRM models — `apps/api/src/robochat_api/crm/models.py`
Add, mirroring `IssueDraft`/`IssueRecord`:
```python
class FeedbackDraft(BaseModel):
    message: str = Field(description="The user's free-form feedback in their own words.")
    sentiment: Literal["positive", "neutral", "negative"] = Field(default="neutral", ...)
    category: Literal["praise", "suggestion", "complaint", "other"] = Field(default="other", ...)
    area: str | None = Field(default=None, description="Optional Robogebra feature/part the feedback is about.")

class FeedbackRecord(FeedbackDraft):
    id: str
    user_id: str
    status: str = "open"
    created_at: datetime
```

### 2. CRM port — `apps/api/src/robochat_api/crm/port.py`
Extend the `CRMPort` Protocol with two methods alongside the issue pair:
```python
async def create_feedback(self, draft: FeedbackDraft, *, user_id: str) -> FeedbackRecord: ...
async def read_feedback(self, feedback_id: str) -> FeedbackRecord | None: ...
```

### 3. Adapters — implement on **both** adapters (identical to issue methods)
- `apps/api/src/robochat_api/crm/memory.py`: add a `self._feedback: dict[str, FeedbackRecord]` map and
  `create_feedback` / `read_feedback`.
- `apps/api/src/robochat_api/crm/mongo.py`: add `create_feedback` / `read_feedback` using a separate
  collection. Add a `collection` param for feedback — store the feedback collection name on the
  adapter (e.g. `__init__(self, database, *, collection="issues", feedback_collection="feedback")`)
  and reuse the same `_id`-mapping + millisecond-truncation pattern. Update `from_settings` to pass
  `settings.crm_feedback_collection`.

### 4. Config — `apps/api/src/robochat_api/config.py`
Add under the CRM block: `crm_feedback_collection: str = "feedback"`.

### 5. Routing — `apps/api/src/robochat_api/graph/state.py` + `llm/router.py`
- `state.py`: add enum member `FEEDBACK_COLLECTION = "feedback_collection"` to `UseCase`.
  (Note: `IssueToolInvocation` is already generic — `tool/args/ok/summary`. **Reuse it as-is** for
  feedback; do not add a new type. `tool_invocations` on `QAState` stays unchanged.)
- `router.py`: add a `feedback_collection` bullet to `_SYSTEM_PROMPT` (user is giving feedback,
  praise, a suggestion, or a general opinion — not reporting a bug and not asking a question). In
  `_coerce`, add a `FEEDBACK_COLLECTION` substring check **before** the `FEATURE_QA` fallback.
  (`"issue_collection"` vs `"feedback_collection"` are distinct substrings, so ordering is safe.)

### 6. Feedback node — `apps/api/src/robochat_api/graph/nodes.py`
Add `FEEDBACK_TOOL_SPEC`, `_FEEDBACK_SYSTEM_PROMPT`, a `_DEFAULT_FEEDBACK_CLARIFY`, and
`collect_feedback_node`, closely mirroring `collect_issue_node` (lines 271–355) but:
- Tool name `submit_feedback`, derived via `ToolSpec.from_model("submit_feedback", ..., FeedbackDraft)`
  (no `exclude=` — every field is LLM-suppliable; there are no server-authoritative fields).
- "Well-formed" gate is just a usable `message`; clarify when the model neither calls the tool nor
  speaks.
- On success: `record = await deps.crm.create_feedback(draft, user_id=state["user_id"])`; stream a
  confirmation like `"Thanks for the feedback! I've logged it (ref {record.id})."`; record one
  `IssueToolInvocation(tool="submit_feedback", ok=True, summary=f"Logged feedback {record.id}")`.
- No `screenshot_keys` handling.

### 7. Graph wiring — `apps/api/src/robochat_api/graph/qa.py`
- Import `collect_feedback_node`; add the `_collect_feedback` wrapper + `builder.add_node("collect_feedback", ...)`.
- `_route_on_use_case` becomes three-way: `ISSUE_COLLECTION → "collect_issue"`,
  `FEEDBACK_COLLECTION → "collect_feedback"`, else `"cache"`. Add `"collect_feedback":
  "collect_feedback"` to the supervisor conditional-edge path map, and `builder.add_edge("collect_feedback", END)`.

### 8. Streaming bridge — `apps/api/src/robochat_api/streaming/bridge.py`
At line 103 the `AgentStateEvent(node=...)` is hardcoded to `"collect_issue"`. Make the node label
reflect the flow that ran: derive from `result.get("use_case")` —
`"collect_feedback" if use_case == UseCase.FEEDBACK_COLLECTION else "collect_issue"`. The
`tool_started`/`tool_result` emission loop is already generic and needs no change.

---

## Frontend changes

### 9. Confirmation chip — `apps/web/src/app/chat/chat-panel.component.ts`
The `.tool-state` chip (lines 56–70) hardcodes issue copy. Branch on the tool name so feedback shows
its own copy while issue copy is unchanged. Cleanest: a small `computed` mapping `toolState().tool`
→ label set, or inline `@if (tool.tool === 'submit_feedback')`:
- running → "Sending your feedback…"
- ok → "Feedback received{{ summary ? ' — ' + summary : '' }}"
- failed → "Couldn't send the feedback…"

No changes needed to `chat-stream.service.ts`, `sse-parser.ts`, or the shared SSE types — the
`tool` field already distinguishes flows and the event protocol is generic.

---

## Tests

### 10. CRM contract — `apps/api/tests/test_crm_port.py`
Add a `_assert_feedback_contract(adapter)` coroutine mirroring `_assert_crm_contract`: build a
`FeedbackDraft`, `create_feedback`, assert identity/lifecycle/fields round-trip via `read_feedback`,
and assert `read_feedback("missing") is None`. Call it from both
`test_in_memory_adapter_honours_contract` and `test_mongo_adapter_honours_contract` (the Mongo one
already uses `AsyncMongoMockClient`).

### 11. Graph routing + persistence — `apps/api/tests/test_graph_supervisor.py`
Add tests mirroring the issue tests, using `StubIntentRouter(UseCase.FEEDBACK_COLLECTION)` and a
`FakeToolCallingProvider` returning a `submit_feedback` call:
- `test_feedback_collection_routing_skips_retrieval` — retriever/Q&A provider untouched.
- `test_tool_call_persists_feedback` — one `ok=True` invocation; read the persisted `FeedbackRecord`
  back from the in-memory CRM and assert `message`/`sentiment`/`category`/`user_id`; confirmation
  text carries the ref.
- `test_feedback_missing_message_asks_clarifying_question` — no tool call → clarify streamed, no CRM write.
- Confirm the existing issue tests still pass (three-way routing must not break the issue path).

### 12. Router coerce (small unit test)
There is no existing `_coerce` unit test (routing is covered via `StubIntentRouter`). Add a tiny test
asserting `LLMIntentRouter._coerce("feedback_collection") == UseCase.FEEDBACK_COLLECTION` and that
`"issue_collection"` / ambiguous inputs still map correctly — guards the substring-ordering in `_coerce`.

### 13. Frontend chip — `apps/web/src/app/chat/chat-panel.component.spec.ts`
Add a test pushing `tool_started`/`tool_result` with `tool: 'submit_feedback'` and asserting the chip
renders "Sending your feedback…" → "Feedback received". Keep the existing issue-chip assertions
(lines ~196–219) intact.

---

## Verification

1. **Backend unit/graph tests** (deterministic, no LLM/Mongo/network):
   ```
   cd apps/api && uv run pytest tests/test_crm_port.py tests/test_graph_supervisor.py -q
   ```
   Also run the full suite to catch the three-way routing change and SSE parity:
   ```
   cd apps/api && uv run pytest -q
   ```
2. **Frontend tests**:
   ```
   cd apps/web && npx ng test --watch=false
   ```
3. **End-to-end smoke** (optional, via the `/run` skill or app): start the stack, type a feedback
   message ("I love the new Study List, but search feels slow"), confirm the supervisor routes to
   the feedback flow, the chip shows "Sending your feedback…" → "Feedback received", and a
   `FeedbackRecord` is persisted (in-memory by default; Mongo when `ROBOCHAT_CRM_BACKEND=mongo`).

## Notes / risks
- The `IssueToolInvocation` name is now slightly misleading (it also carries feedback invocations).
  Reusing it avoids churn; renaming to a generic `ToolInvocation` is out of scope for this issue.
- The router relies on the LLM distinguishing "reporting a bug" (issue) from "giving feedback"
  (feedback). The prompt bullets must draw that line clearly; ambiguous inputs still fall back to the
  safe read-only `FEATURE_QA` path.
