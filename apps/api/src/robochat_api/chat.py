"""The ``POST /chat`` SSE endpoint.

Authenticates the caller via a signed JWT (``current_user``) and streams the
message back as ``token`` events terminated by a ``done`` event. No LLM yet —
pure deterministic echo — proving the streaming + identity transport that
issue 03's widget consumes.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from robochat_api.identity import AuthenticatedUser, current_user
from robochat_api.sse_events import DoneEvent, ErrorEvent, TokenEvent

router = APIRouter()


class ChatRequest(BaseModel):
    """The chat request body. Identity is *not* carried here — by design it
    comes only from the verified token (ADR-0004)."""

    message: str


def _tokenize(message: str) -> list[str]:
    """Split into word-chunks preserving whitespace so that joining every
    chunk reproduces the original message exactly."""
    return re.findall(r"\S+\s*", message)


async def _echo_stream(message: str) -> AsyncIterator[dict[str, str]]:
    """Yield SSE frames: a ``token`` per chunk, then a terminal ``done``.

    The generator body is wrapped so that a mid-stream failure surfaces as an
    ``error`` event frame (none occur in echo, but later slices rely on it).
    """
    try:
        for chunk in _tokenize(message):
            yield {"data": TokenEvent(value=chunk).model_dump_json()}
        yield {"data": DoneEvent().model_dump_json()}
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
    return EventSourceResponse(_echo_stream(request.message))
