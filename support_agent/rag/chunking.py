"""Deterministic chunking strategies for the M4 corpus."""

from __future__ import annotations

import hashlib
import math
import os
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from langchain_text_splitters import RecursiveCharacterTextSplitter

from . import embeddings as embedding_adapters
from .embeddings import EmbeddingError, validate_embedding_vector
from .models import Chunk, LoadedDocument, TextBlock
from .settings import (
    DEFAULT_MAX_DOCUMENT_CHARS,
    DEFAULT_MAX_DOCUMENT_CHUNKS,
    DEFAULT_MAX_DOCUMENT_PAGES,
    RagSettings,
)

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
_SEMANTIC_STRATEGIES = {"semantic", "semantic_embedding"}
_SEMANTIC_FALLBACK_DIMENSIONS = 64
_SEMANTIC_SIMILARITY_FLOOR = 0.12


class ChunkingError(ValueError):
    """Raised for an unsupported or unsafe chunking request."""


def _positive_document_limit(value: Any, name: str) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ChunkingError(f"{name} must be a positive integer") from exc
    if number <= 0:
        raise ChunkingError(f"{name} must be a positive integer")
    return number


def _resolve_document_limits(
    settings: Optional[RagSettings],
    *,
    max_document_chars: Any = None,
    max_document_pages: Any = None,
    max_document_chunks: Any = None,
    max_chunks: Any = None,
) -> Tuple[int, int, int]:
    """Resolve configurable document-size limits for chunking.

    Precedence is explicit argument, explicit ``RagSettings`` object, then
    environment variables ``RAG_MAX_DOCUMENT_CHARS`` / ``RAG_MAX_DOCUMENT_PAGES``
    / ``RAG_MAX_DOCUMENT_CHUNKS``, then the safe defaults.
    """

    def choose(
        argument: Any,
        attribute: str,
        env_name: str,
        default: int,
    ) -> int:
        if argument is not None:
            return _positive_document_limit(argument, attribute)
        if settings is not None:
            return _positive_document_limit(
                getattr(settings, attribute), attribute
            )
        raw = os.getenv(env_name)
        if raw is not None and raw.strip() != "":
            return _positive_document_limit(raw, attribute)
        return default

    chunk_argument = (
        max_document_chunks if max_document_chunks is not None else max_chunks
    )
    return (
        choose(
            max_document_chars,
            "max_document_chars",
            "RAG_MAX_DOCUMENT_CHARS",
            DEFAULT_MAX_DOCUMENT_CHARS,
        ),
        choose(
            max_document_pages,
            "max_document_pages",
            "RAG_MAX_DOCUMENT_PAGES",
            DEFAULT_MAX_DOCUMENT_PAGES,
        ),
        choose(
            chunk_argument,
            "max_document_chunks",
            "RAG_MAX_DOCUMENT_CHUNKS",
            DEFAULT_MAX_DOCUMENT_CHUNKS,
        ),
    )


def _validate_document_size(
    document: LoadedDocument,
    *,
    max_document_chars: int,
    max_document_pages: int,
) -> None:
    blocks = list(document.blocks)
    total_chars = sum(len(str(block.text or "")) for block in blocks)
    if total_chars > max_document_chars:
        raise ChunkingError(
            f"document exceeds the {max_document_chars:,}-character limit "
            f"({total_chars:,} characters)"
        )
    if len(blocks) > max_document_pages:
        raise ChunkingError(
            f"document exceeds the {max_document_pages:,}-page limit "
            f"({len(blocks):,} blocks/pages)"
        )


def _chunk_limit_message(max_chunks: int) -> str:
    return f"document exceeds the {max_chunks:,}-chunk limit"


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
    document: LoadedDocument,
    *,
    size: int,
    overlap: int,
    max_chunks: int = DEFAULT_MAX_DOCUMENT_CHUNKS,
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
        if len(chunks) > max_chunks:
            raise ChunkingError(_chunk_limit_message(max_chunks))
    if len(chunks) > max_chunks:
        raise ChunkingError(_chunk_limit_message(max_chunks))
    return chunks


