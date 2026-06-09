"""Application settings, loaded from ``ROBOCHAT_*`` environment variables.

``get_settings()`` is an lru-cached FastAPI dependency so tests can swap the
configuration via ``app.dependency_overrides[get_settings]``.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the Robochat API."""

    model_config = SettingsConfigDict(env_prefix="ROBOCHAT_")

    # --- Identity (issue 02) ------------------------------------------------
    jwt_secret: str = "local-dev-jwt-secret-change-me"
    jwt_algorithm: str = "HS256"
    jwt_user_claim: str = "user_id"
    cors_origins: list[str] = ["http://localhost:4200"]

    # --- RAG / vector store (issue 04) --------------------------------------
    qdrant_url: str = "http://localhost:6333"
    qdrant_rag_collection: str = "robogebra_docs"
    embeddings_url: str = "http://localhost:8080"

    # --- LLM provider (issue 04) --------------------------------------------
    llm_provider: str = "deepseek"
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    # Deliberately NOT ``deepseek-reasoner`` per the AC.
    deepseek_model: str = "deepseek-chat"
    llm_temperature: float = 0.2

    # --- Langfuse (issue 04) ------------------------------------------------
    # Empty keys mean the SDK is a no-op; tests can leave these blank.
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "http://localhost:3000"

    # --- RAG chunking / retrieval (issue 04) -------------------------------
    rag_top_k: int = 5
    rag_chunk_target_tokens: int = 400
    rag_chunk_similarity_threshold: float = 0.5

    # --- Semantic cache (issue 06) -----------------------------------------
    qdrant_cache_collection: str = "robogebra_qa_cache"
    cache_similarity_threshold: float = 0.92
    cache_ttl_seconds: int = 86_400          # 24h
    cache_enabled: bool = True

    # --- CRM (issue 07) -----------------------------------------------------
    # ``memory`` keeps tests/local on the in-memory adapter; Docker/prod opt
    # into Mongo. Mongo credentials reuse the docker-compose defaults.
    mongo_url: str = "mongodb://robochat:robochat@localhost:27017"
    mongo_db: str = "robochat"
    crm_issues_collection: str = "issues"
    crm_feedback_collection: str = "feedback"
    crm_backend: Literal["memory", "mongo"] = "memory"

    # --- Blob storage / MinIO (issue 08) -----------------------------------
    # ``memory`` keeps tests/local on the in-memory blob store; Docker/prod
    # opt into MinIO (S3-compatible). Credentials reuse the compose defaults.
    blob_backend: Literal["memory", "minio"] = "memory"
    minio_endpoint_url: str = "http://localhost:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin"
    minio_region: str = "auto"
    minio_screenshots_bucket: str = "screenshots"
    upload_max_bytes: int = 5 * 1024 * 1024  # per-file cap
    upload_allowed_content_types: list[str] = [
        "image/png",
        "image/jpeg",
        "image/webp",
        "image/gif",
    ]


@lru_cache
def get_settings() -> Settings:
    return Settings()
