# Topical guardrail (refuse off-topic + math tutoring)

Status: ready-for-agent
Type: AFK

## Parent

`.scratch/robochat/PRD.md`

## What to build

A **Guardrail** node at the front of the graph that classifies whether an incoming message is
in-scope (Robogebra product support: features/benefits/how-it-works, issues, feedback, feature
requests). Anything off-topic — including requests to solve math problems / clear doubts, which
belong to Robogebra's separate in-app AI Assistant — gets a polite streamed refusal and does not
reach the Q&A path. In-scope messages pass through unchanged.

## Acceptance criteria

- [ ] Off-topic questions receive a polite refusal streamed over SSE
- [ ] Math-tutoring requests are refused and point the user to the in-app AI Assistant
- [ ] In-scope feature questions still reach the Q&A path and are answered
- [ ] Graph-level tests assert refusal vs. pass-through for representative in/out-of-scope inputs (deterministic)

## Blocked by

- `04-feature-qa-rag`
