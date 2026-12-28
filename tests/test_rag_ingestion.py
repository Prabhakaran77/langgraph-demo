"""Offline tests for manifest validation, loaders, chunking, and embeddings."""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

import pytest

from ingest_corpus import _parser, _settings
from ingest_corpus import main as ingest_main
from support_agent.rag.chunking import chunk_document
from support_agent.rag.embeddings import (
    BudgetedEmbeddingProvider,
    EmbeddingBudgetExceeded,
    EmbeddingError,
    FakeEmbeddingProvider,
    LiveProviderBlocked,
    OllamaEmbeddingProvider,
    build_embedding_provider,
    resolve_embedding_dimensions,
)
from support_agent.rag.ingest import ingest_manifest
from support_agent.rag.loaders import load_document
from support_agent.rag.manifest import ManifestError, load_manifest
from support_agent.rag.models import DocumentSpec
from support_agent.rag.settings import ConfigurationError, RagSettings

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "corpus" / "manifest.yaml"
GOLD_PATH = ROOT / "experiments" / "rag" / "gold_set_v1.json"


def test_manifest_covers_the_approved_m4_corpus() -> None:
    manifest = load_manifest(MANIFEST_PATH)

    assert manifest.version == "m4-corpus-v1"
    assert len(manifest.documents) == 9
    assert [doc.id for doc in manifest.active_documents] == [
        "doc-vpn-user-guide"
    ]
    assert manifest.active_documents[0].source_type == "pdf"
    assert not any(
        doc.synthetic for doc in manifest.active_documents
    )
    by_type = {}
    for document in manifest.documents:
        by_type.setdefault(document.source_type, []).append(document)

    assert len(by_type["pdf"]) == 1
    assert len(by_type["markdown"]) == 7
    assert len(by_type["html"]) == 1
    assert sum(1 for document in manifest.documents if document.synthetic) == 8
    restricted = manifest.document("doc-vpn-admin-runbook")
    assert restricted is not None
    assert restricted.acl_tags == ("admin",)
    pdf = manifest.document("doc-vpn-user-guide")
    assert pdf is not None
    assert pdf.synthetic is False
    assert pdf.source_type == "pdf"


def _write_manifest(root: Path, documents: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "doc.md").write_text("# Doc\n\nHello.", encoding="utf-8")
    path = root / "corpus" / "manifest.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "version: test\ndocuments:\n" + documents,
        encoding="utf-8",
    )
    return path


def test_manifest_rejects_path_traversal(tmp_path: Path) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text("# Outside", encoding="utf-8")
    root = tmp_path / "root"
    path = _write_manifest(
        root,
        "  - id: doc-escape\n"
        "    title: Escape\n"
        "    source: ../outside.md\n"
        "    type: markdown\n"
        "    version: '1.0'\n",
    )

    with pytest.raises(ManifestError, match="escapes"):
        load_manifest(path, base_dir=root)


def test_manifest_rejects_duplicate_ids_and_type_mismatch(tmp_path: Path) -> None:
    root = tmp_path / "root"
    duplicate = _write_manifest(
        root,
        "  - id: doc-one\n"
        "    title: One\n"
        "    source: doc.md\n"
        "    type: markdown\n"
        "    version: '1.0'\n"
        "  - id: doc-one\n"
        "    title: Two\n"
        "    source: doc.md\n"
        "    type: markdown\n"
        "    version: '1.0'\n",
    )
    with pytest.raises(ManifestError, match="duplicate document id"):
        load_manifest(duplicate, base_dir=root)

    mismatch = _write_manifest(
        root,
        "  - id: doc-mismatch\n"
        "    title: Mismatch\n"
        "    source: doc.md\n"
        "    type: html\n"
        "    version: '1.0'\n",
    )
    with pytest.raises(ManifestError, match="does not match extension"):
        load_manifest(mismatch, base_dir=root)


def test_markdown_loader_preserves_heading_path() -> None:
    manifest = load_manifest(MANIFEST_PATH)
    spec = manifest.document("doc-vpn-windows")
    assert spec is not None

    loaded = load_document(spec)
    sections = {block.section for block in loaded.blocks}

    assert loaded.checksum == spec.checksum
    assert "VPN Client Setup — Windows > Installing the client" in sections
    assert any("run it as an administrator" in b.text for b in loaded.blocks)


def test_html_loader_drops_navigation_and_scripts() -> None:
    manifest = load_manifest(MANIFEST_PATH)
    spec = manifest.document("doc-vpn-faq-html")
    assert spec is not None

    loaded = load_document(spec)
    text = "\n".join(block.text for block in loaded.blocks)

    assert "Service Status" not in text
    assert "window.analytics" not in text
    assert "Error 691" in text
    assert any(
        block.section.endswith("Common errors") for block in loaded.blocks
    )