def _fixed_page_aware_chunks(
    document: LoadedDocument,
    *,
    size: int,
    overlap: int,
    max_chunks: int = DEFAULT_MAX_DOCUMENT_CHUNKS,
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
        if len(chunks) > max_chunks:
            raise ChunkingError(_chunk_limit_message(max_chunks))
    if len(chunks) > max_chunks:
        raise ChunkingError(_chunk_limit_message(max_chunks))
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


def _semantic_provider_label(provider: Any) -> Tuple[str, str]:
    model = str(getattr(provider, "model", "") or type(provider).__name__)
    nested = getattr(provider, "provider", None)
    provider_name: Any = nested
    if not isinstance(provider_name, str) or not provider_name.strip():
        provider_name = getattr(nested, "provider", "") if nested is not None else ""
    provider_name = str(
        provider_name
        or getattr(provider, "model", "")
        or type(provider).__name__
    )
    return provider_name, model


def _ensure_embedding_capability(provider: Any) -> None:
    if not (
        callable(getattr(provider, "embed_documents", None))
        or callable(getattr(provider, "embed_query", None))
    ):
        raise ChunkingError(
            "semantic chunking requires an embedding provider with "
            "embed_documents() or embed_query()"
        )


def _offline_semantic_provider() -> Any:
    """Deterministic offline provider used only as an explicit fallback."""

    return embedding_adapters.build_embedding_provider(
        RagSettings(
            embedding_provider="fake",
            embedding_dim=_SEMANTIC_FALLBACK_DIMENSIONS,
        )
    )


def _resolve_semantic_provider(
    explicit: Any = None,
    *,
    settings: Optional[RagSettings] = None,
) -> Tuple[Any, bool, str]:
    """Resolve the embedding provider used for semantic chunk boundaries.

    An explicit provider (injected by ingestion, Studio, or a caller) is always
    used and any failure is surfaced as :class:`ChunkingError`; there is no
    silent fallback for an injected provider. Without an explicit provider, the
    configured ``RagSettings`` provider is used when one is explicitly selected
    (``EMBEDDING_PROVIDER`` or an explicit ``settings`` argument). Legacy calls
    with no provider configuration fall back to the deterministic offline
    probe, and the fallback is recorded in chunk metadata.
    """

    if explicit is not None:
        _ensure_embedding_capability(explicit)
        return explicit, False, ""

    selected = settings if settings is not None else RagSettings.from_env()
    explicitly_selected = settings is not None or bool(
        (os.getenv("EMBEDDING_PROVIDER") or "").strip()
    )
    if not explicitly_selected and selected.embedding_provider == "gemini":
        provider = _offline_semantic_provider()
        return (
            provider,
            True,
            "No embedding provider was supplied and EMBEDDING_PROVIDER is "
            "not explicitly configured; using the deterministic offline "
            "fake-hash probe for semantic chunking.",
        )
    try:
        provider = embedding_adapters.build_embedding_provider(selected)
    except Exception as exc:
        if not explicitly_selected:
            provider = _offline_semantic_provider()
            return (
                provider,
                True,
                "The default embedding provider is unavailable "
                f"({type(exc).__name__}); using the deterministic offline "
                "fake-hash probe for semantic chunking.",
            )
        raise ChunkingError(
            "semantic chunking embedding provider is unavailable "
            f"({type(exc).__name__})"
        ) from exc
    _ensure_embedding_capability(provider)
    return provider, False, ""


def _semantic_metadata(
    provider: Any,
    *,
    fallback_used: bool,
    fallback_reason: str,
    threshold: float,
) -> Dict[str, Any]:
    provider_name, model = _semantic_provider_label(provider)
    return {
        "semantic_embedding_provider": provider_name,
        "semantic_embedding_model": model,
        "semantic_fallback_used": bool(fallback_used),
        "semantic_fallback_reason": fallback_reason,
        "semantic_similarity_floor": float(threshold),
    }


def _semantic_sentence_vectors(
    provider: Any, sentences: Sequence[str]
) -> List[List[float]]:
    try:
        embed_documents = getattr(provider, "embed_documents", None)
        if callable(embed_documents):
            raw_vectors = embed_documents(list(sentences))
            if not isinstance(raw_vectors, (list, tuple)):
                raise ChunkingError(
                    "semantic chunking embedding provider returned malformed vectors"
                )
            vectors = list(raw_vectors)
        else:
            embed_query = getattr(provider, "embed_query", None)
            if not callable(embed_query):
                raise ChunkingError(
                    "semantic chunking requires an embedding provider with "
                    "embed_documents() or embed_query()"
                )
            vectors = [embed_query(sentence) for sentence in sentences]
    except ChunkingError:
        raise
    except Exception as exc:
        raise ChunkingError(
            "semantic chunking embedding provider failed "
            f"({type(exc).__name__})"
        ) from exc
    if len(vectors) != len(sentences):
        raise ChunkingError(
            "semantic chunking embedding provider returned an unexpected "
            "number of vectors"
        )
    validated: List[List[float]] = []
    for vector in vectors:
        try:
            validated.append(
                validate_embedding_vector(
                    vector, provider="Semantic embedding provider"
                )
            )
        except EmbeddingError as exc:
            raise ChunkingError(
                "semantic chunking embedding provider returned invalid "
                f"vectors: {exc}"
            ) from exc
    return validated


def _semantic_split_with_provider(
    text: str,
    size: int,
    *,
    provider: Any,
    threshold: float = _SEMANTIC_SIMILARITY_FLOOR,
) -> List[str]:
    sentences = [
        part.strip()
        for part in SENTENCE_PATTERN.split(text)
        if part.strip()
    ]
    if not sentences:
        return []
    if len(sentences) == 1:
        return _fixed_split(sentences[0], size)
    vectors = _semantic_sentence_vectors(provider, sentences)
    groups: List[List[str]] = [[sentences[0]]]
    previous_vector = vectors[0]
    current_length = len(sentences[0])
    for index in range(1, len(sentences)):
        sentence = sentences[index]
        similarity = _cosine(previous_vector, vectors[index])
        would_overflow = current_length + 1 + len(sentence) > size
        if would_overflow or similarity < threshold:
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


def _semantic_embedding_split(
    text: str,
    size: int,
    *,
    embedder: Any = None,
    settings: Optional[RagSettings] = None,
    threshold: float = _SEMANTIC_SIMILARITY_FLOOR,
) -> Tuple[List[str], Dict[str, Any]]:
    """Split text at embedding-based sentence boundaries.

    Shared by the ``semantic`` and ``semantic_embedding`` strategies. Returns
    the pieces plus metadata identifying the provider/model and whether an
    explicit offline fallback was used.
    """

    provider, fallback_used, fallback_reason = _resolve_semantic_provider(
        embedder, settings=settings
    )
    metadata = _semantic_metadata(
        provider,
        fallback_used=fallback_used,
        fallback_reason=fallback_reason,
        threshold=threshold,
    )
    return (
        _semantic_split_with_provider(
            text, size, provider=provider, threshold=threshold
        ),
        metadata,
    )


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
    embedder: Any = None,
    embeddings: Any = None,
    embedding_provider: Any = None,
    embedding_function: Any = None,
    settings: Optional[RagSettings] = None,
    semantic_threshold: Optional[float] = None,
    max_document_chars: int | None = None,
    max_document_pages: int | None = None,
    max_document_chunks: int | None = None,
    max_chunks: int | None = None,
) -> List[Chunk]:
    if strategy not in DEFAULT_SIZES:
        raise ChunkingError(f"unknown chunking strategy: {strategy}")

    (
        max_chars_limit,
        max_pages_limit,
        max_chunks_limit,
    ) = _resolve_document_limits(
        settings,
        max_document_chars=max_document_chars,
        max_document_pages=max_document_pages,
        max_document_chunks=max_document_chunks,
        max_chunks=max_chunks,
    )
    _validate_document_size(
        document,
        max_document_chars=max_chars_limit,
        max_document_pages=max_pages_limit,
    )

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
    try:
        threshold = (
            _SEMANTIC_SIMILARITY_FLOOR
            if semantic_threshold is None
            else float(semantic_threshold)
        )
    except (TypeError, ValueError) as exc:
        raise ChunkingError("semantic_threshold must be a finite number") from exc
    if strategy in _SEMANTIC_STRATEGIES and not math.isfinite(threshold):
        raise ChunkingError("semantic_threshold must be a finite number")

    if strategy == "fixed":
        # Fixed windows are document-level by default so page/section
        # boundaries do not cap the configured size. Page-aware mode is an
        # explicit opt-in that preserves block boundaries.
        if boundary_policy == "page_aware":
            return _fixed_page_aware_chunks(
                document,
                size=size,
                overlap=overlap,
                max_chunks=max_chunks_limit,
            )
        return _fixed_document_chunks(
            document,
            size=size,
            overlap=overlap,
            max_chunks=max_chunks_limit,
        )

    explicit_embedder = embedder
    if explicit_embedder is None:
        explicit_embedder = embedding_provider
    if explicit_embedder is None:
        explicit_embedder = embeddings
    if explicit_embedder is None:
        explicit_embedder = embedding_function

    blocks = list(document.blocks)
    if strategy == "heading":
        blocks = _segments_for_heading(blocks)

    semantic_ready = False
    semantic_provider: Any = None
    semantic_metadata: Dict[str, Any] = {}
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
        elif strategy in _SEMANTIC_STRATEGIES:
            if not str(block.text or "").strip():
                pieces = []
            else:
                if not semantic_ready:
                    semantic_provider, fallback_used, fallback_reason = (
                        _resolve_semantic_provider(
                            explicit_embedder, settings=settings
                        )
                    )
                    semantic_metadata = _semantic_metadata(
                        semantic_provider,
                        fallback_used=fallback_used,
                        fallback_reason=fallback_reason,
                        threshold=threshold,
                    )
                    semantic_ready = True
                pieces = _semantic_split_with_provider(
                    block.text,
                    size,
                    provider=semantic_provider,
                    threshold=threshold,
                )
                extra_metadata = dict(semantic_metadata)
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
    if len(chunks) > max_chunks_limit:
        raise ChunkingError(_chunk_limit_message(max_chunks_limit))
    return chunks


