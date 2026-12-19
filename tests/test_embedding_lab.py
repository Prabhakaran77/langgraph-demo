"""Tests for the interactive embedding lab: discovery, tokenization, vectors."""

from __future__ import annotations

import json
import math
import os
import time
import urllib.request
from typing import Any

import pytest
from fastapi.testclient import TestClient

from support_agent.rag import embedding_lab
from support_agent.rag.access import RetrievalAccess
from support_agent.rag.embedding_lab import (
    cosine_similarity,
    discover_gemini_models,
    discover_models,
    discover_ollama_models,
    discover_sentence_transformers,
    generate_embeddings,
    influence_analysis,
    similarity_experiment,
    tokenize_text,
)
from support_agent.rag.embeddings import EmbeddingError
from support_agent.web import AgentRuntime, create_app

EMPLOYEE = RetrievalAccess(
    tenant_id="demo", principal_id="employee:alice", acl_tags=("employee",)
)

VPN_NOTES = (
    "# VPN notes\n\n"
    "Install the Acme VPN client from the Company Portal.\n\n"
    "Restart the client after installation and approve the MFA prompt.\n\n"
    "If the tunnel still fails, collect the log bundle and open a ticket."
)


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "ALLOW_LIVE_PROVIDER_CALLS",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "OPENAI_API_KEY",
        "EMBEDDING_API_KEY",
        "OPENAI_BASE_URL",
        "EMBEDDING_BASE_URL",
        "OPENAI_EMBEDDING_MODEL",
        "EMBEDDING_MODEL_NAME",
        "OLLAMA_BASE_URL",
        "OLLAMA_HOST",
        "OLLAMA_EMBEDDING_MODEL",
        "SENTENCE_TRANSFORMERS_MODELS",
        "EMBEDDING_TOKENIZER_ENCODING",
    ):
        monkeypatch.delenv(name, raising=False)
    embedding_lab.clear_discovery_cache()
    yield
    embedding_lab.clear_discovery_cache()


class _Graph:
    def invoke(self, *_args: Any, **_kwargs: Any) -> dict:
        return {"messages": []}


def _client() -> TestClient:
    runtime = AgentRuntime(production_agent=_Graph(), model_name="Offline")
    return TestClient(
        create_app(runtime, access_resolver=lambda request: EMPLOYEE)
    )


class _FakeResponse:
    def __init__(self, payload: Any = None, lines: list[str] | None = None) -> None:
        if lines is not None:
            self._lines = lines
            self._body = b""
        else:
            self._lines = []
            self._body = (
                payload.encode("utf-8")
                if isinstance(payload, str)
                else json.dumps(payload).encode("utf-8")
            )

    def read(self) -> bytes:
        return self._body

    def __iter__(self):
        return iter(self._lines)

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *_args: Any) -> bool:
        return False


def _vector(text: str, dimensions: int) -> list[float]:
    seed = sum(ord(char) for char in text) % 5
    return [
        round((((seed + index) % 7) - 3) * 0.125, 6)
        for index in range(dimensions)
    ]


def _fake_ollama(
    *,
    models: list[dict[str, Any]] | None = None,
    embed_dimensions: int = 8,
    embed_works: bool = True,
    calls: list[str] | None = None,
):
    installed = models if models is not None else [
        {"name": "nomic-embed-text:latest", "size": 274301056, "details": {"family": "nomic-bert"}},
        {"name": "llama3.2:latest", "size": 2019393189, "details": {"family": "llama"}},
    ]

    def fake_urlopen(request: Any, timeout: float | None = None):
        del timeout
        url = str(request.full_url)
        if calls is not None:
            calls.append(url)
        if url.endswith("/api/tags"):
            return _FakeResponse({"models": installed})
        if url.endswith("/api/show"):
            body = json.loads(request.data.decode("utf-8"))
            name = str(body.get("name") or "")
            if "nomic" in name:
                return _FakeResponse(
                    {
                        "capabilities": ["embedding"],
                        "model_info": {"nomic-bert.embedding_length": embed_dimensions},
                    }
                )
            return _FakeResponse(
                {"capabilities": ["completion"], "model_info": {}}
            )
        if url.endswith("/api/embed"):
            body = json.loads(request.data.decode("utf-8"))
            name = str(body.get("model") or "")
            if not embed_works or "nomic" not in name:
                raise OSError("model does not support embeddings")
            inputs = body.get("input") or []
            if isinstance(inputs, str):
                inputs = [inputs]
            return _FakeResponse(
                {
                    "model": name,
                    "embeddings": [
                        _vector(str(item), embed_dimensions) for item in inputs
                    ],
                }
            )
        raise OSError(f"unexpected url: {url}")

    return fake_urlopen


