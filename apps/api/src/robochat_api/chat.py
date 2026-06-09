"""The ``POST /chat`` SSE endpoint.

Authenticates the caller via a signed JWT (``current_user``) and streams a
grounded Feature-Q&A answer back as typed SSE frames: an
``agent_state{retrieve, retrieving}`` indicator, an
``agent_state{generate, thinking}`` indicator, a run of ``token`` events, and a
terminal ``done`` (or ``error``). The retrieval + generation logic lives in
``streaming.bridge``; this module is only the HTTP + identity seam.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from robochat_api.identity import AuthenticatedUser, current_user
from robochat_api.sse_events import ErrorEvent
from robochat_api.streaming.bridge import stream_qa_turn

router = APIRouter()


class ChatRequest(BaseModel):
    """The chat request body. Identity is *not* carried here — by design it
    comes only from the verified token (ADR-0004).

    ``screenshot_keys`` carries object keys the widget got back from a prior
    ``POST /uploads``; they are merged server-side onto the filed issue (the LLM
    never supplies them — they stay server-authoritative, like identity)."""

    message: str
    screenshot_keys: list[str] = []


async def _qa_stream(
    message: str, *, user_id: str, screenshot_keys: list[str]
) -> AsyncIterator[dict[str, str]]:
    """Adapt the bridge's typed events into ``sse-starlette`` frames.

    The bridge already converts mid-stream failures into ``error`` events, so
    the surrounding ``try/except`` here is a final backstop: any failure
    escaping the bridge still terminates the stream as an ``error`` frame
    rather than a torn connection.
    """
    try:
        async for event in stream_qa_turn(
            message, user_id=user_id, screenshot_keys=screenshot_keys
        ):
            yield {"data": event.model_dump_json()}
    except Exception as exc:  # noqa: BLE001 — surfaced to the client as an event
        yield {
            "data": ErrorEvent(
                code="internal_error", message=str(exc)
            ).model_dump_json()
        }


@router.post("/chat")
async def chat(
    request: ChatRequest,
    user: Annotated[AuthenticatedUser, Depends(current_user)],
) -> EventSourceResponse:
    return EventSourceResponse(
        _qa_stream(
            request.message,
            user_id=user.user_id,
            screenshot_keys=request.screenshot_keys,
        )
    )
