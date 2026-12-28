"""Deterministic chunking strategies for the M4 corpus."""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any, Dict, Iterable, List, Sequence, Tuple

from langchain_text_splitters import RecursiveCharacterTextSplitter

from .models import Chunk, LoadedDocument, TextBlock

DEFAULT_SIZES = {
    "fixed": (1200, 0),
    "recursive": (1600, 200),
    "heading": (1800, 0),
    "sentence": (1800, 0),
    "structure": (1800, 0),
    "sliding_window": (1200, 200),
    "semantic": (1200, 0),
    "semantic_embedding": (1200, 0),
    "parent_child": (1600, 200),
}
SENTENCE_PATTERN = re.compile(r"(?<=[.!?])\s+")
_SEMANTIC_DIMENSIONS = 64
_SEMANTIC_SIMILARITY_FLOOR = 0.12


class ChunkingError(ValueError):
    """Raised for an unsupported or unsafe chunking request."""


def _segment_key(block: TextBlock) -> Tuple[str, int | None]:
    return block.section, block.page


def _structure_metadata(block: TextBlock) -> Dict[str, Any]:
    headings = tuple(
        str(item)
        for item in (getattr(block, "headings", ()) or ())
        if str(item).strip()
    )
    table_count = int(getattr(block, "table_count", 0) or 0)
    has_table = bool(getattr(block, "has_table", False) or table_count > 0)
    heading = headings[-1] if headings else (
        block.section if block.section and block.section != "Document" else ""
    )
    return {
        "heading": heading,
        "headings": list(headings),
        "has_table": has_table,
        "table_count": table_count,
    }


def _structure_for_span(
    spans: Sequence[Tuple[int, int, TextBlock]], start: int, end: int
) -> Dict[str, Any]:
    headings: List[str] = []
    table_count = 0
    has_table = False
    fallback_heading = ""
    for span_start, span_end, block in spans:
        if span_end <= start or span_start >= end:
            continue
        for heading in getattr(block, "headings", ()) or ():
            heading = str(heading)
            if heading.strip() and heading not in headings:
                headings.append(heading)
        if not fallback_heading and block.section and block.section != "Document":
            fallback_heading = block.section
        block_tables = int(getattr(block, "table_count", 0) or 0)
        table_count += block_tables
        has_table = has_table or bool(
            getattr(block, "has_table", False) or block_tables
        )
    return {
        "heading": headings[-1] if headings else fallback_heading,
        "headings": headings,
        "has_table": has_table,
        "table_count": table_count,
    }


def _chunk_id(
    document_id: str,
    version: str,
    strategy: str,
    ordinal: int,
    content: str,
) -> str:
    digest = hashlib.sha256(
        f"{document_id}@{version}|{strategy}|{ordinal}|{content}".encode("utf-8")
    ).hexdigest()
    return f"chk_{digest[:16]}"


def _fixed_split(text: str, size: int, overlap: int = 0) -> List[str]:
    """Fixed character windows with an optional overlap between neighbours."""

    if not text:
        return []
    size = max(1, int(size))
    overlap = max(0, min(int(overlap), size - 1))
    step = max(1, size - overlap)
    return [
        text[start : start + size]
        for start in range(0, len(text), step)
        if text[start : start + size]
    ]


def _document_spans(
    blocks: Sequence[TextBlock],
) -> Tuple[str, List[Tuple[int, int, TextBlock]]]:
    """Join blocks into one text while remembering each block's char range."""

    parts: List[str] = []
    spans: List[Tuple[int, int, TextBlock]] = []
    offset = 0
    for block in blocks:
        text = str(block.text or "")
        if not text:
            continue
        if parts:
            offset += 2  # the "\n\n" separator
        start = offset
        parts.append(text)
        offset += len(text)
        spans.append((start, offset, block))
    return "\n\n".join(parts), spans