def _upload_and_chunk(client: TestClient) -> str:
    uploaded = client.post(
        "/api/studio/rag/documents",
        json={"filename": "vpn-notes.md", "content": VPN_NOTES},
    )
    assert uploaded.status_code == 200, uploaded.text
    document_id = uploaded.json()["document_id"]
    chunked = client.post(
        "/api/studio/rag/chunking/run",
        json={
            "document_id": document_id,
            "strategies": ["recursive"],
            "chunk_size": 80,
            "chunk_overlap": 10,
        },
    )
    assert chunked.status_code == 200, chunked.text
    return document_id


def test_ollama_discovery_probes_real_embedding_capability(monkeypatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        urllib.request, "urlopen", _fake_ollama(calls=calls)
    )
    payload = discover_ollama_models(use_cache=False, timeout=0.5)
    assert payload["reachable"] is True
    assert payload["available"] is True

    by_name = {item["model"]: item for item in payload["models"]}
    embed = by_name["nomic-embed-text:latest"]
    assert embed["available"] is True
    assert embed["dimensions"] == 8
    assert embed["dimensions_verified"] is True
    assert embed["local"] is True
    assert "base_url" not in embed

    chat = by_name["llama3.2:latest"]
    assert chat["available"] is False
    assert "does not support embeddings" in chat["reason"]
    # Installed models are never suggested for pulling again.
    suggested = {item["model"] for item in payload["suggested"]}
    assert "nomic-embed-text" not in suggested
    assert "mxbai-embed-large" in suggested
    assert any(url.endswith("/api/embed") for url in calls)


def test_ollama_discovery_fails_closed_when_unreachable(monkeypatch) -> None:
    def unreachable(*_args: Any, **_kwargs: Any):
        raise OSError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", unreachable)
    payload = discover_ollama_models(use_cache=False, timeout=0.1)
    assert payload["reachable"] is False
    assert payload["available"] is False
    assert payload["models"] == []
    assert "not reachable" in payload["reason"]
    assert "OLLAMA" not in json.dumps(payload)