def test_pdf_loader_preserves_page_and_section_metadata() -> None:
    manifest = load_manifest(MANIFEST_PATH)
    spec = manifest.document("doc-vpn-user-guide")
    assert spec is not None

    loaded = load_document(spec)
    from pypdf import PdfReader

    page_count = len(PdfReader(str(spec.path)).pages)
    assert page_count >= 1
    assert len(loaded.blocks) == page_count
    assert loaded.blocks[0].page == 1
    assert [block.page for block in loaded.blocks] == list(
        range(1, page_count + 1)
    )
    assert all(block.text.strip() for block in loaded.blocks)


def test_chunking_is_deterministic_and_preserves_provenance() -> None:
    manifest = load_manifest(MANIFEST_PATH)
    spec = manifest.document("doc-vpn-windows")
    assert spec is not None
    loaded = load_document(spec)

    first = chunk_document(loaded, strategy="recursive", chunk_size=400, chunk_overlap=40)
    second = chunk_document(
        loaded, strategy="recursive", chunk_size=400, chunk_overlap=40
    )

    assert first
    assert [chunk.chunk_id for chunk in first] == [
        chunk.chunk_id for chunk in second
    ]
    assert len({chunk.chunk_id for chunk in first}) == len(first)
    chunk = first[0]
    assert chunk.document_id == "doc-vpn-windows"
    assert chunk.version == "1.0"
    assert chunk.section
    assert chunk.token_estimate > 0
    assert chunk.metadata["source_type"] == "markdown"


def test_semantic_chunking_is_available_and_deterministic() -> None:
    manifest = load_manifest(MANIFEST_PATH)
    spec = manifest.document("doc-vpn-faq")
    assert spec is not None
    loaded = load_document(spec)

    first = chunk_document(loaded, strategy="semantic", chunk_size=240)
    second = chunk_document(loaded, strategy="semantic", chunk_size=240)

    assert first
    assert [chunk.chunk_id for chunk in first] == [
        chunk.chunk_id for chunk in second
    ]
    assert all(chunk.strategy == "semantic" for chunk in first)
    assert all(len(chunk.content) <= 240 for chunk in first)


def test_fake_embeddings_are_deterministic_and_unit_length() -> None:
    provider = FakeEmbeddingProvider(dimensions=1536)

    first = provider.embed_documents(["reset the VPN password"])
    second = provider.embed_query("reset the VPN password")

    assert len(first[0]) == 1536
    assert first[0] == second
    norm = sum(value * value for value in first[0]) ** 0.5
    assert abs(norm - 1.0) < 1e-9
    assert first[0] != provider.embed_query("cafeteria menu")


def test_ollama_embeddings_use_the_configured_model_and_endpoint() -> None:
    settings = RagSettings(
        embedding_provider="ollama",
        embedding_model="nomic-embed-text",
        embedding_dim=768,
        ollama_base_url="http://127.0.0.1:11434",
        ollama_timeout_seconds=5.0,
    )

    provider = build_embedding_provider(settings)

    assert isinstance(provider, OllamaEmbeddingProvider)
    assert provider.model == "nomic-embed-text"
    assert provider.base_url == "http://127.0.0.1:11434"
    assert provider.timeout == 5.0


