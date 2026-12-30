"""Independent document pipeline for NEXUS Studio.

This module is deliberately self-contained and domain-agnostic. It has no
knowledge of any chat agent, corpus manifest, or support domain. Every
playground that needs documents uses this pipeline:

    upload -> validate -> extract -> clean -> chunk -> metadata ->
    embed -> index

Documents are plain user inputs. Built-in sample material is clearly labelled
as synthetic and is only used when the caller supplies no documents.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import math
import re
import time
import unicodedata
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple
from xml.etree import ElementTree

from ..rag.embeddings import FakeEmbeddingProvider
from .common import elapsed_ms, now_iso, round4
from .errors import PlaygroundValidationError

SUPPORTED_DOCUMENTS: Dict[str, str] = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".txt": "text",
    ".md": "markdown",
    ".markdown": "markdown",
    ".html": "html",
    ".htm": "html",
}
SOURCE_TYPES = ("pdf", "docx", "text", "markdown", "html")
ACCEPTED_EXTENSIONS = tuple(SUPPORTED_DOCUMENTS)
MAX_DOCUMENT_BYTES = 4 * 1024 * 1024
MAX_DOCUMENT_CHARS = 2_000_000
MAX_CHUNKS_PER_DOCUMENT = 2000
MAX_BATCH_DOCUMENTS = 20
CHUNKING_STRATEGIES = ("recursive", "fixed", "heading")
RETRIEVAL_STRATEGIES = ("bm25", "dense", "hybrid", "hybrid_rerank")
RETRIEVAL_ALIASES = {
    "sparse": "bm25",
    "bm25_baseline": "bm25",
    "sparse_baseline": "bm25",
    "dense_baseline": "dense",
    "hybrid_rewrite": "hybrid_rerank",
    "hybrid_rerank": "hybrid_rerank",
}
DEFAULT_CHUNK_STRATEGY = "recursive"
DEFAULT_CHUNK_SIZE = 800
DEFAULT_CHUNK_OVERLAP = 120
EMBEDDING_MODEL = "fake-hash-v1"
EMBEDDING_DIMENSIONS = 256
PIPELINE_STAGES = (
    "upload",
    "validate",
    "extract",
    "clean",
    "chunk",
    "metadata",
    "embed",
    "index",
)

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._ -]+")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_WORD_RE = re.compile(r"[a-z0-9][a-z0-9'_-]*")
_STOPWORDS = {
    "the",
    "a",
    "an",
    "and",
    "or",
    "of",
    "to",
    "in",
    "on",
    "for",
    "with",
    "is",
    "are",
    "was",
    "were",
    "be",
    "as",
    "at",
    "by",
    "from",
    "this",
    "that",
    "these",
    "those",
    "it",
    "its",
    "do",
    "does",
    "did",
    "can",
    "could",
    "should",
    "would",
    "how",
    "what",
    "when",
    "where",
    "why",
    "who",
    "my",
    "your",
    "our",
    "their",
    "i",
    "we",
    "you",
    "they",
    "me",
    "us",
    "them",
    "if",
    "then",
    "than",
    "so",
    "but",
    "not",
    "no",
    "yes",
}


def _word(text: str) -> List[str]:
    return [
        token.casefold()
        for token in _WORD_RE.findall(str(text or ""))
        if token.casefold() not in _STOPWORDS and len(token) > 1
    ]


def _now() -> str:
    return now_iso()


def tokenize_terms(text: str) -> List[str]:
    """Return deterministic lowercase content tokens for local scoring."""

    return _word(text)


# ---------------------------------------------------------------------------
# Validation and extraction
# ---------------------------------------------------------------------------


@dataclass
class ExtractedBlock:
    text: str
    section: str = "Document"
    page: Optional[int] = None


@dataclass
class ExtractedDocument:
    title: str
    blocks: List[ExtractedBlock] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


def sanitize_filename(value: Any) -> str:
    raw = str(value or "").strip().replace("\\", "/")
    name = raw.rsplit("/", 1)[-1]
    name = _SAFE_NAME.sub("_", name).strip(" .")
    if not name:
        raise PlaygroundValidationError("A document filename is required.")
    if len(name) > 160:
        stem, dot, suffix = name.rpartition(".")
        name = ((stem[:120] + (dot + suffix if dot else "")))[:160]
    return name


def decode_upload(
    *,
    filename: Any,
    content: Optional[str] = None,
    content_base64: Optional[str] = None,
) -> Tuple[str, str, bytes]:
    """Validate an upload and return ``(filename, source_type, raw_bytes)``."""

    clean_name = sanitize_filename(filename)
    extension = Path(clean_name).suffix.lower()
    if extension not in SUPPORTED_DOCUMENTS:
        raise PlaygroundValidationError(
            "Unsupported document type. Supported extensions: "
            + ", ".join(ACCEPTED_EXTENSIONS)
            + "."
        )
    source_type = SUPPORTED_DOCUMENTS[extension]
    if content is not None and content_base64 is not None:
        raise PlaygroundValidationError(
            "Provide either content or content_base64, not both."
        )
    if content is None and content_base64 is None:
        raise PlaygroundValidationError("content or content_base64 is required.")
    if content_base64 is not None:
        encoded = "".join(str(content_base64).split())
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise PlaygroundValidationError(
                "content_base64 is not valid base64."
            ) from exc
    else:
        if not isinstance(content, str):
            raise PlaygroundValidationError("content must be a string.")
        raw = content.encode("utf-8")
    if not raw:
        raise PlaygroundValidationError("Uploaded document is empty.")
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise PlaygroundValidationError(
            f"Uploaded document exceeds the {MAX_DOCUMENT_BYTES // (1024 * 1024)} MB limit."
        )
    return clean_name, source_type, raw


def clean_text(text: str) -> str:
    """Normalize text without destroying document structure."""

    value = unicodedata.normalize("NFKC", str(text or ""))
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = "".join(
        char
        for char in value
        if char in {"\n", "\t"} or (ord(char) >= 32 and ord(char) != 127)
    )
    lines = [line.rstrip() for line in value.split("\n")]
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _clean_blocks(blocks: Iterable[ExtractedBlock]) -> List[ExtractedBlock]:
    result: List[ExtractedBlock] = []
    for block in blocks:
        text = clean_text(block.text)
        if not text:
            continue
        result.append(
            ExtractedBlock(
                text=text,
                section=block.section or "Document",
                page=block.page,
            )
        )
    return result


def _extract_pdf(raw: bytes) -> ExtractedDocument:
    try:
        from pypdf import PdfReader
    except Exception as exc:  # pragma: no cover - dependency is pinned
        raise PlaygroundValidationError(
            "PDF extraction is unavailable in this environment."
        ) from exc
    try:
        reader = PdfReader(io.BytesIO(raw))
    except Exception as exc:
        raise PlaygroundValidationError(
            f"Uploaded PDF could not be opened ({type(exc).__name__})."
        ) from exc
    blocks: List[ExtractedBlock] = []
    for index, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        if text.strip():
            blocks.append(ExtractedBlock(text=text, section=f"Page {index}", page=index))
    title = ""
    try:
        metadata = reader.metadata or {}
        title = str(metadata.get("/Title") or "").strip()
    except Exception:
        title = ""
    metadata = {
        "page_count": len(reader.pages),
        "extractor": "pypdf",
    }
    return ExtractedDocument(title=title, blocks=blocks, metadata=metadata)


def _docx_paragraph_text(element: Any, namespace: Dict[str, str]) -> str:
    pieces: List[str] = []
    for node in element.iter():
        tag = node.tag.rsplit("}", 1)[-1]
        if tag == "t" and node.text:
            pieces.append(node.text)
        elif tag == "tab":
            pieces.append("\t")
        elif tag == "br":
            pieces.append("\n")
    return "".join(pieces)


def _extract_docx(raw: bytes) -> ExtractedDocument:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            xml_bytes = archive.read("word/document.xml")
    except (zipfile.BadZipFile, KeyError, OSError) as exc:
        raise PlaygroundValidationError(
            "Uploaded DOCX could not be opened as a valid Word document."
        ) from exc
    try:
        root = ElementTree.fromstring(xml_bytes)
    except ElementTree.ParseError as exc:
        raise PlaygroundValidationError(
            "Uploaded DOCX contains malformed document XML."
        ) from exc
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = root.find(f"{{{ns}}}body")
    if body is None:
        raise PlaygroundValidationError("Uploaded DOCX has no document body.")
    blocks: List[ExtractedBlock] = []
    section = "Document"
    for child in list(body):
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            text = _docx_paragraph_text(child, {})
            style = ""
            style_node = child.find(f".//{{{ns}}}pStyle")
            if style_node is not None:
                style = str(style_node.attrib.get(f"{{{ns}}}val") or "")
            stripped = text.strip()
            if not stripped:
                continue
            if style.lower().startswith("heading"):
                section = stripped[:120]
                blocks.append(ExtractedBlock(text=stripped, section=section))
            else:
                blocks.append(ExtractedBlock(text=stripped, section=section))
        elif tag == "tbl":
            rows: List[str] = []
            for row in child.findall(f"{{{ns}}}tr"):
                cells = [
                    " ".join(_docx_paragraph_text(cell, {}).split())
                    for cell in row.findall(f"{{{ns}}}tc")
                ]
                if any(cells):
                    rows.append(" | ".join(cells))
            if rows:
                blocks.append(
                    ExtractedBlock(text="\n".join(rows), section=section)
                )
    metadata = {"extractor": "zipfile+xml", "paragraph_blocks": len(blocks)}
    return ExtractedDocument(title="", blocks=blocks, metadata=metadata)


def _markdown_blocks(text: str) -> Tuple[List[ExtractedBlock], List[str]]:
    blocks: List[ExtractedBlock] = []
    headings: List[str] = []
    section = "Document"
    buffer: List[str] = []

    def flush() -> None:
        joined = "\n".join(buffer).strip()
        if joined:
            blocks.append(ExtractedBlock(text=joined, section=section))
        buffer.clear()

    in_fence = False
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            buffer.append(line)
            continue
        if not in_fence and re.match(r"^#{1,6}\s+\S", stripped):
            flush()
            heading = stripped.lstrip("#").strip()
            section = heading[:120]
            headings.append(heading)
            buffer.append(line)
            continue
        if not in_fence and not stripped:
            flush()
            continue
        buffer.append(line)
    flush()
    if not blocks and text.strip():
        blocks.append(ExtractedBlock(text=text.strip(), section="Document"))
    return blocks, headings


def _extract_html(raw: bytes) -> ExtractedDocument:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1", errors="replace")
    try:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(text, "html.parser")
        title = ""
        if soup.title and soup.title.string:
            title = soup.title.string.strip()
        for node in soup(["script", "style", "noscript"]):
            node.decompose()
        blocks: List[ExtractedBlock] = []
        section = title or "Document"
        tags = soup.find_all(
            ["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "pre", "blockquote", "td", "th"]
        )
        if tags:
            for node in tags:
                content = " ".join(node.get_text(" ", strip=True).split())
                if not content:
                    continue
                if node.name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
                    section = content[:120]
                    blocks.append(ExtractedBlock(text=content, section=section))
                else:
                    blocks.append(ExtractedBlock(text=content, section=section))
        if not blocks:
            fallback = " ".join(soup.get_text("\n", strip=True).split())
            if fallback:
                blocks.append(ExtractedBlock(text=fallback, section="Document"))
    except PlaygroundValidationError:
        raise
    except Exception as exc:  # pragma: no cover - bs4 is pinned
        raise PlaygroundValidationError(
            f"Uploaded HTML could not be parsed ({type(exc).__name__})."
        ) from exc
    return ExtractedDocument(
        title=title,
        blocks=blocks,
        metadata={"extractor": "beautifulsoup4"},
    )


def _extract_markdown(raw: bytes) -> ExtractedDocument:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise PlaygroundValidationError(
            "Markdown uploads must be valid UTF-8 text."
        ) from exc
    blocks, headings = _markdown_blocks(text)
    title = headings[0] if headings else ""
    return ExtractedDocument(
        title=title,
        blocks=blocks,
        metadata={"extractor": "markdown", "headings": headings[:100]},
    )


def _extract_text(raw: bytes) -> ExtractedDocument:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise PlaygroundValidationError(
            "Text uploads must be valid UTF-8 text."
        ) from exc
    blocks = [
        ExtractedBlock(text=part.strip(), section="Document")
        for part in re.split(r"\n\s*\n", text)
        if part.strip()
    ]
    return ExtractedDocument(
        title="",
        blocks=blocks,
        metadata={"extractor": "utf-8"},
    )


def extract_document(
    filename: str, source_type: str, raw: bytes
) -> ExtractedDocument:
    if source_type == "pdf":
        extracted = _extract_pdf(raw)
    elif source_type == "docx":
        extracted = _extract_docx(raw)
    elif source_type == "html":
        extracted = _extract_html(raw)
    elif source_type == "markdown":
        extracted = _extract_markdown(raw)
    elif source_type == "text":
        extracted = _extract_text(raw)
    else:
        raise PlaygroundValidationError(
            f"Unsupported document source type: {source_type}."
        )
    blocks = _clean_blocks(extracted.blocks)
    if not blocks:
        raise PlaygroundValidationError(
            "Uploaded document contains no readable text."
        )
    total_chars = sum(len(block.text) for block in blocks)
    if total_chars > MAX_DOCUMENT_CHARS:
        raise PlaygroundValidationError(
            "Uploaded document contains too many characters after extraction."
        )
    title = extracted.title.strip() or Path(filename).stem or filename
    metadata = dict(extracted.metadata)
    metadata.update(
        {
            "title": title[:200],
            "block_count": len(blocks),
            "char_count": total_chars,
            "word_count": len(str(" ".join(b.text for b in blocks)).split()),
            "page_count": len(
                {block.page for block in blocks if block.page is not None}
            ),
            "sections": list(
                dict.fromkeys(block.section for block in blocks if block.section)
            )[:100],
        }
    )
    return ExtractedDocument(title=title[:200], blocks=blocks, metadata=metadata)


# ---------------------------------------------------------------------------
# Chunking and metadata
# ---------------------------------------------------------------------------


def _split_long_text(text: str, size: int, overlap: int) -> List[str]:
    if len(text) <= size:
        return [text]
    pieces: List[str] = []
    start = 0
    step = max(1, size - overlap)
    while start < len(text):
        end = min(len(text), start + size)
        piece = text[start:end].strip()
        if piece:
            pieces.append(piece)
        if end >= len(text):
            break
        start += step
    return pieces


def _units_for_block(block: ExtractedBlock) -> List[ExtractedBlock]:
    units: List[ExtractedBlock] = []
    for paragraph in re.split(r"\n\s*\n", block.text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        sentences = [
            sentence.strip()
            for sentence in _SENTENCE_SPLIT.split(paragraph)
            if sentence.strip()
        ]
        for sentence in sentences or [paragraph]:
            units.append(
                ExtractedBlock(
                    text=sentence, section=block.section, page=block.page
                )
            )
    return units


def chunk_blocks(
    blocks: Sequence[ExtractedBlock],
    *,
    strategy: str = DEFAULT_CHUNK_STRATEGY,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> List[Dict[str, Any]]:
    """Split extracted blocks into deterministic, metadata-rich chunks."""

    if strategy not in CHUNKING_STRATEGIES:
        raise PlaygroundValidationError(
            f"strategy must be one of: {', '.join(CHUNKING_STRATEGIES)}."
        )
    try:
        size = int(chunk_size)
        overlap = int(chunk_overlap)
    except (TypeError, ValueError) as exc:
        raise PlaygroundValidationError(
            "chunk_size and chunk_overlap must be integers."
        ) from exc
    if size < 100 or size > 8000:
        raise PlaygroundValidationError("chunk_size must be between 100 and 8000.")
    if overlap < 0 or overlap >= size:
        raise PlaygroundValidationError(
            "chunk_overlap must be >= 0 and smaller than chunk_size."
        )

    chunks: List[Dict[str, Any]] = []

    if strategy == "heading":
        for block in blocks:
            for piece in _split_long_text(block.text, size, overlap):
                chunks.append(
                    {
                        "content": piece,
                        "section": block.section,
                        "page": block.page,
                        "char_count": len(piece),
                        "token_estimate": max(1, len(piece) // 4),
                    }
                )
    elif strategy == "fixed":
        full_text = "\n\n".join(block.text for block in blocks)
        # Map rough offsets back to block metadata.
        offsets: List[Tuple[int, int, ExtractedBlock]] = []
        cursor = 0
        for block in blocks:
            start = cursor
            end = start + len(block.text)
            offsets.append((start, end, block))
            cursor = end + 2
        start = 0
        step = max(1, size - overlap)
        while start < len(full_text):
            end = min(len(full_text), start + size)
            piece = full_text[start:end].strip()
            if piece:
                owner = next(
                    (
                        block
                        for block_start, block_end, block in offsets
                        if block_start <= start < block_end
                        or (start <= block_start < end)
                    ),
                    blocks[0],
                )
                chunks.append(
                    {
                        "content": piece,
                        "section": owner.section,
                        "page": owner.page,
                        "char_count": len(piece),
                        "token_estimate": max(1, len(piece) // 4),
                    }
                )
            if end >= len(full_text):
                break
            start += step
    else:
        buffer: List[str] = []
        buffer_len = 0
        buffer_section = blocks[0].section if blocks else "Document"
        buffer_page = blocks[0].page if blocks else None

        def flush() -> None:
            nonlocal buffer, buffer_len
            if not buffer:
                return
            content = " ".join(buffer).strip()
            if content:
                chunks.append(
                    {
                        "content": content,
                        "section": buffer_section,
                        "page": buffer_page,
                        "char_count": len(content),
                        "token_estimate": max(1, len(content) // 4),
                    }
                )
            # Keep a short overlap from the tail of the flushed content.
            tail = content[-overlap:] if overlap > 0 else ""
            buffer = [tail.strip()] if tail.strip() else []
            buffer_len = len(buffer[0]) if buffer else 0

        for block in blocks:
            for unit in _units_for_block(block):
                text = unit.text
                if len(text) > size:
                    flush()
                    for piece in _split_long_text(text, size, overlap):
                        chunks.append(
                            {
                                "content": piece,
                                "section": unit.section,
                                "page": unit.page,
                                "char_count": len(piece),
                                "token_estimate": max(1, len(piece) // 4),
                            }
                        )
                    continue
                if buffer_len and buffer_len + len(text) + 1 > size:
                    flush()
                if not buffer:
                    buffer_section = unit.section
                    buffer_page = unit.page
                buffer.append(text)
                buffer_len += len(text) + (1 if buffer_len else 0)
        flush()

    if len(chunks) > MAX_CHUNKS_PER_DOCUMENT:
        raise PlaygroundValidationError(
            f"Document produced more than {MAX_CHUNKS_PER_DOCUMENT} chunks; "
            "increase chunk_size or shorten the document."
        )
    for index, chunk in enumerate(chunks):
        chunk["ordinal"] = index + 1
        chunk["char_start"] = (
            chunks[index - 1]["char_start"]
            + chunks[index - 1]["char_count"]
            if index > 0
            else 0
        )
        chunk["char_end"] = chunk["char_start"] + chunk["char_count"]
    return chunks


def embed_texts(texts: Sequence[str]) -> List[List[float]]:
    provider = FakeEmbeddingProvider(
        dimensions=EMBEDDING_DIMENSIONS, model=EMBEDDING_MODEL
    )
    return [[round(float(value), 6) for value in vector] for vector in provider.embed_documents(texts)]


def embed_query(text: str) -> List[float]:
    provider = FakeEmbeddingProvider(
        dimensions=EMBEDDING_DIMENSIONS, model=EMBEDDING_MODEL
    )
    return [round(float(value), 6) for value in provider.embed_query(text)]


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    if not left or not right:
        return 0.0
    limit = min(len(left), len(right))
    dot = sum(float(left[i]) * float(right[i]) for i in range(limit))
    left_norm = math.sqrt(sum(float(left[i]) ** 2 for i in range(limit)))
    right_norm = math.sqrt(sum(float(right[i]) ** 2 for i in range(limit)))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return dot / (left_norm * right_norm)


def build_document_payload(
    *,
    filename: str,
    source_type: str,
    raw: bytes,
    chunk_strategy: str = DEFAULT_CHUNK_STRATEGY,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
    process_embeddings: bool = True,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], Dict[str, List[Dict[str, Any]]]]:
    """Run the full pure pipeline and return document, chunks, and stages."""

    stages: List[Dict[str, Any]] = []

    def record(stage: str, started: float, status: str, detail: str) -> None:
        stages.append(
            {
                "stage": stage,
                "status": status,
                "duration_ms": elapsed_ms(started),
                "detail": detail[:400],
            }
        )

    started = time.perf_counter()
    checksum = hashlib.sha256(raw).hexdigest()
    record(
        "upload",
        started,
        "completed",
        f"{filename}: {len(raw)} bytes received for {source_type}.",
    )

    started = time.perf_counter()
    if not filename or source_type not in SOURCE_TYPES:
        raise PlaygroundValidationError("Invalid document upload.")
    record("validate", started, "completed", f"{source_type} type and size validated.")

    started = time.perf_counter()
    extracted = extract_document(filename, source_type, raw)
    record(
        "extract",
        started,
        "completed",
        f"{len(extracted.blocks)} block(s) extracted with "
        f"{extracted.metadata.get('extractor', source_type)}.",
    )

    started = time.perf_counter()
    cleaned_blocks = _clean_blocks(extracted.blocks)
    if not cleaned_blocks:
        raise PlaygroundValidationError("Document is empty after cleaning.")
    record(
        "clean",
        started,
        "completed",
        f"{sum(len(block.text) for block in cleaned_blocks)} character(s) normalized.",
    )

    started = time.perf_counter()
    chunks = chunk_blocks(
        cleaned_blocks,
        strategy=chunk_strategy,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
    record(
        "chunk",
        started,
        "completed",
        f"{len(chunks)} chunk(s) using {chunk_strategy} ({chunk_size}/{chunk_overlap}).",
    )

    started = time.perf_counter()
    full_text = "\n\n".join(block.text for block in cleaned_blocks)
    metadata = dict(extracted.metadata)
    metadata.update(
        {
            "filename": filename,
            "checksum": checksum,
            "size_bytes": len(raw),
            "source_type": source_type,
            "chunk_strategy": chunk_strategy,
            "chunk_size": chunk_size,
            "chunk_overlap": chunk_overlap,
            "chunk_count": len(chunks),
            "char_count": len(full_text),
            "word_count": len(full_text.split()),
            "sections": list(
                dict.fromkeys(block.section for block in cleaned_blocks)
            )[:100],
        }
    )
    record(
        "metadata",
        started,
        "completed",
        f"Title '{metadata.get('title', filename)}', "
        f"{metadata['word_count']} word(s), {len(metadata['sections'])} section(s).",
    )

    started = time.perf_counter()
    embedding_status = "not_run"
    embedding_reason = "Embedding was not requested."
    if process_embeddings:
        vectors = embed_texts([chunk["content"] for chunk in chunks])
        for chunk, vector in zip(chunks, vectors):
            chunk["embedding"] = vector
        embedding_status = "completed"
        embedding_reason = (
            f"{len(chunks)} chunk(s) embedded with {EMBEDDING_MODEL} "
            f"({EMBEDDING_DIMENSIONS} dims, deterministic offline hash embeddings)."
        )
        metadata["embedding_model"] = EMBEDDING_MODEL
        metadata["embedding_dimensions"] = EMBEDDING_DIMENSIONS
    record("embed", started, embedding_status if embedding_status != "not_run" else "skipped", embedding_reason)

    started = time.perf_counter()
    if process_embeddings:
        for chunk in chunks:
            chunk["indexed"] = True
        index_detail = f"{len(chunks)} chunk(s) indexed for local retrieval."
    else:
        for chunk in chunks:
            chunk["indexed"] = False
        index_detail = "Indexing skipped because embeddings were not requested."
    record("index", started, "completed", index_detail)

    document = {
        "filename": filename,
        "title": str(metadata.get("title") or filename),
        "source_type": source_type,
        "text": full_text,
        "metadata": metadata,
        "checksum": checksum,
        "size_bytes": len(raw),
        "chunk_count": len(chunks),
        "chunk_strategy": chunk_strategy,
        "chunk_size": chunk_size,
        "chunk_overlap": chunk_overlap,
        "embedding_model": EMBEDDING_MODEL if process_embeddings else "",
        "embedding_dimensions": EMBEDDING_DIMENSIONS if process_embeddings else 0,
        "indexed": bool(process_embeddings),
        "pipeline": stages,
        "status": "indexed" if process_embeddings else "chunked",
    }
    return document, chunks, {"stages": stages}


# ---------------------------------------------------------------------------
# Local retrieval over user chunks
# ---------------------------------------------------------------------------


def normalize_retrieval_strategy(strategy: Any) -> str:
    value = str(strategy or "").strip().lower()
    value = RETRIEVAL_ALIASES.get(value, value)
    if value not in RETRIEVAL_STRATEGIES:
        raise PlaygroundValidationError(
            f"retrieval strategy must be one of: {', '.join(RETRIEVAL_STRATEGIES)}."
        )
    return value


def _bm25_scores(documents: Sequence[str], query: str) -> List[float]:
    query_tokens = _word(query)
    tokenized = [_word(document) for document in documents]
    if not tokenized or not query_tokens:
        return [0.0] * len(tokenized)
    n_docs = len(tokenized)
    avg_len = sum(len(tokens) for tokens in tokenized) / max(1, n_docs)
    df: Dict[str, int] = {}
    for tokens in tokenized:
        for term in set(tokens):
            df[term] = df.get(term, 0) + 1
    k1, b = 1.5, 0.75
    scores: List[float] = []
    for tokens in tokenized:
        frequencies: Dict[str, int] = {}
        for token in tokens:
            frequencies[token] = frequencies.get(token, 0) + 1
        score = 0.0
        length = len(tokens) or 1
        for term in query_tokens:
            tf = frequencies.get(term, 0)
            if not tf:
                continue
            idf = math.log(1.0 + (n_docs - df.get(term, 0) + 0.5) / (df.get(term, 0) + 0.5))
            denominator = tf + k1 * (1.0 - b + b * length / (avg_len or 1.0))
            score += idf * tf * (k1 + 1.0) / denominator
        scores.append(score)
    return scores


def _normalize_scores(scores: Sequence[float]) -> List[float]:
    highest = max(scores) if scores else 0.0
    if highest <= 0.0:
        return [0.0 for _ in scores]
    return [round4(value / highest) for value in scores]


def retrieve_chunks(
    chunks: Sequence[Mapping[str, Any]],
    query: str,
    *,
    strategy: str = "hybrid",
    top_k: int = 5,
) -> List[Dict[str, Any]]:
    """Rank caller-owned chunks with BM25, dense hash embeddings, or hybrid."""

    strategy = normalize_retrieval_strategy(strategy)
    k = max(1, min(50, int(top_k)))
    items = [dict(chunk) for chunk in chunks]
    if not items:
        return []
    contents = [str(item.get("content") or "") for item in items]
    bm25_raw = _bm25_scores(contents, query)
    bm25_norm = _normalize_scores(bm25_raw)
    query_vector = embed_query(query)
    dense_scores: List[float] = []
    for item, content in zip(items, contents):
        vector = item.get("embedding")
        if not isinstance(vector, list) or not vector:
            vector = embed_query(content)
        dense_scores.append(round4(max(0.0, cosine_similarity(query_vector, vector))))
    dense_norm = _normalize_scores(dense_scores)
    query_terms = set(_word(query))
    for index, item in enumerate(items):
        content_terms = set(_word(contents[index]))
        overlap = (
            len(query_terms & content_terms) / len(query_terms)
            if query_terms
            else 0.0
        )
        phrase_bonus = (
            1.0
            if query.strip()
            and str(query).strip().casefold() in contents[index].casefold()
            else 0.0
        )
        rerank_bonus = round4(0.15 * overlap + 0.1 * phrase_bonus)
        item["bm25_score"] = round4(bm25_raw[index])
        item["bm25_normalized"] = bm25_norm[index]
        item["dense_score"] = dense_scores[index]
        item["dense_normalized"] = dense_norm[index]
        item["rerank_bonus"] = rerank_bonus
        if strategy == "bm25":
            score = bm25_norm[index]
        elif strategy == "dense":
            score = dense_scores[index]
        elif strategy == "hybrid_rerank":
            score = round4(0.45 * bm25_norm[index] + 0.45 * dense_norm[index] + rerank_bonus)
        else:
            score = round4(0.5 * bm25_norm[index] + 0.5 * dense_norm[index])
        item["score"] = score
        item["backend"] = strategy
        item["query_term_overlap"] = round4(overlap)
    ranked = sorted(
        items,
        key=lambda item: (
            -float(item.get("score") or 0.0),
            -float(item.get("bm25_score") or 0.0),
            int(item.get("ordinal") or 0),
            str(item.get("chunk_id") or ""),
        ),
    )
    result: List[Dict[str, Any]] = []
    for rank, item in enumerate(ranked[:k], start=1):
        item["rank"] = rank
        result.append(item)
    return result


def serialize_chunk(hit: Mapping[str, Any]) -> Dict[str, Any]:
    """Return a UI/API-safe chunk hit without embedding vectors."""

    content = " ".join(str(hit.get("content") or "").split())
    title = str(hit.get("document_title") or hit.get("title") or "")
    filename = str(hit.get("document_filename") or hit.get("filename") or "")
    return {
        "rank": int(hit.get("rank") or 0),
        "chunk_id": str(hit.get("chunk_id") or ""),
        "document_id": str(hit.get("document_id") or ""),
        "title": title,
        "document_title": title,
        "filename": filename,
        "section": str(hit.get("section") or ""),
        "page": hit.get("page"),
        "ordinal": int(hit.get("ordinal") or 0),
        "score": round4(hit.get("score") or 0.0),
        "bm25_score": round4(hit.get("bm25_score") or 0.0),
        "dense_score": round4(hit.get("dense_score") or 0.0),
        "rerank_bonus": round4(hit.get("rerank_bonus") or 0.0),
        "query_term_overlap": round4(hit.get("query_term_overlap") or 0.0),
        "backend": str(hit.get("backend") or ""),
        "snippet": content[:320],
        "content": str(hit.get("content") or ""),
        "length_chars": len(str(hit.get("content") or "")),
    }


# ---------------------------------------------------------------------------
# Built-in synthetic sample content (used only when the caller supplies none)
# ---------------------------------------------------------------------------

SAMPLE_DOCUMENTS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "sample-product-handbook",
        "filename": "sample-product-handbook.md",
        "title": "Nimbus Notes Product Handbook (synthetic sample)",
        "source_type": "markdown",
        "synthetic": True,
        "content": (
            "# Nimbus Notes Product Handbook (synthetic sample)\n\n"
            "## Overview\n"
            "Nimbus Notes is a fictional note-taking product used as a synthetic "
            "sample document for NEXUS Studio. It stores notes in shared "
            "workspaces and synchronizes them across desktop and web clients.\n\n"
            "## Installation\n"
            "Install the desktop app from the downloads page, sign in with your "
            "workspace account, and choose a sync folder. The desktop app "
            "requires at least 200 MB of free disk space.\n\n"
            "## Billing and settings\n"
            "Open workspace settings to change billing preferences, update the "
            "payment method, or download invoices. Only workspace administrators "
            "can edit billing settings.\n\n"
            "## Troubleshooting sync\n"
            "If sync stops, check your network connection, confirm that the "
            "workspace storage quota is not full, and restart the desktop app. "
            "The troubleshooting page lists recent sync errors with timestamps."
        ),
    },
    {
        "id": "sample-remote-work-policy",
        "filename": "sample-remote-work-policy.md",
        "title": "Remote Work Policy (synthetic sample)",
        "source_type": "markdown",
        "synthetic": True,
        "content": (
            "# Remote Work Policy (synthetic sample)\n\n"
            "## Eligibility\n"
            "This fictional policy describes how a sample organization supports "
            "hybrid and remote work for full-time staff.\n\n"
            "## Equipment allowance\n"
            "Team members receive a one-time equipment allowance for a monitor, "
            "headset, and ergonomic accessories. Receipts must be submitted within "
            "thirty days of purchase.\n\n"
            "## Core hours\n"
            "Teams agree on four shared core hours each day for meetings and code "
            "review. Outside core hours, schedules remain flexible.\n\n"
            "## Travel reimbursement\n"
            "Approved travel expenses are reimbursed after the manager reviews the "
            "expense report and the finance team confirms the receipt."
        ),
    },
)

SAMPLE_QUESTIONS: Tuple[Dict[str, Any], ...] = (
    {
        "input": "How do I change billing settings?",
        "expected": "Open workspace settings and edit billing preferences.",
        "expected_terms": ["billing", "settings", "administrator"],
        "document_id": "sample-product-handbook",
    },
    {
        "input": "What should I do when sync stops?",
        "expected": "Check the network, storage quota, restart the app, and inspect recent sync errors.",
        "expected_terms": ["sync", "network", "restart", "troubleshooting"],
        "document_id": "sample-product-handbook",
    },
    {
        "input": "What is the equipment allowance?",
        "expected": "A one-time allowance for a monitor, headset, and ergonomic accessories.",
        "expected_terms": ["equipment", "allowance", "monitor", "receipts"],
        "document_id": "sample-remote-work-policy",
    },
    {
        "input": "When are travel expenses reimbursed?",
        "expected": "After manager review of the expense report and finance confirmation.",
        "expected_terms": ["travel", "reimbursed", "manager", "receipt"],
        "document_id": "sample-remote-work-policy",
    },
)


def sample_chunks(
    *,
    chunk_strategy: str = DEFAULT_CHUNK_STRATEGY,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Process the labelled synthetic sample documents into chunks."""

    documents: List[Dict[str, Any]] = []
    chunks: List[Dict[str, Any]] = []
    for index, sample in enumerate(SAMPLE_DOCUMENTS):
        raw = str(sample["content"]).encode("utf-8")
        document, doc_chunks, _stages = build_document_payload(
            filename=str(sample["filename"]),
            source_type=str(sample["source_type"]),
            raw=raw,
            chunk_strategy=chunk_strategy,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )
        document_id = str(sample["id"])
        document.update(
            {
                "id": document_id,
                "synthetic": True,
                "title": str(sample["title"]),
                "created_at": _now(),
                "updated_at": _now(),
                "version": 1,
            }
        )
        documents.append(document)
        for ordinal, chunk in enumerate(doc_chunks, start=1):
            chunk.update(
                {
                    "chunk_id": f"{document_id}#chunk-{ordinal}",
                    "document_id": document_id,
                    "document_title": document["title"],
                    "document_filename": str(sample["filename"]),
                }
            )
            chunks.append(chunk)
    return documents, chunks


