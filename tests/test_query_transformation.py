"""Tests for the interactive Query Transformation Playground."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from support_agent.platform.services import build_platform_services
from support_agent.playground.errors import PlaygroundNotFoundError
from support_agent.playground.service import PlaygroundService
from support_agent.rag.access import RetrievalAccess

ALICE = RetrievalAccess(
    tenant_id="demo", principal_id="employee:alice", acl_tags=("employee",)
)
BOB = RetrievalAccess(
    tenant_id="demo", principal_id="employee:bob", acl_tags=("employee",)
)

COMPOUND_QUERY = (
    "VPN connection is not working. My password is correct, but I cannot "
    "access the office network."
)

HR_POLICY = """# Employee Leave Policy

## Annual leave
Full-time employees receive 20 days of paid annual leave each year.

## Equipment allowance
Team members receive a one-time equipment allowance for a monitor, headset,
and ergonomic accessories.
Submit receipts within thirty days.

## Travel reimbursement
Approved travel expenses are reimbursed after manager review.
"""

STAGE_ORDER = [
    "user_query",
    "query_analysis",
    "query_rewriting",
    "query_decomposition",
    "llm_agent_processing",
    "retrieval_for_each_subquery",
    "result_aggregation",
    "final_output",
]


def _service(tmp_path: Path, *, platform: Any = None) -> PlaygroundService:
    return PlaygroundService(
        runtime=None,
        platform=platform,
        db_path=tmp_path / "query-transformation.sqlite3",
    )


def _run(
    service: PlaygroundService,
    config: dict[str, Any],
    access: RetrievalAccess = ALICE,
) -> dict[str, Any]:
    executed = service.execute_lab(
        access, "query-transformation", config=config, async_mode=False
    )
    run = executed["run"]
    assert run["status"] == "succeeded", run.get("error")
    return run


def test_real_pipeline_handles_compound_query(tmp_path) -> None:
    service = _service(tmp_path)
    run = _run(service, {"query": COMPOUND_QUERY})
    payload = run["result"]["result"]

    assert payload["pipeline"]["stage_order"] == STAGE_ORDER
    stages = payload["pipeline"]["stages"]
    assert [item["id"] for item in stages] == STAGE_ORDER
    for stage in stages:
        assert stage["name"]
        assert stage["purpose"]
        assert stage["status"] in {"completed", "fallback", "error"}
        assert "input" in stage and "processing" in stage and "output" in stage
        assert isinstance(stage["duration_ms"], (int, float))
    assert all(stage["status"] == "completed" for stage in stages)

    # Query Rewriting uses the existing deterministic implementation.
    rewriting = payload["rewriting"]
    assert rewriting["before"] == COMPOUND_QUERY
    assert rewriting["method"] == "support_agent.rag.advanced.rewrite_query"
    assert rewriting["transformation_source"] == "deterministic_code"
    assert rewriting["llm_used"] is False
    assert rewriting["after"] != COMPOUND_QUERY
    assert "virtual" in rewriting["after"]
    assert "private" in rewriting["after"]
    assert "credential" in rewriting["after"]
    assert "login" in rewriting["after"]
    assert rewriting["why_rewritten"]
    assert rewriting["intent_preserved"]
    improvements = {
        item["term"]: set(item["added_terms"])
        for item in rewriting["terminology_improvements"]
    }
    assert "virtual" in improvements["vpn"]
    assert "credential" in improvements["password"]
    assert rewriting["before"] == COMPOUND_QUERY

    # Query Decomposition uses decompose_query plus deterministic clause split.
    decomposition = payload["decomposition"]
    assert "deterministic clause split" in decomposition["method"]
    assert decomposition["subquery_count"] == 3
    subqueries = decomposition["subqueries"]
    assert [item["subquery"] for item in subqueries] == [
        "VPN connection is not working",
        "My password is correct",
        "I cannot access the office network",
    ]
    for item in subqueries:
        assert item["why_generated"]
        assert item["information_goal"]
        assert item["transformation_status"] == "completed"
        assert item["retrieval_status"] == "completed"
        assert item["search_query"]
    assert "Network connectivity" in subqueries[0]["information_goal"]
    assert "Authentication" in subqueries[1]["information_goal"]
    assert "Office network access" in subqueries[2]["information_goal"]

    # LLM / Agent stage is honestly deterministic and makes no fake LLM call.
    agent = payload["llm_agent"]
    assert agent["component"] == "support_agent.rag.advanced.AgenticRagRouter"
    assert agent["llm_call_made"] is False
    assert agent["prompt_sent"] is None
    assert agent["model_response"] is None
    assert agent["structured_input"]["query"] == COMPOUND_QUERY
    assert agent["structured_response"]["original"] == COMPOUND_QUERY
    assert "AgenticRagRouter.plan" in agent["tools_invoked"]
    assert "BM25Index.search" in agent["tools_planned_next"]
    assert payload["execution"]["llm_call_made"] is False
    assert payload["execution"]["mode"] == "deterministic_code"

    # Retrieval stage ran BM25 for every subquery and kept scores/metadata.
    retrieval = payload["retrieval"]
    assert retrieval["retrieval_method"].startswith("BM25")
    assert retrieval["document_count"] == 2
    assert retrieval["chunk_count"] == 5
    assert retrieval["knowledge_source"] == "builtin_sample"
    assert len(retrieval["per_subquery"]) == 3
    for item in retrieval["per_subquery"]:
        assert item["status"] == "completed"
        assert isinstance(item["hit_count"], int)
        assert item["hit_count"] == len(item["hits"])
        for hit in item["hits"]:
            assert hit["title"]
            assert hit["filename"]
            assert hit["snippet"]
            assert hit["chunk_id"]
            assert hit["document_id"]
            assert isinstance(hit["score"], (int, float))
    hit_counts = [item["hit_count"] for item in retrieval["per_subquery"]]
    assert hit_counts[0] >= 1
    assert hit_counts[2] >= 1

    # Aggregation records real operations and deduplicates repeated chunks.
    aggregation = payload["aggregation"]
    assert aggregation["total_hits_collected"] == sum(hit_counts)
    assert aggregation["duplicates_removed"] >= 1
    operations = " ".join(aggregation["operations_performed"])
    assert "Deduplicate" in operations
    assert "rerank_hits" in operations
    assert "compress_hits" in operations
    assert aggregation["reranking_function"] == "support_agent.rag.advanced.rerank_hits"
    assert "lexical overlap proxy" in aggregation["reranking_nature"]
    assert aggregation["final_results"]
    assert aggregation["final_context_text"]
    assert aggregation["documents_selected_for_next_stage"]

    architecture = payload["architecture"]
    llm_node = next(
        node for node in architecture["nodes"] if node["id"] == "llm_agent"
    )
    assert llm_node["active"] is False
    assert "Not invoked" in llm_node["detail"] or "No LLM call" in llm_node["detail"]
    assert {
        (edge["source"], edge["target"]) for edge in architecture["edges"]
    } >= {
        ("user", "query_transformation"),
        ("aggregation", "output"),
    }
    assert "flowchart LR" in architecture["mermaid"]

    final_output = payload["final_output"]
    assert final_output["answer_generated"] is False
    assert final_output["llm_call_made"] is False
    assert final_output["final_context_text"]


def test_compound_sample_query_decomposes_and_retrieves_evidence(
    tmp_path,
) -> None:
    service = _service(tmp_path)
    query = "How do I change billing settings and what should I do if sync stops?"
    run = _run(service, {"query": query})
    payload = run["result"]["result"]
    decomposition = payload["decomposition"]
    assert decomposition["subquery_count"] == 2
    assert [item["subquery"] for item in decomposition["subqueries"]] == [
        "How do I change billing settings",
        "what should I do if sync stops",
    ]
    per_subquery = payload["retrieval"]["per_subquery"]
    assert all(item["status"] == "completed" for item in per_subquery)
    assert all(item["hit_count"] >= 1 for item in per_subquery)
    final_results = payload["aggregation"]["final_results"]
    assert final_results
    combined = " ".join(
        str(item.get("snippet") or "") for item in final_results
    ).casefold()
    assert "billing" in combined or "sync" in combined
    assert payload["final_output"]["final_result_count"] == len(final_results)


def test_user_document_is_used_and_cross_user_access_is_rejected(
    tmp_path,
) -> None:
    service = _service(tmp_path)
    uploaded = service.upload_document(
        ALICE,
        filename="hr-policy.md",
        content=HR_POLICY,
        module_id="query-transformation",
    )["document"]
    query = "What is the equipment allowance and when are travel expenses reimbursed?"
    run = _run(
        service,
        {"query": query, "document_ids": [uploaded["id"]]},
    )
    payload = run["result"]["result"]
    assert payload["execution"]["knowledge_source"] == "user"
    assert payload["execution"]["synthetic_sample"] is False
    assert payload["retrieval"]["document_count"] == 1
    assert payload["retrieval"]["documents"][0]["filename"] == "hr-policy.md"
    final = payload["aggregation"]["final_results"]
    assert final
    assert all(item["filename"] == "hr-policy.md" for item in final)
    snippet_text = " ".join(item["snippet"] for item in final).casefold()
    assert "equipment" in snippet_text or "travel" in snippet_text
    assert "nimbus" not in snippet_text
    assert run["lineage"]["documents"][0]["id"] == uploaded["id"]

    with pytest.raises(PlaygroundNotFoundError):
        service.execute_lab(
            BOB,
            "query-transformation",
            config={"query": query, "document_ids": [uploaded["id"]]},
            async_mode=False,
        )


def test_zero_hit_query_completes_with_honest_empty_context(
    tmp_path,
) -> None:
    service = _service(tmp_path)
    run = _run(service, {"query": "zzzz qqqq"})
    payload = run["result"]["result"]
    assert payload["retrieval"]["total_hits"] == 0
    assert payload["aggregation"]["final_results"] == []
    assert payload["final_output"]["final_result_count"] == 0
    assert payload["final_output"]["final_context_text"] == ""
    assert all(
        stage["status"] in {"completed", "fallback"}
        for stage in payload["pipeline"]["stages"]
    )
    assert run["result"]["debug"]["warnings"]
    assert any(
        item["kind"] == "simulated"
        for item in run["result"]["evidence"]
    )


def test_llm_boundary_reports_configuration_without_calling_llm(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("ALLOW_LIVE_PROVIDER_CALLS", "1")
    platform = build_platform_services(
        db_path=tmp_path / "platform.sqlite3",
        allow_live=True,
        discover_mcp=False,
    )
    service = _service(tmp_path, platform=platform)
    run = _run(service, {"query": COMPOUND_QUERY})
    agent = run["result"]["result"]["llm_agent"]
    assert agent["llm_call_made"] is False
    assert agent["llm_configuration"]["configured"] is True
    assert "gemini-3.1-flash-lite" in agent["llm_configuration"]["available_models"]
    assert "does not invoke it" in agent["llm_configuration"]["reason"]
    assert agent["prompt_sent"] is None
    assert agent["model_response"] is None
