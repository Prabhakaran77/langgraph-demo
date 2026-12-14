"""Repository secret scan used locally and in CI.

High-signal patterns only, so the scan can run on every commit without a
credential provider. A clean result is not proof of safety; pair it with
provider-side key rotation and dependency scanning.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[1]

PATTERNS = (
    ("google_api_key", re.compile(r"AIza[0-9A-Za-z_-]{35}")),
    ("openai_key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
)
SKIP_SUFFIXES = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".pdf",
    ".ico",
    ".woff",
    ".woff2",
    ".zip",
    ".db",
}
SKIP_NAMES = {".env.example", "security_scan.py"}


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    kind: str

    def public(self) -> dict:
        return {"path": self.path, "line": self.line, "kind": self.kind}


def scan_text(path: str, text: str) -> list[Finding]:
    findings: list[Finding] = []
    for number, line in enumerate(text.splitlines(), start=1):
        for kind, pattern in PATTERNS:
            if pattern.search(line):
                findings.append(Finding(path=path, line=number, kind=kind))
                break
    return findings


def iter_files(root: Path) -> Iterable[Path]:
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if any(part in {".git", ".venv", "node_modules", "dist", "__pycache__"} for part in path.parts):
            continue
        if path.suffix.lower() in SKIP_SUFFIXES or path.name in SKIP_NAMES:
            continue
        yield path


def scan_paths(paths: Sequence[Path]) -> list[Finding]:
    findings: list[Finding] = []
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        findings.extend(scan_text(str(path), text))
    return findings


def git_tracked_files(root: Path) -> list[Path]:
    try:
        output = subprocess.run(
            ["git", "ls-files"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return []
    return [root / line for line in output.splitlines() if line.strip()]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan tracked files for secrets.")
    parser.add_argument("--root", type=Path, default=PROJECT_ROOT)
    parser.add_argument("--all-files", action="store_true", help="Scan the tree instead of git ls-files")
    args = parser.parse_args(argv)

    paths = (
        list(iter_files(args.root))
        if args.all_files
        else git_tracked_files(args.root)
    )
    findings = scan_paths([path for path in paths if path.is_file()])
    if findings:
        for finding in findings:
            print(f"{finding.path}:{finding.line}: possible {finding.kind}", file=sys.stderr)
        print(f"SECRET SCAN FAILED: {len(findings)} finding(s)", file=sys.stderr)
        return 1
    print(f"SECRET SCAN PASSED: {len(paths)} files checked", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
