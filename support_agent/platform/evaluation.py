"""Offline evaluation metrics, judge calibration, and dataset hygiene."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Sequence, Tuple


def recall_at_k(relevant: Sequence[str], retrieved: Sequence[str], k: int) -> float:
    """Fraction of relevant ids present in the first ``k`` retrieved ids."""

    relevant_set = {str(item) for item in relevant}
    if not relevant_set:
        return 0.0
    top = {str(item) for item in list(retrieved)[: max(1, int(k))]}
    return round(len(relevant_set & top) / len(relevant_set), 4)


def precision_at_k(relevant: Sequence[str], retrieved: Sequence[str], k: int) -> float:
    top = list(retrieved)[: max(1, int(k))]
    if not top:
        return 0.0
    relevant_set = {str(item) for item in relevant}
    return round(sum(1 for item in top if str(item) in relevant_set) / len(top), 4)


def reciprocal_rank(relevant: Sequence[str], retrieved: Sequence[str]) -> float:
    relevant_set = {str(item) for item in relevant}
    for position, item in enumerate(retrieved, start=1):
        if str(item) in relevant_set:
            return round(1.0 / position, 4)
    return 0.0


def mean_reciprocal_rank(
    cases: Iterable[Tuple[Sequence[str], Sequence[str]]]
) -> float:
    ranks = [reciprocal_rank(relevant, retrieved) for relevant, retrieved in cases]
    if not ranks:
        return 0.0
    return round(sum(ranks) / len(ranks), 4)


def dcg(gains: Sequence[float]) -> float:
    return sum(
        (2**gain - 1) / math.log2(position + 1)
        for position, gain in enumerate(gains, start=1)
    )


def ndcg_at_k(relevant: Sequence[str], retrieved: Sequence[str], k: int) -> float:
    relevant_set = {str(item) for item in relevant}
    if not relevant_set:
        return 0.0
    top = [str(item) for item in list(retrieved)[: max(1, int(k))]]
    gains = [1.0 if item in relevant_set else 0.0 for item in top]
    ideal = [1.0] * min(len(relevant_set), max(1, int(k)))
    best = dcg(ideal)
    if best == 0:
        return 0.0
    return round(dcg(gains) / best, 4)


def answer_faithfulness(answer: str, context: str) -> float:
    """Token-overlap proxy for groundedness (deterministic, no provider call)."""

    answer_tokens = _content_tokens(answer)
    if not answer_tokens:
        return 0.0
    context_tokens = _content_tokens(context)
    if not context_tokens:
        return 0.0
    supported = answer_tokens & context_tokens
    return round(len(supported) / len(answer_tokens), 4)


def answer_relevance(answer: str, question: str) -> float:
    question_tokens = _content_tokens(question)
    if not question_tokens:
        return 0.0
    answer_tokens = _content_tokens(answer)
    return round(len(question_tokens & answer_tokens) / len(question_tokens), 4)


def hallucination_risk(answer: str, context: str, *, threshold: float = 0.6) -> str:
    faithfulness = answer_faithfulness(answer, context)
    if faithfulness >= threshold:
        return "low"
    if faithfulness >= threshold / 2:
        return "medium"
    return "high"


def _content_tokens(text: str) -> set[str]:
    from ..rag.advanced import tokenize

    return set(tokenize(text))


@dataclass(frozen=True)
class RetrievalCase:
    query: str
    relevant_ids: Tuple[str, ...]
    retrieved_ids: Tuple[str, ...] = ()

    def metrics(self, k: int = 4) -> Dict[str, float]:
        return {
            "recall": recall_at_k(self.relevant_ids, self.retrieved_ids, k),
            "precision": precision_at_k(self.relevant_ids, self.retrieved_ids, k),
            "mrr": reciprocal_rank(self.relevant_ids, self.retrieved_ids),
            "ndcg": ndcg_at_k(self.relevant_ids, self.retrieved_ids, k),
        }


def evaluate_retrieval(
    cases: Sequence[RetrievalCase], *, k: int = 4
) -> Dict[str, Any]:
    per_case = [case.metrics(k) for case in cases]
    if not per_case:
        return {"cases": 0, "k": k, "metrics": {}, "per_case": []}
    keys = ("recall", "precision", "mrr", "ndcg")
    return {
        "cases": len(cases),
        "k": k,
        "metrics": {
            key: round(sum(case[key] for case in per_case) / len(per_case), 4)
            for key in keys
        },
        "per_case": per_case,
    }


@dataclass(frozen=True)
class AnswerCase:
    question: str
    answer: str
    context: str
    expected_terms: Tuple[str, ...] = ()

    def metrics(self) -> Dict[str, Any]:
        tokens = _content_tokens(self.answer)
        expected = [term.casefold() for term in self.expected_terms]
        coverage = (
            round(sum(1 for term in expected if term in tokens) / len(expected), 4)
            if expected
            else 0.0
        )
        return {
            "faithfulness": answer_faithfulness(self.answer, self.context),
            "relevance": answer_relevance(self.answer, self.question),
            "expected_coverage": coverage,
            "hallucination_risk": hallucination_risk(self.answer, self.context),
        }


def evaluate_answers(cases: Sequence[AnswerCase]) -> Dict[str, Any]:
    per_case = [case.metrics() for case in cases]
    if not per_case:
        return {"cases": 0, "metrics": {}, "per_case": []}
    risks = {risk: sum(1 for case in per_case if case["hallucination_risk"] == risk)
             for risk in ("low", "medium", "high")}
    return {
        "cases": len(cases),
        "metrics": {
            "faithfulness": round(
                sum(case["faithfulness"] for case in per_case) / len(per_case), 4
            ),
            "relevance": round(
                sum(case["relevance"] for case in per_case) / len(per_case), 4
            ),
            "expected_coverage": round(
                sum(case["expected_coverage"] for case in per_case) / len(per_case), 4
            ),
        },
        "hallucination_risk": risks,
        "per_case": per_case,
    }


def cohen_kappa(
    judge_a: Sequence[Any], judge_b: Sequence[Any], *, labels: Sequence[Any] = ()
) -> Dict[str, Any]:
    """Inter-rater agreement for two judge label sequences."""

    if len(judge_a) != len(judge_b):
        raise ValueError("judge label sequences must have equal length")
    total = len(judge_a)
    if total == 0:
        return {"agreement": 0.0, "expected": 0.0, "kappa": 0.0, "n": 0}
    distinct = list(labels) or sorted({str(value) for value in judge_a} | {str(value) for value in judge_b})
    observed = sum(1 for a, b in zip(judge_a, judge_b) if a == b) / total
    counts_a = {label: sum(1 for value in judge_a if str(value) == str(label)) for label in distinct}
    counts_b = {label: sum(1 for value in judge_b if str(value) == str(label)) for label in distinct}
    expected = sum(
        (counts_a[label] / total) * (counts_b[label] / total) for label in distinct
    )
    if expected >= 1.0:
        kappa = 1.0 if observed >= 1.0 else 0.0
    else:
        kappa = (observed - expected) / (1.0 - expected)
    return {
        "agreement": round(observed, 4),
        "expected": round(expected, 4),
        "kappa": round(kappa, 4),
        "n": total,
    }


@dataclass
class CostTracker:
    """Budget-aware token/cost accounting with per-task attribution."""

    budget_usd: float = 1.0
    entries: List[Dict[str, Any]] = field(default_factory=list)

    def add(
        self,
        *,
        task: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        cost_usd: float,
    ) -> bool:
        self.entries.append(
            {
                "task": task,
                "model": model,
                "input_tokens": int(input_tokens),
                "output_tokens": int(output_tokens),
                "cost_usd": round(float(cost_usd), 6),
            }
        )
        return self.remaining() >= 0.0

    def total(self) -> float:
        return round(sum(entry["cost_usd"] for entry in self.entries), 6)

    def remaining(self) -> float:
        return round(float(self.budget_usd) - self.total(), 6)

    def within_budget(self) -> bool:
        return self.total() <= float(self.budget_usd)

    def summary(self) -> Dict[str, Any]:
        tasks: Dict[str, Dict[str, Any]] = {}
        for entry in self.entries:
            bucket = tasks.setdefault(
                entry["task"],
                {"requests": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0},
            )
            bucket["requests"] += 1
            bucket["input_tokens"] += entry["input_tokens"]
            bucket["output_tokens"] += entry["output_tokens"]
            bucket["cost_usd"] = round(bucket["cost_usd"] + entry["cost_usd"], 6)
        return {
            "requests": len(self.entries),
            "cost_usd": self.total(),
            "budget_usd": round(float(self.budget_usd), 6),
            "remaining_usd": self.remaining(),
            "within_budget": self.within_budget(),
            "by_task": tasks,
        }


def contamination_report(
    dataset_ids: Sequence[str], corpus_ids: Sequence[str]
) -> Dict[str, Any]:
    """Detect evaluation items that leak into the retrieval corpus."""

    dataset = {str(item) for item in dataset_ids}
    corpus = {str(item) for item in corpus_ids}
    overlap = sorted(dataset & corpus)
    return {
        "dataset_items": len(dataset),
        "corpus_items": len(corpus),
        "overlap": overlap,
        "contaminated": bool(overlap),
        "overlap_ratio": round(len(overlap) / len(dataset), 4) if dataset else 0.0,
    }


def summarize_failures(
    failures: Iterable[Mapping[str, Any]]
) -> Dict[str, int]:
    taxonomy: Dict[str, int] = {}
    for failure in failures:
        category = str(failure.get("category") or "unknown")
        taxonomy[category] = taxonomy.get(category, 0) + 1
    return dict(sorted(taxonomy.items(), key=lambda item: item[1], reverse=True))


def release_gate(
    summary: Mapping[str, Any],
    *,
    min_recall: float = 0.6,
    min_faithfulness: float = 0.5,
    max_high_risk_ratio: float = 0.1,
) -> Dict[str, Any]:
    checks: Dict[str, bool] = {
        "faithfulness": float(summary.get("faithfulness", 0.0)) >= min_faithfulness,
        "hallucination": float(summary.get("high_risk_ratio", 0.0)) <= max_high_risk_ratio,
    }
    recall = summary.get("recall")
    if recall is not None:
        checks["recall"] = float(recall) >= min_recall
    return {"passed": all(checks.values()), "checks": checks}