def chunk_documents(
    documents: Iterable[LoadedDocument],
    *,
    strategy: str = "recursive",
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
    embedder: Any = None,
    embeddings: Any = None,
    embedding_provider: Any = None,
    embedding_function: Any = None,
    settings: Optional[RagSettings] = None,
    semantic_threshold: Optional[float] = None,
    max_document_chars: int | None = None,
    max_document_pages: int | None = None,
    max_document_chunks: int | None = None,
    max_chunks: int | None = None,
    max_total_chunks: int | None = None,
) -> List[Chunk]:
    chunks: List[Chunk] = []
    for document in documents:
        chunks.extend(
            chunk_document(
                document,
                strategy=strategy,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
                embedder=embedder,
                embeddings=embeddings,
                embedding_provider=embedding_provider,
                embedding_function=embedding_function,
                settings=settings,
                semantic_threshold=semantic_threshold,
                max_document_chars=max_document_chars,
                max_document_pages=max_document_pages,
                max_document_chunks=max_document_chunks,
                max_chunks=max_chunks,
            )
        )
    total_limit = (
        DEFAULT_MAX_DOCUMENT_CHUNKS
        if max_total_chunks is None
        else _positive_document_limit(max_total_chunks, "max_total_chunks")
    )
    if len(chunks) > total_limit:
        raise ChunkingError(
            f"corpus exceeds the {total_limit:,}-chunk limit"
        )
    return chunks
