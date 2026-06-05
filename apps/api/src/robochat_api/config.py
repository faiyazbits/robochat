"""Application settings, loaded from ``ROBOCHAT_*`` environment variables.

``get_settings()`` is an lru-cached FastAPI dependency so tests can swap the
configuration via ``app.dependency_overrides[get_settings]``.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the Robochat API."""

    model_config = SettingsConfigDict(env_prefix="ROBOCHAT_")

    jwt_secret: str = "local-dev-jwt-secret-change-me"
    jwt_algorithm: str = "HS256"
    jwt_user_claim: str = "user_id"
    cors_origins: list[str] = ["http://localhost:4200"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
