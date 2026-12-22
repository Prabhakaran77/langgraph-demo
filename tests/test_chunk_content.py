"""Unit tests for chunk content views, diagnostics, and cleaning proposals."""

from __future__ import annotations

import pytest

from support_agent.studio.chunk_content import (
    CLEANING_OPTIONS,
    DEFAULT_CLEANING_OPTIONS,
    clean_chunk_content,
    compact_warnings,
    content_views,
    diagnose_chunk,
)

WRAPPED = (
    "VPN reset guide\n\n"
    "the vpn client is configured on this machine and\n"
    "continues on the next line because the extractor wrapped it\n"
    "without a sentence break\n\n"
    "- first step\n"
    "- second step\n"
)


def test_raw_view_is_always_the_exact_stored_text() -> None:
    raw = "Line one\n\n  indented\ttab\n" + "x" * 50_000
    views = content_views(raw, chunk={"chunk_id": "c1", "metadata": {"page": 2}})
    assert views["raw"] == raw
    assert views["json"]["content"] == raw
    assert views["json"]["chunk_id"] == "c1"
    assert views["formatted"]["available"] is True
    assert views["markdown"]["available"] is True


def test_formatted_view_joins_wrapped_lines_and_keeps_lists() -> None:
    views = content_views(WRAPPED)
    formatted = views["formatted"]
    assert (
        "configured on this machine and continues on the next line"
        in formatted["text"]
    )
    assert "- first step" in formatted["text"]
    assert "- second step" in formatted["text"]
    assert any("wrapped" in note for note in formatted["inferred"])
    assert formatted["source_structure"]["list_items"] == 2
    # No heading was invented for ordinary body text.
    assert "Heading" not in formatted["text"]


def test_markdown_view_preserves_existing_structure() -> None:
    raw = "# Title\n\n- one\n- two\n"
    view = content_views(raw)["markdown"]
    assert view["text"] == raw
    assert view["inferred"] == []


def test_diagnostics_are_evidence_based() -> None:
    assert diagnose_chunk({"content": "   "})[0]["code"] == "empty_content"

    warnings = diagnose_chunk(
        {
            "content": (
                "Repeated running header\nÃ© broken encoding\n"
                "wordNext missing space\n"
                "aaaaaaaaaa repeated\n"
                "Repeated running header\n"
            ),
            "char_count": 80,
            "page": None,
            "chunk_size": 100,
        }
    )
    by_code = {item["code"]: item for item in warnings}
    assert "broken_encoding" in by_code
    assert "missing_spaces" in by_code
    assert "repeated_characters" in by_code
    assert "duplicated_header_footer" in by_code
    assert "missing_page_mapping" in by_code
    for item in warnings:
        assert item["severity"] in {"warning", "info"}
        assert item["message"]

    clean = diagnose_chunk(
        {"content": "A perfectly ordinary sentence about VPN certificates.", "page": 2}
    )
    assert clean == []
    assert compact_warnings(warnings)[0].keys() == {"code", "severity", "message"}


def test_cleaning_preview_is_deterministic_and_non_destructive() -> None:
    raw = WRAPPED
    result = clean_chunk_content(raw)
    assert result["original"] == raw
    assert result["proposed"] != raw
    assert result["stats"]["changed"] is True
    assert set(result["options"]) == set(DEFAULT_CLEANING_OPTIONS)
    assert {item["code"] for item in result["changes"]} >= {"join_wrapped_lines"}
    # The input string is immutable and the stored preview keeps the original.
    assert raw == WRAPPED
    assert clean_chunk_content(raw)["proposed"] == result["proposed"]


def test_cleaning_supports_explicit_options_and_rejects_unknown() -> None:
    only_blank = clean_chunk_content("a\n\n\n\nb", ["collapse_blank_lines"])
    assert only_blank["proposed"] == "a\n\nb"
    assert [item["code"] for item in only_blank["changes"]] == [
        "collapse_blank_lines"
    ]
    assert clean_chunk_content("unchanged", [])["stats"]["changed"] is False
    with pytest.raises(ValueError, match="unknown cleaning option"):
        clean_chunk_content("x", ["not-an-option"])
    for option in CLEANING_OPTIONS:
        assert {"id", "label", "description", "default", "risk"} <= set(option)


def test_review_options_are_opt_in() -> None:
    defaults = set(DEFAULT_CLEANING_OPTIONS)
    for option in CLEANING_OPTIONS:
        if option["risk"] == "review":
            assert option["id"] not in defaults
