# Supervisor router + Issue Collection flow + CRM port

Status: ready-for-agent
Type: AFK

## Parent

`.scratch/robochat/PRD.md`

## What to build

Introduce the **Supervisor** router (after the guardrail) that classifies intent and dispatches to
a use-case sub-agent, and ship the first such flow: **Issue Collection**. The Issue sub-agent uses
**Pydantic**-typed tools to gather a well-formed issue (asking clarifying questions when details
are missing) and persists it through a typed **CRM port** whose initial adapter writes to MongoDB.
Tool invocations surface as `tool_started` / `tool_result` events, and the widget shows the tool
state and a confirmation once the issue is filed.

This establishes the graph shape `guardrail → supervisor → flow` and the CRM port contract reused
by later flows.

## Acceptance criteria

- [ ] Supervisor routes feature questions to Q&A and issue-reporting intent to the Issue flow
- [ ] Issue sub-agent collects required fields, asking clarifying questions when incomplete
- [ ] All tools are defined with Pydantic schemas
- [ ] Issue is persisted via the CRM port to the Mongo-backed adapter
- [ ] `tool_started`/`tool_result` events drive widget tool-state indicators + a filed-confirmation
- [ ] CRM port contract test (create/read Issue) and graph tests for routing + tool-arg extraction (deterministic)

## Blocked by

- `05-topical-guardrail`
