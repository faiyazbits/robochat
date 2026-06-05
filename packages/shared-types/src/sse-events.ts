/**
 * Canonical typed SSE event protocol for Robochat streaming.
 *
 * This is the single source of truth for the TypeScript frontend. The Python
 * backend hand-mirrors these shapes in `apps/api/src/robochat_api/sse_events.py`,
 * and a parity test on both sides keeps them aligned against
 * `sse-events.fixture.json`.
 */

/** Live agent-state labels surfaced to the user as the graph runs. */
export type AgentStateLabel =
  | "thinking"
  | "routing"
  | "retrieving"
  | "running_tool"
  | "awaiting_close";

/** A single streamed answer token. */
export interface TokenEvent {
  type: "token";
  value: string;
}

/** The agent moved into a new observable state at a given graph node. */
export interface AgentStateEvent {
  type: "agent_state";
  node: string;
  state: AgentStateLabel;
}

/** A tool invocation has started. */
export interface ToolStartedEvent {
  type: "tool_started";
  tool: string;
  args?: Record<string, unknown>;
}

/** A tool invocation has finished. */
export interface ToolResultEvent {
  type: "tool_result";
  tool: string;
  ok: boolean;
  summary?: string;
}

/** The semantic cache answered this question. */
export interface CacheHitEvent {
  type: "cache_hit";
  similarity: number;
}

/** The agent is proposing to close the conversation. */
export interface AwaitingCloseEvent {
  type: "awaiting_close";
}

/** The stream has completed normally. */
export interface DoneEvent {
  type: "done";
  conversationId?: string;
}

/** The stream terminated with an error. */
export interface ErrorEvent {
  type: "error";
  code: string;
  message: string;
}

/** Discriminated union of every server-sent event, keyed on `type`. */
export type ServerSentEvent =
  | TokenEvent
  | AgentStateEvent
  | ToolStartedEvent
  | ToolResultEvent
  | CacheHitEvent
  | AwaitingCloseEvent
  | DoneEvent
  | ErrorEvent;

/** All valid `type` discriminants. */
export type ServerSentEventType = ServerSentEvent["type"];
