# Feedback Collection flow

Status: ready-for-agent
Type: AFK

## Parent

`.scratch/robochat/PRD.md`

## What to build

A **Feedback Collection** sub-agent reachable via the supervisor. It collects free-form user
feedback (asking light clarifying questions when useful) and persists it as a structured
`Feedback` record through the existing CRM port / Mongo adapter. Reuses the supervisor, streaming,
and tool-event patterns established by the Issue flow.

## Acceptance criteria

- [ ] Supervisor routes feedback intent to the Feedback flow
- [ ] Feedback sub-agent collects and persists a structured `Feedback` record via the CRM port
- [ ] Tool-state events + a confirmation surface in the widget
- [ ] Graph test for feedback routing + persistence (deterministic); CRM port contract covers `Feedback`

## Blocked by

- `07-supervisor-issue-collection-crm`
