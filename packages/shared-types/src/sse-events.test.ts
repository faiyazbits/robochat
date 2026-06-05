import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import type { ServerSentEvent, ServerSentEventType } from "./sse-events.js";

interface Fixture {
  events: Record<string, Record<string, string>>;
}

const fixture: Fixture = JSON.parse(
  readFileSync(
    fileURLToPath(new URL("../sse-events.fixture.json", import.meta.url)),
    "utf8",
  ),
);

/**
 * One representative value per event variant, each typed as its exact variant.
 * The `Record<ServerSentEventType, ...>` key constraint forces every event
 * `type` to be present, and typing each value as the matching `Extract<...>`
 * makes the compiler reject any missing or misspelled field. Optional fields
 * are included so they surface for the field-name comparison below.
 */
const samples: {
  [K in ServerSentEventType]: Extract<ServerSentEvent, { type: K }>;
} = {
  token: { type: "token", value: "hi" },
  agent_state: { type: "agent_state", node: "supervisor", state: "routing" },
  tool_started: { type: "tool_started", tool: "create_issue", args: {} },
  tool_result: { type: "tool_result", tool: "create_issue", ok: true, summary: "done" },
  cache_hit: { type: "cache_hit", similarity: 0.97 },
  awaiting_close: { type: "awaiting_close" },
  done: { type: "done", conversationId: "c1" },
  error: { type: "error", code: "guardrail", message: "off topic" },
};

/** Field names declared in the fixture for an event, with the `?` marker stripped. */
function fixtureFields(eventType: string): string[] {
  return Object.keys(fixture.events[eventType]).map((k) => k.replace(/\?$/, "")).sort();
}

describe("SSE event contract (TS ⇄ fixture)", () => {
  it("covers exactly the event types in the fixture", () => {
    expect(Object.keys(samples).sort()).toEqual(Object.keys(fixture.events).sort());
  });

  it("declares exactly the fields in the fixture for each event", () => {
    for (const [eventType, sample] of Object.entries(samples)) {
      expect(Object.keys(sample).sort()).toEqual(fixtureFields(eventType));
    }
  });

  it("uses 'type' as the literal discriminant on every event", () => {
    for (const [eventType, sample] of Object.entries(samples)) {
      expect(sample.type).toBe(eventType);
      expect(fixture.events[eventType].type).toBe("literal");
    }
  });
});
