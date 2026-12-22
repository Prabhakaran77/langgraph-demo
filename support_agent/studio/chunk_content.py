"""Pure content views, quality diagnostics, and cleaning proposals for chunks.

Everything here is derived *presentation* or *analysis* over the exact stored
chunk text.  Nothing in this module mutates a chunk, and the raw text is always
returned unchanged alongside every derived view.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Mapping, Optional, Sequence

# ---------------------------------------------------------------------------
# Cleaning options
# ---------------------------------------------------------------------------

CLEANING_OPTIONS: tuple = (
    {
        "id": "normalize_whitespace",
        "label": "Normalize whitespace",
        "description": (
            "Collapse repeated spaces and tabs, replace non-breaking spaces, "
            "and strip trailing whitespace. Line breaks are preserved."
        ),
        "default": True,
        "risk": "safe",
    },
    {
        "id": "join_wrapped_lines",
        "label": "Join wrapped lines",
        "description": (
            "Join hard-wrapped lines inside a paragraph when the previous line "
            "has no sentence-ending punctuation and the next line continues "
            "in lower case. Blank lines, lists, and code fences are untouched."
        ),
        "default": True,
        "risk": "safe",
    },
    {
        "id": "dehyphenate",
        "label": "Rejoin hyphenated words",
        "description": (
            "Join a word split across a line break such as 'configu-\\nration'. "
            "This can be wrong when the hyphen is real; review the preview."
        ),
        "default": False,
        "risk": "review",
    },
    {
        "id": "collapse_blank_lines",
        "label": "Collapse blank lines",
        "description": "Replace three or more consecutive blank lines with one.",
        "default": True,
        "risk": "safe",
    },
    {
        "id": "normalize_unicode",
        "label": "Normalize characters",
        "description": (
            "Apply NFC normalization and remove zero-width and control "
            "characters (newlines and tabs are kept)."
        ),
        "default": True,
        "risk": "safe",
    },
    {
        "id": "remove_repeated_header_footer",
        "label": "Remove repeated header/footer",
        "description": (
            "Remove a duplicated first/last line such as a repeated running "
            "header or page footer. Review the preview before accepting."
        ),
        "default": False,
        "risk": "review",
    },
    {
        "id": "fix_duplicate_lines",
        "label": "Collapse duplicate lines",
        "description": (
            "Collapse consecutive identical non-empty lines. Review the "
            "preview before accepting."
        ),
        "default": False,
        "risk": "review",
    },
    {
        "id": "repair_mojibake",
        "label": "Repair common mojibake",
        "description": (
            "Best-effort repair of common UTF-8 text decoded as Latin-1 "
            "(for example 'Ã©' -> 'é'). Only known sequences are replaced."
        ),
        "default": False,
        "risk": "review",
    },
)

DEFAULT_CLEANING_OPTIONS: tuple = tuple(
    str(option["id"]) for option in CLEANING_OPTIONS if option["default"]
)
_OPTION_BY_ID = {str(option["id"]): option for option in CLEANING_OPTIONS}

_MOJIBAKE = (
    ("â€™", "’"),
    ("â€˜", "‘"),
    ("â€œ", "“"),
    ("â€\x9d", "”"),
    ("â€”", "—"),
    ("â€“", "–"),
    ("Ã©", "é"),
    ("Ã¨", "è"),
    ("Ã ", "à"),
    ("Ã¼", "ü"),
    ("Ã¶", "ö"),
    ("Ã±", "ñ"),
    ("Â ", " "),
)

_LIST_RE = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+\S")
_TABLE_RE = re.compile(r"^\s*\|?.+\|.+\|?\s*$")
_FENCE_RE = re.compile(r"^\s*```")
_MD_HEADING_RE = re.compile(r"^#{1,6}\s+\S")
_SENTENCE_END_RE = re.compile(r"[.!?][\"')\]]?$")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff]")
_SUSPICIOUS_PAIR_RE = re.compile(r"[a-z][A-Z][a-z]|[a-z][.,;:][A-Za-z]")


def _bounded(value: str, limit: int = 90) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _lines(text: str) -> List[str]:
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _in_fences(lines: Sequence[str]) -> List[bool]:
    flags: List[bool] = []
    inside = False
    for line in lines:
        if _FENCE_RE.match(line):
            flags.append(True)
            inside = not inside
            continue
        flags.append(inside)
    return flags


# ---------------------------------------------------------------------------
# Derived views
# ---------------------------------------------------------------------------


def _looks_like_inferred_heading(line: str) -> bool:
    stripped = line.strip()
    if not stripped or len(stripped) > 80:
        return False
    if stripped.endswith((".", ",", ";", "!")):
        return False
    if stripped.endswith(":"):
        return True
    letters = [character for character in stripped if character.isalpha()]
    return bool(letters) and stripped.upper() == stripped


def _formatted_view(raw: str) -> Dict[str, Any]:
    lines = _lines(raw)
    fenced = _in_fences(lines)
    source = {
        "markdown_headings": 0,
        "list_items": 0,
        "table_rows": 0,
        "code_fences": 0,
    }
    output: List[str] = []
    joined = 0
    inferred_headings = 0
    inserted_spacing = 0
    previous_kind = "blank"
    previous_text = ""
    for index, line in enumerate(lines):
        stripped = line.strip()
        if _FENCE_RE.match(line):
            source["code_fences"] += 1
            output.append(line.rstrip())
            previous_kind, previous_text = "fence", stripped
            continue
        if fenced[index]:
            output.append(line.rstrip())
            previous_kind, previous_text = "code", stripped
            continue
        if not stripped:
            if not output or output[-1].strip():
                output.append("")
            previous_kind, previous_text = "blank", ""
            continue
        kind = "text"
        if _MD_HEADING_RE.match(stripped):
            kind = "heading"
            source["markdown_headings"] += 1
        elif _LIST_RE.match(stripped):
            kind = "list"
            source["list_items"] += 1
        elif _TABLE_RE.match(stripped) and stripped.count("|") >= 2:
            kind = "table"
            source["table_rows"] += 1
        elif _looks_like_inferred_heading(stripped):
            kind = "heading_inferred"
            inferred_headings += 1

        if (
            kind == "text"
            and previous_kind in {"text", "joined"}
            and not _SENTENCE_END_RE.search(previous_text)
            and (
                stripped[:1].islower()
                or previous_text.endswith((",", "-", "(", "/"))
            )
        ):
            output[-1] = output[-1].rstrip() + " " + stripped
            joined += 1
            previous_kind = "joined"
            previous_text = stripped
            continue

        if (
            kind in {"heading", "heading_inferred", "list"}
            and previous_kind not in {"blank", "fence"}
            and output
            and output[-1].strip()
        ):
            output.append("")
            inserted_spacing += 1
        output.append(line.rstrip())
        previous_kind, previous_text = kind, stripped

    inferred: List[str] = []
    if joined:
        inferred.append(f"Joined {joined} wrapped line(s) into paragraphs.")
    if inferred_headings:
        inferred.append(
            f"Treated {inferred_headings} heading-like line(s) as headings "
            "(inferred; the source carries no heading metadata)."
        )
    if inserted_spacing:
        inferred.append(f"Inserted {inserted_spacing} blank line(s) around blocks.")
    if not inferred:
        inferred.append("No formatting inference was needed.")
    return {
        "available": True,
        "text": "\n".join(output).strip("\n"),
        "inferred": inferred,
        "source_structure": source,
        "note": (
            "Readable presentation only. Inferred transformations are listed "
            "above; the stored chunk is unchanged."
        ),
    }


def _markdown_view(raw: str) -> Dict[str, Any]:
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    existing = {
        "headings": len(re.findall(r"^#{1,6}\s+\S", text, flags=re.MULTILINE)),
        "lists": len(re.findall(r"^\s*(?:[-*•]|\d+[.)])\s+\S", text, flags=re.MULTILINE)),
        "fences": len(re.findall(r"^\s*```", text, flags=re.MULTILINE)),
        "tables": len(re.findall(r"^\s*\|?.+\|.+\|?\s*$", text, flags=re.MULTILINE)),
    }
    if existing["headings"] or existing["lists"] or existing["fences"]:
        return {
            "available": True,
            "text": text,
            "inferred": [],
            "source_structure": existing,
            "note": "Existing Markdown structure was preserved verbatim.",
        }
    blocks = re.split(r"\n\s*\n", text)
    rendered: List[str] = []
    wrapped_blocks = 0
    for block in blocks:
        lines = [line.rstrip() for line in block.split("\n") if line.strip()]
        if not lines:
            continue
        if all(_LIST_RE.match(line) for line in lines):
            rendered.append("\n".join(lines))
            continue
        if all(_TABLE_RE.match(line) and line.count("|") >= 2 for line in lines):
            rendered.append("\n".join(lines))
            continue
        joined = " ".join(line.strip() for line in lines)
        if len(lines) > 1:
            wrapped_blocks += 1
        rendered.append(joined)
    inferred = (
        [f"Joined {wrapped_blocks} hard-wrapped block(s) into Markdown paragraphs."]
        if wrapped_blocks
        else []
    )
    return {
        "available": True,
        "text": "\n\n".join(rendered),
        "inferred": inferred,
        "source_structure": existing,
        "note": (
            "Markdown representation derived from the stored text. No headings "
            "or content were invented."
        ),
    }


def _json_view(raw: str, chunk: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "chunk_id": chunk.get("chunk_id"),
        "document_id": chunk.get("document_id"),
        "document_version": chunk.get("document_version"),
        "title": chunk.get("title"),
        "ordinal": chunk.get("ordinal"),
        "page": chunk.get("page"),
        "section": chunk.get("section"),
        "strategy": chunk.get("strategy"),
        "char_count": chunk.get("char_count"),
        "token_estimate": chunk.get("token_estimate"),
        "content": raw,
        "metadata": dict(chunk.get("metadata") or {}),
    }


def content_views(
    raw: str, *, chunk: Optional[Mapping[str, Any]] = None
) -> Dict[str, Any]:
    """Return raw plus derived views, never letting a view failure hide raw."""

    text = str(raw or "")
    payload: Dict[str, Any] = {
        "raw": text,
        "formatted": {"available": False, "text": "", "inferred": [], "note": ""},
        "markdown": {"available": False, "text": "", "inferred": [], "note": ""},
        "json": _json_view(text, chunk or {}),
        "note": (
            "Raw is the exact stored chunk. Formatted and Markdown are derived "
            "presentations and never replace it."
        ),
    }
    try:
        payload["formatted"] = _formatted_view(text)
    except Exception as exc:  # pragma: no cover - defensive fallback
        payload["formatted"] = {
            "available": False,
            "text": "",
            "inferred": [],
            "note": f"Formatted view unavailable ({type(exc).__name__}); raw text is intact.",
        }
    try:
        payload["markdown"] = _markdown_view(text)
    except Exception as exc:  # pragma: no cover - defensive fallback
        payload["markdown"] = {
            "available": False,
            "text": "",
            "inferred": [],
            "note": f"Markdown view unavailable ({type(exc).__name__}); raw text is intact.",
        }
    return payload


# ---------------------------------------------------------------------------
# Evidence-based quality diagnostics
# ---------------------------------------------------------------------------

WARNING_SEVERITIES = ("warning", "info")


def diagnose_chunk(chunk: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Return deterministic, evidence-backed warnings for one chunk."""

    content = str(chunk.get("content") or "")
    char_count = int(chunk.get("char_count") or len(content))
    page = chunk.get("page")
    chunk_size = chunk.get("chunk_size")
    warnings: List[Dict[str, Any]] = []

    def add(code: str, severity: str, message: str, evidence: str = "") -> None:
        warnings.append(
            {
                "code": code,
                "severity": severity,
                "message": message,
                "evidence": _bounded(evidence),
            }
        )

    if not content.strip():
        add("empty_content", "warning", "The chunk contains no extractable text.")
        return warnings

    if content != content.strip():
        add(
            "leading_trailing_whitespace",
            "info",
            "The chunk starts or ends with whitespace.",
            repr(content[:12] + "…" + content[-12:]),
        )

    odd = []
    if "\t" in content:
        odd.append("tab")
    if "\u00a0" in content:
        odd.append("non-breaking space")
    if _ZERO_WIDTH_RE.search(content):
        odd.append("zero-width character")
    if re.search(r" {3,}", content):
        odd.append("3+ consecutive spaces")
    if "\r" in content:
        odd.append("carriage return")
    if odd:
        add(
            "unusual_whitespace",
            "warning",
            "Unusual whitespace: " + ", ".join(odd) + ".",
        )

    encoding_evidence = ""
    if "\ufffd" in content:
        encoding_evidence = "replacement character U+FFFD"
    elif _CONTROL_RE.search(content):
        encoding_evidence = "control character"
    elif re.search(r"(Ã.|â€|Â.)", content):
        encoding_evidence = "mojibake sequence"
    if encoding_evidence:
        add(
            "broken_encoding",
            "warning",
            f"Possible broken encoding ({encoding_evidence}).",
        )

    pair = _SUSPICIOUS_PAIR_RE.search(content)
    if pair:
        add(
            "missing_spaces",
            "warning",
            "Possible missing space between words or after punctuation.",
            content[max(0, pair.start() - 20) : pair.end() + 20],
        )

    broken_word = re.search(r"[A-Za-z]-\s*\n\s*[a-z]|[a-z]\n[a-z]", content)
    if broken_word:
        add(
            "broken_words",
            "warning",
            "A word appears to be split across a line break.",
            content[max(0, broken_word.start() - 20) : broken_word.end() + 20],
        )

    repeated = re.search(r"([^\s\d])\1{5,}", content)
    if repeated:
        add(
            "repeated_characters",
            "warning",
            f"Repeated character run: {repeated.group(0)[:8]!r}.",
            repeated.group(0),
        )

    non_empty = [line for line in _lines(content) if line.strip()]
    duplicates = [
        line
        for line in dict.fromkeys(non_empty)
        if len(line.strip()) >= 20 and non_empty.count(line) > 1
    ]
    if duplicates:
        add(
            "duplicate_text",
            "warning",
            f"{len(duplicates)} line(s) repeat inside this chunk.",
            duplicates[0],
        )

    if (
        len(non_empty) >= 2
        and non_empty[0].strip() == non_empty[-1].strip()
        and len(non_empty[0].strip()) >= 10
    ):
        add(
            "duplicated_header_footer",
            "warning",
            "The first and last lines are identical; a running header or footer "
            "may be duplicated.",
            non_empty[0],
        )

    table_rows = [
        line for line in non_empty if line.count("|") >= 2 and _TABLE_RE.match(line)
    ]
    if len(table_rows) >= 2:
        counts = {line.count("|") for line in table_rows}
        if len(counts) > 1:
            add(
                "malformed_table",
                "warning",
                "Table-like rows have inconsistent column counts.",
                f"pipe counts: {sorted(counts)}",
            )

    if page in (None, 0):
        add(
            "missing_page_mapping",
            "info",
            "No page number is mapped for this chunk.",
        )

    if char_count < 40:
        add(
            "suspiciously_short",
            "info",
            f"The chunk is very short ({char_count} characters).",
        )
    long_limit = max(int(chunk_size) * 2, 8000) if chunk_size else 8000
    if char_count > long_limit:
        add(
            "suspiciously_long",
            "info",
            f"The chunk is unusually long ({char_count} characters > {long_limit}).",
        )

    wrapped = 0
    lines = _lines(content)
    for index in range(len(lines) - 1):
        current, following = lines[index].rstrip(), lines[index + 1].lstrip()
        if (
            current
            and following
            and not _SENTENCE_END_RE.search(current)
            and following[:1].islower()
            and not _LIST_RE.match(current)
        ):
            wrapped += 1
    if wrapped >= 2:
        add(
            "broken_line_breaks",
            "info",
            f"{wrapped} line(s) look hard-wrapped; the cleaning playground can "
            "join them.",
        )

    return warnings


