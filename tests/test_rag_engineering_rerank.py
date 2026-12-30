"""Tests for the focused RAG Engineering reranking demo and preserved backend."""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from support_agent.platform.models import ModelSpec, ProviderResponse
from support_agent.playground.errors import PlaygroundNotFoundError
from support_agent.playground.service import PlaygroundService
from support_agent.rag.access import RetrievalAccess
from support_agent.web import AgentRuntime, create_app

ALICE = RetrievalAccess(
    tenant_id="demo", principal_id="employee:alice", acl_tags=("employee",)
)
BOB = RetrievalAccess(
    tenant_id="demo", principal_id="employee:bob", acl_tags=("employee",)
)

HR_POLICY = """# Employee Leave Policy

## Annual leave
Full-time employees receive 20 days of paid annual leave each year. Submit
leave requests in the HR portal at least two weeks before the planned absence.

## Parental leave
Parental leave is 16 weeks of paid leave for all eligible employees. Notify
the HR team when the leave is scheduled.

## Sick leave
Sick leave must be reported to your manager before the start of your shift.

## Equipment
Employees receive a monitor, headset, and ergonomic accessories. Submit
receipts within thirty days.
"""


class _Graph:
    def invoke(self, *_args: Any, **_kwargs: Any) -> dict:
        return {"messages": []}


def _service(tmp_path: Path) -> PlaygroundService:
    return PlaygroundService(
        runtime=None, platform=None, db_path=tmp_path / "studio.sqlite3"
    )


def _demo_config(**overrides: Any) -> dict[str, Any]:
    return {
        "query": "If sync stops what should I do?",
        "rerank_strategy": "lexical",
        "strategy": "dense_baseline",
        "top_k": 5,
        "chunk_strategy": "recursive",
        "chunk_size": 200,
        "chunk_overlap": 40,
        "compare_chunking": False,
        "evaluate_gold": False,
        "compare_strategy": "none",
        "dataset_id": "",
        **overrides,
    }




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


def _manual_rank_changes(
    before: list[dict[str, Any]], after: list[dict[str, Any]]
) -> tuple[list[str], list[str], list[str]]:
    initial = {item["chunk_id"]: item["rank"] for item in before}
    final = {item["chunk_id"]: item["rank"] for item in after}
    moved_up, moved_down, unchanged = [], [], []
    for key, initial_rank in initial.items():
        final_rank = final.get(key)
        if final_rank is None:
            continue
        if final_rank < initial_rank:
            moved_up.append(key)
        elif final_rank > initial_rank:
            moved_down.append(key)
        else:
            unchanged.append(key)
    return moved_up, moved_down, unchanged


