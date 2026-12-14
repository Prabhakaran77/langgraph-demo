"""Iterative RAG, coverage assessment, and authorized ticket-history tests."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import List, Sequence

from support_agent.db import init_database
from support_agent.rag.access import DocumentAccess, RetrievalAccess
from support_agent.rag.iterative import (
    IterativeRagConfig,
    IterativeRagPipeline,
    TicketHistoryRetriever,
    assess_retrieval,
    refine_query,
)
from support_agent.rag.models import RetrievalHit, RetrievalResult
from support_agent.rag.retrieval import InMemoryRetriever
from support_agent.rag.tool import build_kb_tool
from support_agent.tool_contract import execute_tool

EMPLOYEE = RetrievalAccess(
    tenant_id="demo", principal_id="employee:alice", acl_tags=("employee",)
)
ADMIN = RetrievalAccess(
    tenant_id="demo", principal_id="admin:root", acl_tags=("admin", "employee")
)


def _hit(
    chunk_id: str,
    content: str,
    *,
    title: str = "VPN guide",
    section: str = "Install",
    document_id: str = "doc-vpn",
    tenant_id: str = "demo",
    tags: Sequence[str] = ("employee",),
    score: float = 0.9,
) -> RetrievalHit:
    return RetrievalHit(
        chunk_id=chunk_id,
        document_id=document_id,
        title=title,
        version="1.0",
        content=content,
        document_access=DocumentAccess(tenant_id=tenant_id, acl_tags=tuple(tags)),
        section=section,
        score=score,
        rank=1,
        backend="memory",
    )


class ScriptedSource:
    """Return different authorized results for each query round."""

    backend = "scripted"

    def __init__(self, rounds: Sequence[Sequence[RetrievalHit]]):
        self.rounds = list(rounds)
        self.queries: List[str] = []
        self.last_backend = self.backend

    def search(
        self, query: str, *, access: RetrievalAccess, k: int = 4
    ) -> RetrievalResult:
        self.queries.append(query)
        index = min(len(self.queries) - 1, len(self.rounds) - 1)
        hits = tuple(self.rounds[index][:k])
        return RetrievalResult(
            hits=hits,
            backend=self.backend,
            requested_k=k,
            candidate_count=len(self.rounds[index]),
            denied_count=0,
            access_fingerprint=access.fingerprint(),
        )


def _insert_tickets(db_path: Path) -> None:
    init_database(db_path)
    with sqlite3.connect(str(db_path)) as conn:
        conn.executemany(
            "INSERT INTO tickets (ticket_id, employee_name, issue_type, description, "
            "reported_time, status) VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    "T-ALICE",
                    "Alice Smith",
                    "VPN",
                    "VPN client cannot connect from home",
                    "2025-01-02T10:00:00+00:00",
                    "resolved",
                ),
                (
                    "T-BOB",
                    "Bob Jones",
                    "VPN",
                    "Password reset required for VPN",
                    "2025-01-03T10:00:00+00:00",
                    "open",
                ),
            ],
        )
        conn.commit()


def test_assess_retrieval_flags_low_coverage_and_missing_terms() -> None:
    assessment = assess_retrieval(
        "windows client install error",
        [_hit("c1", "client download only", title="Client", section="Client")],
        coverage_threshold=0.6,
    )
    assert assessment.sufficient is False
    assert "low_query_coverage" in assessment.reasons
    assert "install" in assessment.missing_terms

    full = assess_retrieval(
        "windows client install",
        [
            _hit(
                "c2",
                "windows client install steps and setup guidance",
            )
        ],
        coverage_threshold=0.6,
    )
    assert full.sufficient is True
    assert full.coverage == 1.0


def test_refine_query_is_bounded_and_uses_missing_terms() -> None:
    assessment = assess_retrieval(
        "vpn install",
        [_hit("c1", "vpn client download")],
    )
    refined = refine_query("vpn install", assessment, round_number=2, max_terms=8)
    assert "install" in refined
    assert len(refined.split()) <= 8


def test_iterative_pipeline_refines_once_and_preserves_citations() -> None:
    source = ScriptedSource(
        [
            [_hit("c1", "client download", section="Client")],
            [
                _hit("c1", "client download", section="Client"),
                _hit(
                    "c2",
                    "install setup configure the client",
                    title="Install guide",
                    section="Setup",
                    document_id="doc-install",
                ),
            ],
        ]
    )
    pipeline = IterativeRagPipeline(
        [source],
        config=IterativeRagConfig(max_rounds=3, coverage_threshold=0.8),
    )
    result = pipeline.search("vpn install", access=EMPLOYEE, k=4)

    assert result.stopping_reason == "sufficient"
    assert len(result.queries) == 2
    assert result.iterations[0]["round"] == 1
    assert result.iterations[-1]["sufficient"] is True
    assert {hit.chunk_id for hit in result.hits} == {"c1", "c2"}
    assert result.access_fingerprint == EMPLOYEE.fingerprint()
    assert all(hit.rank >= 1 for hit in result.hits)
    assert all(hit.document_access for hit in result.hits)


def test_iterative_pipeline_stops_when_no_new_evidence() -> None:
    same = [_hit("c1", "alpha beta gamma")]
    source = ScriptedSource([same, same, same])
    pipeline = IterativeRagPipeline(
        [source],
        config=IterativeRagConfig(max_rounds=4, coverage_threshold=0.95),
    )
    result = pipeline.search(
        "alpha beta gamma delta epsilon zeta", access=EMPLOYEE, k=4
    )

    assert result.stopping_reason == "no_new_evidence"
    assert len(result.queries) >= 2
    assert result.iterations[-1]["new_hits"] == 0


def test_iterative_pipeline_reauthorizes_every_source_hit() -> None:
    allowed = _hit("c-allowed", "install the vpn client")
    admin_only = _hit(
        "c-admin", "secret admin install notes", tags=("admin",)
    )
    other_tenant = _hit(
        "c-other", "secret other tenant install notes", tenant_id="other"
    )
    pipeline = IterativeRagPipeline([InMemoryRetriever([admin_only, other_tenant])])
    denied = pipeline.search("install", access=EMPLOYEE, k=4)
    assert denied.hits == ()
    assert denied.denied_count >= 2

    leaky_source = ScriptedSource([[allowed, admin_only, other_tenant]])
    guarded = IterativeRagPipeline([leaky_source])
    result = guarded.search("install", access=EMPLOYEE, k=4)
    assert [hit.chunk_id for hit in result.hits] == ["c-allowed"]
    assert result.denied_count == 2


def test_ticket_history_scopes_employee_and_admin(tmp_path: Path) -> None:
    db_path = tmp_path / "tickets.db"
    _insert_tickets(db_path)
    retriever = TicketHistoryRetriever(db_path)

    own = retriever.search("vpn", access=EMPLOYEE, k=10)
    assert [hit.document_id for hit in own.hits] == ["ticket:T-ALICE"]
    assert own.denied_count == 1

    admin = retriever.search("vpn", access=ADMIN, k=10)
    assert {hit.document_id for hit in admin.hits} == {
        "ticket:T-ALICE",
        "ticket:T-BOB",
    }
    assert admin.denied_count == 0


def test_ticket_history_ignores_other_tenant(tmp_path: Path) -> None:
    db_path = tmp_path / "tickets.db"
    _insert_tickets(db_path)
    foreign = RetrievalAccess(
        tenant_id="other", principal_id="employee:alice", acl_tags=("employee",)
    )
    result = TicketHistoryRetriever(db_path).search("vpn", access=foreign, k=5)
    assert result.hits == ()


def test_kb_tool_exposes_iterative_metadata_and_authorization_artifact() -> None:
    source = ScriptedSource(
        [
            [_hit("c1", "client download", title="Client", section="Client")],
            [
                _hit("c1", "client download", title="Client", section="Client"),
                _hit("c2", "install setup steps"),
            ],
        ]
    )
    pipeline = IterativeRagPipeline(
        [source],
        config=IterativeRagConfig(max_rounds=2, coverage_threshold=0.8),
    )
    tool = build_kb_tool(pipeline)
    run = execute_tool(
        tool,
        {"query": "install client"},
        tool_call_id="call_iterative",
        config={"configurable": {"access_context": EMPLOYEE}},
    )

    assert run.success is True
    artifact = run.artifact
    assert artifact is not None
    assert artifact["retrieval"]["backend"] == "iterative"
    assert artifact["retrieval"]["iterative"]["stopping_reason"] == "sufficient"
    assert len(artifact["retrieval"]["iterative"]["queries"]) == 2
    assert artifact["authorization"]["access_fingerprint"] == EMPLOYEE.fingerprint()
    assert len(artifact["citations"]) == 2
