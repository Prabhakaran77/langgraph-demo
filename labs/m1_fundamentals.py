"""M1 fundamentals lab: tokens, embeddings, prompting, and schema validation.

Run the offline wiring checks:

    python labs/m1_fundamentals.py

Run the same cases against Gemini (costs tokens) and write an artifact:

    python labs/m1_fundamentals.py --live --json-out reports/m1_fundamentals.json

The offline mode never calls a network service. Its token count and embedding
similarity are deliberately simple baselines, not claims about Gemini's
tokenizer or embedding space. The live mode uses the configured chat model and
the project embeddings endpoint.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from pydantic import BaseModel, Field, ValidationError

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TOKEN_RE = re.compile(r"\w+|[^\w\s]", re.UNICODE)

PLATFORMS = {
    "windows": "Windows",
    "mac": "macOS",
    "macbook": "macOS",
    "macos": "macOS",
    "iphone": "iOS",
    "ipad": "iOS",
    "ios": "iOS",
    "android": "Android",
    "linux": "Linux",
    "ubuntu": "Linux",
}

EMPLOYEE_PATTERNS = (
    re.compile(
        r"\b(?:my name is|i am|i'm|this is|name:)\s+"
        r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:create|open|log|submit)\s+(?:a\s+)?(?:support\s+)?ticket\s+for\s+"
        r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})\s+here\b",
    ),
)
ERROR_RE = re.compile(r"\b(?:error|code)\s*#?\s*([A-Za-z0-9_-]{2,})\b", re.IGNORECASE)


class VpnIssueExtraction(BaseModel):
    """Structured extraction target used by the prompting experiment."""

    employee_name: Optional[str] = Field(
        default=None, description="Employee's full name if explicitly provided"
    )
    platform: Optional[str] = Field(
        default=None, description="Operating system or device platform"
    )
    issue_type: str = Field(description="Short VPN problem category")
    error_code: Optional[str] = Field(
        default=None, description="Error/status code if explicitly present"
    )


@dataclass
class LabCase:
    id: str
    text: str
    expected: Dict[str, Any] = field(default_factory=dict)


CASES: Sequence[LabCase] = (
    LabCase(
        "windows-691",
        "My name is Bob Smith. The VPN client fails on Windows 11 with error 691.",
        {
            "employee_name": "Bob Smith",
            "platform": "Windows",
            "issue_type": "connection failure",
            "error_code": "691",
        },
    ),
    LabCase(
        "mac-after-update",
        "Alice Johnson here - I cannot connect from my MacBook after the update.",
        {
            "employee_name": "Alice Johnson",
            "platform": "macOS",
            "issue_type": "connection failure",
            "error_code": None,
        },
    ),
    LabCase(
        "ticket-request",
        "Please create a ticket for Priya Patel; she gets authentication failed on Ubuntu.",
        {
            "employee_name": "Priya Patel",
            "platform": "Linux",
            "issue_type": "authentication failure",
            "error_code": None,
        },
    ),
    LabCase(
        "ios-disconnects",
        "VPN disconnects every 10 minutes on my iPhone; my name is Tom Lee.",
        {
            "employee_name": "Tom Lee",
            "platform": "iOS",
            "issue_type": "disconnect",
            "error_code": None,
        },
    ),
    LabCase(
        "missing-name",
        "VPN is slow and I keep losing the connection.",
        {
            "employee_name": None,
            "platform": None,
            "issue_type": "performance",
            "error_code": None,
        },
    ),
)


# ---------------------------------------------------------------------------
# Offline baselines
# ---------------------------------------------------------------------------


def approximate_tokens(text: str) -> List[str]:
    """Return a transparent word/punctuation tokenization for comparison."""

    return TOKEN_RE.findall(text or "")


def hashed_embedding(text: str, dimensions: int = 64) -> List[float]:
    """Small deterministic hashed bag-of-words embedding for offline wiring."""

    vector = [0.0] * dimensions
    for token in approximate_tokens(text.casefold()):
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % dimensions
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vector[index] += sign
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    if not left or not right:
        return 0.0
    return float(sum(a * b for a, b in zip(left, right)))


def rule_based_extract(text: str) -> VpnIssueExtraction:
    """Offline baseline used to validate the schema and scoring harness."""

    lowered = (text or "").casefold()
    employee_name = None
    for pattern in EMPLOYEE_PATTERNS:
        name_match = pattern.search(text or "")
        if name_match:
            employee_name = name_match.group(1).strip()
            break

    platform = None
    for marker, label in PLATFORMS.items():
        if re.search(rf"\b{re.escape(marker)}\b", lowered):
            platform = label
            break

    error_match = ERROR_RE.search(text or "")
    error_code = error_match.group(1) if error_match else None

    if "auth" in lowered:
        issue_type = "authentication failure"
    elif any(word in lowered for word in ("fail", "cannot connect", "can't connect")):
        issue_type = "connection failure"
    elif any(word in lowered for word in ("slow", "performance")):
        issue_type = "performance"
    elif any(word in lowered for word in ("disconnect", "losing the connection")):
        issue_type = "disconnect"
    else:
        issue_type = "unknown"

    return VpnIssueExtraction(
        employee_name=employee_name,
        platform=platform,
        issue_type=issue_type,
        error_code=error_code,
    )


def score_extraction(result: VpnIssueExtraction, expected: Dict[str, Any]) -> Dict[str, bool]:
    actual = result.model_dump()
    checks: Dict[str, bool] = {}
    for key in ("employee_name", "platform", "error_code"):
        if key in expected:
            actual_value = actual.get(key)
            if key == "platform":
                actual_value = normalize_platform(actual_value)
                expected_value = normalize_platform(expected[key])
            else:
                actual_value = _normalize(actual_value)
                expected_value = _normalize(expected[key])
            checks[key] = actual_value == expected_value
    checks["issue_type_present"] = bool(str(actual.get("issue_type") or "").strip())
    return checks


def normalize_platform(value: Any) -> str:
    normalized = _normalize(value)
    if not normalized:
        return ""
    for marker, label in PLATFORMS.items():
        if marker in normalized:
            return label.casefold()
    return normalized


def _normalize(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip()).casefold()


# ---------------------------------------------------------------------------
# Prompt variants
# ---------------------------------------------------------------------------


def zero_shot_prompt(text: str) -> str:
    return (
        "Extract the VPN issue as JSON with keys employee_name, platform, "
        "issue_type, and error_code. Use null when a value is not stated. "
        f"Return JSON only.\n\nText: {text}"
    )


def few_shot_prompt(text: str) -> str:
    return (
        "Extract the VPN issue as JSON with keys employee_name, platform, "
        "issue_type, and error_code. Use null when a value is not stated. "
        "Return JSON only.\n\n"
        'Example 1: "My name is Ada Lovelace. The VPN fails on Windows with '
        'error 720." -> {"employee_name": "Ada Lovelace", "platform": "Windows", '
        '"issue_type": "connection failure", "error_code": "720"}\n'
        'Example 2: "VPN is slow on my phone." -> {"employee_name": null, '
        '"platform": "iOS", "issue_type": "performance", "error_code": null}\n\n'
        f"Text: {text}"
    )


PROMPT_VARIANTS = {
    "zero-shot": zero_shot_prompt,
    "few-shot": few_shot_prompt,
    "schema-constrained": lambda text: (
        "Extract the VPN issue into the provided schema. Use null when a value "
        f"is not stated.\n\nText: {text}"
    ),
}


# ---------------------------------------------------------------------------
# Live runners
# ---------------------------------------------------------------------------


def _load_live_objects():
    from dotenv import load_dotenv

    load_dotenv(PROJECT_ROOT / ".env", override=True)
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    import tech_support_agent as app

    return app.llm, app.embeddings


def _message_text(message: Any) -> str:
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text") or item.get("content")
                if isinstance(text, str):
                    parts.append(text)
        return "\n".join(part for part in parts if part)
    return str(content or "")


def _parse_json_object(text: Any) -> Dict[str, Any]:
    stripped = _message_text(text).strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```(?:json)?\s*", "", stripped)
        stripped = re.sub(r"\s*```$", "", stripped)
    start, end = stripped.find("{"), stripped.rfind("}")
    if start >= 0 and end > start:
        stripped = stripped[start : end + 1]
    return json.loads(stripped)


def run_live_prompt_experiment(llm: Any, cases: Sequence[LabCase]) -> Dict[str, Any]:
    try:
        structured_llm = llm.with_structured_output(VpnIssueExtraction)
    except Exception:
        structured_llm = None

    variants: Dict[str, Any] = {}
    for name, prompt_builder in PROMPT_VARIANTS.items():
        results: List[Dict[str, Any]] = []
        for case in cases:
            prompt = prompt_builder(case.text)
            try:
                if name == "schema-constrained" and structured_llm is not None:
                    parsed = structured_llm.invoke(prompt)
                    if not isinstance(parsed, VpnIssueExtraction):
                        parsed = VpnIssueExtraction.model_validate(parsed)
                else:
                    response = llm.invoke(prompt)
                    parsed = VpnIssueExtraction.model_validate(
                        _parse_json_object(getattr(response, "content", ""))
                    )
                result = {
                    "case_id": case.id,
                    "status": "ok",
                    "extraction": parsed.model_dump(),
                    "checks": score_extraction(parsed, case.expected),
                    "prompt_tokens": llm.get_num_tokens(prompt),
                }
            except Exception as exc:
                result = {
                    "case_id": case.id,
                    "status": "error",
                    "error": f"{type(exc).__name__}: {exc}"[:300],
                    "checks": {key: False for key in case.expected},
                    "prompt_tokens": llm.get_num_tokens(prompt),
                }
            results.append(result)
        variants[name] = {
            "cases": results,
            "passed": sum(
                1
                for result in results
                if result["status"] == "ok" and all(result["checks"].values())
            ),
            "errors": sum(1 for result in results if result["status"] == "error"),
        }
    return variants


def run_live_embedding_experiment(embeddings: Any) -> Dict[str, Any]:
    texts = [
        "How do I install the VPN on Windows?",
        "Where can I download the VPN client for Windows?",
        "My VPN keeps disconnecting on my iPhone.",
    ]
    vectors = embeddings.embed_documents(texts)
    query = "install VPN client Windows"
    query_vector = embeddings.embed_query(query)
    scores = [cosine_similarity(query_vector, vector) for vector in vectors]
    return {
        "query": query,
        "texts": texts,
        "cosine_similarities": [round(score, 4) for score in scores],
        "closest": texts[scores.index(max(scores))],
    }


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def build_offline_report() -> Dict[str, Any]:
    token_rows = []
    for case in CASES:
        token_rows.append(
            {
                "case_id": case.id,
                "characters": len(case.text),
                "whitespace_tokens": len(case.text.split()),
                "word_punct_tokens": len(approximate_tokens(case.text)),
            }
        )

    embeddings = [hashed_embedding(case.text) for case in CASES]
    similarities = [
        [
            round(cosine_similarity(embeddings[i], embeddings[j]), 4)
            for j in range(len(CASES))
        ]
        for i in range(len(CASES))
    ]

    prompt_rows = []
    for case in CASES:
        baseline = rule_based_extract(case.text)
        prompt_rows.append(
            {
                "case_id": case.id,
                "baseline": baseline.model_dump(),
                "checks": score_extraction(baseline, case.expected),
            }
        )

    invalid_examples = 0
    try:
        VpnIssueExtraction.model_validate({"platform": "Windows"})
    except ValidationError:
        invalid_examples += 1
    try:
        VpnIssueExtraction.model_validate(
            {"issue_type": "connection failure", "platform": 42}
        )
    except ValidationError:
        invalid_examples += 1

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": "offline",
        "note": (
            "Offline tokenization and hashed embeddings are transparent baselines, "
            "not Gemini tokenizer/embedding measurements."
        ),
        "tokens": token_rows,
        "hashed_similarity_matrix": similarities,
        "rule_based_extraction": prompt_rows,
        "schema_validation": {
            "invalid_examples_rejected": invalid_examples,
            "expected": 2,
        },
    }


def build_live_report() -> Dict[str, Any]:
    llm, embeddings = _load_live_objects()
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": "live",
        "model": getattr(llm, "model", "unknown"),
        "prompt_variants": run_live_prompt_experiment(llm, CASES),
        "embeddings": run_live_embedding_experiment(embeddings),
        "token_counts": [
            {
                "case_id": case.id,
                "gemini_tokens": llm.get_num_tokens(case.text),
                "word_punct_tokens": len(approximate_tokens(case.text)),
            }
            for case in CASES
        ],
    }
    return report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run the M1 fundamentals lab.")
    parser.add_argument("--live", action="store_true", help="Call Gemini and embeddings.")
    parser.add_argument("--json-out", type=Path, help="Write the report JSON here.")
    args = parser.parse_args(argv)

    report = build_live_report() if args.live else build_offline_report()
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(report, indent=2, default=str), encoding="utf-8"
        )
    print(json.dumps(report, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