def sample_dataset() -> Dict[str, Any]:
    return {
        "id": "sample-dataset",
        "name": "Synthetic sample evaluation set",
        "description": (
            "Clearly labelled synthetic questions about the built-in Nimbus Notes "
            "and Remote Work Policy samples."
        ),
        "kind": "qa",
        "synthetic": True,
        "items": [dict(item) for item in SAMPLE_QUESTIONS],
    }


def render_dataset_items_text(items: Sequence[Mapping[str, Any]]) -> str:
    lines: List[str] = []
    for index, item in enumerate(items, start=1):
        lines.append(
            f"{index}. Q: {item.get('input') or item.get('question') or ''}\n"
            f"   Expected: {item.get('expected') or item.get('expected_answer') or ''}"
        )
    return "\n".join(lines)


def dataset_expected_terms(item: Mapping[str, Any]) -> List[str]:
    explicit = item.get("expected_terms")
    if isinstance(explicit, (list, tuple)):
        return [str(term) for term in explicit if str(term).strip()]
    metadata = item.get("metadata")
    if isinstance(metadata, Mapping):
        nested = metadata.get("expected_terms")
        if isinstance(nested, (list, tuple)):
            return [str(term) for term in nested if str(term).strip()]
    expected = str(
        item.get("expected") or item.get("expected_answer") or ""
    ).strip()
    if not expected:
        return []
    words = [word for word in _word(expected) if len(word) > 2]
    # Keep a compact, deterministic set of meaningful expected terms.
    return list(dict.fromkeys(words))[:8]


