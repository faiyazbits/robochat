"""Typed SSE event protocol for Robochat streaming (Python side).

These Pydantic v2 models hand-mirror the canonical TypeScript definitions in
``packages/shared-types/src/sse-events.ts``. ``tests/test_sse_contract_parity.py``
asserts both sides against ``packages/shared-types/sse-events.fixture.json`` so
the two languages cannot drift.
"""

from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import BaseModel, Field

# Live agent-state labels surfaced to the user as the graph runs.
AgentStateLabel = Literal[
    "thinking",
    "routing",
    "retrieving",
    "running_tool",
    "awaiting_close",
]


class TokenEvent(BaseModel):
    """A single streamed answer token."""

    type: Literal["token"] = "token"
    value: str


class AgentStateEvent(BaseModel):
    """The agent moved into a new observable state at a given graph node."""

    type: Literal["agent_state"] = "agent_state"
    node: str
    state: AgentStateLabel


class ToolStartedEvent(BaseModel):
    """A tool invocation has started."""

    type: Literal["tool_started"] = "tool_started"
    tool: str
    args: dict[str, object] | None = None


class ToolResultEvent(BaseModel):
    """A tool invocation has finished."""

    type: Literal["tool_result"] = "tool_result"
    tool: str
    ok: bool
    summary: str | None = None


class CacheHitEvent(BaseModel):
    """The semantic cache answered this question."""

    type: Literal["cache_hit"] = "cache_hit"
    similarity: float


class AwaitingCloseEvent(BaseModel):
    """The agent is proposing to close the conversation."""

    type: Literal["awaiting_close"] = "awaiting_close"


class DoneEvent(BaseModel):
    """The stream has completed normally."""

    type: Literal["done"] = "done"
    conversationId: str | None = None


class ErrorEvent(BaseModel):
    """The stream terminated with an error."""

    type: Literal["error"] = "error"
    code: str
    message: str


ServerSentEvent = Annotated[
    Union[
        TokenEvent,
        AgentStateEvent,
        ToolStartedEvent,
        ToolResultEvent,
        CacheHitEvent,
        AwaitingCloseEvent,
        DoneEvent,
        ErrorEvent,
    ],
    Field(discriminator="type"),
]

# Every concrete event model, in protocol order. Used by the parity test.
EVENT_MODELS: tuple[type[BaseModel], ...] = (
    TokenEvent,
    AgentStateEvent,
    ToolStartedEvent,
    ToolResultEvent,
    CacheHitEvent,
    AwaitingCloseEvent,
    DoneEvent,
    ErrorEvent,
)
