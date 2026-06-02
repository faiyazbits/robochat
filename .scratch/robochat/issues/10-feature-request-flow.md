# Feature Request flow

Status: ready-for-agent
Type: AFK

## Parent

`.scratch/robochat/PRD.md`

## What to build

A **Feature Request** sub-agent reachable via the supervisor. It captures a suggested feature or
improvement (with enough context to be actionable) and persists it as a structured
`FeatureRequest` record through the existing CRM port / Mongo adapter. Mirrors the Issue/Feedback
flows in structure.

## Acceptance criteria

- [ ] Supervisor routes feature-request / improvement-suggestion intent to this flow
- [ ] Sub-agent collects and persists a structured `FeatureRequest` record via the CRM port
- [ ] Tool-state events + a confirmation surface in the widget
- [ ] Graph test for routing + persistence (deterministic); CRM port contract covers `FeatureRequest`

## Blocked by

- `07-supervisor-issue-collection-crm`