def serialize_document(
    document: Mapping[str, Any], *, include_chunks: bool = False
) -> Dict[str, Any]:
    metadata = document.get("metadata")
    payload: Dict[str, Any] = {
        "id": str(document.get("id") or ""),
        "filename": str(document.get("filename") or ""),
        "title": str(document.get("title") or ""),
        "source_type": str(document.get("source_type") or ""),
        "status": str(document.get("status") or ""),
        "error": str(document.get("error") or ""),
        "size_bytes": int(document.get("size_bytes") or 0),
        "checksum": str(document.get("checksum") or ""),
        "version": int(document.get("version") or 1),
        "chunk_count": int(document.get("chunk_count") or 0),
        "chunk_strategy": str(document.get("chunk_strategy") or ""),
        "chunk_size": int(document.get("chunk_size") or 0),
        "chunk_overlap": int(document.get("chunk_overlap") or 0),
        "embedding_model": str(document.get("embedding_model") or ""),
        "embedding_dimensions": int(document.get("embedding_dimensions") or 0),
        "indexed": bool(document.get("indexed")),
        "metadata": dict(metadata) if isinstance(metadata, Mapping) else {},
        "pipeline": list(document.get("pipeline") or []),
        "synthetic": bool(document.get("synthetic")),
        "created_at": str(document.get("created_at") or ""),
        "updated_at": str(document.get("updated_at") or ""),
    }
    if include_chunks:
        payload["chunks"] = [
            {
                "chunk_id": str(chunk.get("chunk_id") or ""),
                "document_id": str(chunk.get("document_id") or ""),
                "ordinal": int(chunk.get("ordinal") or 0),
                "section": str(chunk.get("section") or ""),
                "page": chunk.get("page"),
                "content": str(chunk.get("content") or ""),
                "char_count": int(chunk.get("char_count") or len(str(chunk.get("content") or ""))),
                "token_estimate": int(chunk.get("token_estimate") or 0),
                "indexed": bool(chunk.get("indexed")),
            }
            for chunk in (document.get("chunks") or [])
        ]
    text = str(document.get("text") or "")
    if text:
        payload["text_preview"] = text[:2000]
        payload["text_truncated"] = len(text) > 2000
    return payload


