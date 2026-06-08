# Plan: Topical Guardrail (issue-05)

## Context

Robochat is a Robogebra product-support assistant. Phase-1 (issue-04) shipped a Feature-Q&A
LangGraph: `START → retrieve → generate → END`, invoked by the SSE bridge. Per the PRD, the
agent topology is gated by a **Guardrail** node that refuses anything off-topic — including
math-tutoring requests, which belong to Robogebra's *separate* in-app AI Assistant, not to
product support.

Today every message reaches RAG. This issue adds the Guardrail at the front of the graph: it
classifies each message as **in_scope**, **off_topic**, or **math_tutoring**. In-scope messages
pass through to retrieve→generate unchanged; the other two get a polite, canned refusal streamed
over SSE and never reach RAG. The math refusal points the user to the in-app AI Assistant.

New graph shape: `START → guardrail → { refuse → END | retrieve → generate → END }`.

## Design decisions

- **Classifier is a new dependency seam**, independent of the generation provider, so tests stub
  it deterministically. Default impl uses the existing `LLMProvider` (drains a non-streamed
  classification into a 3-way enum). This keeps the routing decision decoupled from answer
  generation and makes graph-seam tests fully deterministic.
- **Refusals reuse the existing `answer_stream` mechanism** (canned constants streamed as tokens),
  so the bridge streams them identically to a real answer — **no bridge changes required**.
- **Routing via LangGraph conditional edges** keyed on a new `scope` state field.
- **Bridge agent_state stays unchanged** (user decision): a refused turn reuses the existing
  `retrieve/retrieving` + `generate/thinking` framing. Labels are slightly inaccurate for a
  refusal but harmless; accurate per-node states are deferred to the Supervisor work (issue-07).
  This keeps the existing SSE test green with zero bridge edits.

## Changes

### 1. `apps/api/src/robochat_api/graph/state.py` — Scope enum + state field

Add a `str`-backed enum (JSON-friendly, compares to plain strings) and a `scope` field on
`QAState` (still `total=False`):

```python
class Scope(str, Enum):
    IN_SCOPE = "in_scope"
    OFF_TOPIC = "off_topic"
    MATH_TUTORING = "math_tutoring"
```
Add `scope: Scope` to `QAState`.

### 2. `apps/api/src/robochat_api/llm/classifier.py` — new file (classifier seam)

Mirrors the shape of `llm/provider.py`:
- `Classifier` Protocol: `async classify(self, question: str) -> Scope`.
- `LLMClassifier(provider)`: builds a system+user prompt instructing a single label
  (`in_scope` / `math_tutoring` / `off_topic`), drains `provider.stream_chat(..., temperature=0.0)`
  into a string, and maps it via a fault-tolerant `_coerce()` (substring match; **ambiguous →
  `IN_SCOPE`** so a flaky classifier never blocks a legitimate support question).
- `StubClassifier(decision)`: returns a fixed `Scope`, records `.calls` — the deterministic test
  double. Parallels `FakeProvider` in `provider.py`.

Import note: `classifier.py` imports `Scope` from `graph.state` and `ChatMessage`/`LLMProvider`
from `llm.provider` — no import cycle (`state.py` only imports `rag.retrieve`).

### 3. `apps/api/src/robochat_api/graph/nodes.py` — deps, refusal copy, two nodes

- Extend `GraphDeps` Protocol and `DefaultDeps` dataclass with `classifier: Classifier`.
  `DefaultDeps.__post_init__` defaults `classifier` to `LLMClassifier(self.provider)` when not
  supplied, so callers passing only `retriever`/`provider` keep working.
- Add canned constants `OFF_TOPIC_REFUSAL` and `MATH_TUTORING_REFUSAL` (the latter explicitly
  names the in-app **AI Assistant**).
