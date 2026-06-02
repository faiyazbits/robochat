# History panel

Status: ready-for-agent
Type: AFK

## Parent

`.scratch/robochat/PRD.md`

## What to build

A history view in the widget where a user can browse their past conversations and open any closed
one as a **read-only transcript**, preserving the record (messages and what was filed). Open
conversations can be resumed. Only the authenticated user's own conversations are listed.

## Acceptance criteria

- [ ] Widget lists the user's conversations (closed + open) with enough detail to identify each
- [ ] Opening a closed conversation shows a read-only transcript (no further input)
- [ ] Opening an open conversation resumes it with prior context
- [ ] Only the current user's conversations are listed
- [ ] Component test covers history listing + read-only transcript rendering with mock data

## Blocked by

- `11-conversations-close-lifecycle`