def test_all_three_rerank_strategies_produce_real_before_and_after(
    tmp_path,
) -> None:
    service = _service(tmp_path)
    expected = {
        "lexical": {
            "reranker": "lexical",
            "fallback_used": False,
            "proxy": False,
        },
        "cross_encoder": {
            "reranker": "cross_encoder_lexical_proxy",
            "fallback_used": True,
            "proxy": True,
        },
        "llm": {
            "reranker": "llm_lexical_fallback",
            "fallback_used": True,
            "proxy": True,
        },
    }
    for strategy, expectations in expected.items():
        run = service.execute_lab(
            ALICE,
            "rag-engineering",
            config=_demo_config(rerank_strategy=strategy),
            async_mode=False,
        )["run"]
        assert run["status"] == "succeeded", run.get("error")
        payload = run["result"]["result"]
        rerank = payload["rerank"]
        assert payload["input_source"] == "builtin_sample"
        assert payload["synthetic"] is True
        assert rerank["available"] is True
        assert rerank["initial_order_simulated"] is False
        assert rerank["demo_permutation"] == "none"
        assert rerank["strategy"] == strategy
        assert rerank["reranker"] == expectations["reranker"]
        assert rerank["fallback_used"] is expectations["fallback_used"]
        assert rerank["proxy"] is expectations["proxy"]
        if strategy == "lexical":
            assert rerank["fallback_reason"] == ""
        else:
            assert rerank["fallback_reason"]

        before = rerank["before"]
        after = rerank["after"]
        assert before and after
        # Both sides use the same candidate set and carry display fields.
        assert {item["chunk_id"] for item in before} == {
            item["chunk_id"] for item in after
        }
        for record in before + after:
            assert isinstance(record["rank"], int) and record["rank"] >= 1
            assert isinstance(record["title"], str) and record["title"]
            assert isinstance(record["snippet"], str) and record["snippet"]

        moved_up, moved_down, unchanged = _manual_rank_changes(before, after)
        assert rerank["rank_changes"]["moved_up"] == moved_up
        assert rerank["rank_changes"]["moved_down"] == moved_down
        assert rerank["rank_changes"]["unchanged"] == unchanged
        assert rerank["rank_changes"]["same_candidate_set"] is True
        assert rerank["rank_changes"]["reordered"] is True
        assert rerank["rank_changes"]["changed_count"] == len(moved_up) + len(
            moved_down
        )
        assert moved_up and moved_down
        assert [record["chunk_id"] for record in rerank["before"]] == [
            hit["chunk_id"] for hit in payload["hits"]
        ]
        assert [record["chunk_id"] for record in rerank["original_retrieval_order"]] == [
            hit["chunk_id"] for hit in payload["hits"]
        ]
        assert run["result"]["metrics"]["rerank_rank_changes"] == len(
            moved_up
        ) + len(moved_down)
        assert run["result"]["metrics"]["rerank_fallback"] is (
            expectations["fallback_used"]
        )
        assert "vpn" not in json.dumps(run, default=str).casefold()


def test_user_documents_drive_reranking_and_foreign_ids_are_rejected(
    tmp_path,
) -> None:
    service = _service(tmp_path)
    document = service.upload_document(
        ALICE,
        filename="hr-policy.md",
        content=HR_POLICY,
        module_id="rag-engineering",
    )["document"]
    document_id = document["id"]
    run = service.execute_lab(
        ALICE,
        "rag-engineering",
        config=_demo_config(
            query="How many days of annual leave do employees receive?",
            document_ids=[document_id],
            rerank_strategy="lexical",
        ),
        async_mode=False,
    )["run"]
    assert run["status"] == "succeeded", run.get("error")
    assert run["lineage"]["documents"][0]["id"] == document_id
    payload = run["result"]["result"]
    assert payload["input_source"] == "user"
    assert payload["synthetic"] is False
    rerank = payload["rerank"]
    before, after = rerank["before"], rerank["after"]
    assert before and after
    assert all(record["title"] == "Employee Leave Policy" for record in before + after)
    assert all(record["filename"] == "hr-policy.md" for record in before + after)
    assert document["metadata"]["filename"] == "hr-policy.md"
    combined = " ".join(record["snippet"] for record in before + after).casefold()
    assert "20 days of paid annual leave" in combined
    assert "nimbus" not in combined
    assert rerank["rank_changes"]["reordered"] is True
    assert rerank["rank_changes"]["same_candidate_set"] is True

    # Only the selected document is used even when the caller owns others.
    product_doc = service.upload_document(
        ALICE,
        filename="widget-cloud-api.md",
        content=(
            "# Widget Cloud API\n\n"
            "## Rate limits\n"
            "The default rate limit is 600 requests per minute.\n\n"
            "## Webhooks\n"
            "Webhook deliveries retry three times with exponential backoff.\n"
        ),
        module_id="rag-engineering",
    )["document"]
    product_run = service.execute_lab(
        ALICE,
        "rag-engineering",
        config=_demo_config(
            query="What is the default rate limit?",
            document_ids=[product_doc["id"]],
            rerank_strategy="lexical",
        ),
        async_mode=False,
    )["run"]
    product_rerank = product_run["result"]["result"]["rerank"]
    product_records = product_rerank["before"] + product_rerank["after"]
    assert product_records
    assert all(
        record["filename"] == "widget-cloud-api.md" for record in product_records
    )
    assert all(
        "rate limit" in " ".join(
            record["snippet"].split()
        ).casefold()
        or "webhooks" in " ".join(record["snippet"].split()).casefold()
        or "widget cloud api" in " ".join(record["snippet"].split()).casefold()
        for record in product_records
    )
    assert "annual leave" not in json.dumps(product_run, default=str).casefold()
    assert service.list_documents(ALICE, module_id="rag-engineering")["count"] == 2

    with pytest.raises(PlaygroundNotFoundError):
        service.execute_lab(
            BOB,
            "rag-engineering",
            config=_demo_config(
                document_ids=[document_id],
                simulate_poor_initial_ranking=True,
            ),
            async_mode=False,
        )


