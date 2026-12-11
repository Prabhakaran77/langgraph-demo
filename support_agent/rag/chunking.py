"""Deterministic chunking strategies for the M4 corpus."""

from __future__ import annotations

import hashlib
import re
from typing import Iterable, List, Sequence, Tuple

from langchain_text_splitters import RecursiveCharacterTextSplitter

from .models import Chunk, LoadedDocument, TextBlock

DEFAULT_SIZES = {
    "fixed": (1200, 0),
    "recursive": (1600, 200),
    "heading": (1800, 0),
    "sentence": (1800, 0),
}
SENTENCE_PATTERN = re.compile(r"(?<=[.!?])\s+")


class ChunkingError(ValueError):
    """Raised for an unsupported or unsafe chunking request."""


def _segment_key(block: TextBlock) -> Tuple[str, int | None]:
    return block.section, block.page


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


def _fixed_split(text: str, size: int) -> List[str]:
    return [text[start : start + size] for start in range(0, len(text), size)]


def _recursive_split(text: str, size: int, overlap: int) -> List[str]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=size,
        chunk_overlap=overlap,
        separators=["\n\n", "\n", ". ", " ", ""],
        keep_separator=True,
    )
    return [part for part in splitter.split_text(text) if part.strip()]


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
            merged[-1] = TextBlock(
                text=f"{previous.text}\n\n{block.text}",
                page=previous.page,
                section=previous.section,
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
) -> List[Chunk]:
    if strategy not in DEFAULT_SIZES:
        if strategy == "semantic":
            raise ChunkingError(
                "semantic chunking is not implemented in M4; use fixed, "
                "recursive, heading, or sentence and record the limitation"
            )
        raise ChunkingError(f"unknown chunking strategy: {strategy}")

    default_size, default_overlap = DEFAULT_SIZES[strategy]
    size = int(chunk_size or default_size)
    overlap = int(
        default_overlap if chunk_overlap is None else chunk_overlap
    )
    if size <= 0:
        raise ChunkingError("chunk_size must be positive")
    if overlap < 0 or overlap >= size:
        raise ChunkingError("chunk_overlap must be >= 0 and smaller than chunk_size")

    blocks = list(document.blocks)
    if strategy == "heading":
        blocks = _segments_for_heading(blocks)

    chunks: List[Chunk] = []
    ordinal = 0
    for block in blocks:
        if strategy == "fixed":
            pieces = _fixed_split(block.text, size)
        elif strategy == "recursive" or strategy == "heading":
            pieces = _recursive_split(block.text, size, overlap)
        else:
            pieces = _sentence_split(block.text, size)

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
