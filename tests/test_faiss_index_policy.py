"""Offline checks against the committed P0-1 FAISS index."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("langchain_community")

from langchain_community.vectorstores import FAISS
from langchain_core.embeddings import Embeddings

from support_agent.rag import FaissRetriever, RetrievalAccess
from support_agent.rag.embeddings import FakeEmbeddingProvider
from support_agent.rag.manifest import load_manifest

INDEX_DIR = Path(__file__).resolve().parents[1] / "faiss_index"
MANIFEST_PATH = Path(__file__).resolve().parents[1] / "corpus" / "manifest.yaml"
pytestmark = pytest.mark.skipif(
    not (INDEX_DIR / "index.faiss").exists()
    or not (INDEX_DIR / "index.pkl").exists(),
    reason="committed FAISS index is not available",
)


class OfflineEmbeddings(Embeddings):
    """Offline stand-in with the committed index's vector dimension."""

    def __init__(self, dimensions: int = 3072) -> None:
        self.provider = FakeEmbeddingProvider(dimensions=dimensions)

    def embed_documents(self, texts):
        return self.provider.embed_documents(texts)

    def embed_query(self, text):
        return self.provider.embed_query(text)

EMPLOYEE_ACCESS = RetrievalAccess(
    tenant_id="demo",
    principal_id="test:employee",
    acl_tags=("employee",),
)
ADMIN_ACCESS = RetrievalAccess(
    tenant_id="demo",
    principal_id="test:admin",
    acl_tags=("admin",),
)


@pytest.fixture(scope="module")
def vectorstore():
    return FAISS.load_local(
        str(INDEX_DIR),
        OfflineEmbeddings(),
        allow_dangerous_deserialization=True,
    )


def test_committed_index_has_complete_p01_authorization_metadata(vectorstore) -> None:
    documents = list(vectorstore.docstore._dict.values())
    manifest = load_manifest(MANIFEST_PATH)

    assert len(documents) == vectorstore.index.ntotal
    assert documents
    assert {document.metadata.get("document_id") for document in documents} == {
        spec.id for spec in manifest.active_documents
    }
    for document in documents:
        metadata = document.metadata
        assert metadata.get("tenant_id") == "demo"
        assert isinstance(metadata.get("acl_tags"), list)
        assert metadata.get("acl_tags")
        assert int(metadata.get("metadata_schema_version") or 0) >= 1
        assert metadata.get("document_id")
        assert metadata.get("chunk_id")


def test_committed_index_returns_only_authorized_hits(vectorstore) -> None:
    retriever = FaissRetriever(vectorstore=vectorstore)

    employee = retriever.search("How do I install the VPN client?", access=EMPLOYEE_ACCESS, k=4)
    admin_only = retriever.search(
        "Rotate the gateway certificate", access=ADMIN_ACCESS, k=4
    )

    assert len(employee.hits) == 4
    assert [hit.rank for hit in employee.hits] == [1, 2, 3, 4]
    assert all(hit.document_access.tenant_id == "demo" for hit in employee.hits)
    assert all(
        set(hit.document_access.acl_tags).intersection(EMPLOYEE_ACCESS.acl_tags)
        for hit in employee.hits
    )
    assert all(
        hit.document_id != "doc-vpn-admin-runbook" for hit in employee.hits
    )
    assert employee.candidate_count >= 4
    assert employee.access_fingerprint == EMPLOYEE_ACCESS.fingerprint()

    assert all(
        set(hit.document_access.acl_tags).intersection(ADMIN_ACCESS.acl_tags)
        for hit in admin_only.hits
    )
    assert admin_only.denied_count <= admin_only.candidate_count
