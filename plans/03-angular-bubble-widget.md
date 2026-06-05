# Plan: Angular bubble widget (SSE client) (issue 03)

## Context

Issue-02 shipped the streaming + identity transport: a FastAPI `POST /chat`
(`apps/api/src/robochat_api/chat.py`) that JWT-authenticates the caller and streams the
message back as typed SSE `token` events terminated by `done`, over `sse-starlette`. The
typed event protocol is shared as TS types (`packages/shared-types/src/sse-events.ts`,
consumed via the `@robochat/shared-types` workspace dependency). The Angular app
(`apps/web`) is a bare Angular 19 standalone scaffold that today only typecheck-smoke-tests
the shared contract.

This slice builds the embeddable widget that closes the loop **visually** against the echo
backend: a bubble launcher fixed bottom-right that opens a chat panel, shows static starter
questions, sends a typed message, and renders streamed tokens **token-by-token** with
loading / `done` / `error` states. The standalone app fakes the host-app identity by turning
a typed username into the JWT the backend expects. Real agent behavior arrives later — here
the backend is a pure echo.

### Key constraint driving the design

The backend `/chat` is a **POST** requiring an `Authorization: Bearer <jwt>` header, so the
browser's native `EventSource` (GET-only, cannot send headers) **cannot** be used. The SSE
client is built on `fetch()` + `ReadableStream` with a manual SSE-frame parser. CORS already
allows `http://localhost:4200` with `Authorization`/`Content-Type`
(`apps/api/src/robochat_api/main.py`).

### Decisions locked with the user (HITL)

- **JWT minting:** hand-rolled HS256 signer using the browser **Web Crypto** API
  (`crypto.subtle`, HMAC-SHA256) — **zero new dependencies**, matching the repo's minimal-dep
  style. Shared dev secret default `local-dev-jwt-secret-change-me`
  (`apps/api/src/robochat_api/config.py`, `.env.example`); claim `user_id`, algorithm `HS256`.
- **Component test:** drive the **real** SSE parser via an injected fake `fetch` returning a
  *controllable* `ReadableStream`; push token frames one at a time and assert incremental
  rendering + loading/done/error states.

## Approach

Add a `chat/` feature folder under `apps/web/src/app/` with signal-based standalone
components, a thin fetch-based streaming service, an identity service that mints the dev JWT,
and pure utilities (SSE parser, JWT signer) unit-tested in isolation. Wire DI config (API
base URL, dev secret, injectable `fetch`) through `app.config.ts`, and repurpose
`AppComponent` as the standalone host-identity harness.

## Files to create (under `apps/web/src/app/chat/`)

- **`config.ts`** (new) — `ROBOCHAT_CONFIG` `InjectionToken<{ apiBaseUrl: string; jwtSecret: string }>`
  with default `{ apiBaseUrl: 'http://localhost:8000', jwtSecret: 'local-dev-jwt-secret-change-me' }`,
  and a `FETCH` `InjectionToken<typeof fetch>` defaulting to `fetch.bind(globalThis)`. `FETCH`
  is the seam tests override.

- **`jwt.ts`** (new) — `mintHs256(payload, secret): Promise<string>`. Base64url-encodes
  header `{alg:'HS256',typ:'JWT'}` + payload, signs with Web Crypto
  (`crypto.subtle.importKey` + `sign('HMAC', ...)`). Includes `iat` and a short `exp`
  (now + 1h) so tokens look real and exercise the backend's expiry path. Local-only dev
  harness, documented as such.
- **`jwt.spec.ts`** (new) — round-trip: decode the produced token's segments, assert header
  + claims (`user_id`, `exp` present).

- **`sse-parser.ts`** (new) —
  `async *parseSse(body: ReadableStream<Uint8Array>): AsyncGenerator<ServerSentEvent>`.
  UTF-8 decodes, buffers across chunks, splits events on blank lines, accumulates `data:`
  lines, **ignores comment lines (`:` / sse-starlette ping) and `event:`/`id:` fields**,
  `JSON.parse`es each payload, yields it typed as `ServerSentEvent` (from
  `@robochat/shared-types`). Pure and independently testable.
- **`sse-parser.spec.ts`** (new) — feed canned multi-chunk byte sequences (including a frame
  split mid-`data:` line and an interleaved `: ping` comment); assert the exact ordered typed
  events out.

- **`chat-stream.service.ts`** (new) — `ChatStreamService` (`providedIn: 'root'`). Method
  `stream(message: string): AsyncGenerator<ServerSentEvent>` (internal `AbortController` for
  cancellation). Mints a token via `IdentityService`, `POST`s `${apiBaseUrl}/chat` with
  `Authorization: Bearer`, body `{ message }`, then delegates the response body to `parseSse`.
  On non-OK HTTP (e.g. 401) yields a synthetic `ErrorEvent { code, message }` so the UI shows
  the error state uniformly.
- **`chat-stream.service.spec.ts`** (new) — override `FETCH` with a fake returning a
  `Response` whose body is a `ReadableStream` of encoded frames; assert the yielded typed
  event sequence and that the request carries the `Authorization` header + correct URL/body.

