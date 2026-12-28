"""Offline tests for RAG caching, retrieval, structure metadata, and prompts."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, List

import pytest
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.messages import HumanMessage

from support_agent.graph import build_agent
from support_agent.rag.access import (
    DocumentAccess,
    RetrievalAccess,
    with_access,
)
from support_agent.rag.advanced import (
    AdvancedRagConfig,
    AdvancedRagPipeline,
    expand_parent_context,
)
from support_agent.rag.chunking import chunk_document
from support_agent.rag.embeddings import (
    BudgetedEmbeddingProvider,
    EmbeddingError,
    FakeEmbeddingProvider,
)
from support_agent.rag.faiss_index import (
    EMBEDDING_CACHE_FILENAME,
    CachedRuntimeEmbeddings,
    refresh_faiss_index,
)
from support_agent.rag.loaders import (
    load_document,
    pdf_page_diagnostics,
)
from support_agent.rag.manifest import load_manifest
from support_agent.rag.models import (
    DocumentSpec,
    LoadedDocument,
    RetrievalHit,
    TextBlock,
)
from support_agent.rag.retrieval import (
    FaissRetriever,
    InMemoryRetriever,
)
from support_agent.tracing import run_config
from tests.conftest import (
    TEST_ACCESS,
    ScriptedChatLLM,
    ScriptedStructuredLLM,
    evaluation_response,
    plan_response,
    tool_call,
)

ROOT = Path(__file__).resolve().parents[1]
ACCESS = RetrievalAccess(
    tenant_id="demo", principal_id="test:employee", acl_tags=("employee",)
)


class _CountingEmbeddings(Embeddings):
    """Deterministic embeddings that count provider-level work."""

    def __init__(
        self,
        dimensions: int = 8,
        *,
        model: str = "fake-hash-v1",
        fail: bool = False,
    ):
        self.model = model
        self.dimensions = dimensions
        self.fail = fail
        self.provider = FakeEmbeddingProvider(
            dimensions=dimensions, model=model
        )
        self.document_calls = 0
        self.document_items = 0
        self.query_calls = 0

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        self.document_calls += 1
        self.document_items += len(texts)
        if self.fail:
            raise RuntimeError("provider unavailable")
        return self.provider.embed_documents(texts)

    def embed_query(self, text: str) -> List[float]:
        self.query_calls += 1
        if self.fail:
            raise RuntimeError("provider unavailable")
        return self.provider.embed_query(text)


class _ShortVectorProvider:
    model = "short"
    dimensions = 2

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        return [[0.0, 1.0]]

    def embed_query(self, text: str) -> List[float]:
        return [0.0, 1.0]


# ---------------------------------------------------------------------------
# Embedding caches
# ---------------------------------------------------------------------------


def test_budgeted_embedding_cache_deduplicates_and_skips_budget_on_hits() -> None:
    raw = _CountingEmbeddings(dimensions=8)
    provider = BudgetedEmbeddingProvider(raw, max_tokens=10_000)

    first = provider.embed_documents(
        ["install vpn", "install vpn", "reset password"]
    )

    assert len(first) == 3
    assert first[0] == first[1]
    assert raw.document_calls == 1
    assert raw.document_items == 2
    assert provider.cache_misses == 2
    assert provider.cache_hits == 1
    document_tokens = provider.tokens_used

    repeated = provider.embed_documents(["reset password", "install vpn"])
    assert repeated == [first[2], first[0]]
    assert raw.document_calls == 1
    assert raw.document_items == 2
    assert provider.tokens_used == document_tokens
    assert provider.cache_hits == 3

    query = provider.embed_query("reset vpn")
    assert provider.embed_query("reset vpn") == query
    assert raw.query_calls == 1
    assert provider.tokens_used > document_tokens
    query_tokens = provider.tokens_used
    provider.embed_query("reset vpn")
    assert provider.tokens_used == query_tokens

    # Document and query caches stay separate: providers use different tasks.
    provider.embed_documents(["only as a query"])
    assert raw.document_calls == 2
    provider.embed_query("only as a query")
    assert raw.query_calls == 2


def test_budgeted_embedding_cache_is_a_bounded_lru() -> None:
    raw = _CountingEmbeddings(dimensions=8)
    provider = BudgetedEmbeddingProvider(
        raw, max_tokens=10_000, max_cache_entries=2
    )

    provider.embed_query("alpha query")
    provider.embed_query("beta query")
    assert raw.query_calls == 2
    provider.embed_query("alpha query")  # refresh alpha in LRU order
    assert raw.query_calls == 2
    provider.embed_query("gamma query")  # evicts beta
    assert raw.query_calls == 3
    provider.embed_query("alpha query")
    assert raw.query_calls == 3
    provider.embed_query("beta query")  # beta was evicted
    assert raw.query_calls == 4
    assert len(provider._query_cache) == 2

    provider.embed_documents(["doc one"])
    provider.embed_documents(["doc two"])
    provider.embed_documents(["doc three"])
    assert len(provider._document_cache) == 2


def test_budgeted_embedding_provider_rejects_mismatched_vector_count() -> None:
    provider = BudgetedEmbeddingProvider(_ShortVectorProvider())

    with pytest.raises(EmbeddingError, match="unexpected number of vectors"):
        provider.embed_documents(["one", "two"])


def test_cached_runtime_embeddings_deduplicates_and_caches_queries() -> None:
    raw = _CountingEmbeddings(dimensions=8)
    cached = CachedRuntimeEmbeddings(raw, max_entries=2)

    vectors = cached.embed_documents(["first", "first", "second"])
    assert len(vectors) == 3
    assert vectors[0] == vectors[1]
    assert raw.document_calls == 1
    assert raw.document_items == 2
    assert cached.cache_misses == 2
    assert cached.cache_hits == 1

    cached.embed_documents(["second", "first"])
    assert raw.document_calls == 1
    assert raw.document_items == 2
    assert cached.cache_hits == 3

    assert cached.embed_query("vpn") == cached.embed_query("vpn")
    assert raw.query_calls == 1
    assert len(cached._documents) == 2


# ---------------------------------------------------------------------------
# FAISS query embedding and refresh cache
# ---------------------------------------------------------------------------


def _faiss_document(
    index: int,
    *,
    acl: str,
) -> Document:
    return Document(
        page_content=f"VPN guide entry {index}",
        metadata={
            "metadata_schema_version": 1,
            "tenant_id": "demo",
            "acl_tags": [acl],
            "document_id": f"doc-{acl}-{index}",
            "chunk_id": f"chk-{acl}-{index}",
            "source": f"{acl}.md",
            "title": f"{acl.title()} Guide",
            "version": "1.0",
            "page_label": "1",
        },
    )


class _ByVectorStore:
    def __init__(self, documents: List[Document]):
        self.documents = documents
        self.embeddings = _QueryEmbeddingCounter()
        self.index = SimpleNamespace(ntotal=len(documents))
        self.by_vector_calls: List[tuple[List[float], int]] = []
        self.text_calls = 0

    def similarity_search_with_score_by_vector(
        self, vector: List[float], k: int = 4
    ) -> List[tuple[Document, float]]:
        self.by_vector_calls.append((list(vector), k))
        return [
            (document, float(index))
            for index, document in enumerate(self.documents[:k])
        ]

    def similarity_search_with_score(
        self, query: str, k: int = 4
    ) -> List[tuple[Document, float]]:
        self.text_calls += 1
        raise AssertionError("text query must not be used")


class _QueryEmbeddingCounter:
    def __init__(self) -> None:
        self.calls = 0

    def embed_query(self, text: str) -> List[float]:
        self.calls += 1
        return [1.0, 0.0, 0.0, 0.0]


def test_faiss_retriever_embeds_query_once_while_expanding_candidates() -> None:
    documents = [_faiss_document(index, acl="admin") for index in range(40)]
    documents.extend(_faiss_document(index, acl="employee") for index in range(4))
    store = _ByVectorStore(documents)
    retriever = FaissRetriever(vectorstore=store)

    result = retriever.search("install VPN client", access=ACCESS, k=4)

    assert store.embeddings.calls == 1
    assert store.text_calls == 0
    assert [k for _vector, k in store.by_vector_calls] == [16, 32, 44]
    assert all(
        vector == [1.0, 0.0, 0.0, 0.0] for vector, _k in store.by_vector_calls
    )
    assert [hit.chunk_id for hit in result.hits] == [
        f"chk-employee-{index}" for index in range(4)
    ]
    assert result.candidate_count == 44
    assert result.denied_count == 40


def test_faiss_retriever_falls_back_to_text_search_without_embedding_access() -> None:
    documents = [
        _faiss_document(index, acl="employee") for index in range(4)
    ]

    class _TextOnlyStore:
        def __init__(self) -> None:
            self.index = SimpleNamespace(ntotal=len(documents))
            self.text_calls = 0
            self.by_vector_calls = 0

        def similarity_search_with_score(
            self, query: str, k: int = 4
        ) -> List[tuple[Document, float]]:
            self.text_calls += 1
            return [(document, 0.5) for document in documents[:k]]

        def similarity_search_with_score_by_vector(
            self, vector: List[float], k: int = 4
        ) -> List[tuple[Document, float]]:
            self.by_vector_calls += 1
            raise AssertionError("by-vector search needs an embedding")

    store = _TextOnlyStore()
    retriever = FaissRetriever(vectorstore=store)

    result = retriever.search("install VPN client", access=ACCESS, k=4)

    assert store.text_calls == 1
    assert store.by_vector_calls == 0
    assert len(result.hits) == 4


def _synthetic_manifest(tmp_path: Path) -> Path:
    sections = []
    for index in range(6):
        paragraph = (
            f"Section {index} explains VPN client configuration step {index} "
            "with gateway, certificate, sign-in, and troubleshooting details. "
        ) * 3
        sections.append(f"## Section {index}\n\n{paragraph}")
    markdown = "# Synthetic Large VPN Manual\n\n" + "\n\n".join(sections)
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir(parents=True, exist_ok=True)
    (corpus_dir / "large-vpn.md").write_text(markdown, encoding="utf-8")
    manifest = corpus_dir / "manifest.yaml"
    manifest.write_text(
        "version: synthetic-optimization-test\n"
        "documents:\n"
        "  - id: doc-large-vpn\n"
        "    title: Synthetic Large VPN Manual\n"
        "    source: corpus/large-vpn.md\n"
        "    type: markdown\n"
        "    version: '1.0'\n"
        "    acl_tags: [employee]\n"
        "    synthetic: true\n",
        encoding="utf-8",
    )
    return manifest


def test_faiss_refresh_reuses_embedding_cache_and_namespaces_identity(
    tmp_path: Path,
) -> None:
    manifest = _synthetic_manifest(tmp_path)
    index_dir = tmp_path / "faiss_index"

    first_embeddings = _CountingEmbeddings(dimensions=8)
    first = refresh_faiss_index(
        manifest_path=manifest,
        index_dir=index_dir,
        embeddings=first_embeddings,
        batch_size=2,
    )
    cache_path = index_dir / EMBEDDING_CACHE_FILENAME
    assert cache_path.is_file()
    assert first["embedding_cache_hits"] == 0
    assert first["embedding_cache_misses"] == first["chunk_count"]
    assert first_embeddings.document_items == first["embedding_cache_misses"]

    second_embeddings = _CountingEmbeddings(dimensions=8)
    second = refresh_faiss_index(
        manifest_path=manifest,
        index_dir=index_dir,
        embeddings=second_embeddings,
        batch_size=2,
    )
    assert second_embeddings.document_calls == 0
    assert second_embeddings.document_items == 0
    assert second["embedding_cache_hits"] == second["chunk_count"]
    assert second["embedding_cache_misses"] == 0

    # A dimension change changes the cache key and must call the provider.
    dimension_embeddings = _CountingEmbeddings(dimensions=12)
    dimensions = refresh_faiss_index(
        manifest_path=manifest,
        index_dir=index_dir,
        embeddings=dimension_embeddings,
        batch_size=2,
    )
    assert dimensions["embedding_cache_hits"] == 0
    assert dimensions["embedding_cache_misses"] == dimensions["chunk_count"]
    assert dimension_embeddings.document_items == dimensions["chunk_count"]
    assert dimensions["embedding_dimensions"] == 12

    # A model change changes the cache key as well.
    model_embeddings = _CountingEmbeddings(dimensions=12, model="fake-hash-v2")
    model_changed = refresh_faiss_index(
        manifest_path=manifest,
        index_dir=index_dir,
        embeddings=model_embeddings,
        batch_size=2,
    )
    assert model_changed["embedding_cache_hits"] == 0
    assert model_changed["embedding_cache_misses"] == model_changed["chunk_count"]
    assert model_embeddings.document_items == model_changed["chunk_count"]


def test_faiss_refresh_failure_leaves_index_and_cache_untouched(
    tmp_path: Path,
) -> None:
    manifest = _synthetic_manifest(tmp_path)
    index_dir = tmp_path / "faiss_index"
    refresh_faiss_index(
        manifest_path=manifest,
        index_dir=index_dir,
        embeddings=_CountingEmbeddings(dimensions=8),
        batch_size=2,
    )
    metadata_before = (index_dir / "nexus_index.json").read_bytes()
    cache_before = (index_dir / EMBEDDING_CACHE_FILENAME).read_bytes()

    with pytest.raises(RuntimeError, match="provider unavailable"):
        refresh_faiss_index(
            manifest_path=manifest,
            index_dir=index_dir,
            embeddings=_CountingEmbeddings(
                dimensions=8, model="broken-model", fail=True
            ),
            batch_size=2,
        )

    assert (index_dir / "nexus_index.json").read_bytes() == metadata_before
    assert (index_dir / EMBEDDING_CACHE_FILENAME).read_bytes() == cache_before
    assert not list(tmp_path.glob("faiss_index.build-*"))
    assert not list(tmp_path.glob("faiss_index.backup-*"))


def test_faiss_refresh_recovers_from_a_corrupt_cache_file(
    tmp_path: Path,
) -> None:
    manifest = _synthetic_manifest(tmp_path)
    index_dir = tmp_path / "faiss_index"
    refresh_faiss_index(
        manifest_path=manifest,
        index_dir=index_dir,
        embeddings=_CountingEmbeddings(dimensions=8),
        batch_size=2,
    )
    cache_path = index_dir / EMBEDDING_CACHE_FILENAME
    cache_path.write_bytes(b"\xff\xfe\x00not-json")

    embeddings = _CountingEmbeddings(dimensions=8)
    rebuilt = refresh_faiss_index(
        manifest_path=manifest,
        index_dir=index_dir,
        embeddings=embeddings,
        batch_size=2,
    )

    assert rebuilt["embedding_cache_hits"] == 0
    assert rebuilt["embedding_cache_misses"] == rebuilt["chunk_count"]
    assert embeddings.document_items == rebuilt["chunk_count"]
    payload = json.loads(cache_path.read_text(encoding="utf-8"))
    assert payload["version"] == 1
    assert isinstance(payload["entries"], dict)


# ---------------------------------------------------------------------------
# Structure metadata in loaders and chunking
# ---------------------------------------------------------------------------


TABLE_MARKDOWN = (
    "# Install VPN\n\n"
    "Use the company portal.\n\n"
    "| Step | Action |\n"
    "| --- | --- |\n"
    "| 1 | Download |\n\n"
    "## Troubleshoot\n\n"
    "Collect the log bundle.\n"
)


def _document_spec(
    source: str, source_type: str, path: Path | None = None
) -> DocumentSpec:
    return DocumentSpec(
        id="doc-structure",
        title="Structure Guide",
        source=source,
        source_type=source_type,
        version="1.0",
        path=path,
    )


def test_markdown_loader_detects_headings_and_tables_for_chunks(
    tmp_path: Path,
) -> None:
    path = tmp_path / "table-notes.md"
    path.write_text(TABLE_MARKDOWN, encoding="utf-8")
    loaded = load_document(_document_spec("table-notes.md", "markdown", path))

    assert len(loaded.blocks) == 2
    first, second = loaded.blocks
    assert first.headings == ("Install VPN",)
    assert first.section == "Install VPN"
    assert first.has_table is True
    assert first.table_count == 1
    assert second.headings == ("Install VPN", "Troubleshoot")
    assert second.section == "Install VPN > Troubleshoot"
    assert second.has_table is False
    assert second.table_count == 0

    chunks = chunk_document(loaded, strategy="recursive")
    assert any(chunk.metadata["has_table"] for chunk in chunks)
    table_chunk = next(
        chunk for chunk in chunks if chunk.metadata["has_table"]
    )
    assert table_chunk.metadata["table_count"] == 1
    assert table_chunk.metadata["heading"] == "Install VPN"
    assert table_chunk.metadata["headings"] == ["Install VPN"]


def test_html_loader_detects_headings_and_table_counts(tmp_path: Path) -> None:
    source = (
        "<html><body><nav>Navigation</nav><main>"
        "<h1>VPN Support</h1><p>Intro paragraph.</p>"
        "<table><tr><th>Error</th><th>Cause</th></tr>"
        "<tr><td>691</td><td>Auth failure</td></tr></table>"
        "<h2>Fix</h2><p>Retry sign-in.</p>"
        "</main></body></html>"
    )
    path = tmp_path / "support.html"
    path.write_text(source, encoding="utf-8")
    loaded = load_document(_document_spec("support.html", "html", path))

    assert len(loaded.blocks) == 2
    first, second = loaded.blocks
    assert "Navigation" not in first.text
    assert first.headings == ("VPN Support",)
    assert first.section == "VPN Support"
    assert first.has_table is True
    assert first.table_count == 1
    assert "691" in first.text
    assert second.headings == ("VPN Support", "Fix")
    assert second.section == "VPN Support > Fix"
    assert second.has_table is False
    assert second.table_count == 0


def test_pdf_loader_reports_structure_metadata_and_diagnostics() -> None:
    manifest = load_manifest(ROOT / "corpus" / "manifest.yaml")
    spec = manifest.document("doc-vpn-user-guide")
    assert spec is not None and spec.path is not None

    loaded = load_document(spec)
    assert len(loaded.blocks) == 3
    first, _second, third = loaded.blocks
    assert "VPN TROUBLESHOOTING GUIDE" in first.headings
    assert "1. VPN client cannot connect to the gateway" in first.headings
    assert first.has_table is False
    assert first.table_count == 0
    assert third.headings == ()
    assert third.has_table is True
    assert third.table_count == 1

    diagnostics = pdf_page_diagnostics(spec, spec.path)
    assert [item["page"] for item in diagnostics] == [1, 2, 3]
    assert diagnostics[0]["headings"] == list(first.headings)
    assert diagnostics[0]["has_table"] is False
    assert diagnostics[2]["has_table"] is True
    assert diagnostics[2]["table_count"] == 1


STRUCTURED_DOCUMENT = LoadedDocument(
    spec=DocumentSpec(
        id="doc-structured",
        title="Structured Guide",
        source="structured.md",
        source_type="markdown",
        version="1.0",
    ),
    blocks=(
        TextBlock(
            text="Alpha installation instructions. " * 8,
            page=1,
            section="Setup",
            headings=("VPN Setup", "Install"),
            has_table=True,
            table_count=2,
        ),
        TextBlock(
            text="Beta troubleshooting guidance. " * 8,
            page=2,
            section="Repair",
            headings=("VPN Setup", "Repair"),
            has_table=False,
            table_count=0,
        ),
    ),
    checksum="0" * 64,
)


@pytest.mark.parametrize(
    "strategy",
    [
        "fixed",
        "recursive",
        "heading",
        "sentence",
        "structure",
        "sliding_window",
        "semantic",
        "semantic_embedding",
        "parent_child",
    ],
)
def test_all_chunk_strategies_propagate_structure_metadata(
    strategy: str,
) -> None:
    chunks = chunk_document(
        STRUCTURED_DOCUMENT,
        strategy=strategy,
        chunk_size=160,
        chunk_overlap=20,
    )

    assert chunks
    for chunk in chunks:
        assert {"heading", "headings", "has_table", "table_count"} <= set(
            chunk.metadata
        )
        assert chunk.metadata["heading"]
        assert chunk.metadata["has_table"] == (
            chunk.metadata["table_count"] > 0
        )
    assert any(
        chunk.metadata["headings"] == ["VPN Setup", "Install"]
        and chunk.metadata["heading"] == "Install"
        and chunk.metadata["has_table"] is True
        and chunk.metadata["table_count"] == 2
        for chunk in chunks
    )
    assert any(
        chunk.metadata["headings"] == ["VPN Setup", "Repair"]
        and chunk.metadata["heading"] == "Repair"
        and chunk.metadata["has_table"] is False
        and chunk.metadata["table_count"] == 0
        for chunk in chunks
    )


def test_fixed_chunk_aggregates_structure_across_continuous_blocks() -> None:
    document = LoadedDocument(
        spec=STRUCTURED_DOCUMENT.spec,
        blocks=(
            TextBlock(
                text="Short alpha text.",
                page=1,
                section="Setup",
                headings=("VPN Setup", "Install"),
                has_table=True,
                table_count=1,
            ),
            TextBlock(
                text="Short beta text.",
                page=2,
                section="Repair",
                headings=("VPN Setup", "Repair"),
                has_table=True,
                table_count=1,
            ),
        ),
        checksum="0" * 64,
    )

    continuous = chunk_document(document, strategy="fixed", chunk_size=1000)
    assert len(continuous) == 1
    metadata = continuous[0].metadata
    assert metadata["headings"] == ["VPN Setup", "Install", "Repair"]
    assert metadata["heading"] == "Repair"
    assert metadata["has_table"] is True
    assert metadata["table_count"] == 2

    page_aware = chunk_document(
        document,
        strategy="fixed",
        chunk_size=1000,
        boundary_policy="page_aware",
    )
    assert len(page_aware) == 2
    assert page_aware[0].metadata["headings"] == ["VPN Setup", "Install"]
    assert page_aware[0].metadata["table_count"] == 1
    assert page_aware[1].metadata["headings"] == ["VPN Setup", "Repair"]
    assert page_aware[1].metadata["table_count"] == 1


def test_heading_strategy_merges_structure_for_same_section() -> None:
    document = LoadedDocument(
        spec=STRUCTURED_DOCUMENT.spec,
        blocks=(
            TextBlock(
                text="First setup paragraph.",
                page=1,
                section="Setup",
                headings=("VPN Setup", "Install"),
                has_table=True,
                table_count=1,
            ),
            TextBlock(
                text="Second setup paragraph.",
                page=1,
                section="Setup",
                headings=("VPN Setup", "Configure"),
                has_table=False,
                table_count=0,
            ),
        ),
        checksum="0" * 64,
    )

    chunks = chunk_document(document, strategy="heading", chunk_size=1000)

    assert len(chunks) == 1
    metadata = chunks[0].metadata
    assert metadata["headings"] == ["VPN Setup", "Install", "Configure"]
    assert metadata["heading"] == "Configure"
    assert metadata["has_table"] is True
    assert metadata["table_count"] == 1


# ---------------------------------------------------------------------------
# Parent-context expansion
# ---------------------------------------------------------------------------


def _parent_hit(
    chunk_id: str,
    *,
    parent_id: str = "",
    parent_content: str | None = None,
    content: str = "child chunk",
    tags: tuple[str, ...] = ("employee",),
) -> RetrievalHit:
    metadata: dict[str, Any] = {}
    if parent_id:
        metadata["parent_id"] = parent_id
    if parent_content is not None:
        metadata["parent_content"] = parent_content
    return RetrievalHit(
        chunk_id=chunk_id,
        document_id="doc-parent",
        title="Parent Guide",
        version="1.0",
        content=content,
        document_access=DocumentAccess(tenant_id="demo", acl_tags=tags),
        page=1,
        section="Setup",
        score=0.8,
        metadata=metadata,
        backend="memory",
    )


def test_expand_parent_context_dedupes_filters_and_truncates() -> None:
    first = _parent_hit(
        "c1", parent_id="p1", parent_content="Parent one context"
    )
    duplicate_parent = _parent_hit(
        "c2", parent_id="p1", parent_content="Parent one context"
    )
    long_parent = _parent_hit(
        "c3", parent_id="p2", parent_content="x" * 300
    )
    unauthorized = _parent_hit(
        "c4",
        parent_id="p3",
        parent_content="Admin only parent",
        tags=("admin",),
    )
    plain = _parent_hit("c5", content="plain child")

    expanded = expand_parent_context(
        [first, duplicate_parent, long_parent, unauthorized, plain],
        access=ACCESS,
        max_chars=100,
    )

    assert [hit.chunk_id for hit in expanded] == ["c1", "c3", "c5"]
    assert expanded[0].content == "Parent one context"
    assert expanded[0].metadata["parent_expanded"] is True
    assert "parent_expanded" not in first.metadata
    assert expanded[1].content.endswith("…")
    assert len(expanded[1].content) == 100
    assert expanded[1].metadata["parent_expanded"] is True
    assert expanded[2].content == "plain child"
    assert "parent_expanded" not in expanded[2].metadata


def test_pipeline_parent_context_option_expands_by_default_off() -> None:
    first = _parent_hit(
        "c1",
        parent_id="p1",
        parent_content="Parent context with full VPN setup steps.",
        content="child chunk one",
    )
    second = _parent_hit(
        "c2",
        parent_id="p1",
        parent_content="Parent context with full VPN setup steps.",
        content="child chunk two",
    )
    base = InMemoryRetriever([first, second])

    expanded = AdvancedRagPipeline(
        base,
        config=AdvancedRagConfig(
            rerank=False,
            rewrite=False,
            decompose=False,
            compress=False,
            parent_context=True,
            cache=False,
            max_context_chars=200,
        ),
    ).search("vpn setup", access=ACCESS, k=2)
    assert len(expanded.hits) == 1
    assert expanded.hits[0].content == (
        "Parent context with full VPN setup steps."
    )
    assert expanded.hits[0].metadata["parent_expanded"] is True

    default = AdvancedRagPipeline(
        base,
        config=AdvancedRagConfig(
            rerank=False,
            rewrite=False,
            decompose=False,
            compress=False,
            cache=False,
        ),
    ).search("vpn setup", access=ACCESS, k=2)
    assert [hit.chunk_id for hit in default.hits] == ["c1", "c2"]
    assert all("parent_expanded" not in hit.metadata for hit in default.hits)


# ---------------------------------------------------------------------------
# Graph prompt compaction and deduplication
# ---------------------------------------------------------------------------


class _CapturingStructuredLLM(ScriptedStructuredLLM):
    def __init__(self, responses):
        super().__init__(responses)
        self.messages: List[List[Any]] = []

    def invoke(self, messages, **kwargs):
        self.messages.append(list(messages))
        return super().invoke(messages, **kwargs)


class _CapturingChatLLM(ScriptedChatLLM):
    def __init__(self, responses):
        super().__init__(responses)
        self.messages: List[List[Any]] = []

    def invoke(self, messages, **kwargs):
        self.messages.append(list(messages))
        return super().invoke(messages, **kwargs)


def test_graph_prompts_are_compact_and_deduplicate_kb_context(
    temp_db, support_tools
) -> None:
    planner = _CapturingStructuredLLM(
        [
            plan_response(
                goal="Explain how to install the VPN client",
                tasks=[
                    {
                        "step": 1,
                        "description": "Search the VPN knowledge base.",
                        "tool_hint": "search_vpn_knowledge_base",
                    }
                ],
                requires_tools=True,
            )
        ]
    )
    executor = _CapturingChatLLM(
        [
            tool_call("search_vpn_knowledge_base", {"query": "install VPN"}),
            "Install it from the Company Portal.",
        ]
    )
    judge = _CapturingStructuredLLM([evaluation_response(92)])
    graph = build_agent(executor, planner, judge, support_tools)

    result = graph.invoke(
        {"messages": [HumanMessage(content="How do I install the VPN client?")]},
        config=with_access(
            run_config(run_name="test-rag-prompt-compaction"), TEST_ACCESS
        ),
    )

    assert result["evaluation"]["passed"] is True
    assert result["final_response"]
    assert planner.calls == 1
    assert executor.calls == 2
    assert judge.calls == 1

    planner_raw = planner.messages[0][-1].content
    assert "\n" not in planner_raw
    planner_context = json.loads(planner_raw)
    assert len(planner_raw) < len(
        json.dumps(planner_context, indent=2, default=str)
    )
    assert {
        "latest_user_message",
        "conversation",
        "available_tools",
        "current_plan",
        "correction_instructions",
        "evaluator_feedback",
        "completed_operations_this_turn",
        "pending_consent_action",
        "pending_ticket_request",
        "active_tickets",
        "instructions",
    } <= set(planner_context)
    assert "search_vpn_knowledge_base" in planner_context["available_tools"]

    judge_raw = judge.messages[0][-1].content
    assert "\n" not in judge_raw
    judge_context = json.loads(judge_raw)
    assert len(judge_raw) < len(
        json.dumps(judge_context, indent=2, default=str)
    )
    assert {
        "execution_plan",
        "conversation",
        "current_turn_tool_results",
        "retrieved_context",
        "executor_error",
        "completed_operations_this_turn",
        "tool_parameters",
        "draft_response",
    } <= set(judge_context)

    kb_content = "Restart the client after installation"
    assert judge_raw.count(kb_content) == 1
    conversation = judge_context["conversation"]
    assert (
        "[knowledge-base result included once in retrieved_context]"
        in conversation
    )
    assert '"query":"install VPN"' in conversation
    assert kb_content not in conversation

    tool_record = judge_context["current_turn_tool_results"][0]
    assert tool_record["tool"] == "search_vpn_knowledge_base"
    assert tool_record["result"] == (
        "[knowledge-base content included once in retrieved_context]"
    )
    assert tool_record["citations"]
    assert all("snippet" not in item for item in tool_record["citations"])
    assert any("chunk_id" in item for item in tool_record["citations"])

    retrieved = judge_context["retrieved_context"][0]
    assert kb_content in retrieved["content"]
    assert retrieved["citations"]
    assert all("snippet" not in item for item in retrieved["citations"])
    assert any("chunk_id" in item for item in retrieved["citations"])
