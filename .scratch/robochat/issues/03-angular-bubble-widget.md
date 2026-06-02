# Angular bubble widget (SSE client)

Status: ready-for-agent
Type: AFK

## Parent

`.scratch/robochat/PRD.md`

## What to build

The embeddable chat widget: a bubble launcher fixed to the bottom-right corner that opens a chat
panel. The panel sends a typed message to the backend echo endpoint and renders the streamed
`token` events **token-by-token**, with a basic loading state until `done`. A list of static
pre-populated starter questions is shown when the panel opens. The standalone test app fakes the
host-app identity by turning a typed username into the JWT the backend expects.

Built with Angular standalone components + signals. This slice closes the loop visually against
the echo backend; real agent behavior arrives in later slices.

## Acceptance criteria

- [ ] Bubble in the bottom-right corner opens/closes the chat panel
- [ ] Panel shows static pre-populated starter questions on open
- [ ] User can send a typed message and see streamed tokens render incrementally
- [ ] Loading state shows until the `done` event; basic error state on `error`
- [ ] Standalone app turns a typed username into the JWT sent to the backend
- [ ] Component test drives the SSE client with a mock event stream and asserts incremental token rendering + loading/done states

## Blocked by

- `02-backend-sse-echo-identity`
