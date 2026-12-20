"""Agent-owned knowledge base: isolation, persistence, and retrieval tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient
from langchain_core.embeddings import Embeddings

from support_agent.agent_kb import AgentKbScope
from support_agent.rag.access import DocumentAccess, RetrievalAccess
from support_agent.rag.agent_kb import AgentKnowledgeRetriever, CompositeRetriever
from support_agent.rag.models import RetrievalHit, RetrievalResult
from support_agent.rag.tool import build_runtime_kb_tool
from support_agent.studio.errors import StudioNotFoundError, StudioRequestError
from support_agent.studio.rag_lab import StudioRagLab, UploadStore
from support_agent.web import AgentRuntime, create_app

EMPLOYEE = RetrievalAccess(
    tenant_id="demo", principal_id="employee:alice", acl_tags=("employee",)
)
OTHER = RetrievalAccess(
    tenant_id="demo", principal_id="employee:bob", acl_tags=("employee",)
)
FOREIGN = RetrievalAccess(
    tenant_id="other", principal_id="employee:mallory", acl_tags=("employee",)
)

NOTES = (
    "# VPN notes\n\n"
    "Install the Acme VPN client from the Company Portal.\n\n"
    "The magic reset code is ZX-42.\n"
)


class HashEmbeddings(Embeddings):
    """Deterministic small embeddings for offline FAISS tests."""

    def __init__(self, dimensions: int = 16) -> None:
        self.dimensions = dimensions

    def _vector(self, text: str) -> List[float]:
        vector = [0.0] * self.dimensions
        for index, character in enumerate(str(text)):
            vector[index % self.dimensions] += (ord(character) % 31) / 31.0
        norm = sum(value * value for value in vector) ** 0.5 or 1.0
        return [round(value / norm, 6) for value in vector]

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> List[float]:
        return self._vector(text)


def _scope(tmp_path: Path) -> AgentKbScope:
    return AgentKbScope(directory=tmp_path / "agent_kb")


def _record(
    content: str,
    *,
    chunk_id: str = "chk-agent-1",
    document_id: str = "agent-doc-1",
    tenant: str = "demo",
    tags: tuple = ("employee",),
) -> Dict[str, Any]:
    return {
        "chunk_id": chunk_id,
        "content": content,
        "metadata": {
            "document_id": document_id,
            "chunk_id": chunk_id,
            "tenant_id": tenant,
            "acl_tags": list(tags),
            "metadata_schema_version": 1,
            "title": "Agent notes",
            "source": "notes.md",
            "section": "Document",
            "page": 1,
            "version": "1",
        },
    }


def test_agent_scope_never_shares_rag_studio_storage(tmp_path: Path) -> None:
    scope = _scope(tmp_path)
    studio = StudioRagLab(uploads=UploadStore())

    agent_document = scope.upload(EMPLOYEE, filename="agent-notes.md", content=NOTES)
    assert scope.lab.uploads.list_for_access(EMPLOYEE.fingerprint())
    assert studio.uploads.list_for_access(EMPLOYEE.fingerprint()) == []

    studio.upload_document(EMPLOYEE, filename="studio-notes.md", content=NOTES)
    agent_ids = {
        item.document_id for item in scope.lab.uploads.list_for_access(EMPLOYEE.fingerprint())
    }
    studio_ids = {
        item.document_id for item in studio.uploads.list_for_access(EMPLOYEE.fingerprint())
    }
    assert agent_document["document_id"] in agent_ids
    assert agent_ids.isdisjoint(studio_ids)
    assert scope.summary()["isolated_from_rag_studio"] is True


def test_agent_scope_restores_after_restart_and_stays_caller_scoped(
    tmp_path: Path,
) -> None:
    first = _scope(tmp_path)
    uploaded = first.upload(EMPLOYEE, filename="agent-notes.md", content=NOTES)
    assert first.list_documents(OTHER) == []

    second = _scope(tmp_path)
    assert second.restore() == 1
    documents = second.list_documents(EMPLOYEE)
    assert [item["document_id"] for item in documents] == [uploaded["document_id"]]
    assert second.list_documents(OTHER) == []
    assert second.summary()["chunk_count"] >= 1


def test_agent_scope_delete_requires_confirmation_and_ownership(
    tmp_path: Path,
) -> None:
    scope = _scope(tmp_path)
    uploaded = scope.upload(EMPLOYEE, filename="agent-notes.md", content=NOTES)

    with pytest.raises(StudioRequestError):
        scope.delete_document(EMPLOYEE, uploaded["document_id"])
    with pytest.raises(StudioNotFoundError):
        scope.delete_document(OTHER, uploaded["document_id"], confirm=True)

    removed = scope.delete_document(
        EMPLOYEE, uploaded["document_id"], confirm=True
    )
    assert removed["deleted"] is True
    assert scope.list_documents(EMPLOYEE) == []


def test_agent_retriever_returns_only_authorized_agent_chunks() -> None:
    retriever = AgentKnowledgeRetriever(
        lambda: [
            _record("The magic reset code is ZX-42."),
            _record(
                "Foreign tenant secret.",
                chunk_id="chk-foreign",
                document_id="agent-doc-foreign",
                tenant="other",
            ),
        ],
        HashEmbeddings(),
    )
    result = retriever.search("magic reset code", access=EMPLOYEE, k=2)
    assert result.backend == "agent_kb"
    assert result.hits
    assert all(hit.document_access.tenant_id == "demo" for hit in result.hits)
    assert "chk-foreign" not in {hit.chunk_id for hit in result.hits}
    assert result.denied_count >= 1
    assert retriever.summary()["total_vectors"] == 2


class _StaticRetriever:
    backend = "static"

    def __init__(self, hit: RetrievalHit) -> None:
        self.hit = hit
        self.last_backend = self.backend

    def search(
        self, query: str, *, access: RetrievalAccess, k: int = 4
    ) -> RetrievalResult:
        return RetrievalResult(
            hits=(self.hit,),
            backend=self.backend,
            requested_k=k,
            candidate_count=1,
            denied_count=0,
            access_fingerprint=access.fingerprint(),
        )


def _hit(chunk_id: str, content: str) -> RetrievalHit:
    return RetrievalHit(
        chunk_id=chunk_id,
        document_id=f"doc-{chunk_id}",
        title="Doc",
        version="1",
        content=content,
        document_access=DocumentAccess("demo", ("employee",)),
        backend="static",
        rank=1,
    )


def test_composite_retriever_fuses_corpus_and_agent_sources() -> None:
    composite = CompositeRetriever(
        _StaticRetriever(_hit("chk-corpus", "corpus answer")),
        _StaticRetriever(_hit("chk-agent", "agent answer")),
    )
    result = composite.search("answer", access=EMPLOYEE, k=2)
    assert result.backend == "composite"
    assert {hit.chunk_id for hit in result.hits} == {"chk-corpus", "chk-agent"}
    assert [hit.rank for hit in result.hits] == [1, 2]


def test_kb_tool_uses_agent_uploads_without_touching_corpus_index() -> None:
    from langchain_community.vectorstores import FAISS

    embeddings = HashEmbeddings()
    corpus = FAISS.from_texts(
        ["Corpus document about VPN certificates."],
        embeddings,
        metadatas=[
            {
                "document_id": "doc-corpus",
                "chunk_id": "chk-corpus",
                "tenant_id": "demo",
                "acl_tags": ["employee"],
                "metadata_schema_version": 1,
            }
        ],
    )
    agent_retriever = AgentKnowledgeRetriever(
        lambda: [_record("The magic reset code is ZX-42.")], embeddings
    )
    tool = build_runtime_kb_tool(corpus, extra_retriever=agent_retriever)
    from support_agent.rag.access import with_access
    from support_agent.tool_contract import execute_tool

    run = execute_tool(
        tool,
        {"query": "magic reset code"},
        tool_call_id="call_agent_kb",
        config=with_access({"configurable": {}}, EMPLOYEE),
    )
    assert run.success is True
    assert "ZX-42" in run.value
    artifact = run.artifact
    assert artifact["authorization"]["backend"] == "composite"
    assert artifact["retrieval"]["authorized_hit_count"] >= 1


def _web_client(tmp_path: Path) -> TestClient:
    runtime = AgentRuntime(
        production_agent=object(),
        model_name="Offline",
        agent_kb=_scope(tmp_path),
    )
    return TestClient(
        create_app(runtime, access_resolver=lambda request: EMPLOYEE)
    )


def test_chat_upload_reaches_agent_inspector_only(tmp_path: Path) -> None:
    client = _web_client(tmp_path)
    uploaded = client.post(
        "/api/knowledge/documents",
        json={"filename": "agent-notes.md", "content": NOTES},
    )
    assert uploaded.status_code == 200, uploaded.text
    document_id = uploaded.json()["document_id"]

    listing = client.get("/api/knowledge/documents").json()
    assert listing["scope"] == "agent_knowledge_base"
    assert listing["isolated_from_rag_studio"] is True
    assert [item["document_id"] for item in listing["documents"]] == [document_id]

    inspector = client.get("/api/studio/inspector/kb").json()
    assert inspector["scope"] == "agent_knowledge_base"
    assert [item["document_id"] for item in inspector["uploads"]["documents"]] == [
        document_id
    ]
    chunks = client.get(
        f"/api/studio/inspector/kb/documents/{document_id}/chunks"
    ).json()
    assert chunks["total_chunks"] >= 1

    studio = client.app.state.studio.rag
    assert studio.uploads.list_for_access(EMPLOYEE.fingerprint()) == []
    studio_upload = client.post(
        "/api/studio/rag/documents",
        json={"filename": "studio-notes.md", "content": NOTES},
    )
    assert studio_upload.status_code == 200, studio_upload.text
    studio_id = studio_upload.json()["document_id"]
    inspector_after = client.get("/api/studio/inspector/kb").json()
    assert all(
        item["document_id"] != studio_id
        for item in inspector_after["uploads"]["documents"]
    )

    deleted = client.delete(
        f"/api/knowledge/documents/{document_id}", params={"confirm": True}
    )
    assert deleted.status_code == 200, deleted.text
    assert client.get("/api/knowledge/documents").json()["documents"] == []