- **`identity.service.ts`** (new) — `IdentityService` (root). `username = signal<string>('')`;
  `setUsername(name)`; `async token(): Promise<string>` →
  `mintHs256({ user_id: username }, jwtSecret)`. Guards against an empty username.

- **`starter-questions.ts`** (new) — exported `STARTER_QUESTIONS: string[]`, feature-specific
  to Robogebra (Search, Study List, Edit and Explore, Notes and Links — per the PRD and the
  `docs/*.pdf` knowledge base).

- **`chat.types.ts`** (new) — `ChatMessage = { role: 'user' | 'assistant'; text: string }`
  and `ChatStatus = 'idle' | 'streaming' | 'error'`.

- **`chat-panel.component.ts`** (new, `app-chat-panel`) — the conversation surface. Signals:
  `messages = signal<ChatMessage[]>([])`, `status = signal<ChatStatus>('idle')`,
  `errorMessage = signal<string | null>(null)`, `draft = signal('')`; computed
  `showStarters = computed(() => messages().length === 0)`. `send(text)`:
  1. push user message + an empty assistant message; `status='streaming'`.
  2. `for await (const ev of stream.stream(text))` → switch: `token` → append `ev.value` to
     the last assistant message (immutable `update`); `error` → `status='error'`, set
     `errorMessage`; `done` → `status='idle'`.
  3. wrapped in try/catch → network failure sets `status='error'`.
  Clicking a starter question calls `send(question)`. Template: starter list (when
  `showStarters`), message list, a loading indicator while `streaming`, an error banner on
  `error`, and an input + send button (disabled while streaming or username empty).
- **`chat-panel.component.spec.ts`** (new) — **the key acceptance test.** Real
  `ChatPanelComponent` + `ChatStreamService` + `IdentityService`, with `FETCH` overridden by a
  fake returning a *controllable* `ReadableStream` (test holds the controller). Call
  `send('Hello world')`, enqueue `token` frames one at a time, awaiting
  `fixture.whenStable()` + `detectChanges()` between each, asserting: starters hidden after
  send, assistant text grows incrementally (`'Hello '` then `'Hello world'`), `status` is
  `'streaming'` until the `done` frame flips it to `'idle'`. A second case enqueues an `error`
  frame and asserts the error state.

- **`chat-widget.component.ts`** (new, `app-chat-widget`) — the launcher. `isOpen = signal(false)`;
  a round button fixed bottom-right (component CSS, `position: fixed`); renders
  `<app-chat-panel>` when `isOpen()`; toggle opens/closes.

## Files to modify

- **`apps/web/src/app/app.component.ts` / `.html`** — repurpose as the standalone host
  harness: keep `<h1>Robochat</h1>` (existing spec asserts it), add a username input bound to
  `IdentityService.setUsername`, render `<app-chat-widget>`. Import `ChatWidgetComponent`,
  drop the unused `RouterOutlet`/smoke field.
- **`apps/web/src/app/app.config.ts`** — provide `ROBOCHAT_CONFIG` and `FETCH` defaults.
- **`apps/web/src/app/app.component.spec.ts`** — keep existing title/heading assertions
  green; add `ROBOCHAT_CONFIG`/`FETCH` providers to the TestBed if construction needs them.

## Reused existing code

- Event types from **`@robochat/shared-types`** (`ServerSentEvent`, `TokenEvent`, `DoneEvent`,
  `ErrorEvent`) — already a dependency in `apps/web/package.json`; do **not** redefine shapes.
- The backend echo tokenization preserves whitespace per `token`, so plain string
  concatenation of `value`s reproduces the message exactly — the panel just appends.
- JWT claim/algorithm per `apps/api/src/robochat_api/identity.py` + `config.py`; shared dev
  secret + CORS origin per `.env.example`.

## Verification (end-to-end)

1. Backend: `cd apps/api && uv run uvicorn robochat_api.main:app --reload --port 8000`.
2. Web: `cd apps/web && pnpm start` → open `http://localhost:4200`.
3. Type a username; click the bottom-right bubble → panel opens showing the static starter
   questions. Click one (or type a message) → tokens render incrementally, loading indicator
   until `done`. Confirm the echoed text matches the input.
4. Negative path: mismatch the secret/username to confirm the `error` banner appears on a 401
   (synthetic `error` event).
5. Automated: `cd apps/web && pnpm test -- --watch=false --browsers=ChromeHeadless`
   (Karma/Jasmine) — covers `sse-parser.spec` (chunk-split + ping), `jwt.spec` (round-trip),
   `chat-stream.service.spec` (header/body/event sequence), and the key
   `chat-panel.component.spec` (incremental rendering + loading/done/error). Plus
   `pnpm run typecheck`. Backend stays green: `cd apps/api && uv run pytest`.

## Out of scope (later slices)

- Agent-state chips, tool events, cache, close-lifecycle, history — those protocol events
  exist but belong to later slices; the panel handles only `token`/`done`/`error` now (other
  event types are safely ignored).
- Adding a `web`/`api` Docker service (compose currently holds only infra); the widget runs
  via `ng serve` against a locally-run uvicorn, matching the existing CORS default.
- The dev JWT secret living in the frontend is intentional and local-only (harness faking
  host identity), not a production path.
