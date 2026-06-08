"""HTTP + SSE seam test for ``POST /chat`` in the RAG slice.

This is the canonical happy-path test for the endpoint (it replaces the
deleted echo test ``test_chat_sse.py``). It drives the *real* bridge — Langfuse
no-op, the real SSE framing — while injecting a fake compiled graph that yields
one retrieved chunk and a deterministic three-token answer stream. The JWT auth
path (401s) is still exercised because the bridge runs behind ``current_user``.
"""

from __future__ import annotations

import datetime as dt
import json

import jwt
import pytest
from fastapi.testclient import TestClient

from robochat_api.config import Settings, get_settings
from robochat_api.llm.provider import ChatMessage, FakeProvider
from robochat_api.main import app

TEST_SECRET = "test-secret"


def _test_settings() -> Settings:
    # langfuse_public_key is empty by default → tracing is a no-op.
    return Settings(jwt_secret=TEST_SECRET)


def _mint(claims: dict[str, object], secret: str = TEST_SECRET) -> str:
    return jwt.encode(claims, secret, algorithm="HS256")


class _FakeGraph:
    """Stands in for the compiled QA graph: returns a single retrieved chunk
    and a streamed answer from the injected ``FakeProvider``."""

    def __init__(self, provider: FakeProvider) -> None:
        self._provider = provider

    async def ainvoke(self, state: dict[str, object], *_a: object, **_k: object) -> dict[str, object]:
        stream = self._provider.stream_chat(
            [ChatMessage(role="user", content=str(state.get("question", "")))]
        )
        return {"chunks": ["fake-chunk"], "answer_stream": stream, "final_answer": ""}


class _RefusingGraph:
    """Stands in for the compiled QA graph when the guardrail refuses: streams a
    canned refusal as token-like pieces, no retrieval."""

    def __init__(self, refusal: str, scope: str) -> None:
        self._refusal = refusal
        self._scope = scope

    async def ainvoke(self, state: dict[str, object], *_a: object, **_k: object) -> dict[str, object]:
        async def _stream():
            for piece in self._refusal.split(" "):
                yield f"{piece} "

        return {
            "chunks": [],
            "answer_stream": _stream(),
            "final_answer": "",
            "scope": self._scope,
        }


class _CacheHitGraph:
    """Stands in for the compiled QA graph on a cache hit: replays the cached
    answer as token-like pieces and carries a ``cache_hit`` marker."""

    def __init__(self, answer: str, similarity: float) -> None:
        self._answer = answer
        self._similarity = similarity

    async def ainvoke(self, state: dict[str, object], *_a: object, **_k: object) -> dict[str, object]:
        async def _stream():
            words = self._answer.split(" ")
            for i, word in enumerate(words):
                yield word if i == len(words) - 1 else f"{word} "

        return {
            "chunks": [],
            "answer_stream": _stream(),
            "final_answer": "",
            "cache_hit": {"similarity": self._similarity},
        }


class _IssueGraph:
    """Stands in for the compiled graph on the Issue Collection path: routes to
    issue_collection, records one filed tool invocation, and streams a
    confirmation as token-like pieces."""

    def __init__(self, confirmation: str, *, issue_id: str = "issue-1") -> None:
        self._confirmation = confirmation
        self._issue_id = issue_id

    async def ainvoke(self, state: dict[str, object], *_a: object, **_k: object) -> dict[str, object]:
        from robochat_api.graph.state import IssueToolInvocation, UseCase

        async def _stream():
            words = self._confirmation.split(" ")
            for i, word in enumerate(words):
                yield word if i == len(words) - 1 else f"{word} "

        return {
            "chunks": [],
            "answer_stream": _stream(),
            "final_answer": "",
            "use_case": UseCase.ISSUE_COLLECTION,
            "tool_invocations": [
                IssueToolInvocation(
                    tool="file_issue",
                    args={"title": "Search crashes", "area": "Search"},
                    ok=True,
                    summary=f"Filed issue {self._issue_id}",
                )
            ],
        }


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    app.dependency_overrides[get_settings] = _test_settings
    provider = FakeProvider(["Hello ", "world", "!"])
    monkeypatch.setattr(
        "robochat_api.streaming.bridge._default_qa_graph", _FakeGraph(provider)
    )
    yield TestClient(app)
    app.dependency_overrides.clear()


def _parse_sse(body: str) -> list[dict[str, object]]:
    """Extract the JSON payload of each ``data:`` line, in order."""
    events: list[dict[str, object]] = []
    for line in body.splitlines():
        if line.startswith("data:"):
            events.append(json.loads(line[len("data:") :].strip()))
    return events