def _block_at(
    spans: Sequence[Tuple[int, int, TextBlock]],
    position: int,
    *,
    prefer_next: bool,
) -> TextBlock | None:
    for start, end, block in spans:
        if start <= position < end:
            return block
    if prefer_next:
        for start, _end, block in spans:
            if start > position:
                return block
    for _start, end, block in reversed(spans):
        if end <= position:
            return block
    return spans[0][2] if spans else None


def _pages_between(
    spans: Sequence[Tuple[int, int, TextBlock]], start: int, end: int
) -> List[int]:
    pages: List[int] = []
    for span_start, span_end, block in spans:
        if span_end <= start:
            continue
        if span_start >= end:
            break
        page = block.page
        if page is not None and page not in pages:
            pages.append(page)
    return pages


def _fixed_document_chunks(
    document: LoadedDocument, *, size: int, overlap: int
) -> List[Chunk]:
    """Fixed windows across the whole document rather than per page.

    Page/section boundaries must not cap the window size; a chunk that crosses
    pages keeps the page where it starts plus the full page span in metadata.
    """

    text, spans = _document_spans(document.blocks)
    if not text:
        return []
    step = max(1, size - overlap)
    chunks: List[Chunk] = []
    previous_end = 0
    ordinal = 0
    for start in range(0, len(text), step):
        window = text[start : start + size]
        if not window:
            break
        left = len(window) - len(window.lstrip())
        right = len(window.rstrip())
        if right <= left:
            continue  # whitespace-only window: nothing meaningful to keep
        content = window[left:right]
        char_start = start + left
        char_end = start + right
        if char_end <= previous_end:
            # Fully contained in the previous chunk (possible with a large
            # overlap); keeping it would only duplicate a tiny tail.
            continue
        start_block = _block_at(spans, char_start, prefer_next=True)
        end_block = _block_at(spans, char_end - 1, prefer_next=False)
        if start_block is None or end_block is None:
            continue
        ordinal += 1
        chunks.append(
            Chunk(
                chunk_id=_chunk_id(
                    document.spec.id,
                    document.spec.version,
                    "fixed",
                    ordinal,
                    content,
                ),
                document_id=document.spec.id,
                version=document.spec.version,
                title=document.spec.title,
                ordinal=ordinal,
                content=content,
                page=start_block.page,
                section=start_block.section,
                token_estimate=max(1, len(content) // 4),
                strategy="fixed",
                metadata={
                    "source": document.spec.source,
                    "source_type": document.spec.source_type,
                    "synthetic": document.spec.synthetic,
                    "tags": list(document.spec.tags),
                    "strategy": "fixed",
                    "boundary_policy": "continuous",
                    "offset_scope": "document",
                    "char_start": char_start,
                    "char_end": char_end,
                    "overlap_with_previous": max(0, previous_end - char_start),
                    "page_start": start_block.page,
                    "page_end": end_block.page,
                    "pages": _pages_between(spans, char_start, char_end),
                    "section_start": start_block.section,
                    "section_end": end_block.section,
                    **_structure_for_span(spans, char_start, char_end),
                },
            )
        )
        previous_end = char_end
    if len(chunks) > 10_000:
        raise ChunkingError("document exceeds the 10,000-chunk limit")
    return chunks


def _fixed_page_aware_chunks(
    document: LoadedDocument, *, size: int, overlap: int
) -> List[Chunk]:
    """Fixed windows that restart at every page/section block.

    This is the explicit page-aware policy: chunks never cross a block
    boundary, so a short page yields a short chunk. Offsets are relative to the
    block and the block index is recorded.
    """

    step = max(1, size - overlap)
    chunks: List[Chunk] = []
    ordinal = 0
    for block_index, block in enumerate(document.blocks, start=1):
        text = str(block.text or "")
        if not text:
            continue
        previous_end = 0
        for start in range(0, len(text), step):
            window = text[start : start + size]
            if not window:
                break
            left = len(window) - len(window.lstrip())
            right = len(window.rstrip())
            if right <= left:
                continue
            content = window[left:right]
            char_start = start + left
            char_end = start + right
            if char_end <= previous_end:
                continue
            ordinal += 1
            chunks.append(
                Chunk(
                    chunk_id=_chunk_id(
                        document.spec.id,
                        document.spec.version,
                        "fixed",
                        ordinal,
                        content,
                    ),
                    document_id=document.spec.id,
                    version=document.spec.version,
                    title=document.spec.title,
                    ordinal=ordinal,
                    content=content,
                    page=block.page,
                    section=block.section,
                    token_estimate=max(1, len(content) // 4),
                    strategy="fixed",
                    metadata={
                        "source": document.spec.source,
                        "source_type": document.spec.source_type,
                        "synthetic": document.spec.synthetic,
                        "tags": list(document.spec.tags),
                        "strategy": "fixed",
                        "boundary_policy": "page_aware",
                        "offset_scope": "block",
                        "block_index": block_index,
                        "char_start": char_start,
                        "char_end": char_end,
                        "overlap_with_previous": max(0, previous_end - char_start),
                        "page_start": block.page,
                        "page_end": block.page,
                        "pages": [block.page] if block.page is not None else [],
                        "section_start": block.section,
                        "section_end": block.section,
                        **_structure_metadata(block),
                    },
                )
            )
            previous_end = char_end
    if len(chunks) > 10_000:
        raise ChunkingError("document exceeds the 10,000-chunk limit")
    return chunks


def _recursive_split(text: str, size: int, overlap: int) -> List[str]:
    overlap = max(0, min(int(overlap), max(0, int(size) - 1)))
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=size,
        chunk_overlap=overlap,
        separators=["\n\n", "\n", ". ", " ", ""],
        keep_separator=True,
    )
    return [part for part in splitter.split_text(text) if part.strip()]


def _structure_split(text: str, size: int, overlap: int) -> List[str]:
    """One chunk per structural block unless it exceeds the size limit."""

    stripped = str(text or "").strip()
    if not stripped:
        return []
    if len(stripped) <= size:
        return [stripped]
    return _recursive_split(stripped, size, overlap)


def _sliding_window_split(text: str, size: int, overlap: int) -> List[str]:
    """Deterministic overlapping character windows with word-boundary preference."""

    if not text:
        return []
    if len(text) <= size:
        return [text]
    step = max(1, size - overlap)
    pieces: List[str] = []
    length = len(text)
    start = 0
    while start < length:
        end = min(length, start + size)
        if end < length:
            window = text[start:end]
            lower = max(1, int(len(window) * 0.65))
            best = -1
            for separator in ("\n\n", "\n", ". ", "; ", ", ", " "):
                index = window.rfind(separator, lower)
                if index > best:
                    best = index + len(separator)
            if 0 < best <= len(window):
                end = start + best
        piece = text[start:end].strip()
        if piece:
            pieces.append(piece)
        if end >= length:
            break
        start += step
    return pieces


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm <= 0 or right_norm <= 0:
        return 0.0
    return dot / (left_norm * right_norm)


def _semantic_embedding_split(text: str, size: int) -> List[str]:
    """Offline sentence-embedding boundary splitter for semantic strategies.

    Shared by the ``semantic`` and ``semantic_embedding`` strategies. This is
    deterministic plumbing evidence from :class:`FakeEmbeddingProvider`, not a
    semantic-quality model.
    """

    from .embeddings import FakeEmbeddingProvider

    sentences = [part.strip() for part in SENTENCE_PATTERN.split(text) if part.strip()]
    if not sentences:
        return []
    if len(sentences) == 1:
        return _fixed_split(sentences[0], size)
    provider = FakeEmbeddingProvider(
        dimensions=_SEMANTIC_DIMENSIONS, model="fake-hash-v1"
    )
    vectors = provider.embed_documents(sentences)
    groups: List[List[str]] = [[sentences[0]]]
    previous_vector = vectors[0]
    current_length = len(sentences[0])
    for index in range(1, len(sentences)):
        sentence = sentences[index]
        similarity = _cosine(previous_vector, vectors[index])
        would_overflow = current_length + 1 + len(sentence) > size
        if would_overflow or similarity < _SEMANTIC_SIMILARITY_FLOOR:
            groups.append([sentence])
            current_length = len(sentence)
        else:
            groups[-1].append(sentence)
            current_length += 1 + len(sentence)
        previous_vector = vectors[index]
    pieces: List[str] = []
    for group in groups:
        joined = " ".join(group).strip()
        if not joined:
            continue
        if len(joined) <= size:
            pieces.append(joined)
        else:
            pieces.extend(_recursive_split(joined, size, 0))
    return pieces


def _parent_child_pieces(
    text: str,
    *,
    document_id: str,
    version: str,
    size: int,
    overlap: int,
) -> List[Tuple[str, Dict[str, Any]]]:
    """Build parent context windows and child retrieval chunks."""

    parents = _recursive_split(text, size, overlap)
    child_size = max(80, min(size, max(80, size // 4)))
    child_overlap = min(max(0, overlap), max(0, child_size // 4))
    results: List[Tuple[str, Dict[str, Any]]] = []
    for parent_ordinal, parent in enumerate(parents, start=1):
        parent_content = parent.strip()
        if not parent_content:
            continue
        digest = hashlib.sha256(
            f"{document_id}@{version}|parent_child|{parent_ordinal}|{parent_content}".encode(
                "utf-8"
            )
        ).hexdigest()
        parent_id = f"par_{digest[:16]}"
        children = (
            _recursive_split(parent_content, child_size, child_overlap)
            if len(parent_content) > child_size
            else [parent_content]
        )
        for child_ordinal, child in enumerate(children, start=1):
            content = child.strip()
            if not content:
                continue
            results.append(
                (
                    content,
                    {
                        "parent_id": parent_id,
                        "parent_ordinal": parent_ordinal,
                        "parent_content": parent_content,
                        "parent_char_count": len(parent_content),
                        "child_ordinal": child_ordinal,
                        "child_count": len(children),
                    },
                )
            )
    return results


def _sentence_split(text: str, size: int) -> List[str]:
    sentences = [part.strip() for part in SENTENCE_PATTERN.split(text) if part.strip()]
    if not sentences:
        return []
    chunks: List[str] = []
    window = 3
    step = 2
    for start in range(0, len(sentences), step):
        group = " ".join(sentences[start : start + window])
        if not group:
            continue
        if len(group) <= size:
            chunks.append(group)
        else:
            chunks.extend(_fixed_split(group, size))
        if start + window >= len(sentences):
            break
    return chunks


def _segments_for_heading(
    blocks: Sequence[TextBlock],
) -> List[TextBlock]:
    merged: List[TextBlock] = []
    for block in blocks:
        if (
            merged
            and merged[-1].section == block.section
            and merged[-1].page == block.page
        ):
            previous = merged[-1]
            headings = list(previous.headings)
            for heading in block.headings:
                if heading not in headings:
                    headings.append(heading)
            merged[-1] = TextBlock(
                text=f"{previous.text}\n\n{block.text}",
                page=previous.page,
                section=previous.section,
                headings=tuple(headings),
                has_table=bool(previous.has_table or block.has_table),
                table_count=int(previous.table_count or 0)
                + int(block.table_count or 0),
            )
        else:
            merged.append(block)
    return merged


def chunk_document(
    document: LoadedDocument,
    *,
    strategy: str = "recursive",
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
    boundary_policy: str = "continuous",
) -> List[Chunk]:
    if strategy not in DEFAULT_SIZES:
        raise ChunkingError(f"unknown chunking strategy: {strategy}")

    default_size, default_overlap = DEFAULT_SIZES[strategy]
    size = int(default_size if chunk_size is None else chunk_size)
    overlap = int(
        default_overlap if chunk_overlap is None else chunk_overlap
    )
    if size <= 0:
        raise ChunkingError("chunk_size must be positive")
    if overlap < 0 or overlap >= size:
        raise ChunkingError("chunk_overlap must be >= 0 and smaller than chunk_size")
    if boundary_policy not in {"continuous", "page_aware"}:
        raise ChunkingError(
            "boundary_policy must be continuous or page_aware"
        )

    if strategy == "fixed":
        # Fixed windows are document-level by default so page/section
        # boundaries do not cap the configured size. Page-aware mode is an
        # explicit opt-in that preserves block boundaries.
        if boundary_policy == "page_aware":
            return _fixed_page_aware_chunks(
                document, size=size, overlap=overlap
            )
        return _fixed_document_chunks(document, size=size, overlap=overlap)

    blocks = list(document.blocks)
    if strategy == "heading":
        blocks = _segments_for_heading(blocks)

    chunks: List[Chunk] = []
    ordinal = 0
    for block in blocks:
        extra_metadata: Dict[str, Any] = {}
        if strategy == "recursive" or strategy == "heading":
            pieces = _recursive_split(block.text, size, overlap)
        elif strategy == "sentence":
            pieces = _sentence_split(block.text, size)
        elif strategy == "structure":
            pieces = _structure_split(block.text, size, overlap)
        elif strategy == "sliding_window":
            pieces = _sliding_window_split(block.text, size, overlap)
        elif strategy in {"semantic", "semantic_embedding"}:
            pieces = _semantic_embedding_split(block.text, size)
        elif strategy == "parent_child":
            parent_pieces = _parent_child_pieces(
                block.text,
                document_id=document.spec.id,
                version=document.spec.version,
                size=size,
                overlap=overlap,
            )
            pieces = [content for content, _meta in parent_pieces]
            yield_pairs = parent_pieces
        else:  # pragma: no cover - validated above
            raise ChunkingError(f"unknown chunking strategy: {strategy}")

        if strategy == "parent_child":
            for content, meta in yield_pairs:
                content = content.strip()
                if not content:
                    continue
                ordinal += 1
                chunks.append(
                    Chunk(
                        chunk_id=_chunk_id(
                            document.spec.id,
                            document.spec.version,
                            strategy,
                            ordinal,
                            content,
                        ),
                        document_id=document.spec.id,
                        version=document.spec.version,
                        title=document.spec.title,
                        ordinal=ordinal,
                        content=content,
                        page=block.page,
                        section=block.section,
                        token_estimate=max(1, len(content) // 4),
                        strategy=strategy,
                        metadata={
                            "source": document.spec.source,
                            "source_type": document.spec.source_type,
                            "synthetic": document.spec.synthetic,
                            "tags": list(document.spec.tags),
                            "strategy": strategy,
                            **_structure_metadata(block),
                            **meta,
                        },
                    )
                )
            continue

        for piece in pieces:
            content = piece.strip()
            if not content:
                continue
            ordinal += 1
            chunks.append(
                Chunk(
                    chunk_id=_chunk_id(
                        document.spec.id,
                        document.spec.version,
                        strategy,
                        ordinal,
                        content,
                    ),
                    document_id=document.spec.id,
                    version=document.spec.version,
                    title=document.spec.title,
                    ordinal=ordinal,
                    content=content,
                    page=block.page,
                    section=block.section,
                    token_estimate=max(1, len(content) // 4),
                    strategy=strategy,
                    metadata={
                        "source": document.spec.source,
                        "source_type": document.spec.source_type,
                        "synthetic": document.spec.synthetic,
                        "tags": list(document.spec.tags),
                        "strategy": strategy,
                        **_structure_metadata(block),
                        **extra_metadata,
                    },
                )
            )
    if len(chunks) > 10_000:
        raise ChunkingError("document exceeds the 10,000-chunk limit")
    return chunks


def chunk_documents(
    documents: Iterable[LoadedDocument],
    *,
    strategy: str = "recursive",
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
) -> List[Chunk]:
    chunks: List[Chunk] = []
    for document in documents:
        chunks.extend(
            chunk_document(
                document,
                strategy=strategy,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
            )
        )
    if len(chunks) > 10_000:
        raise ChunkingError("corpus exceeds the 10,000-chunk limit")
    return chunks
