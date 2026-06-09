"""The bridge between the QA graph and the typed SSE event stream.

``stream_qa_turn`` is the only thing the chat endpoint calls. It:

1. Wraps the turn in a Langfuse span (no-op when ``langfuse_public_key`` is
   empty so tests don't need Langfuse running).
2. Emits an ``agent_state{node=retrieve, state=retrieving}`` event.
3. Runs the compiled graph.
4. Emits an ``agent_state{node=generate, state=thinking}`` event.
5. Iterates the answer stream and yields one ``token`` per chunk.
6. Yields a terminal ``done`` (or ``error`` on failure).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from langfuse import get_client as _get_langfuse_client

from robochat_api.config import Settings, get_settings
from robochat_api.graph.qa import qa_graph as _default_qa_graph
from robochat_api.sse_events import (
    AgentStateEvent,
    BaseModel,
    DoneEvent,
    ServerSentEvent,
)


async def stream_qa_turn(
    message: str,
    *,
    user_id: str,
    screenshot_keys: list[str] | None = None,
    graph: Any | None = None,
    settings: Settings | None = None,
) -> AsyncIterator[ServerSentEvent]:
    """Stream SSE events for one Q&A turn.

    The two injectable seams are the compiled graph and the settings (which
    in turn selects the LLM provider). Tests pass stubs for both.
    ``screenshot_keys`` (uploaded out-of-band via ``POST /uploads``) enter the
    initial graph state so the issue-collection node can attach them.
    """
    settings = settings or get_settings()
    graph = graph if graph is not None else _default_qa_graph
    langfuse = _get_langfuse_client()

    update = (
        {"user_id": user_id, "question": message}
        if langfuse and settings.langfuse_public_key
        else None
    )
    span_cm = (
        langfuse.start_as_current_span(name="feature_qa", input=update)
        if update
        else _NoopSpan()
    )

    with span_cm as span:
        try:
            yield AgentStateEvent(node="retrieve", state="retrieving")
            if span is not None:
                _safe_update(span, metadata={"node": "retrieve", "state": "retrieving"})

            result = await graph.ainvoke(
                {
                    "question": message,
                    "user_id": user_id,
                    "screenshot_keys": screenshot_keys or [],
                }
            )
            answer_stream = result.get("answer_stream")
            final_answer = result.get("final_answer", "")

            # The graph has routed by now; surface the supervisor's decision
            # when it actually ran (in-scope turns set ``use_case``; a refused
            # turn never reaches the supervisor).
            if result.get("use_case") is not None:
                yield AgentStateEvent(node="supervisor", state="routing")

            yield AgentStateEvent(node="generate", state="thinking")

            cache_hit = result.get("cache_hit")
            if cache_hit:
                from robochat_api.sse_events import CacheHitEvent

                yield CacheHitEvent(similarity=float(cache_hit["similarity"]))

            # Tool invocations recorded by collect_issue: emit running_tool, then
            # for each invocation a started→result pair, preserving protocol
            # order (started → result → confirmation tokens). Nodes never emit
            # events; the bridge is the only emitter, so these surface after the
            # node ran but in the correct order.
            tool_invocations = result.get("tool_invocations")
            if tool_invocations:
                from robochat_api.sse_events import (
                    ToolResultEvent,
                    ToolStartedEvent,
                )

                from robochat_api.graph.state import UseCase

                node = (
                    "collect_feedback"
                    if result.get("use_case") == UseCase.FEEDBACK_COLLECTION
                    else "collect_issue"
                )
                yield AgentStateEvent(node=node, state="running_tool")
                for inv in tool_invocations:
                    yield ToolStartedEvent(tool=inv.tool, args=inv.args)
                    yield ToolResultEvent(
                        tool=inv.tool, ok=inv.ok, summary=inv.summary
                    )

            if answer_stream is None:
                # No LLM configured: yield the buffered final_answer as one
                # token so the client still sees a body, then close.
                if final_answer:
                    yield _token(final_answer)
            else:
                pieces: list[str] = []
                async for piece in answer_stream:
                    pieces.append(piece)
                    yield _token(piece)
                final_answer = "".join(pieces)

            if span is not None:
                _safe_update(span, output={"answer": final_answer})

            yield DoneEvent()
        except Exception as exc:  # noqa: BLE001 — surfaced to the client
            from robochat_api.sse_events import ErrorEvent

            if span is not None:
                _safe_update(span, level="ERROR", status_message=str(exc))
            yield ErrorEvent(code="internal_error", message=str(exc))
        finally:
            if langfuse and settings.langfuse_public_key:
                try:
                    langfuse.flush()
                except Exception:  # noqa: BLE001 — never fail the stream on flush
                    pass


def _token(value: str) -> BaseModel:
    from robochat_api.sse_events import TokenEvent

    return TokenEvent(value=value)


def _safe_update(span: Any, **fields: Any) -> None:
    """Best-effort span update — never let tracing kill the user-facing stream."""
    try:
        span.update(**fields)
    except Exception:  # noqa: BLE001
        pass


class _NoopSpan:
    """A context manager that yields ``None`` so the streaming code can treat
    the tracing seam uniformly when Langfuse is disabled."""

    def __enter__(self) -> None:
        return None

    def __exit__(self, *_args: object) -> None:
        return None

    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_args: object) -> None:
        return None
