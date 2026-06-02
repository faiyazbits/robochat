# Backend SSE echo endpoint + JWT identity

Status: ready-for-agent
Type: AFK

## Parent

`.scratch/robochat/PRD.md`

## What to build

A FastAPI chat endpoint that accepts a message and streams a response back over **SSE** using the
typed event protocol from the shared contracts package. No LLM yet — it echoes the input as
streamed `token` events ending with `done`, proving the end-to-end streaming transport.

The endpoint authenticates the caller via a **signed JWT** carrying the user identity claim; the
backend trusts the token, never a raw username. Requests without a valid token are rejected.

## Acceptance criteria

- [ ] `POST`/SSE chat endpoint streams `token` events then a terminal `done` event
- [ ] Events conform to the shared SSE protocol types
- [ ] Requests require a valid signed JWT; the user identity is taken from the token claim, not the body
- [ ] Invalid/missing token returns an auth error (and an `error` event where applicable)
- [ ] HTTP+SSE endpoint test asserts the ordered event stream for an echo request (deterministic, no real LLM)

## Blocked by

- `01-infra-monorepo-scaffold`