def test_legacy_full_rag_engineering_capabilities_remain_available(
    tmp_path,
) -> None:
    service = _service(tmp_path)
    run = service.execute_lab(
        ALICE,
        "rag-engineering",
        config={
            "query": "How do I change billing settings?",
            "strategy": "hybrid_rerank",
            "compare_strategy": "bm25_baseline",
            "compare_chunking": True,
            "evaluate_gold": True,
            "rerank_strategy": "lexical",
        },
        async_mode=False,
    )["run"]
    assert run["status"] == "succeeded", run.get("error")
    payload = run["result"]["result"]
    assert payload["chunking_comparison"]
    assert payload["gold_evaluation"]["available"] is True
    assert payload["comparison"]["strategy"] == "bm25_baseline"
    assert payload["rerank"]["before"]
    assert payload["rerank"]["after"]


def test_http_rerank_demo_accepts_strategy_selection(temp_db) -> None:
    runtime = AgentRuntime(production_agent=_Graph(), model_name="Offline")
    client = TestClient(
        create_app(runtime, access_resolver=lambda request: ALICE)
    )
    response = client.post(
        "/api/playground/labs/rag-engineering/execute",
        json={
            "config": _demo_config(rerank_strategy="cross_encoder"),
            "async": False,
        },
    )
    assert response.status_code == 200, response.text
    run = response.json()["run"]
    assert run["status"] == "succeeded"
    rerank = run["result"]["result"]["rerank"]
    assert rerank["strategy"] == "cross_encoder"
    assert rerank["fallback_used"] is True
    assert rerank["before"]
    assert rerank["after"]


def test_uploaded_pdf_keeps_original_filename_through_processing_and_retrieval(
    tmp_path,
) -> None:
    service = _service(tmp_path)
    pdf = _make_pdf(
        "Employee Leave Policy. Full-time employees receive 20 days of paid "
        "annual leave. Submit requests in the HR portal."
    )
    uploaded = service.upload_document(
        ALICE,
        filename="Employee Leave Policy.pdf",
        content_base64=base64.b64encode(pdf).decode("ascii"),
        chunk_strategy="recursive",
        chunk_size=200,
        chunk_overlap=40,
        module_id="rag-engineering",
    )["document"]
    assert uploaded["filename"] == "Employee Leave Policy.pdf"
    assert uploaded["title"] == "Employee Leave Policy"
    assert uploaded["metadata"]["filename"] == "Employee Leave Policy.pdf"
    assert uploaded["status"] == "indexed"
    assert uploaded["chunk_count"] >= 1

    run = service.execute_lab(
        ALICE,
        "rag-engineering",
        config=_demo_config(
            query="How many days of annual leave do employees receive?",
            document_ids=[uploaded["id"]],
            rerank_strategy="lexical",
        ),
        async_mode=False,
    )["run"]
    assert run["status"] == "succeeded", run.get("error")
    assert run["lineage"]["documents"][0]["filename"] == "Employee Leave Policy.pdf"
    rerank = run["result"]["result"]["rerank"]
    records = rerank["before"] + rerank["after"]
    assert records
    assert all(record["filename"] == "Employee Leave Policy.pdf" for record in records)
    assert all(
        record["title"] == "Employee Leave Policy" for record in records
    )
    assert any(
        "20 days of paid annual leave" in record["snippet"]
        for record in records
    )
    assert "anonymous" not in json.dumps(run, default=str).casefold()