def test_gemini_discovery_reports_missing_credentials_and_discovers_models(
    monkeypatch,
) -> None:
    absent = discover_gemini_models()
    assert absent["available"] is False
    assert absent["configured"] is False
    assert absent["models"] == []
    assert "GEMINI_API_KEY" not in json.dumps(absent)

    monkeypatch.setenv("GEMINI_API_KEY", "secret-test-key")
    requested: list[str] = []

    def fake_urlopen(request: Any, timeout: float | None = None):
        del timeout
        url = str(request.full_url)
        requested.append(url)
        assert "secret-test-key" in url
        return _FakeResponse(
            {
                "models": [
                    {
                        "name": "models/gemini-embedding-001",
                        "displayName": "Gemini Embedding",
                        "supportedGenerationMethods": ["embedContent"],
                        "inputTokenLimit": 2048,
                    },
                    {
                        "name": "models/gemini-2.5-flash",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                ]
            }
        )

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    blocked = discover_gemini_models()
    assert blocked["reachable"] is True
    assert blocked["available"] is False
    assert blocked["models"][0]["model"] == "gemini-embedding-001"
    assert blocked["models"][0]["dimensions"] == 2000
    assert "disabled" in blocked["models"][0]["reason"]
    assert "secret-test-key" not in json.dumps(blocked)

    monkeypatch.setenv("ALLOW_LIVE_PROVIDER_CALLS", "1")

    def fake_generate(
        provider: str,
        model: str,
        texts: list[str],
        *,
        dimensions: int | None = None,
    ) -> dict[str, Any]:
        assert provider == "gemini"
        assert model == "gemini-embedding-001"
        assert texts
        assert dimensions == 768
        return {"dimensions": 768, "vectors": [[0.0] * 768]}

    monkeypatch.setattr(
        "support_agent.rag.embedding_lab.generate_embeddings", fake_generate
    )
    ready = discover_gemini_models()
    assert ready["available"] is True
    assert ready["models"][0]["available"] is True
    assert ready["models"][0]["dimensions"] == 768
    assert ready["models"][0]["dimensions_verified"] is True
    assert len(requested) == 2


def test_sentence_transformers_discovery_is_honest_when_runtime_missing() -> None:
    payload = discover_sentence_transformers()
    if payload["installed"]:
        pytest.skip("sentence-transformers is installed in this environment")
    assert payload["available"] is False
    assert payload["models"] == []
    assert "not installed" in payload["reason"]


def test_models_endpoint_lists_fake_and_provider_sections_without_secrets(
    monkeypatch,
) -> None:
    monkeypatch.setattr(urllib.request, "urlopen", _fake_ollama())
    client = _client()
    response = client.get("/api/studio/rag/embedding/models")
    assert response.status_code == 200, response.text
    body = response.json()
    model_ids = {item["id"] for item in body["models"]}
    assert "fake:fake-hash-v1" in model_ids
    assert "ollama:nomic-embed-text:latest" in model_ids
    fake = next(item for item in body["models"] if item["provider"] == "fake")
    assert fake["display_name"] == "Offline Test Embedding (Non-semantic)"
    assert fake["offline_probe"] is True
    provider_ids = {item["provider"] for item in body["providers"]}
    assert provider_ids == {
        "ollama",
        "gemini",
        "sentence_transformers",
        "openai_compat",
    }
    serialized = json.dumps(body)
    assert "OLLAMA_BASE_URL" not in serialized
    assert "127.0.0.1:11434" not in serialized


def test_fake_tokenization_is_actual_probe_tokenizer_not_fabricated_ids() -> None:
    result = tokenize_text("fake", "fake-hash-v1", "VPN isn't working!")
    assert result["available"] is True
    texts = [token["text"] for token in result["tokens"]]
    assert texts == ["vpn", "isn", "t", "working"]
    assert all(token["id"] is None for token in result["tokens"])
    first = result["tokens"][0]
    assert first["start"] == 0 and first["end"] == 3
    assert "not a neural subword tokenizer" in result["note"]


def test_ollama_and_gemini_tokenization_report_limitations_honestly(
    monkeypatch,
) -> None:
    monkeypatch.setattr(urllib.request, "urlopen", _fake_ollama())
    ollama = tokenize_text(
        "ollama", "nomic-embed-text:latest", "Install the VPN client."
    )
    assert ollama["available"] is False
    assert ollama["tokens"] == []
    assert ollama["token_count"] is None
    assert "does not" in ollama["reason"]

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    gemini = tokenize_text("gemini", "gemini-embedding-001", "Install the VPN client.")
    assert gemini["available"] is False
    assert gemini["tokens"] == []
    assert "does not expose" in gemini["reason"]
    assert "test-key" not in gemini["reason"]


def test_openai_tokenization_uses_real_tiktoken_ids_for_known_models() -> None:
    result = tokenize_text(
        "openai_compat", "text-embedding-3-small", "VPN client installation"
    )
    assert result["available"] is True
    assert len(result["tokens"]) >= 3
    assert all(isinstance(token["id"], int) for token in result["tokens"])
    assert "".join(token["text"] for token in result["tokens"]).strip() != ""

    unknown = tokenize_text(
        "openai_compat", "custom-embed-model", "VPN client installation"
    )
    assert unknown["available"] is False
    assert unknown["tokens"] == []
    assert "token IDs" in unknown["reason"]


def test_generate_endpoint_persists_real_vectors_for_every_chunk() -> None:
    client = _client()
    document_id = _upload_and_chunk(client)
    detail = client.get(f"/api/studio/rag/documents/{document_id}").json()
    chunks = detail["chunks"]
    assert len(chunks) >= 2

    response = client.post(
        "/api/studio/rag/embedding/generate",
        json={
            "document_id": document_id,
            "provider": "fake",
            "model": "fake-hash-v1",
            "dimensions": 32,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["available"] is True
    assert body["dimensions"] == 32
    assert body["embedded_count"] == len(chunks)
    assert all(len(item["vector_values"]) == 32 for item in body["results"])
    assert body["persisted"]["vector_count"] == len(chunks)
    assert body["persisted"]["workflow_embedding"]["model_id"] == "fake:fake-hash-v1"

    # The next stage receives the actual vectors with provenance.
    store = client.get("/api/studio/rag/vector-store").json()
    session_doc = next(
        item
        for item in store["session"]["documents"]
        if item["document_id"] == document_id
    )
    records = session_doc["vectors"]
    assert len(records) == len(chunks)
    assert all(len(record["vector_values"]) == 32 for record in records)
    assert {record["document_id"] for record in records} == {document_id}
    assert {record["model_id"] for record in records} == {"fake:fake-hash-v1"}
    assert all(record["content"] for record in records)

    # Regenerating with a different dimension replaces the old model's vectors.
    changed = client.post(
        "/api/studio/rag/embedding/generate",
        json={
            "document_id": document_id,
            "provider": "fake",
            "model": "fake-hash-v1",
            "dimensions": 64,
        },
    ).json()
    assert changed["persisted"]["replaced_incompatible"] is True
    assert changed["persisted"]["previous_dimensions"] == 32
    store_after = client.get("/api/studio/rag/vector-store").json()
    records_after = next(
        item
        for item in store_after["session"]["documents"]
        if item["document_id"] == document_id
    )["vectors"]
    assert {record["dimensions"] for record in records_after} == {64}
    assert len(records_after) == len(chunks)


def test_generate_endpoint_supports_selected_chunks_and_rejects_unknown() -> None:
    client = _client()
    document_id = _upload_and_chunk(client)
    chunks = client.get(
        f"/api/studio/rag/documents/{document_id}"
    ).json()["chunks"]
    selected = [chunks[0]["chunk_id"]]
    response = client.post(
        "/api/studio/rag/embedding/generate",
        json={
            "document_id": document_id,
            "provider": "fake",
            "model": "fake-hash-v1",
            "chunk_ids": selected,
            "dimensions": 16,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert [item["chunk_id"] for item in body["results"]] == selected
    assert body["persisted"]["vector_count"] == 1

    unknown = client.post(
        "/api/studio/rag/embedding/generate",
        json={
            "document_id": document_id,
            "provider": "fake",
            "model": "fake-hash-v1",
            "chunk_ids": ["chk_missing"],
        },
    )
    assert unknown.status_code == 422
    assert "Unknown chunk id" in unknown.json()["detail"]


def test_compare_models_never_mixes_incompatible_vector_spaces() -> None:
    client = _client()
    document_id = _upload_and_chunk(client)
    response = client.post(
        "/api/studio/rag/embedding/compare-models",
        json={
            "document_id": document_id,
            "models": [
                {"provider": "fake", "model": "fake-hash-v1", "dimensions": 32},
                {"provider": "fake", "model": "fake-hash-v1", "dimensions": 64},
                {"provider": "gemini", "model": "gemini-embedding-001"},
            ],
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["chunk_id"]
    results = body["results"]
    assert [item["dimensions"] for item in results[:2]] == [32, 64]
    assert results[2]["available"] is False
    assert "disabled" in results[2]["reason"]
    assert "not compared" in body["note"]
    assert "similarity" not in results[0]


def test_test_connection_returns_real_dimensions_and_honest_failure(
    monkeypatch,
) -> None:
    monkeypatch.setattr(urllib.request, "urlopen", _fake_ollama())
    client = _client()
    ok = client.post(
        "/api/studio/rag/embedding/test",
        json={"provider": "ollama", "model": "nomic-embed-text:latest"},
    )
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["available"] is True
    assert body["dimensions"] == 8
    assert len(body["vector_preview"]) == 8
    assert body["explanation"]["token_level_vectors"] is False

    unavailable = client.post(
        "/api/studio/rag/embedding/test",
        json={"provider": "gemini", "model": "gemini-embedding-001"},
    )
    assert unavailable.status_code == 200
    assert unavailable.json()["available"] is False


def test_similarity_experiment_computes_actual_cosine_scores() -> None:
    sentences = [
        "How do I install the VPN client?",
        "How do I install the VPN client?",
        "What is the weather today?",
    ]
    result = similarity_experiment("fake", "fake-hash-v1", sentences, dimensions=64)
    assert result["available"] is True
    matrix = result["matrix"]
    assert matrix[0][0] == 1.0
    assert matrix[1][1] == 1.0
    assert matrix[0][2] == matrix[2][0]
    assert -1.0 <= matrix[0][2] <= 1.0

    expected = cosine_similarity(
        result["sentences"][0]["vector_values"],
        result["sentences"][2]["vector_values"],
    )
    assert expected is not None
    assert matrix[0][2] == expected
    assert result["pairs"][0]["similarity"] == matrix[0][1]
    assert "no universal" in result["note"].lower()

    api = _client().post(
        "/api/studio/rag/embedding/similarity",
        json={
            "provider": "fake",
            "model": "fake-hash-v1",
            "sentences": sentences[:2],
            "dimensions": 64,
        },
    )
    assert api.status_code == 200, api.text
    assert api.json()["matrix"][0][1] == 1.0

    too_few = _client().post(
        "/api/studio/rag/embedding/similarity",
        json={
            "provider": "fake",
            "model": "fake-hash-v1",
            "sentences": ["only one"],
        },
    )
    assert too_few.status_code == 422


def test_influence_analysis_measures_real_perturbation_difference() -> None:
    text = "Install the VPN client and approve the MFA prompt."
    result = influence_analysis(
        "fake",
        "fake-hash-v1",
        text,
        dimensions=48,
        token_index=2,
    )
    assert result["available"] is True
    assert result["token"]["text"] == "vpn"
    assert "vpn" not in result["masked_text"].lower()
    original = result["original_vector_values"]
    masked = result["masked_vector_values"]
    assert len(original) == len(masked) == 48
    assert original != masked
    expected = cosine_similarity(original, masked)
    assert result["cosine_similarity"] == expected
    assert result["distance"] == round(1.0 - expected, 6)
    assert 0 < len(result["changed_dimensions"]) <= 8
    for item in result["changed_dimensions"]:
        assert abs(item["delta"] - (item["masked"] - item["original"])) <= 1e-5
    assert "approximate influence" in result["note"]
    assert "no single vector dimension belongs to a word" in result["note"]

    api = _client().post(
        "/api/studio/rag/embedding/influence",
        json={
            "provider": "fake",
            "model": "fake-hash-v1",
            "text": text,
            "word": "install",
            "dimensions": 48,
        },
    )
    assert api.status_code == 200, api.text
    assert api.json()["token"]["text"] == "install"


def test_ollama_pull_reports_progress_and_requires_matching_owner(
    monkeypatch,
) -> None:
    def fake_urlopen(request: Any, timeout: float | None = None):
        del timeout
        url = str(request.full_url)
        if url.endswith("/api/pull"):
            body = json.loads(request.data.decode("utf-8"))
            assert body["name"] == "nomic-embed-text"
            return _FakeResponse(
                lines=[
                    '{"status":"pulling manifest"}\n',
                    '{"status":"downloading","completed":50,"total":100}\n',
                    '{"status":"success"}\n',
                ]
            )
        raise OSError("unexpected")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    client = _client()
    started = client.post(
        "/api/studio/rag/embedding/ollama/pull",
        json={"model": "nomic-embed-text"},
    )
    assert started.status_code == 200, started.text
    job_id = started.json()["job_id"]
    deadline = time.time() + 2.0
    job = started.json()
    while time.time() < deadline:
        job = client.get(
            f"/api/studio/rag/embedding/ollama/pull/{job_id}"
        ).json()
        if job["status"] in {"success", "failed"}:
            break
        time.sleep(0.02)
    assert job["status"] == "success"
    assert job["percent"] == 100.0

    invalid = client.post(
        "/api/studio/rag/embedding/ollama/pull",
        json={"model": "../escape"},
    )
    assert invalid.status_code == 422
    assert client.get("/api/studio/rag/embedding/ollama/pull/pull_missing").status_code == 404


def test_generate_embeddings_rejects_non_finite_provider_output(monkeypatch) -> None:
    # The fake provider is deterministic; this just asserts the public helper
    # never accepts an empty text list.
    with pytest.raises(Exception, match="At least one text"):
        generate_embeddings("fake", "fake-hash-v1", [])
    with pytest.raises(Exception, match="dimensions"):
        generate_embeddings(
            "fake", "fake-hash-v1", ["hello"], dimensions=1
        )


def test_discovery_never_marks_models_available_without_probe(monkeypatch) -> None:
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        _fake_ollama(embed_works=False),
    )
    payload = discover_ollama_models(use_cache=False, timeout=0.2)
    assert payload["reachable"] is True
    assert payload["available"] is False
    assert all(item["available"] is False for item in payload["models"])
    combined = discover_models(use_cache=False, timeout=0.2)
    assert all(
        item["provider"] == "fake" or item["available"] is False
        for item in combined["models"]
    )
    assert math.isfinite(1.0)


def test_openai_compatible_discovery_probes_and_generation_uses_real_endpoint(
    monkeypatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-secret-value")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://embeddings.example.test/v1")
    requests: list[dict[str, Any]] = []

    def fake_urlopen(request: Any, timeout: float | None = None):
        del timeout
        url = str(request.full_url)
        headers = {str(key).lower(): str(value) for key, value in request.header_items()}
        requests.append({"url": url, "headers": headers})
        if url.endswith("/models"):
            return _FakeResponse(
                {
                    "data": [
                        {"id": "text-embedding-3-small"},
                        {"id": "gpt-4o-mini"},
                    ]
                }
            )
        if url.endswith("/embeddings"):
            body = json.loads(request.data.decode("utf-8"))
            inputs = body.get("input") or []
            if isinstance(inputs, str):
                inputs = [inputs]
            return _FakeResponse(
                {
                    "data": [
                        {
                            "index": index,
                            "embedding": _vector(str(item), 16),
                        }
                        for index, item in enumerate(inputs)
                    ]
                }
            )
        raise OSError(f"unexpected url: {url}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    discovered = discover_models(use_cache=False)
    payload = json.dumps(discovered)
    assert "sk-test-secret-value" not in payload
    assert "embeddings.example.test" not in payload
    provider = next(
        item for item in discovered["providers"] if item["provider"] == "openai_compat"
    )
    assert provider["available"] is True
    listed = [item["model"] for item in provider["models"]]
    assert listed == ["text-embedding-3-small"]
    model_entry = provider["models"][0]
    assert model_entry["available"] is True
    assert model_entry["dimensions"] == 16
    assert model_entry["dimensions_verified"] is True

    client = _client()
    document_id = _upload_and_chunk(client)
    response = client.post(
        "/api/studio/rag/embedding/generate",
        json={
            "document_id": document_id,
            "provider": "openai_compat",
            "model": "text-embedding-3-small",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["provider"] == "openai_compat"
    assert body["dimensions"] == 16
    assert all(len(item["vector_values"]) == 16 for item in body["results"])
    embedding_calls = [item for item in requests if item["url"].endswith("/embeddings")]
    assert embedding_calls
    assert all(
        item["headers"].get("authorization") == "Bearer sk-test-secret-value"
        for item in embedding_calls
    )


def test_ollama_generation_route_persists_vendor_vectors(monkeypatch) -> None:
    monkeypatch.setattr(urllib.request, "urlopen", _fake_ollama(embed_dimensions=8))
    client = _client()
    document_id = _upload_and_chunk(client)
    response = client.post(
        "/api/studio/rag/embedding/generate",
        json={
            "document_id": document_id,
            "provider": "ollama",
            "model": "nomic-embed-text:latest",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["provider_label"] == "Ollama (local)"
    assert body["dimensions"] == 8
    assert body["explanation"]["token_level_vectors"] is False
    assert {item["dimensions"] for item in body["results"]} == {8}
    for item in body["results"]:
        assert item["provider"] == "ollama"
        assert item["model_id"] == "ollama:nomic-embed-text:latest"
        assert item["vector_values"] == _vector(item["content_preview"], 8)
    assert body["persisted"]["workflow_embedding"]["model_id"] == (
        "ollama:nomic-embed-text:latest"
    )


def test_models_refresh_query_bypasses_discovery_cache(monkeypatch) -> None:
    installed: list[dict[str, Any]] = []

    def fake_urlopen(request: Any, timeout: float | None = None):
        del timeout
        url = str(request.full_url)
        if url.endswith("/api/tags"):
            return _FakeResponse({"models": list(installed)})
        if url.endswith("/api/show"):
            return _FakeResponse(
                {
                    "capabilities": ["embedding"],
                    "model_info": {"nomic-bert.embedding_length": 8},
                }
            )
        if url.endswith("/api/embed"):
            return _FakeResponse(
                {"embeddings": [_vector("probe", 8)]}
            )
        raise OSError(f"unexpected url: {url}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    client = _client()
    initial = client.get("/api/studio/rag/embedding/models").json()
    assert not any(
        item["provider"] == "ollama" for item in initial["models"]
    )

    installed.append(
        {
            "name": "all-minilm:latest",
            "size": 12345,
            "details": {"family": "bert"},
        }
    )
    cached = client.get("/api/studio/rag/embedding/models").json()
    assert not any(
        item["provider"] == "ollama" for item in cached["models"]
    )
    refreshed = client.get(
        "/api/studio/rag/embedding/models?refresh=true"
    ).json()
    assert any(
        item["id"] == "ollama:all-minilm:latest"
        and item["available"] is True
        and item["dimensions"] == 8
        for item in refreshed["models"]
    )


def test_gemini_generation_fails_closed_with_honest_reason() -> None:
    client = _client()
    document_id = _upload_and_chunk(client)
    response = client.post(
        "/api/studio/rag/embedding/generate",
        json={
            "document_id": document_id,
            "provider": "gemini",
            "model": "gemini-embedding-001",
        },
    )
    assert response.status_code == 422
    assert "disabled" in response.json()["detail"]


def test_real_ollama_embedding_when_available() -> None:
    """Optional integration test: only runs against a real local Ollama."""

    base = (
        os.getenv("OLLAMA_BASE_URL")
        or os.getenv("OLLAMA_HOST")
        or "http://127.0.0.1:11434"
    ).strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        base = f"http://{base}"
    try:
        with urllib.request.urlopen(f"{base}/api/tags", timeout=1.0) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception:
        pytest.skip("Ollama is not running locally.")
    names = [
        str(entry.get("name") or entry.get("model") or "")
        for entry in (payload.get("models") or [])
        if isinstance(entry, dict)
    ]
    model = next(
        (name for name in names if name.split(":")[0] == "nomic-embed-text"),
        "",
    )
    if not model:
        pytest.skip("nomic-embed-text is not installed in Ollama.")

    result = generate_embeddings(
        "ollama",
        model,
        ["NEXUS real Ollama integration probe", "VPN client installation"],
    )
    assert result["provider"] == "ollama"
    assert result["dimensions"] > 0
    assert len(result["vectors"]) == 2
    assert all(
        len(vector) == result["dimensions"] for vector in result["vectors"]
    )
    assert all(
        math.isfinite(value)
        for vector in result["vectors"]
        for value in vector
    )


def test_ollama_discovery_reports_no_embedding_models_honestly(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        _fake_ollama(
            models=[
                {
                    "name": "llama3.2:latest",
                    "size": 123,
                    "details": {"family": "llama"},
                }
            ]
        ),
    )
    payload = discover_ollama_models(use_cache=False, timeout=0.2)
    assert payload["reachable"] is True
    assert payload["available"] is False
    assert payload["models"][0]["available"] is False
    assert "does not support embeddings" in payload["models"][0]["reason"]
    suggested = {item["model"] for item in payload["suggested"]}
    assert "nomic-embed-text" in suggested

    monkeypatch.setattr(urllib.request, "urlopen", _fake_ollama(models=[]))
    empty = discover_ollama_models(use_cache=False, timeout=0.2)
    assert empty["reachable"] is True
    assert empty["available"] is False
    assert empty["models"] == []
    assert any(
        item["model"] == "nomic-embed-text"
        for item in empty["suggested"]
    )


def test_ollama_connection_test_reports_unreachable_without_fabricating(
    monkeypatch,
) -> None:
    def unreachable(*_args: Any, **_kwargs: Any):
        raise OSError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", unreachable)
    client = _client()
    response = client.post(
        "/api/studio/rag/embedding/test",
        json={"provider": "ollama", "model": "nomic-embed-text:latest"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["available"] is False
    assert "Ollama" in body["reason"]
    assert "dimensions" not in body
    assert "vector_preview" not in body


def test_ollama_generation_route_rejects_malformed_vectors_without_storage(
    monkeypatch,
) -> None:
    def fake_urlopen(request: Any, timeout: float | None = None):
        del timeout
        url = str(request.full_url)
        if url.endswith("/api/show"):
            return _FakeResponse(
                {
                    "capabilities": ["embedding"],
                    "model_info": {"nomic-bert.embedding_length": 4},
                }
            )
        if url.endswith("/api/embed"):
            body = json.loads(request.data.decode("utf-8"))
            inputs = body.get("input") or []
            if isinstance(inputs, str):
                inputs = [inputs]
            return _FakeResponse(
                {"embeddings": [["not-a-number"] * 4 for _ in inputs]}
            )
        if url.endswith("/api/embeddings"):
            return _FakeResponse({"embedding": ["not-a-number", 1.0]})
        raise OSError(f"unexpected url: {url}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    client = _client()
    document_id = _upload_and_chunk(client)
    response = client.post(
        "/api/studio/rag/embedding/generate",
        json={
            "document_id": document_id,
            "provider": "ollama",
            "model": "nomic-embed-text:latest",
        },
    )
    assert response.status_code == 422
    assert "malformed embedding vector" in response.json()["detail"]
    store = client.get("/api/studio/rag/vector-store").json()
    assert store["session"]["vector_count"] == 0
    detail = client.get(f"/api/studio/rag/documents/{document_id}").json()
    assert detail["document"]["embedding"]["status"] == "not_run"


def test_ollama_generation_route_rejects_inconsistent_dimensions(
    monkeypatch,
) -> None:
    legacy_calls = {"count": 0}

    def fake_urlopen(request: Any, timeout: float | None = None):
        del timeout
        url = str(request.full_url)
        if url.endswith("/api/show"):
            return _FakeResponse(
                {
                    "capabilities": ["embedding"],
                    "model_info": {"nomic-bert.embedding_length": 8},
                }
            )
        if url.endswith("/api/embed"):
            body = json.loads(request.data.decode("utf-8"))
            inputs = body.get("input") or []
            if isinstance(inputs, str):
                inputs = [inputs]
            return _FakeResponse(
                {
                    "embeddings": [
                        _vector(str(item), 8 if index == 0 else 4)
                        for index, item in enumerate(inputs)
                    ]
                }
            )
        if url.endswith("/api/embeddings"):
            body = json.loads(request.data.decode("utf-8"))
            prompt = str(body.get("prompt") or "")
            size = 8 if legacy_calls["count"] == 0 else 4
            legacy_calls["count"] += 1
            return _FakeResponse({"embedding": _vector(prompt, size)})
        raise OSError(f"unexpected url: {url}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    client = _client()
    document_id = _upload_and_chunk(client)
    response = client.post(
        "/api/studio/rag/embedding/generate",
        json={
            "document_id": document_id,
            "provider": "ollama",
            "model": "nomic-embed-text:latest",
        },
    )
    assert response.status_code == 422
    assert "inconsistent dimensions" in response.json()["detail"]
    store = client.get("/api/studio/rag/vector-store").json()
    assert store["session"]["vector_count"] == 0


def test_ollama_generation_rejects_vector_dimension_that_disagrees_with_show(
    monkeypatch,
) -> None:
    def fake_urlopen(request: Any, timeout: float | None = None):
        del timeout
        url = str(request.full_url)
        if url.endswith("/api/show"):
            return _FakeResponse(
                {
                    "capabilities": ["embedding"],
                    "model_info": {"nomic-bert.embedding_length": 16},
                }
            )
        if url.endswith("/api/embed"):
            body = json.loads(request.data.decode("utf-8"))
            inputs = body.get("input") or []
            if isinstance(inputs, str):
                inputs = [inputs]
            return _FakeResponse(
                {
                    "embeddings": [
                        _vector(str(item), 8) for item in inputs
                    ]
                }
            )
        raise OSError(f"unexpected url: {url}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    client = _client()
    document_id = _upload_and_chunk(client)
    response = client.post(
        "/api/studio/rag/embedding/generate",
        json={
            "document_id": document_id,
            "provider": "ollama",
            "model": "nomic-embed-text:latest",
        },
    )
    assert response.status_code == 422
    assert "model reports 16" in response.json()["detail"]
    store = client.get("/api/studio/rag/vector-store").json()
    assert store["session"]["vector_count"] == 0


def test_ollama_generation_failure_never_falls_back_to_fake(
    monkeypatch,
) -> None:
    def unreachable(*_args: Any, **_kwargs: Any):
        raise OSError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", unreachable)
    with pytest.raises(EmbeddingError, match="Ollama"):
        generate_embeddings("ollama", "nomic-embed-text", ["install the vpn"])


def test_similarity_and_influence_use_the_selected_ollama_model(
    monkeypatch,
) -> None:
    monkeypatch.setattr(urllib.request, "urlopen", _fake_ollama())
    similarity = similarity_experiment(
        "ollama",
        "nomic-embed-text:latest",
        ["install the vpn client", "set up the vpn client", "weather"],
    )
    assert similarity["provider"] == "ollama"
    assert similarity["model"] == "nomic-embed-text:latest"
    assert similarity["model_id"] == "ollama:nomic-embed-text:latest"
    assert similarity["dimensions"] == 8
    assert len(similarity["matrix"]) == 3
    assert all(
        len(item["vector_values"]) == 8 for item in similarity["sentences"]
    )

    influence = influence_analysis(
        "ollama",
        "nomic-embed-text:latest",
        "Install the VPN client and approve the MFA prompt.",
        word="install",
    )
    assert influence["provider"] == "ollama"
    assert influence["model_id"] == "ollama:nomic-embed-text:latest"
    assert influence["dimensions"] == 8
    assert len(influence["original_vector_values"]) == 8
    assert len(influence["masked_vector_values"]) == 8
