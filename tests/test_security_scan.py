"""Tests for the repository secret scanner."""

from __future__ import annotations

from pathlib import Path

from scripts.security_scan import Finding, main, scan_paths, scan_text


def test_scan_detects_high_signal_secret_patterns() -> None:
    findings = scan_text(
        "config.py",
        "\n".join(
            [
                "google = 'AIza" + "A" * 35 + "'",
                "openai = 'sk-" + "b" * 24 + "'",
                "aws = 'AKIA" + "C" * 16 + "'",
                "-----BEGIN " + "PRIVATE KEY-----",
            ]
        ),
    )
    assert {finding.kind for finding in findings} == {
        "google_api_key",
        "openai_key",
        "aws_access_key",
        "private_key",
    }


def test_scan_ignores_ordinary_text() -> None:
    findings = scan_text(
        "README.md",
        "Set GEMINI_API_KEY in .env and never commit it. Example: sk-placeholder.",
    )
    assert findings == []


def test_scan_paths_reports_findings(tmp_path: Path) -> None:
    target = tmp_path / "leak.txt"
    target.write_text("token sk-" + "z" * 24, encoding="utf-8")
    findings = scan_paths([target])
    assert isinstance(findings[0], Finding)
    assert findings[0].kind == "openai_key"


def test_main_returns_nonzero_on_secret(tmp_path: Path) -> None:
    (tmp_path / "leak.txt").write_text("AKIA" + "D" * 16, encoding="utf-8")
    assert main(["--root", str(tmp_path), "--all-files"]) == 1


def test_main_passes_clean_tree(tmp_path: Path) -> None:
    (tmp_path / "clean.txt").write_text("nothing sensitive", encoding="utf-8")
    assert main(["--root", str(tmp_path), "--all-files"]) == 0