def test_simulate_poor_initial_ranking_deterministically_permutes_candidates(
    tmp_path,
) -> None:
    service = _service(tmp_path)
    document = service.upload_document(
        ALICE,
        filename="hr-policy.md",
        content=HR_POLICY,
        module_id="rag-engineering",
    )["document"]
    config = _demo_config(
        query="How many days of annual leave do employees receive?",
        document_ids=[document["id"]],
        rerank_strategy="lexical",
        simulate_poor_initial_ranking=True,
    )
    first = service.execute_lab(
        ALICE, "rag-engineering", config=config, async_mode=False
    )["run"]
    assert first["status"] == "succeeded", first.get("error")
    rerank = first["result"]["result"]["rerank"]
    assert rerank["initial_order_simulated"] is True
    assert rerank["demo_permutation"] == "reverse"
    original = rerank["original_retrieval_order"]
    before = rerank["before"]
    after = rerank["after"]
    assert len(original) >= 2
    original_ids = [record["chunk_id"] for record in original]
    before_ids = [record["chunk_id"] for record in before]
    after_ids = [record["chunk_id"] for record in after]
    assert before_ids == list(reversed(original_ids))
    assert before_ids != original_ids
    assert set(before_ids) == set(after_ids) == set(original_ids)
    assert rerank["rank_changes"]["same_candidate_set"] is True

    # The permutation changes order only: content, title, filename, and scores
    # of each candidate are preserved.
    original_by_id = {record["chunk_id"]: record for record in original}
    for record in before:
        source = original_by_id[record["chunk_id"]]
        assert record["title"] == source["title"]
        assert record["filename"] == source["filename"]
        assert record["snippet"] == source["snippet"]
        assert record["score"] == source["score"]
    for record in after:
        source = original_by_id[record["chunk_id"]]
        assert record["title"] == source["title"]
        assert record["filename"] == source["filename"]
        assert record["snippet"] == source["snippet"]

    # Repeating the same inputs produces the same simulated order and result.
    second = service.execute_lab(
        ALICE, "rag-engineering", config=config, async_mode=False
    )["run"]
    assert second["status"] == "succeeded"
    second_rerank = second["result"]["result"]["rerank"]
    assert [record["chunk_id"] for record in second_rerank["before"]] == before_ids
    assert [record["chunk_id"] for record in second_rerank["after"]] == after_ids
    assert [record["rank"] for record in second_rerank["after"]] == [
        record["rank"] for record in after
    ]


def test_all_three_strategies_work_with_simulated_initial_ranking(
    tmp_path,
) -> None:
    service = _service(tmp_path)
    modes = {
        "lexical": (False, False),
        "cross_encoder": (True, True),
        "llm": (True, True),
    }
    before_by_strategy = {}
    for strategy, (fallback, proxy) in modes.items():
        run = service.execute_lab(
            ALICE,
            "rag-engineering",
            config=_demo_config(
                rerank_strategy=strategy,
                simulate_poor_initial_ranking=True,
            ),
            async_mode=False,
        )["run"]
        assert run["status"] == "succeeded", run.get("error")
        rerank = run["result"]["result"]["rerank"]
        assert rerank["initial_order_simulated"] is True
        assert rerank["fallback_used"] is fallback
        assert rerank["proxy"] is proxy
        if fallback:
            assert rerank["fallback_reason"]
        else:
            assert rerank["fallback_reason"] == ""
        before_by_strategy[strategy] = [
            record["chunk_id"] for record in rerank["before"]
        ]
        assert rerank["rank_changes"]["same_candidate_set"] is True
        assert {record["chunk_id"] for record in rerank["before"]} == {
            record["chunk_id"] for record in rerank["after"]
        }
    assert (
        before_by_strategy["lexical"]
        == before_by_strategy["cross_encoder"]
        == before_by_strategy["llm"]
    )


