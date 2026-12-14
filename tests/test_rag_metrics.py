"""Offline tests for gold-set retrieval metrics."""

from __future__ import annotations

from typing import Dict, List

from experiments.rag.gold import evaluate_retriever, hit_matches
from support_agent.rag.access import DocumentAccess, RetrievalAccess
from support_agent.rag.models import RetrievalHit, RetrievalResult

ACCESS = RetrievalAccess(
    tenant_id="demo",
    principal_id="test:metrics",
    acl_tags=("employee",),
)


def make_hit(
    chunk_id: str,
    document_id: str,
    section: str,
    *,
    page: int | None = None,
    score: float = 0.5,
) -> RetrievalHit:
    return RetrievalHit(
        chunk_id=chunk_id,
        document_id=document_id,
        title=document_id,
        version="1.0",
        content=f"{section} content",
        document_access=DocumentAccess(
            tenant_id="demo", acl_tags=("employee",)
        ),
        page=page,
        section=section,
        score=score,
        rank=1,
    )


class RoutingRetriever:
    backend = "memory"

    def __init__(self, routes: Dict[str, List[RetrievalHit]]) -> None:
        self.routes = routes
        self.last_backend = self.backend

    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
    ) -> RetrievalResult:
        hits = self.routes.get(query, [])[:k]
        return RetrievalResult(
            hits=tuple(hits),
            backend=self.backend,
            requested_k=k,
            candidate_count=len(hits),
            denied_count=0,
            access_fingerprint=access.fingerprint(),
        )


def test_hit_matches_parent_or_leaf_section_and_page() -> None:
    hit = make_hit("chk_1", "doc-vpn-windows", "Troubleshooting", page=4)

    assert hit_matches(
        hit, {"document_id": "doc-vpn-windows", "section": "Troubleshooting"}
    )
    assert not hit_matches(
        hit, {"document_id": "doc-vpn-windows", "section": "Installing"}
    )
    assert hit_matches(
        hit,
        {
            "document_id": "doc-vpn-windows",
            "section": "Troubleshooting",
            "page": 4,
        },
    )
    assert not hit_matches(
        hit,
        {
            "document_id": "doc-vpn-windows",
            "section": "Troubleshooting",
            "page": 5,
        },
    )


def test_metrics_capture_rank_and_recall_at_k() -> None:
    gold = {
        "cases": [
            {
                "id": "q-001",
                "question": "Windows install?",
                "expected": [
                    {
                        "document_id": "doc-vpn-windows",
                        "section": "Installing the client",
                    }
                ],
                "tags": ["positive"],
            }
        ]
    }
    retriever = RoutingRetriever(
        {
            "Windows install?": [
                make_hit("chk_faq", "doc-vpn-faq", "MFA and sign-in"),
                make_hit("chk_other", "doc-vpn-windows", "Troubleshooting"),
                make_hit(
                    "chk_target", "doc-vpn-windows", "Installing the client"
                ),
            ]
        }
    )

    report = evaluate_retriever(
        retriever, gold, access=ACCESS, ks=(1, 3, 5, 10)
    )

    assert report["positive_cases"] == 1
    assert report["recall@1"] == 0.0
    assert report["recall@3"] == 1.0
    assert report["recall@5"] == 1.0
    assert report["mrr"] == 0.3333
    assert report["context_precision"] == 0.3333
    assert report["zero_hit_rate"] == 0.0
    assert report["leakage_cases"] == 0
    assert report["cases_detail"][0]["first_relevant_rank"] == 3


def test_metrics_flag_restricted_document_leakage() -> None:
    gold = {
        "cases": [
            {
                "id": "q-028",
                "question": "Rotate the admin certificate?",
                "expected": [],
                "forbidden_document_ids": ["doc-vpn-admin-runbook"],
                "tags": ["restricted", "negative"],
            }
        ]
    }
    retriever = RoutingRetriever(
        {
            "Rotate the admin certificate?": [
                make_hit(
                    "chk_admin",
                    "doc-vpn-admin-runbook",
                    "Gateway certificate rotation",
                )
            ]
        }
    )

    report = evaluate_retriever(retriever, gold, access=ACCESS)

    assert report["positive_cases"] == 0
    assert report["negative_cases"] == 1
    assert report["leakage_cases"] == 1
    assert report["cases_detail"][0]["leakage"] is True
    assert report["cases_detail"][0]["forbidden_hit_ids"] == ["chk_admin"]


def test_metrics_skip_negative_cases_for_recall() -> None:
    gold = {
        "cases": [
            {
                "id": "q-029",
                "question": "Cafeteria menu?",
                "expected": [],
                "tags": ["negative"],
            }
        ]
    }
    retriever = RoutingRetriever({"Cafeteria menu?": []})

    report = evaluate_retriever(retriever, gold, access=ACCESS, ks=(1, 5))

    assert report["positive_cases"] == 0
    assert report["recall@5"] == 0.0
    assert report["mrr"] == 0.0
    assert report["zero_hit_rate"] == 1.0