def test_streams_agent_state_then_tokens_then_done(client: TestClient) -> None:
    token = _mint({"user_id": "u1"})
    response = client.post(
        "/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "How does Edit and Explore work?"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")

    events = _parse_sse(response.text)

    # The very first frame must be the retrieving indicator so the widget can
    # show "Retrieving from docs…" before any token arrives.
    assert events[0] == {"type": "agent_state", "node": "retrieve", "state": "retrieving"}
    assert events[1] == {"type": "agent_state", "node": "generate", "state": "thinking"}

    types = [e["type"] for e in events]
    assert types == [
        "agent_state",
        "agent_state",
        "token",
        "token",
        "token",
        "done",
    ]

    tokens = [e["value"] for e in events if e["type"] == "token"]
    assert "".join(tokens) == "Hello world!"


def test_streams_refusal_end_to_end(monkeypatch: pytest.MonkeyPatch) -> None:
    app.dependency_overrides[get_settings] = _test_settings
    refusal = "Please use the in-app AI Assistant for math."
    monkeypatch.setattr(
        "robochat_api.streaming.bridge._default_qa_graph",
        _RefusingGraph(refusal, scope="math_tutoring"),
    )
    try:
        token = _mint({"user_id": "u1"})
        response = TestClient(app).post(
            "/chat",
            headers={"Authorization": f"Bearer {token}"},
            json={"message": "solve 2x + 3 = 7"},
        )

        assert response.status_code == 200
        events = _parse_sse(response.text)

        types = [e["type"] for e in events]
        assert types[0] == "agent_state"
        assert types[1] == "agent_state"
        assert types[-1] == "done"
        assert all(t == "token" for t in types[2:-1])

        tokens = [e["value"] for e in events if e["type"] == "token"]
        assert "AI Assistant" in "".join(tokens)
    finally:
        app.dependency_overrides.clear()


def test_streams_cache_hit_end_to_end(monkeypatch: pytest.MonkeyPatch) -> None:
    app.dependency_overrides[get_settings] = _test_settings
    cached = "Edit and Explore updates the construction live."
    monkeypatch.setattr(
        "robochat_api.streaming.bridge._default_qa_graph",
        _CacheHitGraph(cached, similarity=0.97),
    )
    try:
        token = _mint({"user_id": "u1"})
        response = TestClient(app).post(
            "/chat",
            headers={"Authorization": f"Bearer {token}"},
            json={"message": "How does Edit and Explore work?"},
        )

        assert response.status_code == 200
        events = _parse_sse(response.text)

        types = [e["type"] for e in events]
        # Two leading agent_state frames, the cache_hit frame, then tokens, done.
        assert types[0] == "agent_state"
        assert types[1] == "agent_state"
        assert types[2] == "cache_hit"
        assert types[-1] == "done"
        assert all(t == "token" for t in types[3:-1])

        cache_hit_frame = events[2]
        assert cache_hit_frame["similarity"] == 0.97

        tokens = [e["value"] for e in events if e["type"] == "token"]
        assert "".join(tokens) == cached
    finally:
        app.dependency_overrides.clear()


def test_streams_issue_collection_tool_events_end_to_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app.dependency_overrides[get_settings] = _test_settings
    confirmation = "I've filed your issue 'Search crashes' (ref issue-1)."
    monkeypatch.setattr(
        "robochat_api.streaming.bridge._default_qa_graph",
        _IssueGraph(confirmation, issue_id="issue-1"),
    )
    try:
        token = _mint({"user_id": "u1"})
        response = TestClient(app).post(
            "/chat",
            headers={"Authorization": f"Bearer {token}"},
            json={"message": "Search crashes when I open Study List"},
        )

        assert response.status_code == 200
        events = _parse_sse(response.text)
        types = [e["type"] for e in events]

        # Ordered SSE contract for the issue path: routing → thinking →
        # running_tool → tool_started → tool_result → token(s) → done.
        assert types[0] == "agent_state"  # retrieve/retrieving (pre-graph)
        routing = next(e for e in events if e.get("state") == "routing")
        assert routing["node"] == "supervisor"

        started_idx = types.index("tool_started")
        result_idx = types.index("tool_result")
        first_token_idx = types.index("token")
        assert started_idx < result_idx < first_token_idx
        assert types[-1] == "done"

        # running_tool agent_state precedes the tool_started frame.
        running = next(
            i for i, e in enumerate(events) if e.get("state") == "running_tool"
        )
        assert running < started_idx

        started = events[started_idx]
        assert started["tool"] == "file_issue"
        assert started["args"] == {"title": "Search crashes", "area": "Search"}

        result_frame = events[result_idx]
        assert result_frame["ok"] is True
        assert result_frame["summary"] == "Filed issue issue-1"

        tokens = [e["value"] for e in events if e["type"] == "token"]
        assert "".join(tokens) == confirmation
    finally:
        app.dependency_overrides.clear()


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
