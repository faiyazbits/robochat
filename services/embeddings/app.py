"""bge-m3 embeddings service.

A small FastAPI app that wraps ``BAAI/bge-m3`` via FlagEmbedding on CPU. The
model is loaded once at startup; ``/health`` only reports ready after the load
completes, so compose dependents wait for a warm model.

Endpoints:
- ``POST /embed`` -> ``{"input": str | list[str]}`` -> dense vectors.
- ``GET /health`` -> ``{"status": "ok", "model": ..., "dim": 1024}`` once ready.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Union

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

MODEL_NAME = "BAAI/bge-m3"
EMBED_DIM = 1024

# Populated at startup; stays None until the model finishes loading.
_model: object | None = None


def _load_model() -> object:
    from FlagEmbedding import BGEM3FlagModel

    return BGEM3FlagModel(MODEL_NAME, use_fp16=False)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _model
    _model = _load_model()
    yield
    _model = None


app = FastAPI(title="Robochat Embeddings (bge-m3)", version="0.0.0", lifespan=lifespan)


class EmbedRequest(BaseModel):
    input: Union[str, list[str]]


class EmbedResponse(BaseModel):
    embeddings: list[list[float]]
    model: str = MODEL_NAME
    dim: int = EMBED_DIM


@app.get("/health")
def health() -> dict[str, object]:
    if _model is None:
        raise HTTPException(status_code=503, detail="model not loaded")
    return {"status": "ok", "model": MODEL_NAME, "dim": EMBED_DIM}


@app.post("/embed", response_model=EmbedResponse)
def embed(request: EmbedRequest) -> EmbedResponse:
    if _model is None:
        raise HTTPException(status_code=503, detail="model not loaded")

    texts = [request.input] if isinstance(request.input, str) else request.input
    output = _model.encode(texts, return_dense=True, return_sparse=False, return_colbert_vecs=False)  # type: ignore[attr-defined]
    dense = output["dense_vecs"]
    embeddings = [vec.tolist() for vec in dense]
    return EmbedResponse(embeddings=embeddings)