def parse_dataset_items(payload: Any) -> List[Dict[str, Any]]:
    """Normalize user-provided evaluation items from JSON or text."""

    if payload is None:
        return []
    raw_items: Any = payload
    if isinstance(payload, str):
        text = payload.strip()
        if not text:
            return []
        try:
            raw_items = json.loads(text)
        except ValueError:
            # Accept one line per case: "question | expected answer".
            items: List[Dict[str, Any]] = []
            for line in text.splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                if "|" in stripped:
                    question, expected = stripped.split("|", 1)
                else:
                    question, expected = stripped, ""
                items.append(
                    {"input": question.strip(), "expected": expected.strip()}
                )
            return [item for item in items if item["input"]]
        if isinstance(raw_items, Mapping):
            raw_items = raw_items.get("cases") or raw_items.get("items") or []
    if not isinstance(raw_items, list):
        raise PlaygroundValidationError(
            "Dataset items must be a list of {input, expected} objects or JSON text."
        )
    items: List[Dict[str, Any]] = []
    for index, row in enumerate(raw_items, start=1):
        if not isinstance(row, Mapping):
            raise PlaygroundValidationError(
                f"Dataset item #{index} must be an object."
            )
        question = str(
            row.get("input")
            or row.get("question")
            or row.get("prompt")
            or ""
        ).strip()
        if not question:
            raise PlaygroundValidationError(
                f"Dataset item #{index} is missing an input/question."
            )
        if len(question) > 4000:
            raise PlaygroundValidationError(
                f"Dataset item #{index} input is too long."
            )
        expected = str(
            row.get("expected")
            or row.get("expected_answer")
            or row.get("answer")
            or ""
        ).strip()
        context = str(row.get("context") or "").strip()
        metadata = row.get("metadata")
        item: Dict[str, Any] = {
            "input": question,
            "expected": expected,
            "context": context,
            "metadata": dict(metadata) if isinstance(metadata, Mapping) else {},
        }
        terms = row.get("expected_terms")
        if isinstance(terms, (list, tuple)):
            item["expected_terms"] = [str(term).strip() for term in terms if str(term).strip()]
        elif isinstance(terms, str) and terms.strip():
            item["expected_terms"] = [
                part.strip() for part in terms.split(",") if part.strip()
            ]
        document_id = row.get("document_id")
        if document_id:
            item["document_id"] = str(document_id)
        items.append(item)
    if len(items) > 500:
        raise PlaygroundValidationError("A dataset can contain at most 500 items.")
    return items


