# Robochat

An embeddable product-support assistant for Robogebra: it answers questions about
the product (grounded in the docs), runs guided flows to collect issues, feedback,
and feature requests, and refuses off-topic requests — all streamed live.

## Language

**Robochat**:
The product-support assistant — the system this repo builds. Embedded as a
chat-bubble widget in the host app.
_Avoid_: chatbot, support bot, the assistant (ambiguous with the AI Assistant below)

**AI Assistant**:
Robogebra's *separate, pre-existing* in-app math tutor that explains solution
steps. Robochat refuses math-tutoring requests and defers them here. Named only to
draw the boundary — it is not built in this repo.
_Avoid_: using "AI Assistant" or "assistant" to mean Robochat

**Conversation**:
A single user's chat thread with Robochat, persisted with a lifecycle
(`open → awaiting_close → closed`) and scoped to one user.
_Avoid_: session, thread, chat

**Use case**:
One of Robochat's four guided flows handled by a dedicated sub-agent: Feature Q&A,
Issue Collection, Feedback Collection, Feature Request.
_Avoid_: flow, intent, skill

**Supervisor**:
The LangGraph node that routes an in-scope message to the right use-case sub-agent.
_Avoid_: router, orchestrator, dispatcher

**Guardrail**:
The LangGraph node that gates relevance — it refuses off-topic requests and math
tutoring before the Supervisor routes.
_Avoid_: filter, moderator, gate

**CRM port**:
The typed interface through which the collection use cases persist `Issue`,
`Feedback`, and `FeatureRequest` records. The initial adapter writes to MongoDB; a
real CRM is a later drop-in behind the same port.
_Avoid_: CRM client, CRM service, repository
