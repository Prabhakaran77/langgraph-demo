"""Deterministic unit tests for Recall@K, MRR and nDCG metric calculations."""

from __future__ import annotations

import pytest

from support_agent.platform.evaluation import (
    RetrievalCase,
    dcg,
    evaluate_retrieval,
    mean_reciprocal_rank,
    ndcg_at_k,
    recall_at_k,
    reciprocal_rank,
)


def test_recall_at_k_manual_examples() -> None:
    relevant = ["a", "b", "c"]
    retrieved = ["x", "a", "b"]
    assert recall_at_k(relevant, retrieved, 3) == pytest.approx(2 / 3, abs=1e-4)
    assert recall_at_k(relevant, retrieved, 2) == pytest.approx(1 / 3, abs=1e-4)
    assert recall_at_k(relevant, [], 3) == 0.0
    assert recall_at_k([], retrieved, 3) == 0.0
    # Duplicate relevant labels count once in the denominator.
    assert recall_at_k(["a", "a", "b"], ["a"], 3) == 0.5


def test_reciprocal_rank_and_mrr_manual_examples() -> None:
    assert reciprocal_rank(["a", "b"], ["x", "a", "b"]) == 0.5
    assert reciprocal_rank(["a"], ["a", "x"]) == 1.0
    assert reciprocal_rank(["a"], ["x", "y"]) == 0.0
    assert mean_reciprocal_rank(
        [
            (["a"], ["x", "a"]),
            (["b"], ["b", "x"]),
        ]
    ) == pytest.approx(0.75)
    assert mean_reciprocal_rank([]) == 0.0


def test_ndcg_at_k_manual_examples() -> None:
    # Relevant at ranks 1 and 3:
    # DCG = 1/log2(2) + 1/log2(4) = 1.5
    # IDCG = 1/log2(2) + 1/log2(3) = 1.6309
    assert dcg([1.0, 0.0, 1.0]) == pytest.approx(1.5)
    assert dcg([1.0, 1.0]) == pytest.approx(1.6309, abs=1e-4)
    assert ndcg_at_k(["a", "b"], ["a", "x", "b"], 3) == pytest.approx(
        0.9197, abs=1e-4
    )
    assert ndcg_at_k(["a", "b"], ["a", "x", "b"], 2) == pytest.approx(
        0.6131, abs=1e-4
    )
    # Relevant at ranks 2 and 3: DCG = 1/log2(3) + 1/log2(4)
    assert ndcg_at_k(["a", "b"], ["x", "a", "b"], 3) == pytest.approx(
        0.6934, abs=1e-4
    )
    # K larger than the retrieved list uses only the retrieved positions.
    assert ndcg_at_k(["a"], ["a"], 5) == 1.0
    # No relevant documents or no retrieved results gives 0.
    assert ndcg_at_k([], ["a"], 3) == 0.0
    assert ndcg_at_k(["a"], [], 3) == 0.0


def test_evaluate_retrieval_averages_oracle_metric_values() -> None:
    report = evaluate_retrieval(
        [
            RetrievalCase("q1", ("a", "b"), ("x", "a", "b")),
            RetrievalCase("q2", ("c",), ("c", "x")),
        ],
        k=3,
    )
    assert report["cases"] == 2
    assert report["metrics"] == {
        "recall": 1.0,
        "precision": 0.5834,
        "mrr": 0.75,
        "ndcg": 0.8467,
    }
    assert report["per_case"][0]["recall"] == 1.0
    assert report["per_case"][0]["mrr"] == 0.5
    assert report["per_case"][0]["ndcg"] == pytest.approx(0.6934, abs=1e-4)
    assert report["per_case"][1]["mrr"] == 1.0
    assert report["per_case"][1]["ndcg"] == 1.0