def evaluate_retrieval(
    chunks: Sequence[Mapping[str, Any]],
    items: Sequence[Mapping[str, Any]],
    *,
    strategy: str,
    top_k: int,
) -> Dict[str, Any]:
    """Evaluate retrieval over user-supplied items using expected terms."""

    rows: List[Dict[str, Any]] = []
    term_total = 0
    term_found = 0
    reciprocal_sum = 0.0
    hits = 0
    for index, item in enumerate(items, start=1):
        question = str(item.get("input") or item.get("question") or "")
        expected_terms = dataset_expected_terms(item)
        selected_chunks = [dict(chunk) for chunk in chunks]
        document_id = str(item.get("document_id") or "")
        if document_id:
            selected_chunks = [
                chunk
                for chunk in selected_chunks
                if str(chunk.get("document_id") or "") == document_id
            ]
        retrieved = retrieve_chunks(
            selected_chunks, question, strategy=strategy, top_k=top_k
        )
        combined = "\n".join(
            str(hit.get("content") or "") for hit in retrieved
        ).casefold()
        found_terms = [
            term for term in expected_terms if term.casefold() in combined
        ]
        missing_terms = [
            term for term in expected_terms if term.casefold() not in combined
        ]
        first_rank = 0
        for hit in retrieved:
            content = str(hit.get("content") or "").casefold()
            if expected_terms and any(term.casefold() in content for term in expected_terms):
                first_rank = int(hit.get("rank") or 0)
                break
            if not expected_terms and retrieved:
                first_rank = 1
                break
        hit = bool(retrieved) and (
            not expected_terms or bool(found_terms)
        )
        if hit:
            hits += 1
        if first_rank:
            reciprocal_sum += 1.0 / first_rank
        term_total += len(expected_terms)
        term_found += len(found_terms)
        rows.append(
            {
                "index": index,
                "question": question,
                "expected": str(item.get("expected") or ""),
                "expected_terms": expected_terms,
                "found_terms": found_terms,
                "missing_terms": missing_terms,
                "retrieved_count": len(retrieved),
                "first_relevant_rank": first_rank or None,
                "hit": hit,
                "top_hit": serialize_chunk(retrieved[0]) if retrieved else None,
            }
        )
    cases = len(rows)
    return {
        "strategy": strategy,
        "top_k": int(top_k),
        "cases": cases,
        "hits": hits,
        "hit_rate": round4(hits / cases) if cases else 0.0,
        "recall_at_k": round4(term_found / term_total) if term_total else (
            round4(hits / cases) if cases else 0.0
        ),
        "mrr": round4(reciprocal_sum / cases) if cases else 0.0,
        "expected_terms_total": term_total,
        "expected_terms_found": term_found,
        "cases_detail": rows,
        "label": (
            "Actual lexical/vector retrieval over caller-owned chunks; expected terms "
            "are matched deterministically against returned chunk text."
        ),
    }


