"""Tests for the independent RAG Evaluation Playground module."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pytest

from support_agent.playground.errors import PlaygroundNotFoundError
from support_agent.playground.service import PlaygroundService
from support_agent.rag.access import RetrievalAccess

ALICE = RetrievalAccess(
    tenant_id="demo", principal_id="employee:alice", acl_tags=("employee",)
)
BOB = RetrievalAccess(
    tenant_id="demo", principal_id="employee:bob", acl_tags=("employee",)
)

STAGE_ORDER = [
    "user_query",
    "knowledge_base_retrieval",
    "ranked_documents",
    "gold_set_comparison",
    "metric_calculation",
    "evaluation_results",
]

HYBRID_DOC = """# Hybrid Search Overview

Hybrid search combines BM25 lexical retrieval with dense vector retrieval.
Hybrid search benefits include better recall when exact words and semantic
meaning both matter. Reciprocal rank fusion merges the candidate lists.
"""

EVALUATION_DOC = """# Retrieval Evaluation Metrics Guide

Recall@K measures how many expected relevant documents appear in the top K
results. MRR measures the rank of the first relevant document. nDCG measures
ranking quality with higher weight for relevant documents near the top.
"""


def _service(tmp_path: Path) -> PlaygroundService:
    return PlaygroundService(
        runtime=None,
        platform=None,
        db_path=tmp_path / "rag-evaluation.sqlite3",
    )


def _run(
    service: PlaygroundService,
    config: dict[str, Any],
    access: RetrievalAccess = ALICE,
) -> dict[str, Any]:
    result = service.execute_lab(
        access, "rag-evaluation", config=config, async_mode=False
    )
    run = result["run"]
    assert run["status"] == "succeeded", run.get("error")
    return run


def test_default_single_query_evaluates_sample_knowledge_base(tmp_path) -> None:
    service = _service(tmp_path)
    run = _run(service, {})
    payload = run["result"]["result"]
    assert payload["mode"] == "single"
    assert payload["query"] == "What are the benefits of hybrid search?"
    assert payload["top_k"] == 3
    assert payload["knowledge_base"]["source"] == "builtin_sample"
    assert payload["knowledge_base"]["synthetic"] is True
    assert payload["knowledge_base"]["document_count"] == 5
    assert payload["pipeline"]["stage_order"] == STAGE_ORDER
    stages = payload["pipeline"]["stages"]
    assert [item["id"] for item in stages] == STAGE_ORDER
    for stage in stages:
        assert stage["name"]
        assert stage["purpose"]
        assert stage["status"] == "completed"
        assert "input" in stage and "processing" in stage and "output" in stage
        assert isinstance(stage["duration_ms"], (int, float))
    case = payload["single"]
    assert case is not None
    assert case["retrieved_count"] == 3
    assert [item["title"] for item in case["retrieved"]] == [
        "Hybrid Search Overview",
        "Reciprocal Rank Fusion Explained",
        "BM25 and Dense Retrieval Comparison",
    ]
    assert all(item["relevant"] for item in case["retrieved"])
    assert case["gold_set"]["found_count"] == 3
    assert case["gold_set"]["missing_count"] == 0
    assert case["metrics"]["recall_at_k"] == 1.0
    assert case["metrics"]["mrr"] == 1.0
    assert case["metrics"]["ndcg_at_k"] == 1.0
    assert case["metrics"]["precision_at_k"] == 1.0
    assert case["calculations"]["recall_at_k"]["numerator"] == 3
    assert case["calculations"]["recall_at_k"]["denominator"] == 3
    assert case["calculations"]["mrr"]["first_relevant_rank"] == 1
    assert "3 / 3 = 1.0" in case["calculations"]["recall_at_k"]["substitution"]
    assert case["summaries"]["recall_at_k"] == (
        "Found 3 of 3 expected relevant document(s) in the top 3."
    )
    assert "vpn" not in json.dumps(run, default=str).casefold()


def test_single_query_metrics_reflect_real_ranking_positions(tmp_path) -> None:
    service = _service(tmp_path)
    run = _run(
        service,
        {
            "query": "How does BM25 compare with dense retrieval?",
            "expected_documents": (
                "BM25 and Dense Retrieval Comparison\n"
                "Hybrid Search Overview"
            ),
            "top_k": 3,
        },
    )
    case = run["result"]["result"]["single"]
    assert [item["title"] for item in case["retrieved"]] == [
        "BM25 and Dense Retrieval Comparison",
        "Reciprocal Rank Fusion Explained",
        "Hybrid Search Overview",
    ]
    assert [item["relevant"] for item in case["retrieved"]] == [True, False, True]
    assert case["metrics"]["recall_at_k"] == 1.0
    assert case["metrics"]["mrr"] == 1.0
    assert case["metrics"]["ndcg_at_k"] == 0.9197
    assert case["gold_set"]["found_count"] == 2
    assert case["gold_set"]["missing_count"] == 0


def test_missing_expected_document_is_reported_in_gold_set(tmp_path) -> None:
    service = _service(tmp_path)
    run = _run(
        service,
        {
            "query": "What are the benefits of hybrid search?",
            "expected_documents": (
                "Hybrid Search Overview\n"
                "Nonexistent Benchmark Document"
            ),
            "top_k": 3,
        },
    )
    case = run["result"]["result"]["single"]
    assert case["gold_set"]["expected_count"] == 2
    assert case["gold_set"]["found_count"] == 1
    assert case["gold_set"]["missing_count"] == 0
    assert case["gold_set"]["unmatched_count"] == 1
    unmatched = case["gold_set"]["unmatched"][0]
    assert unmatched["label"] == "Nonexistent Benchmark Document"
    assert unmatched["matched_to_corpus"] is False
    assert unmatched["found"] is False
    assert case["metrics"]["recall_at_k"] == 0.5


def test_zero_hit_query_reports_zero_metrics(tmp_path) -> None:
    service = _service(tmp_path)
    run = _run(
        service,
        {
            "query": "zzzz qqqq",
            "expected_documents": "Hybrid Search Overview",
            "top_k": 3,
        },
    )
    case = run["result"]["result"]["single"]
    assert case["retrieved"] == []
    assert case["metrics"]["recall_at_k"] == 0.0
    assert case["metrics"]["mrr"] == 0.0
    assert case["metrics"]["ndcg_at_k"] == 0.0
    assert case["gold_set"]["missing_count"] == 1
    assert case["summaries"]["mrr"] == (
        "No relevant document appeared in the retrieved results."
    )


def test_benchmark_mode_averages_metrics_across_multiple_queries(
    tmp_path,
) -> None:
    service = _service(tmp_path)
    run = _run(service, {"mode": "benchmark", "top_k": 3})
    payload = run["result"]["result"]
    benchmark = payload["benchmark"]
    assert payload["single"] is None
    assert benchmark is not None
    assert benchmark["test_query_count"] == 4
    assert benchmark["successful_evaluations"] == 4
    assert benchmark["queries_with_relevant_hits"] == 4
    assert benchmark["k"] == 3
    assert benchmark["dataset_source"] == "builtin_benchmark_dataset"
    assert len(benchmark["cases"]) == 4
    assert benchmark["average_metrics"] == {
        "average_recall_at_k": 0.875,
        "average_mrr": 0.8333,
        "average_ndcg_at_k": 0.8066,
        "average_precision_at_k": 0.5833,
    }
    # Averages are the actual means of the per-case metrics.
    cases = benchmark["cases"]
    assert round(
        sum(item["metrics"]["recall_at_k"] for item in cases) / len(cases), 4
    ) == benchmark["average_metrics"]["average_recall_at_k"]
    assert round(
        sum(item["metrics"]["mrr"] for item in cases) / len(cases), 4
    ) == benchmark["average_metrics"]["average_mrr"]
    assert round(
        sum(item["metrics"]["ndcg_at_k"] for item in cases) / len(cases), 4
    ) == benchmark["average_metrics"]["average_ndcg_at_k"]
    last = cases[-1]
    assert last["query"] == "How is retrieval quality evaluated?"
    assert last["metrics"]["recall_at_k"] == 0.5
    assert last["gold_set"]["missing_count"] == 1
    assert "vpn" not in json.dumps(run, default=str).casefold()


def test_user_documents_dataset_and_access_isolation(tmp_path) -> None:
    service = _service(tmp_path)
    hybrid_doc = service.upload_document(
        ALICE,
        filename="hybrid-search.md",
        content=HYBRID_DOC,
        module_id="rag-evaluation",
    )["document"]
    eval_doc = service.upload_document(
        ALICE,
        filename="evaluation-guide.md",
        content=EVALUATION_DOC,
        module_id="rag-evaluation",
    )["document"]
    assert hybrid_doc["title"] == "Hybrid Search Overview"
    assert eval_doc["title"] == "Retrieval Evaluation Metrics Guide"

    run = _run(
        service,
        {
            "query": "What are the benefits of hybrid search?",
            "expected_documents": "Hybrid Search Overview",
            "document_ids": [hybrid_doc["id"]],
            "top_k": 2,
        },
    )
    payload = run["result"]["result"]
    assert payload["knowledge_base"]["source"] == "user_documents"
    assert payload["knowledge_base"]["synthetic"] is False
    assert payload["knowledge_base"]["document_count"] == 1
    case = payload["single"]
    assert case["retrieved"]
    assert all(
        item["document_id"] == hybrid_doc["id"] for item in case["retrieved"]
    )
    assert case["metrics"]["recall_at_k"] == 1.0
    assert "Nimbus Notes" not in json.dumps(run, default=str)
    assert run["lineage"]["documents"][0]["id"] == hybrid_doc["id"]

    # A saved dataset works as a benchmark source for the same caller.
    dataset = service.create_dataset(
        ALICE,
        name="Hybrid evaluation benchmark",
        items=[
            {
                "input": "What are the benefits of hybrid search?",
                "expected": "Hybrid Search Overview",
                "metadata": {"document_id": hybrid_doc["id"]},
            },
            {
                "input": "How is retrieval quality measured?",
                "expected": "Retrieval Evaluation Metrics Guide",
                "metadata": {"document_id": eval_doc["id"]},
            },
        ],
        document_ids=[hybrid_doc["id"], eval_doc["id"]],
        module_id="rag-evaluation",
    )["dataset"]
    benchmark_run = _run(
        service,
        {
            "mode": "benchmark",
            "dataset_id": dataset["id"],
            "document_ids": [hybrid_doc["id"], eval_doc["id"]],
            "top_k": 2,
        },
    )
    benchmark = benchmark_run["result"]["result"]["benchmark"]
    assert benchmark["dataset_source"] == "saved_dataset"
    assert benchmark["test_query_count"] == 2
    assert benchmark["successful_evaluations"] == 2
    assert len(benchmark["cases"]) == 2

    with pytest.raises(PlaygroundNotFoundError):
        service.execute_lab(
            BOB,
            "rag-evaluation",
            config={
                "query": "What are the benefits of hybrid search?",
                "expected_documents": "Hybrid Search Overview",
                "document_ids": [hybrid_doc["id"]],
            },
            async_mode=False,
        )
    with pytest.raises(PlaygroundNotFoundError):
        service.execute_lab(
            BOB,
            "rag-evaluation",
            config={
                "mode": "benchmark",
                "dataset_id": dataset["id"],
                "document_ids": [hybrid_doc["id"]],
            },
            async_mode=False,
        )


def _make_pdf(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length "
        + str(len(stream)).encode()
        + b" >>\nstream\n"
        + stream
        + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{index} 0 obj\n".encode())
        out.extend(obj)
        out.extend(b"\nendobj\n")
    xref = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        out.extend(f"{offset:010d} 00000 n \n".encode())
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)


def _upload_pdf(
    service: PlaygroundService,
    *,
    filename: str = "sample_hr_policy_handbook_10_pages.pdf",
    text: str = (
        "Sample Employee HR Policy Handbook. Remote work is available for up "
        "to three days per week. Flexible work arrangements are also available."
    ),
) -> dict[str, Any]:
    return service.upload_document(
        ALICE,
        filename=filename,
        content_base64=base64.b64encode(_make_pdf(text)).decode("ascii"),
        chunk_strategy="recursive",
        chunk_size=360,
        chunk_overlap=40,
        module_id="rag-evaluation",
    )["document"]


def test_uploaded_pdf_with_stale_sample_gold_set_reports_unmatched_zero(
    tmp_path,
) -> None:
    service = _service(tmp_path)
    uploaded = _upload_pdf(service)
    assert uploaded["filename"] == "sample_hr_policy_handbook_10_pages.pdf"
    assert uploaded["status"] == "indexed"
    run = _run(
        service,
        {
            "query": "Tell me about remote work",
            "expected_documents": (
                "Retrieval Evaluation Metrics Guide\n"
                "Hybrid Search Overview"
            ),
            "document_ids": [uploaded["id"]],
            "top_k": 3,
        },
    )
    payload = run["result"]["result"]
    case = payload["single"]
    assert case["retrieved"]
    top = case["retrieved"][0]
    assert top["document_id"] == uploaded["id"]
    assert top["filename"] == "sample_hr_policy_handbook_10_pages.pdf"
    # Relevance is explicit Gold Set membership, never inferred from content.
    assert top["relevant"] is False
    assert top["relevance_reason"] == "Not listed in the Gold Set."
    assert case["metrics"]["recall_at_k"] == 0.0
    assert case["metrics"]["mrr"] == 0.0
    assert case["metrics"]["ndcg_at_k"] == 0.0
    assert case["gold_set"]["unmatched_count"] == 2
    assert case["gold_set"]["missing_count"] == 0
    statuses = [row["status"] for row in case["gold_set"]["rows"]]
    assert statuses == ["unmatched", "unmatched"]
    for row in case["gold_set"]["rows"]:
        assert row["matched_to_corpus"] is False
        assert row["found"] is False
        assert row["match_explanation"]
    assert "match the selected knowledge base" in case["zero_score_explanation"]
    assert "did not match any document" in case["summaries"]["recall_at_k"]


def test_uploaded_pdf_referenced_by_id_is_relevant_and_metrics_agree(
    tmp_path,
) -> None:
    service = _service(tmp_path)
    uploaded = _upload_pdf(service)
    run = _run(
        service,
        {
            "query": "Tell me about remote work",
            "expected_document_ids": [uploaded["id"]],
            "expected_documents": "",
            "document_ids": [uploaded["id"]],
            "top_k": 3,
        },
    )
    case = run["result"]["result"]["single"]
    relevant_ids = set(case["expected_document_ids"])
    assert relevant_ids == {uploaded["id"]}
    for document in case["retrieved"]:
        assert document["relevant"] is (document["document_id"] in relevant_ids)
    top = case["retrieved"][0]
    assert top["relevant"] is True
    assert "Listed in the Gold Set" in top["relevance_reason"]
    assert case["gold_set"]["found_count"] == 1
    assert case["gold_set"]["missing_count"] == 0
    assert case["gold_set"]["unmatched_count"] == 0
    assert case["gold_set"]["rows"][0]["status"] == "found"
    assert case["gold_set"]["rows"][0]["retrieved_rank"] == 1
    assert case["metrics"]["recall_at_k"] == 1.0
    assert case["metrics"]["mrr"] == 1.0
    assert case["metrics"]["ndcg_at_k"] == 1.0
    assert case["calculations"]["recall_at_k"]["substitution"] == "1 / 1 = 1.0"
    assert case["zero_score_explanation"] == ""


def test_filename_normalization_and_duplicate_gold_entries(tmp_path) -> None:
    service = _service(tmp_path)
    uploaded = service.upload_document(
        ALICE,
        filename="Sample_HR_Policy_Handbook.pdf",
        content_base64=base64.b64encode(
            _make_pdf("Sample HR Policy Handbook. Remote work is available.")
        ).decode("ascii"),
        chunk_strategy="recursive",
        chunk_size=360,
        chunk_overlap=40,
        module_id="rag-evaluation",
    )["document"]
    run = _run(
        service,
        {
            "query": "Tell me about remote work",
            "expected_documents": (
                "Sample HR Policy Handbook\n"
                "sample_hr_policy_handbook.pdf"
            ),
            "document_ids": [uploaded["id"]],
            "top_k": 3,
        },
    )
    case = run["result"]["result"]["single"]
    assert case["retrieved"][0]["relevant"] is True
    assert case["metrics"]["recall_at_k"] == 1.0
    assert case["gold_set"]["found_count"] == 1
    # Typed title and filename both resolved to the same document and merged.
    assert len(case["gold_set"]["rows"]) == 1
    assert case["gold_set"]["rows"][0]["found"] is True


def test_ambiguous_gold_set_title_is_reported_without_auto_relevance(
    tmp_path,
) -> None:
    service = _service(tmp_path)
    first = service.upload_document(
        ALICE,
        filename="guide-a.md",
        content="# Duplicate Guide\n\nRemote work policy A.",
        module_id="rag-evaluation",
    )["document"]
    second = service.upload_document(
        ALICE,
        filename="guide-b.md",
        content="# Duplicate Guide\n\nRemote work policy B.",
        module_id="rag-evaluation",
    )["document"]
    run = _run(
        service,
        {
            "query": "Tell me about remote work",
            "expected_documents": "Duplicate Guide",
            "document_ids": [first["id"], second["id"]],
            "top_k": 3,
        },
    )
    case = run["result"]["result"]["single"]
    assert case["metrics"]["recall_at_k"] == 0.0
    assert case["metrics"]["mrr"] == 0.0
    assert case["metrics"]["ndcg_at_k"] == 0.0
    assert all(document["relevant"] is False for document in case["retrieved"])
    row = case["gold_set"]["rows"][0]
    assert row["matched_to_corpus"] is False
    assert row["ambiguous"] is True
    assert row["status"] == "ambiguous"
    assert len(row["candidate_document_ids"]) == 2
    assert "match multiple documents" in case["zero_score_explanation"]


def test_empty_gold_set_does_not_fall_back_to_default_sample_titles(
    tmp_path,
) -> None:
    service = _service(tmp_path)
    run = _run(
        service,
        {
            "query": "What are the benefits of hybrid search?",
            "expected_documents": "",
            "expected_document_ids": [],
            "top_k": 3,
        },
    )
    case = run["result"]["result"]["single"]
    assert case["retrieved"]
    assert case["expected_documents"] == []
    assert case["expected_document_ids"] == []
    assert case["gold_set"]["expected_count"] == 0
    assert case["gold_set"]["rows"] == []
    assert case["metrics"]["recall_at_k"] == 0.0
    assert case["metrics"]["mrr"] == 0.0
    assert case["metrics"]["ndcg_at_k"] == 0.0
    assert "No Gold Set documents were provided" in case["summaries"]["recall_at_k"]
    assert "No Gold Set documents were provided" in case["zero_score_explanation"]


def test_matched_but_not_retrieved_is_distinct_from_unmatched(tmp_path) -> None:
    service = _service(tmp_path)
    run = _run(
        service,
        {
            "query": "What are the benefits of hybrid search?",
            "expected_documents": (
                "Hybrid Search Overview\n"
                "Reciprocal Rank Fusion Explained"
            ),
            "top_k": 1,
        },
    )
    case = run["result"]["result"]["single"]
    assert case["retrieved"][0]["title"] == "Hybrid Search Overview"
    assert case["gold_set"]["found_count"] == 1
    assert case["gold_set"]["missing_count"] == 1
    assert case["gold_set"]["unmatched_count"] == 0
    by_label = {row["label"]: row for row in case["gold_set"]["rows"]}
    assert by_label["Hybrid Search Overview"]["status"] == "found"
    assert by_label["Reciprocal Rank Fusion Explained"]["status"] == "not_retrieved"
    assert by_label["Reciprocal Rank Fusion Explained"]["missing_reason"]
    assert case["metrics"]["recall_at_k"] == 0.5
    assert case["metrics"]["mrr"] == 1.0


def test_multiple_chunks_of_one_document_are_deduplicated_in_ranking(
    tmp_path,
) -> None:
    service = _service(tmp_path)
    long_content = "# Remote Work Policy\n\n" + "\n\n".join(
        f"Remote work section {index}. Remote work allows flexible work arrangements.\n"
        for index in range(1, 8)
    )
    uploaded = service.upload_document(
        ALICE,
        filename="remote-work.md",
        content=long_content,
        chunk_strategy="fixed",
        chunk_size=120,
        chunk_overlap=10,
        module_id="rag-evaluation",
    )["document"]
    assert uploaded["chunk_count"] > 1
    run = _run(
        service,
        {
            "query": "remote work flexible arrangements",
            "expected_document_ids": [uploaded["id"]],
            "expected_documents": "",
            "document_ids": [uploaded["id"]],
            "top_k": 3,
        },
    )
    case = run["result"]["result"]["single"]
    assert case["retrieved_count"] == 1
    assert case["retrieved"][0]["document_id"] == uploaded["id"]
    assert case["retrieved"][0]["relevant"] is True
    assert case["metrics"]["recall_at_k"] == 1.0