- `guardrail_node(state, *, deps)` → `{"scope": await deps.classifier.classify(state["question"])}`.
- `refuse_node(state, *, deps)` → picks the message by `state["scope"]`, returns
  `{"answer_stream": _stream(), "final_answer": "", "chunks": []}` where `_stream()` is an async
  generator yielding the refusal (word-split for token-like UX). Mirrors `generate_node`'s shape so
  the bridge consumes it unchanged.

### 4. `apps/api/src/robochat_api/graph/qa.py` — rewire the graph

- Add module-level selector `_route_on_scope(state) -> "retrieve" if scope == IN_SCOPE else "refuse"`
  (reads only; never classifies).
- In `build_qa_graph`: add `guardrail` and `refuse` nodes; move the `START` edge to `guardrail`;
  wire `add_conditional_edges("guardrail", _route_on_scope, {"retrieve": "retrieve", "refuse": "refuse"})`;
  add `refuse → END`; keep `retrieve → generate → END`.
- `default_deps()` builds the classifier explicitly: `LLMClassifier(provider)` (or relies on
  `__post_init__`).

**LangGraph gotchas:** the selector's return string must be a key in the path map (else runtime
error); the `guardrail` node sets `scope`, the selector only reads it; `refuse` needs its own
terminal `→ END` or the graph won't compile.

### 5. Bridge — no change

`streaming/bridge.py::stream_qa_turn` already streams `result["answer_stream"]`; the refusal flows
through untouched (per the UX decision above).

## Tests

### `apps/api/tests/test_graph_qa.py`
- **Fix the existing `test_graph_retrieves_then_generates`**: inject
  `classifier=StubClassifier(Scope.IN_SCOPE)` into `DefaultDeps`. **Load-bearing** — without it, the
  shared-provider `LLMClassifier` would consume the `FakeProvider`'s chunks and break
  `assert len(provider.calls) == 1`.
- **Add** three deterministic cases (build the graph with `StubClassifier(<decision>)`, run via a
  single `asyncio.run` that both `ainvoke`s and drains, matching the existing pattern):
  - `test_off_topic_refuses_without_retrieving`: asserts refusal text streamed, `retriever.queries == []`,
    `provider.calls == []`, `result["scope"] == Scope.OFF_TOPIC`.
  - `test_math_tutoring_points_to_in_app_assistant`: asserts the math refusal streamed and contains
    "AI Assistant"; RAG bypassed.
  - `test_in_scope_passes_through_to_generate`: the existing retrieve→generate assertions hold.

### `apps/api/tests/test_chat_rag.py`
- **Add** one HTTP/SSE case proving the bridge streams a refusal end-to-end. Add a small
  `_RefusingGraph` (returns `{"answer_stream": <refusal>, "scope": "math_tutoring", "chunks": [], ...}`),
  monkeypatch `robochat_api.streaming.bridge._default_qa_graph` with it, POST `/chat`, assert frame
  types `[agent_state, agent_state, token..., done]` and that the token text contains "AI Assistant".
- The canonical happy-path test is **unchanged** (it injects `_FakeGraph`, bypassing real nodes).

## Verification

1. `cd apps/api && uv run pytest` — full suite green, including the 3 new graph cases, the SSE
   refusal case, and the updated existing graph test.
2. Targeted: `uv run pytest tests/test_graph_qa.py tests/test_chat_rag.py -v`.
3. Optional manual end-to-end (real DeepSeek key set): start the API, POST `/chat` with a Bearer
   token and:
   - an off-topic message ("what's the weather?") → polite refusal tokens, no retrieval;
   - a math message ("solve 2x+3=7") → refusal pointing to the in-app AI Assistant;
   - a product message ("how does Edit and Explore work?") → normal grounded answer.

## Critical files

- `apps/api/src/robochat_api/graph/state.py`
- `apps/api/src/robochat_api/llm/classifier.py` (new)
- `apps/api/src/robochat_api/graph/nodes.py`
- `apps/api/src/robochat_api/graph/qa.py`
- `apps/api/tests/test_graph_qa.py`
- `apps/api/tests/test_chat_rag.py`
