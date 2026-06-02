# Conversations persistence + close lifecycle

Status: ready-for-agent
Type: AFK

## Parent

`.scratch/robochat/PRD.md`

## What to build

Persist conversations per user and implement the close lifecycle `open → awaiting_close → closed`.
A **LangGraph MongoDB checkpointer** stores thread/agent state (so open conversations can resume),
and an application-level `conversations` collection (status, use_case, user_id, messages,
timestamps) records the user-facing thread. When a flow reaches a terminal state and the user has
no follow-up, the agent **proposes closing** (emitting `awaiting_close`); explicit acceptance marks
the conversation `closed`, while declining keeps it open. A manual close control is also available.
Per-user isolation is enforced — a user can only see their own conversations.

## Acceptance criteria

- [ ] Conversations persist with status, use_case, user_id, messages, timestamps
- [ ] Agent proposes close on task completion (emits `awaiting_close`); accept → `closed`, decline → stays `open`
- [ ] Manual close control transitions a conversation to `closed`
- [ ] Open conversations resume with prior context via the checkpointer
- [ ] A conversation created as user A is not retrievable as user B
- [ ] Tests cover the lifecycle transitions and identity isolation

## Blocked by

- `07-supervisor-issue-collection-crm`
