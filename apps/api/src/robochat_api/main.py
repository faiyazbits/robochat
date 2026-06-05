"""Minimal FastAPI app.

Exposes ``/health`` and the ``POST /chat`` SSE echo endpoint (JWT-authenticated).
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from robochat_api import chat
from robochat_api.config import get_settings

app = FastAPI(title="Robochat API", version="0.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(chat.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