def test_gemini_embeddings_are_blocked_without_live_permission(
    monkeypatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    settings = RagSettings(
        embedding_provider="gemini",
        embedding_dim=1536,
        allow_live_calls=False,
    )

    with pytest.raises(LiveProviderBlocked, match="ALLOW_LIVE_PROVIDER_CALLS"):
        build_embedding_provider(settings)


def test_embedding_budget_fails_closed() -> None:
    provider = BudgetedEmbeddingProvider(
        FakeEmbeddingProvider(dimensions=16), max_tokens=2
    )

    with pytest.raises(EmbeddingBudgetExceeded, match="cap exceeded"):
        provider.embed_documents(["a sentence with many words in it"])


def test_settings_validate_backend_dimension_and_database_requirement() -> None:
    with pytest.raises(ConfigurationError, match="RETRIEVAL_BACKEND"):
        RagSettings(retrieval_backend="oracle").validate()
    with pytest.raises(ConfigurationError, match="EMBEDDING_DIM"):
        RagSettings(embedding_dim=3072).validate()
    with pytest.raises(ConfigurationError, match="DATABASE_URL"):
        RagSettings(retrieval_backend="pgvector").validate()

    settings = RagSettings.from_env(
        {
            "RETRIEVAL_BACKEND": "faiss",
            "EMBEDDING_PROVIDER": "fake",
            "EMBEDDING_DIM": "768",
            "RETRIEVAL_K": "3",
        }
    )
    assert settings.embedding_dim == 768
    assert settings.k == 3


def test_dry_run_ingests_every_document_without_a_database(tmp_path: Path) -> None:
    report = ingest_manifest(
        MANIFEST_PATH,
        store=None,
        embedder=None,
        strategy="recursive",
        dry_run=True,
        report_dir=tmp_path,
    )

    assert report["status"] == "dry_run"
    assert report["document_count"] == 1
    assert report["ingested_documents"] == 1
    assert report["chunk_count"] > 0
    assert report["errors"] == []
    assert (tmp_path / f"{report['run_id']}.json").exists()


def test_cli_dry_run_ignores_pgvector_settings_without_database(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    monkeypatch.setenv("RETRIEVAL_BACKEND", "pgvector")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("EMBEDDING_PROVIDER", "gemini")

    code = ingest_main(
        [
            "--dry-run",
            "--manifest",
            str(MANIFEST_PATH),
            "--report-dir",
            str(tmp_path),
        ]
    )

    assert code == 0
    import json

    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "dry_run"
    assert report["document_count"] == 1


def test_gold_set_has_thirty_valid_provisional_cases() -> None:
    from experiments.rag.gold import load_gold_set, validate_gold_set

    manifest = load_manifest(MANIFEST_PATH)
    payload = load_gold_set(GOLD_PATH)

    assert validate_gold_set(payload, manifest) == []
    assert payload["labels_reviewed"] is False
    assert payload["status"] == "provisional"
    assert len({case["id"] for case in payload["cases"]}) == 30
    assert any(case["expected"] == [] for case in payload["cases"])
    assert any("forbidden_document_ids" in case for case in payload["cases"])


def test_gold_validation_catches_unknown_documents_and_duplicate_ids() -> None:
    from experiments.rag.gold import load_gold_set, validate_gold_set

    manifest = load_manifest(MANIFEST_PATH)
    payload = load_gold_set(GOLD_PATH)
    payload = {
        **payload,
        "cases": [
            {
                "id": "q-001",
                "question": "Duplicate?",
                "expected": [{"document_id": "doc-missing", "section": "X"}],
                "tags": ["negative"],
            },
            {
                "id": "q-001",
                "question": "Duplicate?",
                "expected": [],
                "tags": "not-a-list",
            },
        ],
    }

    errors = validate_gold_set(payload, manifest)
    joined = "\n".join(errors)

    assert "duplicate case id" in joined
    assert "not in the manifest" in joined
    assert "tags must be a list" in joined
    assert "expected 30 cases" in joined


def test_document_spec_requires_a_resolved_source_path(tmp_path: Path) -> None:
    spec = DocumentSpec(
        id="doc-no-path",
        title="No path",
        source="missing.md",
        source_type="markdown",
        version="1.0",
    )

    from support_agent.rag.loaders import LoaderError

    with pytest.raises(LoaderError, match="no resolved path"):
        load_document(spec)


class _FakeResponse:
    def __init__(self, payload: object) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *_args: object) -> bool:
        return False


def _ollama_probe_urlopen(dimensions: int, calls: list[str] | None = None):
    def fake_urlopen(request: object, timeout: float | None = None):
        del timeout
        url = str(getattr(request, "full_url", ""))
        if calls is not None:
            calls.append(url)
        if url.endswith("/api/embed"):
            body = json.loads(getattr(request, "data", b"{}").decode("utf-8"))
            inputs = body.get("input") or []
            if isinstance(inputs, str):
                inputs = [inputs]
            return _FakeResponse(
                {
                    "model": body.get("model"),
                    "embeddings": [
                        [1.0 / max(1, dimensions)] * dimensions
                        for _ in inputs
                    ],
                }
            )
        if url.endswith("/api/show"):
            return _FakeResponse(
                {
                    "capabilities": ["embedding"],
                    "model_info": {
                        "nomic-bert.embedding_length": dimensions
                    },
                }
            )
        raise OSError(f"unexpected url: {url}")

    return fake_urlopen


class _RecordingStore:
    def __init__(self, dimension: int) -> None:
        self.dimension = dimension
        self.started: list[dict] = []
        self.upserted: list[dict] = []
        self.finished: list[dict] = []

    def start_ingestion_run(self, **kwargs: object) -> None:
        self.started.append(dict(kwargs))

    def cached_embeddings(self, texts, provider) -> list[list[float]]:
        assert provider.dimensions == self.dimension
        return [[0.1] * self.dimension for _ in texts]

    def upsert_document(
        self,
        document,
        chunks,
        embeddings,
        *,
        strategy: str,
        model: str,
        dimension: int,
        corpus_version: str = "",
    ) -> dict:
        self.upserted.append(
            {
                "chunks": len(chunks),
                "embeddings": len(embeddings),
                "strategy": strategy,
                "model": model,
                "dimension": dimension,
                "corpus_version": corpus_version,
            }
        )
        return {"status": "inserted", "chunks": len(chunks)}

    def finish_ingestion_run(self, run_id: str, **kwargs: object) -> None:
        self.finished.append({"run_id": run_id, **kwargs})


def test_settings_default_ollama_model_and_dimension() -> None:
    settings = RagSettings.from_env({"EMBEDDING_PROVIDER": "ollama"})
    assert settings.embedding_provider == "ollama"
    assert settings.embedding_model == "nomic-embed-text"
    assert settings.embedding_dim == 768
    assert settings.ollama_base_url == "http://127.0.0.1:11434"


def test_cli_provider_override_selects_ollama_defaults(
    monkeypatch,
) -> None:
    for name in (
        "EMBEDDING_PROVIDER",
        "EMBEDDING_MODEL",
        "EMBEDDING_DIM",
        "OLLAMA_EMBEDDING_MODEL",
        "OLLAMA_BASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("EMBEDDING_PROVIDER", "gemini")

    args = _parser().parse_args(["--embedding-provider", "ollama"])
    settings = _settings(args)

    assert settings.embedding_provider == "ollama"
    assert settings.embedding_model == "nomic-embed-text"
    assert settings.embedding_dim == 768

    monkeypatch.setenv("OLLAMA_EMBEDDING_MODEL", "mxbai-embed-large")
    args = _parser().parse_args(["--embedding-provider", "ollama"])
    settings = _settings(args)
    assert settings.embedding_model == "mxbai-embed-large"


def test_resolve_embedding_dimensions_probes_real_ollama_response(
    monkeypatch,
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        urllib.request, "urlopen", _ollama_probe_urlopen(8, calls)
    )
    provider = OllamaEmbeddingProvider("nomic-embed-text")
    assert provider.dimensions == 0

    dimensions = resolve_embedding_dimensions(
        provider, expected_dimensions=8
    )

    assert dimensions == 8
    assert provider.dimensions == 8
    assert any(url.endswith("/api/embed") for url in calls)


def test_resolve_embedding_dimensions_rejects_store_mismatch(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        urllib.request, "urlopen", _ollama_probe_urlopen(8)
    )
    provider = OllamaEmbeddingProvider("nomic-embed-text")

    with pytest.raises(EmbeddingError, match="configured for 16 dimensions"):
        resolve_embedding_dimensions(provider, expected_dimensions=16)


def test_ingest_preflight_uses_discovered_dimensions_for_storage(
    tmp_path: Path, monkeypatch
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        urllib.request, "urlopen", _ollama_probe_urlopen(8, calls)
    )
    provider = OllamaEmbeddingProvider("nomic-embed-text")
    store = _RecordingStore(dimension=8)

    report = ingest_manifest(
        MANIFEST_PATH,
        store=store,
        embedder=provider,
        strategy="recursive",
        dry_run=False,
        report_dir=tmp_path,
    )

    assert report["status"] == "completed"
    assert report["embedding_dim"] == 8
    assert provider.dimensions == 8
    assert store.started[0]["dimension"] == 8
    assert store.started[0]["model"] == "nomic-embed-text"
    assert store.upserted[0]["dimension"] == 8
    assert any(url.endswith("/api/embed") for url in calls)


def test_ingest_preflight_rejects_dimension_mismatch_before_writing(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(
        urllib.request, "urlopen", _ollama_probe_urlopen(8)
    )
    provider = OllamaEmbeddingProvider("nomic-embed-text")
    store = _RecordingStore(dimension=16)

    with pytest.raises(EmbeddingError, match="configured for 16 dimensions"):
        ingest_manifest(
            MANIFEST_PATH,
            store=store,
            embedder=provider,
            strategy="recursive",
            dry_run=False,
            report_dir=tmp_path,
        )

    assert store.started == []
    assert store.upserted == []
    assert not list(tmp_path.glob("*.json"))


def test_ingest_preflight_fails_closed_when_ollama_unavailable(
    tmp_path: Path, monkeypatch
) -> None:
    def unreachable(*_args: object, **_kwargs: object):
        raise OSError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", unreachable)
    provider = OllamaEmbeddingProvider("nomic-embed-text")
    store = _RecordingStore(dimension=8)

    with pytest.raises(EmbeddingError, match="Ollama request failed"):
        ingest_manifest(
            MANIFEST_PATH,
            store=store,
            embedder=provider,
            strategy="recursive",
            dry_run=False,
            report_dir=tmp_path,
        )

    assert store.started == []
    assert store.upserted == []
