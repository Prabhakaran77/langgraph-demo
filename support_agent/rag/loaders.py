"""Source loaders with page and section metadata preservation."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

from bs4 import BeautifulSoup

from .manifest import sha256_bytes
from .models import DocumentSpec, LoadedDocument, TextBlock

_WHITESPACE = re.compile(r"[ \t\u00a0]+")
_MANY_NEWLINES = re.compile(r"\n{3,}")
_PAGE_NUMBER = re.compile(r"^\s*(?:page\s*)?\d{1,4}\s*$", re.IGNORECASE)
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


class LoaderError(ValueError):
    """Raised when a source cannot be parsed safely."""


def normalize_text(text: str) -> str:
    """Normalize Unicode and whitespace without destroying paragraphs."""

    normalized = unicodedata.normalize("NFKC", text or "")
    normalized = normalized.replace("\r\n", "\n").replace("\r", "\n")
    normalized = normalized.replace("\u00a0", " ")
    lines = [_WHITESPACE.sub(" ", line).strip() for line in normalized.split("\n")]
    normalized = "\n".join(lines)
    return _MANY_NEWLINES.sub("\n\n", normalized).strip()


def _clean_pdf_pages(
    pages: Sequence[Sequence[str]],
) -> Tuple[List[List[str]], List[List[str]]]:
    """Remove repeated running headers/footers and page numbers.

    Returns the cleaned pages and the removed lines per page so Studio can
    explain normalization instead of hiding it.
    """

    page_count = max(1, len(pages))
    counts: Counter[str] = Counter()
    for lines in pages:
        counts.update({line.casefold(): 1 for line in lines if line})
    threshold = max(3, page_count // 2)
    repeated = {
        line
        for line, count in counts.items()
        if count >= threshold and len(line) < 140
    }
    cleaned: List[List[str]] = []
    removed: List[List[str]] = []
    for lines in pages:
        kept: List[str] = []
        dropped: List[str] = []
        for line in lines:
            if not line:
                continue
            if _PAGE_NUMBER.match(line) or line.casefold() in repeated:
                dropped.append(line)
            else:
                kept.append(line)
        cleaned.append(kept)
        removed.append(dropped)
    return cleaned, removed


def _clean_pdf_lines(
    pages: Sequence[Sequence[str]],
) -> List[List[str]]:
    return _clean_pdf_pages(pages)[0]


def _pdf_section_map(reader) -> List[Tuple[int, str]]:
    entries: List[Tuple[int, str]] = []

    def walk(items) -> None:
        for item in items:
            if isinstance(item, list):
                walk(item)
                continue
            title = getattr(item, "title", None)
            if title is None and hasattr(item, "get"):
                title = item.get("/Title")
            try:
                page = reader.get_destination_page_number(item) + 1
            except Exception:
                page = 0
            if title and page:
                entries.append((page, str(title).strip()))

    try:
        walk(reader.outline or [])
    except Exception:
        return []
    entries.sort(key=lambda item: item[0])
    return entries


def _section_for_page(page: int, entries: Sequence[Tuple[int, str]]) -> str:
    current = "Document"
    for start, title in entries:
        if start <= page:
            current = title
        else:
            break
    return current


def load_pdf(spec: DocumentSpec, path: Path) -> List[TextBlock]:
    from pypdf import PdfReader

    try:
        reader = PdfReader(str(path))
    except Exception as exc:
        raise LoaderError(f"could not read PDF {spec.source}: {exc}") from exc
    raw_pages: List[List[str]] = []
    for page in reader.pages:
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        raw_pages.append(
            [line.strip() for line in normalize_text(text).split("\n")]
        )
    cleaned_pages = _clean_pdf_lines(raw_pages)
    sections = _pdf_section_map(reader)
    blocks: List[TextBlock] = []
    for page_number, lines in enumerate(cleaned_pages, start=1):
        text = normalize_text("\n".join(lines))
        if not text:
            continue
        blocks.append(
            TextBlock(
                text=text,
                page=page_number,
                section=_section_for_page(page_number, sections),
            )
        )
    if not blocks:
        raise LoaderError(f"PDF {spec.source} produced no extractable text")
    return blocks


def pdf_page_diagnostics(
    spec: DocumentSpec, path: Path, *, max_text_chars: int = 2000
) -> List[Dict[str, Any]]:
    """Per-page extraction/cleaning report for the Studio inspector.

    It runs the same pypdf extraction, Unicode normalization, and header/footer
    cleaning as :func:`load_pdf`, and additionally reports which lines were
    removed so normalization is inspectable rather than silent.
    """

    from pypdf import PdfReader

    try:
        reader = PdfReader(str(path))
    except Exception as exc:
        raise LoaderError(f"could not read PDF {spec.source}: {exc}") from exc
    raw_pages: List[List[str]] = []
    for page in reader.pages:
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        raw_pages.append(
            [line.strip() for line in normalize_text(text).split("\n")]
        )
    cleaned_pages, removed_pages = _clean_pdf_pages(raw_pages)
    sections = _pdf_section_map(reader)
    report: List[Dict[str, Any]] = []
    for page_number, (raw, kept, removed) in enumerate(
        zip(raw_pages, cleaned_pages, removed_pages), start=1
    ):
        text = normalize_text("\n".join(kept))
        raw_text = normalize_text("\n".join(line for line in raw if line))
        report.append(
            {
                "page": page_number,
                "section": _section_for_page(page_number, sections),
                "raw_line_count": len([line for line in raw if line]),
                "kept_line_count": len(kept),
                "removed_line_count": len(removed),
                "removed_lines": [line[:200] for line in removed[:20]],
                "raw_chars": len(raw_text),
                "cleaned_chars": len(text),
                "text": text[:max_text_chars],
                "text_truncated": len(text) > max_text_chars,
            }
        )
    return report


def _join_section(path: Sequence[str]) -> str:
    return " > ".join(part for part in path if part) or "Document"


def load_markdown(spec: DocumentSpec, path: Path) -> List[TextBlock]:
    try:
        source = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise LoaderError(f"{spec.source} is not valid UTF-8") from exc
    path_parts: List[str] = []
    current_section = spec.title
    buffer: List[str] = []
    blocks: List[TextBlock] = []

    def flush() -> None:
        nonlocal buffer
        text = normalize_text("\n".join(buffer))
        if text:
            blocks.append(TextBlock(text=text, section=current_section))
        buffer = []

    for line in source.splitlines():
        match = _HEADING.match(line)
        if match:
            flush()
            level = len(match.group(1))
            title = normalize_text(match.group(2))
            path_parts = path_parts[: max(0, level - 1)]
            path_parts.append(title)
            current_section = _join_section(path_parts)
            continue
        buffer.append(line)
    flush()
    if not blocks:
        raise LoaderError(f"{spec.source} produced no readable content")
    return blocks


def _html_blocks(spec: DocumentSpec, source: str) -> List[TextBlock]:
    soup = BeautifulSoup(source, "html.parser")
    for tag in soup(
        ["script", "style", "nav", "header", "footer", "aside", "form", "noscript"]
    ):
        tag.decompose()
    root = soup.find("main") or soup.find("article") or soup.body or soup
    path_parts: List[str] = []
    current_section = spec.title
    blocks: List[TextBlock] = []
    buffer: List[str] = []

    def flush() -> None:
        nonlocal buffer
        text = normalize_text("\n".join(buffer))
        if text:
            blocks.append(TextBlock(text=text, section=current_section))
        buffer = []

    for tag in root.find_all(
        ["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "pre", "blockquote", "td"]
    ):
        if tag.find_parent(["li", "p", "td", "pre", "blockquote"]) is not None:
            continue
        text = normalize_text(tag.get_text(" ", strip=True))
        if not text:
            continue
        if tag.name and tag.name.startswith("h") and len(tag.name) == 2:
            flush()
            level = int(tag.name[1])
            path_parts = path_parts[: max(0, level - 1)]
            path_parts.append(text)
            current_section = _join_section(path_parts)
            continue
        buffer.append(text)
    flush()
    if not blocks:
        text = normalize_text(root.get_text(" ", strip=True))
        if text:
            blocks.append(TextBlock(text=text, section=current_section))
    if not blocks:
        raise LoaderError(f"{spec.source} produced no readable content")
    return blocks


def load_document(spec: DocumentSpec) -> LoadedDocument:
    path = spec.path
    if path is None:
        raise LoaderError(f"document {spec.id} has no resolved path")
    if spec.source_type == "pdf":
        blocks = load_pdf(spec, path)
    elif spec.source_type == "markdown":
        blocks = load_markdown(spec, path)
    elif spec.source_type == "html":
        try:
            source = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise LoaderError(f"{spec.source} is not valid UTF-8") from exc
        blocks = _html_blocks(spec, source)
    else:
        raise LoaderError(f"unsupported source type: {spec.source_type}")
    checksum = spec.checksum or sha256_bytes(path.read_bytes())
    return LoadedDocument(spec=spec, blocks=tuple(blocks), checksum=checksum)