def chunks_for_documents(
    documents: Sequence[Mapping[str, Any]],
    *,
    strategy: str = DEFAULT_CHUNK_STRATEGY,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
    preferred: Optional[Sequence[Mapping[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Chunk resolved documents with the requested settings.

    When every selected document was stored with the same settings, the
    pre-computed (and richer) chunks are reused. Otherwise text is re-chunked
    deterministically from the stored extracted text.
    """

    if preferred is not None and documents and all(
        str(doc.get("chunk_strategy") or DEFAULT_CHUNK_STRATEGY) == strategy
        and int(doc.get("chunk_size") or DEFAULT_CHUNK_SIZE) == int(chunk_size)
        and int(doc.get("chunk_overlap") or DEFAULT_CHUNK_OVERLAP)
        == int(chunk_overlap)
        for doc in documents
    ):
        return [dict(chunk) for chunk in preferred]
    chunks: List[Dict[str, Any]] = []
    for document in documents:
        document_id = str(document.get("id") or "")
        title = str(document.get("title") or document.get("filename") or "")
        text = str(document.get("text") or "")
        source_type = str(document.get("source_type") or "text")
        if source_type == "markdown":
            blocks, _headings = _markdown_blocks(text)
        else:
            blocks = [
                ExtractedBlock(text=part.strip(), section="Document")
                for part in re.split(r"\n\s*\n", text)
                if part.strip()
            ]
        if not blocks and text.strip():
            blocks = [ExtractedBlock(text=text.strip(), section="Document")]
        doc_chunks = chunk_blocks(
            blocks,
            strategy=strategy,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )
        for ordinal, chunk in enumerate(doc_chunks, start=1):
            chunk.update(
                {
                    "chunk_id": f"{document_id}#chunk-{ordinal}",
                    "document_id": document_id,
                    "document_title": title,
                    "document_filename": str(document.get("filename") or ""),
                }
            )
            chunks.append(chunk)
    return chunks
