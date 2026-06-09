"""End-to-end seam test for the screenshot-attachment slice.

The AC's primary assertion: an uploaded file lands in object storage and its
reference is attached to the persisted issue. We drive the real ``POST /uploads``
endpoint (FastAPI ``TestClient``) against a shared in-memory blob store, then
drive an issue-filing turn through the compiled graph carrying the returned key
and read the persisted ``IssueRecord`` back from the CRM. A rejection case
(disallowed content-type) covers the validation path.
"""

from __future__ import annotations

import asyncio

import jwt
import pytest
from fastapi.testclient import TestClient

from robochat_api.blobs.memory import InMemoryBlobStore
from robochat_api.config import Settings, get_settings
from robochat_api.crm.memory import InMemoryCRMAdapter
from robochat_api.graph.nodes import DefaultDeps
from robochat_api.graph.qa import build_qa_graph
from robochat_api.llm.classifier import StubClassifier
from robochat_api.llm.provider import (
    FakeProvider,
    FakeToolCallingProvider,
    ProposedToolCall,
    ToolCallingTurn,
)
from robochat_api.llm.router import StubIntentRouter
from robochat_api.main import app
from robochat_api.rag.cache import StubSemanticCache
from robochat_api.graph.state import Scope, UseCase
from robochat_api.uploads import get_blob_store

TEST_SECRET = "test-secret"


def _test_settings() -> Settings:
    return Settings(jwt_secret=TEST_SECRET, blob_backend="memory")


def _mint(claims: dict[str, object], secret: str = TEST_SECRET) -> str:
    return jwt.encode(claims, secret, algorithm="HS256")


@pytest.fixture
def store() -> InMemoryBlobStore:
    return InMemoryBlobStore()


@pytest.fixture
def client(store: InMemoryBlobStore) -> TestClient:
    app.dependency_overrides[get_settings] = _test_settings
    app.dependency_overrides[get_blob_store] = lambda: store
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_upload_lands_in_storage_and_reference_attaches_to_issue(
    client: TestClient, store: InMemoryBlobStore
) -> None:
    token = _mint({"user_id": "u1"})

    # 1. Upload an image: 200, a key comes back, and the object exists.
    response = client.post(
        "/uploads",
        headers={"Authorization": f"Bearer {token}"},
        files={"files": ("bug.png", b"fake-png-bytes", "image/png")},
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body["files"]) == 1
    key = body["files"][0]["key"]
    assert body["files"][0]["filename"] == "bug.png"
    assert body["files"][0]["contentType"] == "image/png"
    assert store.exists(key)

    # 2. File an issue carrying that key and confirm it lands on the record.
    crm = InMemoryCRMAdapter()
    tool_provider = FakeToolCallingProvider(
        [
            ToolCallingTurn(
                tool_calls=[
                    ProposedToolCall(
                        name="file_issue",
                        arguments={
                            "title": "Search crashes",
                            "description": "Crashes when opening Search.",
                            "area": "Search",
                        },
                    )
                ]
            )
        ]
    )
    deps = DefaultDeps(
        retriever=_NullRetriever(),
        provider=FakeProvider(["unused"]),
        classifier=StubClassifier(Scope.IN_SCOPE),
        cache=StubSemanticCache(hit=None),
        router=StubIntentRouter(UseCase.ISSUE_COLLECTION),
        tool_provider=tool_provider,
        crm=crm,
    )
    graph = build_qa_graph(deps)

    async def _run() -> tuple[dict[str, object], str]:
        result = await graph.ainvoke(
            {
                "question": "Search crashes when I open it",
                "user_id": "u1",
                "screenshot_keys": [key],
            }
        )
        answer = "".join([piece async for piece in result["answer_stream"]])
        return result, answer

    result, answer = asyncio.run(_run())

    invocation = result["tool_invocations"][0]
    issue_id = (invocation.summary or "").removeprefix("Filed issue ").strip()

    async def _read():
        return await crm.read_issue(issue_id)

    stored = asyncio.run(_read())
    assert stored is not None
    assert stored.screenshot_keys == [key]
    # The confirmation acknowledges the attachment.
    assert "1 screenshot attached" in answer


def test_disallowed_content_type_is_rejected(client: TestClient) -> None:
    token = _mint({"user_id": "u1"})
    response = client.post(
        "/uploads",
        headers={"Authorization": f"Bearer {token}"},
        files={"files": ("notes.txt", b"plain text", "text/plain")},
    )
    assert response.status_code == 400


def test_upload_requires_auth(client: TestClient) -> None:
    response = client.post(
        "/uploads",
        files={"files": ("bug.png", b"fake-png-bytes", "image/png")},
    )
    assert response.status_code == 401


class _NullRetriever:
    """A retriever that is never called on the issue-collection path."""

    async def search(self, query: str, *, top_k: int | None = None) -> list:
        return []
