"""HTTP + SSE seam test for ``POST /chat``: deterministic echo, no LLM.

Mints JWTs with a known test secret and overrides ``get_settings`` so the app
verifies against the same secret.
"""

from __future__ import annotations

import datetime as dt
import json

import jwt
import pytest
from fastapi.testclient import TestClient

from robochat_api.config import Settings, get_settings
from robochat_api.identity import verify_token
from robochat_api.main import app

TEST_SECRET = "test-secret"


def _test_settings() -> Settings:
    return Settings(jwt_secret=TEST_SECRET)


def _mint(claims: dict[str, object], secret: str = TEST_SECRET) -> str:
    return jwt.encode(claims, secret, algorithm="HS256")


@pytest.fixture
def client() -> TestClient:
    app.dependency_overrides[get_settings] = _test_settings
    yield TestClient(app)
    app.dependency_overrides.clear()


def _parse_sse(body: str) -> list[dict[str, object]]:
    """Extract the JSON payload of each ``data:`` line, in order."""
    events: list[dict[str, object]] = []
    for line in body.splitlines():
        if line.startswith("data:"):
            events.append(json.loads(line[len("data:") :].strip()))
    return events


def test_happy_path_streams_tokens_then_done(client: TestClient) -> None:
    token = _mint({"user_id": "u1"})
    response = client.post(
        "/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "Hello world"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")

    events = _parse_sse(response.text)
    types = [e["type"] for e in events]
    assert types[-1] == "done"
    assert set(types[:-1]) == {"token"}
    assert types.count("done") == 1

    values = [e["value"] for e in events if e["type"] == "token"]
    assert "".join(values) == "Hello world"


def test_missing_token_is_401(client: TestClient) -> None:
    response = client.post("/chat", json={"message": "hi"})
    assert response.status_code == 401


def test_bad_signature_is_401(client: TestClient) -> None:
    token = _mint({"user_id": "u1"}, secret="wrong-secret")
    response = client.post(
        "/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "hi"},
    )
    assert response.status_code == 401


def test_expired_token_is_401(client: TestClient) -> None:
    past = dt.datetime.now(tz=dt.timezone.utc) - dt.timedelta(hours=1)
    token = _mint({"user_id": "u1", "exp": past})
    response = client.post(
        "/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "hi"},
    )
    assert response.status_code == 401


def test_identity_comes_from_token_claim() -> None:
    """``verify_token`` sources ``user_id`` from the token, and ``ChatRequest``
    structurally cannot carry identity."""
    token = _mint({"user_id": "alice"})
    user = verify_token(token, _test_settings())
    assert user.user_id == "alice"