def test_no_change_outcome_is_reported_honestly_with_simulation(tmp_path) -> None:
    service = _service(tmp_path)
    document = service.upload_document(
        ALICE,
        filename="office-notice.md",
        content="# Office Notice\n\nThe office closes at 5pm on Friday.",
        module_id="rag-engineering",
    )["document"]
    run = service.execute_lab(
        ALICE,
        "rag-engineering",
        config=_demo_config(
            query="When does the office close?",
            document_ids=[document["id"]],
            rerank_strategy="lexical",
            simulate_poor_initial_ranking=True,
        ),
        async_mode=False,
    )["run"]
    assert run["status"] == "succeeded", run.get("error")
    rerank = run["result"]["result"]["rerank"]
    assert rerank["initial_order_simulated"] is True
    assert len(rerank["before"]) == 1
    assert len(rerank["after"]) == 1
    assert rerank["before"][0]["chunk_id"] == rerank["after"][0]["chunk_id"]
    assert rerank["rank_changes"]["reordered"] is False
    assert rerank["rank_changes"]["changed_count"] == 0


# ---------------------------------------------------------------------------
# Two-action Search -> Run Reranking flow
# ---------------------------------------------------------------------------


def _http_client() -> TestClient:
    runtime = AgentRuntime(production_agent=_Graph(), model_name="Offline")
    client = TestClient(
        create_app(runtime, access_resolver=lambda request: ALICE)
    )
    client.headers.update({"X-Studio-Module-Id": "rag-engineering"})
    return client


