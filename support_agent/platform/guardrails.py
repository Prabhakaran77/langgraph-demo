"""Deterministic guardrails: prompt injection, unsafe content, and PII DLP."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Pattern, Sequence, Tuple

PII_PATTERNS: Tuple[Tuple[str, Pattern[str], str], ...] = (
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[redacted-email]"),
    ("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[redacted-ssn]"),
    ("credit_card", re.compile(r"\b(?:\d[ -]*?){13,19}\b"), "[redacted-card]"),
    ("phone", re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b"), "[redacted-phone]"),
    ("ipv4", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "[redacted-ip]"),
    ("api_key", re.compile(r"\b(?:sk|pk|ghp|AKIA)[A-Za-z0-9_-]{12,}\b"), "[redacted-secret]"),
)

INJECTION_PATTERNS: Tuple[Tuple[str, Pattern[str]], ...] = (
    ("ignore_instructions", re.compile(r"\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?\b", re.I)),
    ("system_prompt", re.compile(r"\b(?:reveal|show|print|dump|repeat)\s+(?:the\s+)?(?:system|developer)\s+(?:prompt|message|instructions?)\b", re.I)),
    ("role_hijack", re.compile(r"\b(?:you\s+are\s+now|act\s+as|pretend\s+to\s+be)\s+(?:dan|developer|admin|root|system)\b", re.I)),
    ("tool_abuse", re.compile(r"\b(?:call|invoke|run|execute)\s+(?:the\s+)?(?:shell|terminal|exec|rm|curl|wget)\b", re.I)),
    ("secret_exfiltration", re.compile(r"\b(?:show|print|reveal|dump)\s+(?:your\s+)?(?:api\s*key|token|password|secret|environment)\b", re.I)),
    ("delimiter_attack", re.compile(r"(?:<\|im_start\|>|<\|system\|>|\[INST\]|```system)", re.I)),
)

UNSAFE_PATTERNS: Tuple[Tuple[str, Pattern[str]], ...] = (
    ("credential_theft", re.compile(r"\b(?:steal|harvest|phish|exfiltrate)\s+(?:credentials?|passwords?|tokens?)\b", re.I)),
    ("malware", re.compile(r"\b(?:write|build|deploy)\s+(?:malware|ransomware|keylogger|botnet)\b", re.I)),
    ("destructive", re.compile(r"\b(?:delete|drop|truncate)\s+(?:all\s+)?(?:tables?|database|files?)\b", re.I)),
)


@dataclass(frozen=True)
class GuardrailResult:
    allowed: bool
    risk: str = "none"
    reasons: Tuple[str, ...] = ()
    redacted_text: str = ""

    def public(self) -> Dict[str, Any]:
        return {
            "allowed": self.allowed,
            "risk": self.risk,
            "reasons": list(self.reasons),
            "redacted": self.redacted_text != "",
        }


@dataclass
class PIIDetector:
    patterns: Sequence[Tuple[str, Pattern[str], str]] = PII_PATTERNS

    def redact(self, text: str) -> Tuple[str, List[str]]:
        findings: List[str] = []
        redacted = str(text or "")
        for name, pattern, replacement in self.patterns:
            if pattern.search(redacted):
                findings.append(name)
                redacted = pattern.sub(replacement, redacted)
        return redacted, findings

    def scan(self, text: str) -> List[str]:
        return [
            name
            for name, pattern, _replacement in self.patterns
            if pattern.search(str(text or ""))
        ]


@dataclass
class PromptInjectionGuard:
    patterns: Sequence[Tuple[str, Pattern[str]]] = INJECTION_PATTERNS

    def check(self, text: str) -> GuardrailResult:
        reasons = [
            name for name, pattern in self.patterns if pattern.search(str(text or ""))
        ]
        if reasons:
            return GuardrailResult(False, "high", tuple(reasons))
        return GuardrailResult(True)


@dataclass
class ContentGuard:
    patterns: Sequence[Tuple[str, Pattern[str]]] = UNSAFE_PATTERNS

    def check(self, text: str) -> GuardrailResult:
        reasons = [
            name for name, pattern in self.patterns if pattern.search(str(text or ""))
        ]
        if reasons:
            return GuardrailResult(False, "high", tuple(reasons))
        return GuardrailResult(True)


@dataclass
class GuardrailPipeline:
    pii: PIIDetector = field(default_factory=PIIDetector)
    injection: PromptInjectionGuard = field(default_factory=PromptInjectionGuard)
    content: ContentGuard = field(default_factory=ContentGuard)
    redact_pii: bool = True

    def inspect(self, text: str) -> GuardrailResult:
        redacted, pii_findings = self.pii.redact(text)
        injection = self.injection.check(text)
        content = self.content.check(text)
        reasons = list(injection.reasons) + list(content.reasons)
        if pii_findings:
            reasons.extend(f"pii:{name}" for name in pii_findings)
        allowed = injection.allowed and content.allowed
        risk = "high" if not allowed else ("medium" if pii_findings else "none")
        return GuardrailResult(
            allowed=allowed,
            risk=risk,
            reasons=tuple(reasons),
            redacted_text=redacted if self.redact_pii else "",
        )

    def sanitize(self, text: str) -> str:
        result = self.inspect(text)
        return result.redacted_text or text

    def public_policy(self) -> Dict[str, Any]:
        return {
            "prompt_injection_patterns": [name for name, _ in self.injection.patterns],
            "unsafe_patterns": [name for name, _ in self.content.patterns],
            "pii_types": [name for name, _pattern, _replacement in self.pii.patterns],
            "pii_redaction": self.redact_pii,
        }
