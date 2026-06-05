"""Minimal FastAPI app.

Only a ``/health`` route ships in this slice; the ``/chat`` SSE endpoint and JWT
identity verification arrive in issue 02.
"""

from __future__ import annotations

from fastapi import FastAPI

app = FastAPI(title="Robochat API", version="0.0.0")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
