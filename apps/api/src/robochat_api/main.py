"""Minimal FastAPI app.

Exposes ``/health``, the ``POST /chat`` SSE endpoint, and the ``POST /uploads``
screenshot-attachment endpoint (both JWT-authenticated).
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from robochat_api import chat, uploads
from robochat_api.config import get_settings

app = FastAPI(title="Robochat API", version="0.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(chat.router)
app.include_router(uploads.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
