"""JWT identity seam.

Per ADR-0004 the host app signs a token carrying a ``user_id`` claim; we verify
the signature and trust that claim. Identity is *never* sourced from the request
body. Token failures are rejected with a plain HTTP 401 before any stream opens.
"""

from __future__ import annotations

from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from robochat_api.config import Settings, get_settings


class AuthenticatedUser(BaseModel):
    """The verified caller identity extracted from the token."""

    user_id: str


def verify_token(token: str, settings: Settings) -> AuthenticatedUser:
    """Verify an HS256 token and return its identity.

    Raises ``jwt.InvalidTokenError`` (or a subclass such as
    ``ExpiredSignatureError``) on a bad signature or expired token, and
    ``jwt.InvalidTokenError`` when the ``user_id`` claim is missing.
    """
    claims = jwt.decode(
        token,
        settings.jwt_secret,
        algorithms=[settings.jwt_algorithm],
    )
    user_id = claims.get(settings.jwt_user_claim)
    if not user_id:
        raise jwt.InvalidTokenError(
            f"token is missing the {settings.jwt_user_claim!r} claim"
        )
    return AuthenticatedUser(user_id=str(user_id))


# ``auto_error=False`` so a missing/invalid header yields our own 401 (with
# ``WWW-Authenticate: Bearer``) rather than HTTPBearer's default 403.
_bearer = HTTPBearer(auto_error=False)


def current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthenticatedUser:
    """FastAPI dependency: the authenticated caller, or a 401."""
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return verify_token(credentials.credentials, settings)
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
