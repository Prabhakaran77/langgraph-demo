"""HTTP access-context and session-binding tests."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from support_agent.web import AgentRuntime, create_app
from tests.conftest import TEST_ACCESS, TEST_ADMIN_ACCESS


def _client(
    *,
    access_context: Any = None,
    access_resolver: Any = None,
) -> TestClient:
    runtime = AgentRuntime(
        production_agent=object(),
        model_name="Scripted Gemini",
        access_context=access_context,
    )
    return TestClient(
        create_app(runtime, access_resolver=access_resolver)
    )


def test_web_fails_closed_without_an_access_context() -> None:
    client = _client()

    session = client.post("/api/session", json={})
    chat = client.post(
        "/api/chat", json={"session_id": "s1", "message": "install VPN"}
    )

    assert session.status_code == 401
    assert chat.status_code == 401
    assert client.get("/api/health").status_code == 200


def test_web_uses_an_explicit_local_access_context() -> None:
    client = _client(access_context=TEST_ACCESS)

    response = client.post("/api/session", json={})

    assert response.status_code == 200
    assert response.json()["session_id"]


def test_web_session_is_bound_to_the_resolved_access_context() -> None:
    current = {"access": TEST_ACCESS}

    def resolver(request):
        return current["access"]

    client = _client(access_resolver=resolver)
    created = client.post("/api/session", json={})
    assert created.status_code == 200
    session_id = created.json()["session_id"]

    current["access"] = TEST_ADMIN_ACCESS
    reuse = client.post("/api/session", json={"session_id": session_id})
    chat = client.post(
        "/api/chat",
        json={"session_id": session_id, "message": "show admin runbook"},
    )

    assert reuse.status_code == 403
    assert chat.status_code == 403
    assert "session" in reuse.json()["detail"].casefold()


def test_web_delete_session_requires_the_same_access_context() -> None:
    current = {"access": TEST_ACCESS}

    def resolver(request):
        return current["access"]

    client = _client(access_resolver=resolver)
    session_id = client.post("/api/session", json={}).json()["session_id"]

    current["access"] = TEST_ADMIN_ACCESS
    denied = client.delete(f"/api/session/{session_id}")

    assert denied.status_code == 403
    assert denied.json()["detail"]
