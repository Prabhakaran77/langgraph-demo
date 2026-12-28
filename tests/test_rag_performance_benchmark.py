"""Tests for the RAG performance and large-document benchmark module."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import List

import pytest

from experiments.rag.performance_benchmark import (
    DEFAULT_PAGE_SIZES,
    STRATEGIES,
    benchmark_chunking_strategies,
    benchmark_embedding_cache,
    benchmark_repeated_indexing,
    benchmark_retrieval,
    build_synthetic_document,
    build_synthetic_markdown,
    chunking_csv_rows,
    embedding_cache_csv_rows,
    embedding_evidence,
    export_csv,
    export_json,
    indexing_csv_rows,
    main,
    render_markdown,
    retrieval_csv_rows,
    run_benchmark,
    write_synthetic_pdf,
)
from support_agent.rag.chunking import ChunkingError, chunk_document
from support_agent.rag.embeddings import FakeEmbeddingProvider
from support_agent.rag.loaders import load_document
from support_agent.rag.models import DocumentSpec, LoadedDocument, TextBlock
from support_agent.rag.settings import ConfigurationError, RagSettings


def _document(
    blocks: List[TextBlock], *, source_type: str = "markdown"
) -> LoadedDocument:
    return LoadedDocument(
        spec=DocumentSpec(
            id="doc-limit-test",
            title="Limit test",
            source="limit.md",
            source_type=source_type,
            version="1.0",
        ),
        blocks=tuple(blocks),
        checksum="0" * 64,
    )


def test_synthetic_documents_have_identical_prefix_and_metadata() -> None:
    assert DEFAULT_PAGE_SIZES == (10, 100, 500)
    assert set(STRATEGIES) == {
        "fixed",
        "recursive",
        "heading",
        "sentence",
        "structure",
        "sliding_window",
        "semantic",
        "semantic_embedding",
        "parent_child",
    }
    ten = build_synthetic_document(10, source_type="pdf")
    hundred = build_synthetic_document(100, source_type="pdf")
    five_hundred = build_synthetic_document(500, source_type="pdf")

    assert [block.text for block in ten.blocks] == [
        block.text for block in hundred.blocks[:10]
    ]
    assert [block.text for block in ten.blocks] == [
        block.text for block in five_hundred.blocks[:10]
    ]
    assert [block.page for block in five_hundred.blocks] == list(
        range(1, 501)
    )
    even = five_hundred.blocks[1]
    odd = five_hundred.blocks[0]
    assert even.has_table is True
    assert even.table_count == 1
    assert "| Step | Action |" in even.text
    assert odd.has_table is False
    assert odd.table_count == 0
    assert even.headings == ("VPN Manual", "Section 2")


def test_all_implemented_strategies_are_benchmarked_with_actual_measurements() -> None:
    report = benchmark_chunking_strategies(
        page_sizes=(2, 3),
        strategies=STRATEGIES,
    )

    assert report["embedding"]["is_fake"] is True
    assert report["embedding"]["evidence_level"] == "offline-fake-provider"
    for page_count in ("2", "3"):
        assert set(report["results"][page_count]) == set(STRATEGIES)
        for strategy in STRATEGIES:
            record = report["results"][page_count][strategy]
            assert record["available"] is True, (page_count, strategy, record)
            assert record["error_type"] == ""
            assert record["duration_ms"] >= 0
            assert record["duration_runs_ms"]
            assert record["chunk_count"] > 0
            assert record["avg_chunk_chars"] > 0
            assert record["max_chunk_chars"] >= record["avg_chunk_chars"]
            assert record["min_chunk_chars"] <= record["avg_chunk_chars"]
            memory = record["memory"]
            assert memory["tracemalloc_measured"] is True
            assert memory["tracemalloc_peak_bytes"] > 0
            preservation = record["metadata_preservation"]
            assert preservation["all_required_present"] is True
            assert preservation["chunks_with_required_keys"] == record[
                "chunk_count"
            ]
            assert preservation["with_source"] == record["chunk_count"]
            assert preservation["with_strategy"] == record["chunk_count"]
    assert report["results"]["3"]["fixed"]["metadata_preservation"][
        "page_boundary_crossing_chunks"
    ] > 0
    assert report["results"]["3"]["fixed"]["overlap"]["metadata_reported"] is True
    assert (
        report["results"]["3"]["sentence"]["overlap"][
            "measured_adjacent_pairs_with_overlap"
        ]
        > 0
    )


def test_benchmark_reports_oversized_documents_gracefully() -> None:
    report = benchmark_chunking_strategies(
        page_sizes=(5,),
        strategies=("fixed", "recursive"),
        max_document_pages=3,
    )

    for strategy in ("fixed", "recursive"):
        record = report["results"]["5"][strategy]
        assert record["available"] is False
        assert record["error_type"] == "ChunkingError"
        assert "3-page limit" in record["reason"]
        assert record["chunk_count"] == 0
        assert record["duration_ms"] >= 0


def test_configurable_document_limits_via_arguments_settings_and_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = _document(
        [
            TextBlock(text="a" * 100, page=1),
            TextBlock(text="b" * 100, page=2),
            TextBlock(text="c" * 100, page=3),
        ]
    )

    with pytest.raises(ChunkingError, match="50-character limit"):
        chunk_document(document, strategy="fixed", max_document_chars=50)
    with pytest.raises(ChunkingError, match="2-page limit"):
        chunk_document(document, strategy="fixed", max_document_pages=2)
    with pytest.raises(ChunkingError, match="1-chunk limit"):
        chunk_document(
            document, strategy="fixed", chunk_size=100, max_chunks=1
        )
    with pytest.raises(ChunkingError, match="max_document_chars"):
        chunk_document(document, strategy="fixed", max_document_chars=0)

    settings = RagSettings.from_env({"RAG_MAX_DOCUMENT_PAGES": "2"})
    assert settings.max_document_pages == 2
    assert settings.public_summary()["max_document_pages"] == 2
    with pytest.raises(ChunkingError, match="2-page limit"):
        chunk_document(document, strategy="fixed", settings=settings)
    with pytest.raises(ConfigurationError, match="RAG_MAX_DOCUMENT_CHARS"):
        RagSettings(max_document_chars=0).validate()

    monkeypatch.setenv("RAG_MAX_DOCUMENT_CHARS", "150")
    with pytest.raises(ChunkingError, match="150-character limit"):
        chunk_document(document, strategy="fixed")


def test_large_real_pdf_preserves_pages_and_crosses_page_boundaries(
    tmp_path: Path,
) -> None:
    pdf_path = write_synthetic_pdf(tmp_path / "large-vpn.pdf", 30)
    spec = DocumentSpec(
        id="doc-large-pdf",
        title="Large Synthetic PDF",
        source="large-vpn.pdf",
        source_type="pdf",
        version="1.0",
        path=pdf_path,
    )

    loaded = load_document(spec)

    assert len(loaded.blocks) == 30
    assert [block.page for block in loaded.blocks] == list(range(1, 31))
    assert "page 1." in loaded.blocks[0].text
    assert "page 30." in loaded.blocks[-1].text
    with pytest.raises(ChunkingError, match="5-page limit"):
        chunk_document(
            loaded, strategy="fixed", max_document_pages=5
        )

    chunks = chunk_document(
        loaded,
        strategy="fixed",
        chunk_size=700,
        chunk_overlap=0,
    )
    assert chunks
    assert all(
        chunk.metadata["page_start"] <= chunk.metadata["page_end"]
        for chunk in chunks
    )
    assert any(
        chunk.metadata["page_end"] > chunk.metadata["page_start"]
        for chunk in chunks
    )
    assert all(
        {"source", "source_type", "strategy", "heading", "headings"}
        <= set(chunk.metadata)
        for chunk in chunks
    )


def test_large_markdown_tables_and_long_sections_preserve_metadata(
    tmp_path: Path,
) -> None:
    markdown_path = tmp_path / "large-vpn.md"
    markdown_path.write_text(
        build_synthetic_markdown(30), encoding="utf-8"
    )
    spec = DocumentSpec(
        id="doc-large-markdown",
        title="Large Synthetic Markdown",
        source="large-vpn.md",
        source_type="markdown",
        version="1.0",
        path=markdown_path,
    )

    loaded = load_document(spec)

    assert len(loaded.blocks) >= 30
    table_blocks = [
        block for block in loaded.blocks if block.has_table
    ]
    assert table_blocks
    assert all(block.table_count >= 1 for block in table_blocks)
    assert any(
        "Section 1" in block.section for block in loaded.blocks
    )

    chunks = chunk_document(
        loaded,
        strategy="recursive",
        chunk_size=260,
        chunk_overlap=40,
    )
    assert chunks
    assert max(len(chunk.content) for chunk in chunks) <= 260
    assert any(chunk.metadata["has_table"] for chunk in chunks)
    assert any(chunk.metadata["table_count"] >= 1 for chunk in chunks)
    assert all(
        chunk.metadata["source"] == "large-vpn.md"
        and chunk.metadata["source_type"] == "markdown"
        and chunk.metadata["strategy"] == "recursive"
        for chunk in chunks
    )

    long_section = _document(
        [
            TextBlock(
                text=" ".join(
                    ["This long VPN section repeats configuration guidance."]
                    * 60
                ),
                section="Long Section",
                headings=("Manual", "Long Section"),
            )
        ]
    )
    long_chunks = chunk_document(
        long_section,
        strategy="recursive",
        chunk_size=200,
        chunk_overlap=20,
    )
    assert len(long_chunks) > 1
    assert all(
        chunk.metadata["heading"] == "Long Section"
        and chunk.metadata["headings"] == ["Manual", "Long Section"]
        for chunk in long_chunks
    )


def test_embedding_cache_cold_vs_warm_records_calls_hits_misses_and_time() -> None:
    report = benchmark_embedding_cache()

    assert report["embedding"]["is_fake"] is True
    assert report["embedding"]["live"] is False
    assert "OFFLINE FAKE PROVIDER" in report["embedding"]["label"]
    assert report["text_count"] == 10
    assert report["unique_text_count"] == 10
    assert report["vectors_equal"] is True

    cold = report["cold"]
    warm = report["warm"]
    assert cold["provider_document_calls"] == 1
    assert cold["provider_document_items"] == 10
    assert cold["provider_query_calls"] == 1
    assert cold["cache_hits"] == 0
    assert cold["cache_misses"] == 11
    assert cold["duration_ms"] >= 0

    assert warm["provider_document_calls"] == 0
    assert warm["provider_document_items"] == 0
    assert warm["provider_query_calls"] == 0
    assert warm["cache_hits"] == 11
    assert warm["cache_misses"] == 0
    assert warm["tokens_used"] == 0
    assert warm["cache_hits_total"] == 11
    assert warm["duration_ms"] >= 0


def test_repeated_indexing_reuses_disk_cache_for_unchanged_corpus() -> None:
    report = benchmark_repeated_indexing()

    assert report["embedding"]["is_fake"] is True
    assert report["document_count"] >= 1
    assert report["chunk_count"] > 0
    initial = report["initial"]
    repeated = report["repeated"]
    assert initial["provider_document_calls"] >= 1
    assert initial["provider_document_items"] == report["chunk_count"]
    assert initial["embedding_cache_hits"] == 0
    assert initial["embedding_cache_misses"] == report["chunk_count"]
    assert initial["cache_file_exists"] is True
    assert initial["duration_ms"] >= 0

    assert repeated["provider_document_calls"] == 0
    assert repeated["provider_document_items"] == 0
    assert repeated["embedding_cache_hits"] == report["chunk_count"]
    assert repeated["embedding_cache_misses"] == 0
    assert repeated["unchanged_chunk_count"] is True
    assert repeated["unchanged_vector_count"] is True
    assert repeated["vector_count"] == initial["vector_count"]
    assert repeated["duration_ms"] >= 0


def test_retrieval_benchmark_measures_latency_and_recall_at_five() -> None:
    report = benchmark_retrieval(strategies=("recursive",))

    assert report["k"] == 5
    assert report["dataset"]["version"] == "rag-gold-v1"
    assert report["dataset"]["case_count"] == 30
    assert report["dataset"]["labels_reviewed"] is False
    assert report["embedding"]["is_fake"] is True
    result = report["results"]["recursive"]
    assert result["available"] is True
    assert result["chunk_count"] > 0
    for retriever in ("bm25", "dense_hash_256"):
        metrics = result["retrievers"][retriever]
        assert metrics["cases"] == 30
        assert 0.0 <= metrics["recall@5"] <= 1.0
        assert metrics["latency_p50_ms"] >= 0
        assert metrics["latency_p95_ms"] >= metrics["latency_p50_ms"]
        assert metrics["leakage_cases"] == 0
        assert metrics["query_runs"] == 30


def test_embedding_evidence_distinguishes_fake_custom_and_live() -> None:
    fake = FakeEmbeddingProvider(dimensions=8)
    fake_report = embedding_evidence(fake)
    assert fake_report["is_fake"] is True
    assert fake_report["live"] is False
    assert fake_report["evidence_level"] == "offline-fake-provider"
    assert "OFFLINE FAKE PROVIDER" in fake_report["label"]
    assert embedding_evidence(fake, live=True)["live"] is False

    class CustomProvider:
        model = "custom-model-v1"
        provider = "custom"

        def embed_documents(self, texts):
            return [[1.0, 0.0] for _ in texts]

        def embed_query(self, text):
            return [1.0, 0.0]

    custom_offline = embedding_evidence(CustomProvider())
    assert custom_offline["is_fake"] is False
    assert custom_offline["live"] is False
    assert custom_offline["evidence_level"] == "offline-custom-provider"
    custom_live = embedding_evidence(CustomProvider(), live=True)
    assert custom_live["live"] is True
    assert custom_live["evidence_level"] == "live-embedding-provider"
    assert "REAL EMBEDDING PROVIDER" in custom_live["label"]


def test_markdown_report_and_json_csv_exports_use_measured_values(
    tmp_path: Path,
) -> None:
    report = run_benchmark(
        page_sizes=(2,),
        strategies=("fixed", "recursive"),
        measure_memory=False,
    )
    markdown = render_markdown(report)

    assert "RAG Performance & Large Document Benchmark" in markdown
    assert "OFFLINE FAKE PROVIDER" in markdown
    assert "not semantic quality" in markdown
    assert "| Strategy | Available | Duration ms |" in markdown
    assert "**Chunk count by strategy**" in markdown
    assert "**Chunking duration by strategy (ms)**" in markdown
    assert "**Recall@5 by strategy (bm25)**" in markdown
    assert "fallback" not in markdown.lower()
    fixed = report["chunking"]["results"]["2"]["fixed"]
    assert f"| fixed | yes | {fixed['duration_ms']:.3f} |" in markdown
    assert str(fixed["chunk_count"]) in markdown

    json_path = export_json(report, tmp_path / "benchmark.json")
    assert json.loads(json_path.read_text(encoding="utf-8")) == report

    csv_path = export_csv(report, tmp_path / "benchmark.csv")
    csv_text = csv_path.read_text(encoding="utf-8")
    assert "section,record,metric,value" in csv_text
    assert "chunk_count" in csv_text
    assert "fixed" in csv_text
    assert "embedding_cache" in csv_text
    assert "retrieval" in csv_text
    assert "recall@5" in csv_text

    split_dir = export_csv(report, tmp_path / "tables")
    for name in (
        "chunking.csv",
        "embedding_cache.csv",
        "indexing.csv",
        "retrieval.csv",
    ):
        assert (split_dir / name).exists()

    with (split_dir / "chunking.csv").open(
        newline="", encoding="utf-8"
    ) as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 2
    assert {row["strategy"] for row in rows} == {"fixed", "recursive"}
    assert chunking_csv_rows(report)[0]["document_pages"] == 2
    assert embedding_cache_csv_rows(report)[0]["run"] == "cold"
    assert indexing_csv_rows(report)[0]["run"] == "initial"
    assert retrieval_csv_rows(report)[0]["strategy"] == "fixed"


def test_cli_exports_json_csv_and_markdown(
    tmp_path: Path,
) -> None:
    json_path = tmp_path / "out.json"
    csv_path = tmp_path / "out.csv"
    markdown_path = tmp_path / "out.md"

    code = main(
        [
            "--page-sizes",
            "2",
            "--strategies",
            "fixed",
            "--print-format",
            "none",
            "--json-out",
            str(json_path),
            "--csv-out",
            str(csv_path),
            "--markdown-out",
            str(markdown_path),
        ]
    )

    assert code == 0
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["benchmark_version"] == "rag-performance-benchmark-v1"
    assert payload["embedding_evidence"]["is_fake"] is True
    assert "fixed" in csv_path.read_text(encoding="utf-8")
    markdown = markdown_path.read_text(encoding="utf-8")
    assert "RAG Performance & Large Document Benchmark" in markdown
    assert "| fixed | yes |" in markdown