def test_search_action_runs_only_initial_retrieval(temp_db, monkeypatch) -> None:
    import support_agent.playground.labs.rag_engineering as rag_module

    def fail_rerank(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("Search must not execute reranking.")

    monkeypatch.setattr(rag_module.RerankingRetriever, "search", fail_rerank)
    client = _http_client()
    response = client.post(
        "/api/playground/labs/rag-engineering/retrieve",
        json={"config": _demo_config()},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["available"] is True
    assert body["action"] == "retrieve"
    assert "rerank" not in body
    retrieval = body["retrieval"]
    assert retrieval["available"] is True
    assert retrieval["action"] == "retrieve"
    assert retrieval["retrieval_id"].startswith("pg_ret_")
    assert retrieval["initial_order_simulated"] is False
    assert retrieval["demo_permutation"] == "none"
    results = retrieval["initial_results"]
    original = retrieval["original_retrieval_order"]
    assert results
    assert [item["chunk_id"] for item in results] == [
        item["chunk_id"] for item in original
    ]
    assert [item["rank"] for item in results] == list(
        range(1, len(results) + 1)
    )
    for item in results:
        assert item["title"]
        assert item["snippet"]
    assert "after" not in retrieval


def test_search_with_simulation_permutes_only_after_retrieval(temp_db) -> None:
    client = _http_client()
    response = client.post(
        "/api/playground/labs/rag-engineering/retrieve",
        json={"config": _demo_config(simulate_poor_initial_ranking=True)},
    )
    assert response.status_code == 200, response.text
    retrieval = response.json()["retrieval"]
    assert retrieval["initial_order_simulated"] is True
    assert retrieval["demo_permutation"] == "reverse"
    original = retrieval["original_retrieval_order"]
    initial = retrieval["initial_results"]
    original_ids = [item["chunk_id"] for item in original]
    initial_ids = [item["chunk_id"] for item in initial]
    assert len(original_ids) >= 2
    assert initial_ids == list(reversed(original_ids))
    assert set(initial_ids) == set(original_ids)
    assert [item["rank"] for item in initial] == list(
        range(1, len(initial) + 1)
    )
    original_by_id = {item["chunk_id"]: item for item in original}
    for item in initial:
        source = original_by_id[item["chunk_id"]]
        assert item["title"] == source["title"]
        assert item["snippet"] == source["snippet"]
        assert item["score"] == source["score"]
    assert "after" not in retrieval


def test_rerank_action_reuses_stored_candidates_without_repeating_retrieval(
    temp_db, monkeypatch
) -> None:
    import support_agent.playground.labs.rag_engineering as rag_module

    client = _http_client()
    search = client.post(
        "/api/playground/labs/rag-engineering/retrieve",
        json={"config": _demo_config(simulate_poor_initial_ranking=True)},
    )
    assert search.status_code == 200, search.text
    retrieval = search.json()["retrieval"]
    retrieval_id = retrieval["retrieval_id"]
    initial_ids = [item["chunk_id"] for item in retrieval["initial_results"]]

    def fail_retrieve(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("Run Reranking must not repeat retrieval.")

    monkeypatch.setattr(rag_module, "retrieve_chunks", fail_retrieve)

    response = client.post(
        "/api/playground/labs/rag-engineering/rerank",
        json={
            "retrieval_id": retrieval_id,
            "rerank_strategy": "lexical",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["available"] is True
    assert body["action"] == "rerank"
    rerank = body["rerank"]
    assert rerank["available"] is True
    assert rerank["retrieval_id"] == retrieval_id
    assert rerank["strategy"] == "lexical"
    assert rerank["initial_order_simulated"] is True
    assert rerank["fallback_used"] is False
    assert rerank["proxy"] is False
    assert rerank["fallback_reason"] == ""
    assert [item["chunk_id"] for item in rerank["before"]] == initial_ids
    assert set(item["chunk_id"] for item in rerank["after"]) == set(initial_ids)
    assert all(
        item["title"] and item["snippet"] and item["filename"]
        for item in rerank["after"]
    )
    assert rerank["rank_changes"]["same_candidate_set"] is True

    # Unavailable strategies fail with explicit setup instructions instead of
    # silently substituting the lexical reranker.
    for unavailable in ("cross_encoder", "llm"):
        denied = client.post(
            "/api/playground/labs/rag-engineering/rerank",
            json={
                "retrieval_id": retrieval_id,
                "rerank_strategy": unavailable,
            },
        )
        assert denied.status_code == 422, denied.text
        assert "is not configured" in denied.json()["detail"]
        assert "pip install" in denied.json()["detail"] or "GEMINI_API_KEY" in denied.json()["detail"]

    deleted = client.delete(
        f"/api/playground/labs/rag-engineering/retrievals/{retrieval_id}"
    )
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True, "retrieval_id": retrieval_id}
    after_delete = client.post(
        "/api/playground/labs/rag-engineering/rerank",
        json={"retrieval_id": retrieval_id, "rerank_strategy": "lexical"},
    )
    assert after_delete.status_code == 404
    assert "Retrieval session not found" in after_delete.json()["detail"]


def test_retrieval_session_is_isolated_between_callers(temp_db) -> None:
    service = PlaygroundService(
        runtime=None, platform=None, db_path=Path(temp_db)
    )
    created = service.retrieve_rerank_candidates(ALICE, config=_demo_config())
    retrieval_id = created["retrieval"]["retrieval_id"]
    with pytest.raises(PlaygroundNotFoundError):
        service.rerank_retrieved_candidates(
            BOB, retrieval_id=retrieval_id, rerank_strategy="lexical"
        )
    assert service.delete_retrieval_session(BOB, retrieval_id)["deleted"] is False
    reranked = service.rerank_retrieved_candidates(
        ALICE, retrieval_id=retrieval_id, rerank_strategy="lexical"
    )
    assert reranked["action"] == "rerank"
    assert reranked["rerank"]["after"]


def _http_client_with_platform(platform: Any) -> TestClient:
    runtime = AgentRuntime(
        production_agent=_Graph(), model_name="Offline", platform=platform
    )
    client = TestClient(
        create_app(runtime, access_resolver=lambda request: ALICE)
    )
    client.headers.update({"X-Studio-Module-Id": "rag-engineering"})
    return client


def test_strategy_availability_explains_requirements(temp_db, monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("ALLOW_LIVE_PROVIDER_CALLS", raising=False)
    client = _http_client()
    response = client.get(
        "/api/playground/labs/rag-engineering/rerank-strategies"
    )
    assert response.status_code == 200, response.text
    strategies = {
        item["id"]: item for item in response.json()["strategies"]
    }
    assert list(strategies) == ["lexical", "cross_encoder", "llm"]

    lexical = strategies["lexical"]
    assert lexical["label"] == "Lexical Reranking"
    assert lexical["available"] is True
    assert lexical["status"] == "Ready"
    assert (
        lexical["description"]
        == "Uses keyword and text overlap to estimate query-document relevance."
    )
    assert (
        lexical["how_it_works"]
        == "Compares query terms with document content and related metadata, then calculates a relevance score."
    )
    assert lexical["requirement"] == "No external model required."
    assert lexical["best_for"] == "Fast, lightweight reranking."
    assert lexical["missing"] == []

    cross = strategies["cross_encoder"]
    assert cross["label"] == "Cross-Encoder Reranking"
    assert cross["available"] is False
    assert cross["status"] == "Not configured"
    assert (
        cross["description"]
        == "Uses a neural model to evaluate the query and each document together."
    )
    assert (
        cross["how_it_works"]
        == "Scores each query-document pair and orders documents based on the model's relevance scores."
    )
    assert cross["requirement"] == "Configured Cross-Encoder model and required dependencies."
    assert cross["best_for"] == "More semantic relevance evaluation."
    assert any(
        "sentence-transformers" in item for item in cross["missing"]
    )
    assert any(
        "pip install '.[rerank]'" in item
        for item in cross["setup_instructions"]
    )
    assert any(
        "cross-encoder/ms-marco-MiniLM-L-6-v2" in item
        for item in cross["setup_instructions"]
    )

    llm = strategies["llm"]
    assert llm["label"] == "LLM Reranking"
    assert llm["available"] is False
    assert llm["status"] == "Not configured"
    assert (
        llm["description"]
        == "Uses an LLM to assess and reorder retrieved documents."
    )
    assert (
        llm["how_it_works"]
        == "Provides the query and retrieved candidates to the LLM and obtains a relevance-based ordering."
    )
    assert llm["requirement"] == "Configured LLM provider, API credentials and model."
    assert llm["best_for"] == "Flexible relevance evaluation using language understanding."
    assert any("GEMINI_API_KEY" in item for item in llm["missing"])
    assert any("ALLOW_LIVE_PROVIDER_CALLS=1" in item for item in llm["missing"])
    assert any("gemini-3.1-flash-lite" in item for item in llm["setup_instructions"])
    assert llm["setup_instructions"]


def test_cross_encoder_strategy_executes_when_configured(temp_db, monkeypatch) -> None:
    class _FakeCrossEncoder:
        model_name = "fake-cross-encoder"

        def predict(self, pairs):
            # Deliberately output an increasing score by candidate position so
            # the resulting order is the reverse of the initial retrieval order.
            return [
                round((index + 1) / max(1, len(pairs)), 4)
                for index in range(len(pairs))
            ]

    monkeypatch.setattr(
        "support_agent.rag.reranking.create_default_cross_encoder",
        lambda model_name=None: _FakeCrossEncoder(),
    )
    client = _http_client()
    availability = client.get(
        "/api/playground/labs/rag-engineering/rerank-strategies"
    ).json()
    cross = next(
        item
        for item in availability["strategies"]
        if item["id"] == "cross_encoder"
    )
    assert cross["available"] is True
    assert cross["status"] == "Ready"
    assert cross["missing"] == []

    search = client.post(
        "/api/playground/labs/rag-engineering/retrieve",
        json={"config": _demo_config()},
    )
    retrieval = search.json()["retrieval"]
    initial_ids = [item["chunk_id"] for item in retrieval["initial_results"]]
    response = client.post(
        "/api/playground/labs/rag-engineering/rerank",
        json={
            "retrieval_id": retrieval["retrieval_id"],
            "rerank_strategy": "cross_encoder",
        },
    )
    assert response.status_code == 200, response.text
    rerank = response.json()["rerank"]
    assert rerank["strategy"] == "cross_encoder"
    assert rerank["reranker"] == "cross_encoder"
    assert rerank["model_name"] == "fake-cross-encoder"
    assert rerank["fallback_used"] is False
    assert rerank["proxy"] is False
    assert [item["chunk_id"] for item in rerank["before"]] == initial_ids
    assert [item["chunk_id"] for item in rerank["after"]] == list(
        reversed(initial_ids)
    )


class _FakeProviders:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[str, list[dict[str, str]]]] = []

    def available_models(self):
        return [
            ModelSpec(
                "gemini-3.1-flash-lite",
                "gemini",
                context_window=1_000_000,
            )
        ]

    def complete(self, model, messages, **_kwargs):
        self.calls.append((str(model), [dict(item) for item in messages]))
        if self.fail:
            raise RuntimeError("provider unavailable")
        prompt = str(messages[-1].get("content") or "")
        indices = [int(value) for value in re.findall(r"^\[(\d+)\]", prompt, re.M)]
        ranking = list(reversed(indices))
        scores = {
            str(index): round(
                1.0 - position / max(1, len(ranking)), 4
            )
            for position, index in enumerate(ranking)
        }
        return ProviderResponse(
            text=json.dumps({"ranking": ranking, "scores": scores}),
            model=str(model),
            provider="gemini",
        )


def test_llm_strategy_executes_when_configured(temp_db, monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("ALLOW_LIVE_PROVIDER_CALLS", "1")
    providers = _FakeProviders()
    client = _http_client_with_platform(SimpleNamespace(providers=providers))
    availability = client.get(
        "/api/playground/labs/rag-engineering/rerank-strategies"
    ).json()
    llm = next(
        item for item in availability["strategies"] if item["id"] == "llm"
    )
    assert llm["available"] is True
    assert llm["status"] == "Ready"
    assert llm["missing"] == []

    search = client.post(
        "/api/playground/labs/rag-engineering/retrieve",
        json={"config": _demo_config()},
    )
    retrieval = search.json()["retrieval"]
    initial_ids = [item["chunk_id"] for item in retrieval["initial_results"]]
    response = client.post(
        "/api/playground/labs/rag-engineering/rerank",
        json={
            "retrieval_id": retrieval["retrieval_id"],
            "rerank_strategy": "llm",
        },
    )
    assert response.status_code == 200, response.text
    rerank = response.json()["rerank"]
    assert rerank["strategy"] == "llm"
    assert rerank["reranker"] == "llm"
    assert rerank["fallback_used"] is False
    assert rerank["proxy"] is False
    assert [item["chunk_id"] for item in rerank["before"]] == initial_ids
    assert [item["chunk_id"] for item in rerank["after"]] == list(
        reversed(initial_ids)
    )
    assert providers.calls
    assert providers.calls[0][0] == "gemini-3.1-flash-lite"


def test_llm_runtime_failure_falls_back_with_transparent_metadata(
    temp_db, monkeypatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("ALLOW_LIVE_PROVIDER_CALLS", "1")
    providers = _FakeProviders(fail=True)
    client = _http_client_with_platform(SimpleNamespace(providers=providers))
    search = client.post(
        "/api/playground/labs/rag-engineering/retrieve",
        json={"config": _demo_config()},
    )
    retrieval = search.json()["retrieval"]
    initial_ids = [item["chunk_id"] for item in retrieval["initial_results"]]
    response = client.post(
        "/api/playground/labs/rag-engineering/rerank",
        json={
            "retrieval_id": retrieval["retrieval_id"],
            "rerank_strategy": "llm",
        },
    )
    assert response.status_code == 200, response.text
    rerank = response.json()["rerank"]
    assert rerank["strategy"] == "llm"
    assert rerank["fallback_used"] is True
    assert rerank["proxy"] is True
    assert "LLM reranking failed" in rerank["fallback_reason"]
    assert rerank["after"]
    assert {item["chunk_id"] for item in rerank["after"]} == set(initial_ids)
