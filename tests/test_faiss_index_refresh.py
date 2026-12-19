"""Offline tests for rebuilding the runtime FAISS index from the corpus."""

from __future__ import annotations

from pathlib import Path

import pytest
from langchain_community.vectorstores import FAISS
from langchain_core.embeddings import Embeddings

from support_agent.rag.access import RetrievalAccess
from support_agent.rag.embeddings import FakeEmbeddingProvider
from support_agent.rag.faiss_index import (
    INDEX_METADATA_FILENAME,
    build_corpus_documents,
    corpus_fingerprint,
    index_freshness,
    read_index_metadata,
    refresh_faiss_index,
)
from support_agent.rag.retrieval import FaissRetriever

MANIFEST = Path("corpus/manifest.yaml")
EMPLOYEE = RetrievalAccess(
    tenant_id="demo", principal_id="employee:test", acl_tags=("employee",)
)


class _LabEmbeddings(Embeddings):
    """LangChain Embeddings around the deterministic offline probe."""

    model = "fake-hash-v1"

    def __init__(self, dimensions: int = 32):
        self.provider = FakeEmbeddingProvider(dimensions)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self.provider.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        return self.provider.embed_query(text)


def _embeddings(dimensions: int = 32) -> _LabEmbeddings:
    return _LabEmbeddings(dimensions)


def test_corpus_documents_cover_every_manifest_document() -> None:
    documents, manifest = build_corpus_documents(MANIFEST)

    assert len(manifest.documents) == 9
    assert len(manifest.active_documents) == 1
    assert documents
    assert {doc.metadata["document_id"] for doc in documents} == {
        spec.id for spec in manifest.active_documents
    }
    for document in documents:
        metadata = document.metadata
        assert metadata["tenant_id"] == "demo"
        assert metadata["acl_tags"]
        assert metadata["metadata_schema_version"] == 1
        assert metadata["chunk_id"]
        assert metadata["document_id"]
        assert document.page_content


def test_refresh_writes_metadata_and_keeps_a_backup(tmp_path: Path) -> None:
    index_dir = tmp_path / "faiss_index"
    first = refresh_faiss_index(
        manifest_path=MANIFEST,
        index_dir=index_dir,
        embeddings=_embeddings(),
    )
    assert first["backup_dir"] is None
    assert first["vector_count"] == first["chunk_count"]
    assert (index_dir / INDEX_METADATA_FILENAME).is_file()

    fresh, reason = index_freshness(
        index_dir, MANIFEST, embedding_model="fake-hash-v1"
    )
    assert fresh is True, reason

    second = refresh_faiss_index(
        manifest_path=MANIFEST,
        index_dir=index_dir,
        embeddings=_embeddings(48),
    )
    assert second["backup_dir"] is not None
    backup = Path(second["backup_dir"])
    assert (backup / "index.faiss").is_file()
    assert (backup / "index.pkl").is_file()
    assert read_index_metadata(backup) is not None

    metadata = read_index_metadata(index_dir)
    assert metadata is not None
    assert metadata["embedding_dimensions"] == 48
    assert metadata["document_count"] == 1


def test_index_freshness_detects_missing_metadata_and_model_change(
    tmp_path: Path,
) -> None:
    index_dir = tmp_path / "faiss_index"
    missing, reason = index_freshness(
        index_dir, MANIFEST, embedding_model="fake-hash-v1"
    )
    assert missing is False
    assert "no NEXUS build metadata" in reason

    refresh_faiss_index(
        manifest_path=MANIFEST,
        index_dir=index_dir,
        embeddings=_embeddings(),
    )
    mismatch, reason = index_freshness(
        index_dir, MANIFEST, embedding_model="gemini-embedding-2"
    )
    assert mismatch is False
    assert "runtime uses gemini-embedding-2" in reason


def test_fingerprint_tracks_model_and_chunking_configuration() -> None:
    baseline = corpus_fingerprint(
        MANIFEST, embedding_model="fake-hash-v1", strategy="recursive"
    )
    assert baseline != corpus_fingerprint(
        MANIFEST, embedding_model="gemini-embedding-2", strategy="recursive"
    )
    assert baseline != corpus_fingerprint(
        MANIFEST, embedding_model="fake-hash-v1", strategy="fixed"
    )
    assert baseline != corpus_fingerprint(
        MANIFEST,
        embedding_model="fake-hash-v1",
        strategy="recursive",
        chunk_size=800,
    )


def test_failed_embedding_leaves_the_existing_index_untouched(
    tmp_path: Path,
) -> None:
    index_dir = tmp_path / "faiss_index"
    refresh_faiss_index(
        manifest_path=MANIFEST,
        index_dir=index_dir,
        embeddings=_embeddings(),
    )
    before = read_index_metadata(index_dir)
    assert before is not None

    class _FailingEmbeddings:
        model = "broken-model"

        def embed_documents(self, _texts: list[str]) -> list[list[float]]:
            raise RuntimeError("provider unavailable")

        def embed_query(self, _text: str) -> list[float]:
            raise RuntimeError("provider unavailable")

    with pytest.raises(RuntimeError, match="provider unavailable"):
        refresh_faiss_index(
            manifest_path=MANIFEST,
            index_dir=index_dir,
            embeddings=_FailingEmbeddings(),
        )
    assert read_index_metadata(index_dir) == before


def test_rebuilt_index_is_authorization_compatible(tmp_path: Path) -> None:
    index_dir = tmp_path / "faiss_index"
    refresh_faiss_index(
        manifest_path=MANIFEST,
        index_dir=index_dir,
        embeddings=_embeddings(),
    )
    store = FAISS.load_local(
        str(index_dir), _embeddings(), allow_dangerous_deserialization=True
    )
    retriever = FaissRetriever(vectorstore=store)

    result = retriever.search("How do I reset the VPN client?", access=EMPLOYEE, k=4)

    assert result.hits
    assert all(
        hit.document_id != "doc-vpn-admin-runbook" for hit in result.hits
    )
    assert all(hit.metadata["metadata_schema_version"] == 1 for hit in result.hits)