def compact_warnings(warnings: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Strip evidence for list payloads while keeping the card badges honest."""

    return [
        {
            "code": str(item.get("code") or ""),
            "severity": str(item.get("severity") or "info"),
            "message": str(item.get("message") or ""),
        }
        for item in warnings
    ]


# ---------------------------------------------------------------------------
# Cleaning preview
# ---------------------------------------------------------------------------


def _normalize_whitespace(text: str) -> tuple:
    changed = 0
    output: List[str] = []
    for line in text.split("\n"):
        original = line
        line = line.replace("\u00a0", " ").replace("\t", " ")
        indent = len(line) - len(line.lstrip(" "))
        keep = indent if indent <= 8 else 0
        body = re.sub(r" {2,}", " ", line[keep:])
        line = " " * keep + body.rstrip()
        if line != original:
            changed += 1
        output.append(line)
    return "\n".join(output), changed


def _join_wrapped_lines(text: str) -> tuple:
    lines = text.split("\n")
    fenced = _in_fences(lines)
    output: List[str] = []
    joined = 0
    for index, line in enumerate(lines):
        stripped = line.strip()
        can_join = (
            output
            and output[-1].strip()
            and stripped
            and not fenced[index]
            and not _LIST_RE.match(output[-1])
            and not _MD_HEADING_RE.match(output[-1])
            and not _SENTENCE_END_RE.search(output[-1].rstrip())
            and (
                stripped[:1].islower()
                or output[-1].rstrip().endswith((",", "-", "(", "/"))
            )
            and not _LIST_RE.match(line)
            and not _MD_HEADING_RE.match(line)
        )
        if can_join:
            output[-1] = output[-1].rstrip() + " " + stripped
            joined += 1
        else:
            output.append(line.rstrip())
    return "\n".join(output), joined


def _dehyphenate(text: str) -> tuple:
    pattern = re.compile(r"([A-Za-z])-\s*\n\s*([a-z])")
    count = len(pattern.findall(text))
    return pattern.sub(r"\1\2", text), count


def _collapse_blank_lines(text: str) -> tuple:
    pattern = re.compile(r"\n{3,}")
    count = len(pattern.findall(text))
    return pattern.sub("\n\n", text), count


def _normalize_unicode(text: str) -> tuple:
    normalized = unicodedata.normalize("NFC", text)
    without_zero_width = _ZERO_WIDTH_RE.sub("", normalized)
    without_control = _CONTROL_RE.sub("", without_zero_width)
    removed = len(text) - len(without_control)
    changed = removed + (0 if normalized == text else 1)
    return without_control, changed


def _remove_repeated_header_footer(text: str) -> tuple:
    lines = text.split("\n")
    non_empty = [index for index, line in enumerate(lines) if line.strip()]
    if len(non_empty) < 2:
        return text, 0
    first, last = non_empty[0], non_empty[-1]
    if lines[first].strip() != lines[last].strip() or len(lines[first].strip()) < 10:
        return text, 0
    del lines[last]
    return "\n".join(lines), 1


def _fix_duplicate_lines(text: str) -> tuple:
    output: List[str] = []
    removed = 0
    for line in text.split("\n"):
        if (
            output
            and line.strip()
            and line == output[-1]
            and len(line.strip()) >= 8
        ):
            removed += 1
            continue
        output.append(line)
    return "\n".join(output), removed


def _repair_mojibake(text: str) -> tuple:
    count = 0
    for broken, fixed in _MOJIBAKE:
        occurrences = text.count(broken)
        if occurrences:
            text = text.replace(broken, fixed)
            count += occurrences
    return text, count


_CLEANERS = {
    "normalize_whitespace": _normalize_whitespace,
    "join_wrapped_lines": _join_wrapped_lines,
    "dehyphenate": _dehyphenate,
    "collapse_blank_lines": _collapse_blank_lines,
    "normalize_unicode": _normalize_unicode,
    "remove_repeated_header_footer": _remove_repeated_header_footer,
    "fix_duplicate_lines": _fix_duplicate_lines,
    "repair_mojibake": _repair_mojibake,
}

_APPLY_ORDER = (
    "repair_mojibake",
    "normalize_unicode",
    "dehyphenate",
    "normalize_whitespace",
    "join_wrapped_lines",
    "collapse_blank_lines",
    "remove_repeated_header_footer",
    "fix_duplicate_lines",
)


def resolve_cleaning_options(options: Optional[Sequence[str]]) -> List[str]:
    selected = (
        list(DEFAULT_CLEANING_OPTIONS) if options is None else [str(item) for item in options]
    )
    unknown = sorted(set(selected) - set(_OPTION_BY_ID))
    if unknown:
        raise ValueError(f"unknown cleaning option(s): {', '.join(unknown)}")
    return [name for name in _APPLY_ORDER if name in set(selected)]


def clean_chunk_content(
    raw: str, options: Optional[Sequence[str]] = None
) -> Dict[str, Any]:
    """Return a proposed cleaned text plus a change summary. Never stores it."""

    original = str(raw or "")
    selected = resolve_cleaning_options(options)
    text = original
    changes: List[Dict[str, Any]] = []
    for name in selected:
        before = text
        text, count = _CLEANERS[name](text)
        if count and text != before:
            option = _OPTION_BY_ID[name]
            changes.append(
                {
                    "code": name,
                    "label": str(option["label"]),
                    "risk": str(option["risk"]),
                    "count": int(count),
                    "detail": str(option["description"]),
                }
            )
    return {
        "available": True,
        "original": original,
        "proposed": text,
        "options": selected,
        "option_catalog": [dict(option) for option in CLEANING_OPTIONS],
        "changes": changes,
        "stats": {
            "chars_before": len(original),
            "chars_after": len(text),
            "lines_before": len(_lines(original)) if original else 0,
            "lines_after": len(_lines(text)) if text else 0,
            "removed_chars": len(original) - len(text),
            "changed": text != original,
        },
        "note": (
            "Preview only. The stored chunk is not modified until an explicit, "
            "confirmed apply creates a new version."
        ),
    }
