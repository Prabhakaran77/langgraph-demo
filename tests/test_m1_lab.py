"""Tests for the M1 fundamentals lab (offline mode only)."""

from __future__ import annotations

import math

from labs.m1_fundamentals import (
    CASES,
    VpnIssueExtraction,
    approximate_tokens,
    build_offline_report,
    cosine_similarity,
    hashed_embedding,
    rule_based_extract,
    score_extraction,
)


def test_approximate_tokens_keeps_punctuation():
    assert approximate_tokens("VPN, error 691.") == ["VPN", ",", "error", "691", "."]


def test_hashed_embedding_is_normalized_and_similarity_is_sane():
    left = hashed_embedding("install the vpn on windows")
    right = hashed_embedding("install the vpn on windows")
    other = hashed_embedding("billing question about invoices")
    assert math.isclose(math.sqrt(sum(value * value for value in left)), 1.0)
    assert math.isclose(cosine_similarity(left, right), 1.0)
    assert cosine_similarity(left, other) < cosine_similarity(left, right)


def test_rule_based_extraction_matches_fixtures():
    for case in CASES:
        result = rule_based_extract(case.text)
        checks = score_extraction(result, case.expected)
        assert all(checks.values()), (case.id, result.model_dump(), checks)


def test_schema_rejects_missing_issue_type():
    try:
        VpnIssueExtraction.model_validate({"platform": "Windows"})
    except Exception as exc:  # noqa: BLE001 - assert validation failure
        assert "issue_type" in str(exc)
    else:
        raise AssertionError("schema should require issue_type")


def test_offline_report_covers_every_case():
    report = build_offline_report()
    assert report["mode"] == "offline"
    assert len(report["tokens"]) == len(CASES)
    assert len(report["rule_based_extraction"]) == len(CASES)
    assert report["schema_validation"]["invalid_examples_rejected"] == 2
    assert all(
        all(row["checks"].values())
        for row in report["rule_based_extraction"]
    )
