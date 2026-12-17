"""Correctness tests for document-level fixed-size chunking."""

from __future__ import annotations

import math
from pathlib import Path
from typing import List, Sequence

import pytest

from support_agent.rag.chunking import ChunkingError, chunk_document
from support_agent.rag.loaders import load_document
from support_agent.rag.manifest import load_manifest
from support_agent.rag.models import DocumentSpec, LoadedDocument, TextBlock

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "corpus" / "manifest.yaml"


def _loaded(
    blocks: Sequence[TextBlock],
    *,
    document_id: str = "doc-test",
    source_type: str = "markdown",
) -> LoadedDocument:
    spec = DocumentSpec(
        id=document_id,
        title="Fixed chunking test document",
        source="test.md",
        source_type=source_type,
        version="1.0",
        tenant_id="demo",
        acl_tags=("employee",),
    )
    return LoadedDocument(spec=spec, blocks=tuple(blocks), checksum="0" * 64)


def _sizes(chunks: Sequence) -> List[int]:
    return [len(chunk.content) for chunk in chunks]


def test_fixed_chunks_have_exact_configured_size() -> None:
    text = "x" * 1000
    chunks = chunk_document(
        _loaded([TextBlock(text=text)]),
        strategy="fixed",
        chunk_size=300,
        chunk_overlap=0,
    )

    assert _sizes(chunks) == [300, 300, 300, 100]
    assert [chunk.ordinal for chunk in chunks] == [1, 2, 3, 4]
    assert all(chunk.strategy == "fixed" for chunk in chunks)
    assert "".join(chunk.content for chunk in chunks) == text


def test_fixed_spans_page_boundaries_instead_of_capping_per_page() -> None:
    # Mirrors a PDF: several blocks with different lengths. A per-block splitter
    # used to cap every page at its own length.
    blocks = [
        TextBlock(text="a" * 58, page=1),
        TextBlock(text="b" * 1343, page=2),
        TextBlock(text="c" * 1207, page=3),
        TextBlock(text="d" * 922, page=4),
    ]
    total = sum(len(block.text) for block in blocks) + 2 * (len(blocks) - 1)
    chunks = chunk_document(
        _loaded(blocks), strategy="fixed", chunk_size=400, chunk_overlap=0
    )

    assert len(chunks) == math.ceil(total / 400)
    assert max(_sizes(chunks)) == 400
    # Every window except the final remainder is essentially full; trimming
    # only removes at most two normalized whitespace characters per edge.
    assert all(size >= 396 for size in _sizes(chunks)[:-1])
    assert _sizes(chunks)[-1] <= 400
    # At least one chunk crosses a page boundary.
    assert any(
        (chunk.metadata.get("page_end") or 0)
        > (chunk.metadata.get("page_start") or 0)
        for chunk in chunks
    )
    assert [chunk.page for chunk in chunks] == sorted(
        chunk.page for chunk in chunks
    )


def test_fixed_final_partial_chunk_is_kept() -> None:
    text = "".join(chr(ord("a") + index % 26) for index in range(250))
    chunks = chunk_document(
        _loaded([TextBlock(text=text)]),
        strategy="fixed",
        chunk_size=100,
        chunk_overlap=0,
    )

    assert _sizes(chunks) == [100, 100, 50]
    assert chunks[-1].content == text[200:250]


def test_fixed_zero_overlap_partitions_the_text() -> None:
    text = "".join(str(index % 10) for index in range(95))
    chunks = chunk_document(
        _loaded([TextBlock(text=text)]),
        strategy="fixed",
        chunk_size=40,
        chunk_overlap=0,
    )

    assert _sizes(chunks) == [40, 40, 15]
    assert "".join(chunk.content for chunk in chunks) == text
    assert [chunk.metadata["overlap_with_previous"] for chunk in chunks] == [
        0,
        0,
        0,
    ]
    assert [chunk.metadata["char_start"] for chunk in chunks] == [0, 40, 80]


def test_fixed_nonzero_overlap_shares_exact_boundaries() -> None:
    text = "0123456789" * 20  # 200 characters, no whitespace
    chunks = chunk_document(
        _loaded([TextBlock(text=text)]),
        strategy="fixed",
        chunk_size=50,
        chunk_overlap=10,
    )

    assert _sizes(chunks) == [50, 50, 50, 50, 40]
    assert [chunk.metadata["overlap_with_previous"] for chunk in chunks] == [
        0,
        10,
        10,
        10,
        10,
    ]
    assert [chunk.metadata["char_start"] for chunk in chunks] == [
        0,
        40,
        80,
        120,
        160,
    ]
    for previous, current in zip(chunks, chunks[1:]):
        overlap = current.metadata["overlap_with_previous"]
        assert previous.content[-overlap:] == current.content[:overlap]


def test_fixed_large_overlap_skips_fully_contained_tail() -> None:
    text = "y" * 100
    chunks = chunk_document(
        _loaded([TextBlock(text=text)]),
        strategy="fixed",
        chunk_size=50,
        chunk_overlap=49,
    )

    # A tail window fully contained in its predecessor would only duplicate a
    # tiny suffix, so it is dropped rather than emitted as a 1-char chunk.
    assert len(chunks) == 51
    assert _sizes(chunks)[-1] == 50
    for previous, current in zip(chunks, chunks[1:]):
        assert current.metadata["char_end"] > previous.metadata["char_end"]
        assert (
            current.metadata["overlap_with_previous"]
            <= previous.metadata["char_end"] - current.metadata["char_start"]
        )


def test_fixed_short_document_is_one_chunk() -> None:
    chunks = chunk_document(
        _loaded([TextBlock(text="short doc")]),
        strategy="fixed",
        chunk_size=500,
        chunk_overlap=50,
    )

    assert _sizes(chunks) == [len("short doc")]
    assert chunks[0].content == "short doc"


def test_fixed_empty_document_produces_no_chunks() -> None:
    assert (
        chunk_document(_loaded([]), strategy="fixed", chunk_size=100) == []
    )
    assert (
        chunk_document(
            _loaded([TextBlock(text="   \n\n  ")]),
            strategy="fixed",
            chunk_size=100,
        )
        == []
    )


def test_fixed_preserves_page_and_section_metadata() -> None:
    blocks = [
        TextBlock(text="alpha " * 100, page=1, section="Alpha > Start"),
        TextBlock(text="beta " * 100, page=2, section="Beta > Continue"),
    ]
    joined = "\n\n".join(block.text for block in blocks)
    chunks = chunk_document(
        _loaded(blocks), strategy="fixed", chunk_size=300, chunk_overlap=50
    )

    assert any(
        (chunk.metadata.get("page_end") or 0)
        > (chunk.metadata.get("page_start") or 0)
        for chunk in chunks
    )
    for chunk in chunks:
        metadata = chunk.metadata
        assert chunk.page == metadata["page_start"]
        assert metadata["page_start"] <= metadata["page_end"]
        assert metadata["pages"] == sorted(set(metadata["pages"]))
        assert chunk.page in metadata["pages"]
        assert metadata["section_start"]
        assert metadata["section_end"]
        assert joined[metadata["char_start"] : metadata["char_end"]] == chunk.content
        assert chunk.document_id == "doc-test"
        assert chunk.metadata["source"] == "test.md"
        assert chunk.metadata["strategy"] == "fixed"


def test_fixed_handles_unicode_and_special_characters() -> None:
    text = ("Ünïcode✅🚀e\u0301" * 40).rstrip()
    chunks = chunk_document(
        _loaded([TextBlock(text=text)]),
        strategy="fixed",
        chunk_size=64,
        chunk_overlap=0,
    )

    assert "".join(chunk.content for chunk in chunks) == text
    for chunk in chunks:
        assert isinstance(chunk.content, str)
        assert len(chunk.content) <= 64
        assert chunk.token_estimate >= 1
        assert text[
            chunk.metadata["char_start"] : chunk.metadata["char_end"]
        ] == chunk.content


def test_fixed_rejects_invalid_sizes_and_overlap() -> None:
    document = _loaded([TextBlock(text="content")])

    with pytest.raises(ChunkingError, match="positive"):
        chunk_document(document, strategy="fixed", chunk_size=0)
    with pytest.raises(ChunkingError, match="smaller than chunk_size"):
        chunk_document(document, strategy="fixed", chunk_size=100, chunk_overlap=100)
    with pytest.raises(ChunkingError, match=">= 0"):
        chunk_document(document, strategy="fixed", chunk_size=100, chunk_overlap=-1)


def test_fixed_is_deterministic() -> None:
    document = _loaded([TextBlock(text="deterministic " * 60, page=1)])

    first = chunk_document(
        document, strategy="fixed", chunk_size=120, chunk_overlap=20
    )
    second = chunk_document(
        document, strategy="fixed", chunk_size=120, chunk_overlap=20
    )

    assert [chunk.chunk_id for chunk in first] == [
        chunk.chunk_id for chunk in second
    ]
    assert len({chunk.chunk_id for chunk in first}) == len(first)


def _vpn_pdf() -> LoadedDocument:
    manifest = load_manifest(MANIFEST_PATH)
    spec = manifest.document("doc-vpn-user-guide")
    assert spec is not None
    return load_document(spec)


def test_fixed_on_the_real_vpn_pdf_respects_size_and_pages() -> None:
    loaded = _vpn_pdf()
    joined_length = sum(len(block.text) for block in loaded.blocks) + 2 * (
        len(loaded.blocks) - 1
    )
    chunks = chunk_document(
        loaded, strategy="fixed", chunk_size=1200, chunk_overlap=0
    )
    sizes = _sizes(chunks)

    assert len(chunks) == math.ceil(joined_length / 1200)
    assert max(sizes) == 1200
    assert sizes[-1] <= 1200
    # Non-final windows are full-sized modulo trimmed edge whitespace.
    assert min(sizes[:-1]) >= 1196
    page_numbers = {block.page for block in loaded.blocks}
    for chunk in chunks:
        assert chunk.page in page_numbers
        assert chunk.metadata["page_start"] <= chunk.metadata["page_end"]
        assert chunk.metadata["pages"]
        assert chunk.metadata["pages"] == sorted(set(chunk.metadata["pages"]))
        assert chunk.page == chunk.metadata["page_start"]
    assert [chunk.page for chunk in chunks] == sorted(chunk.page for chunk in chunks)


def test_fixed_vpn_pdf_overlap_is_actually_shared() -> None:
    loaded = _vpn_pdf()
    chunks = chunk_document(
        loaded, strategy="fixed", chunk_size=1200, chunk_overlap=200
    )

    overlaps = [chunk.metadata["overlap_with_previous"] for chunk in chunks]
    assert overlaps[0] == 0
    assert max(overlaps) == 200
    assert sum(1 for value in overlaps if value > 0) > 1
    for previous, current in zip(chunks, chunks[1:]):
        overlap = current.metadata["overlap_with_previous"]
        assert overlap <= 200
        if overlap:
            assert previous.content[-overlap:] == current.content[:overlap]


def test_fixed_page_aware_policy_preserves_block_boundaries() -> None:
    blocks = [
        TextBlock(text="a" * 58, page=1, section="Page one"),
        TextBlock(text="b" * 1343, page=2, section="Page two"),
    ]
    continuous = chunk_document(
        _loaded(blocks), strategy="fixed", chunk_size=400, chunk_overlap=0
    )
    page_aware = chunk_document(
        _loaded(blocks),
        strategy="fixed",
        chunk_size=400,
        chunk_overlap=0,
        boundary_policy="page_aware",
    )

    # Continuous mode fills the first window across the page boundary.
    assert _sizes(continuous)[0] == 400
    # Page-aware mode keeps the short first page short, by design.
    assert _sizes(page_aware)[0] == 58
    assert all(
        chunk.metadata["boundary_policy"] == "page_aware"
        for chunk in page_aware
    )
    assert {chunk.metadata["block_index"] for chunk in page_aware} == {1, 2}
    assert page_aware[0].page == 1
    assert page_aware[-1].page == 2
    assert max(_sizes(page_aware)) == 400
    assert [chunk.page for chunk in page_aware] == sorted(
        chunk.page for chunk in page_aware
    )
    # Non-fixed strategies ignore the policy and stay block-scoped.
    recursive = chunk_document(
        _loaded(blocks), strategy="recursive", chunk_size=400, chunk_overlap=0
    )
    recursive_aware = chunk_document(
        _loaded(blocks),
        strategy="recursive",
        chunk_size=400,
        chunk_overlap=0,
        boundary_policy="page_aware",
    )
    assert [chunk.chunk_id for chunk in recursive] == [
        chunk.chunk_id for chunk in recursive_aware
    ]


def test_fixed_page_aware_overlap_stays_within_a_block() -> None:
    text = "0123456789" * 25  # 250 characters, no whitespace
    chunks = chunk_document(
        _loaded([TextBlock(text=text, page=1)]),
        strategy="fixed",
        chunk_size=100,
        chunk_overlap=20,
        boundary_policy="page_aware",
    )

    assert _sizes(chunks) == [100, 100, 90]
    assert [chunk.metadata["overlap_with_previous"] for chunk in chunks] == [
        0,
        20,
        20,
    ]
    for previous, current in zip(chunks, chunks[1:]):
        overlap = current.metadata["overlap_with_previous"]
        assert previous.content[-overlap:] == current.content[:overlap]


def test_fixed_rejects_unknown_boundary_policy() -> None:
    with pytest.raises(ChunkingError, match="boundary_policy"):
        chunk_document(
            _loaded([TextBlock(text="content")]),
            strategy="fixed",
            boundary_policy="magic",
        )


def test_fixed_handles_a_large_document() -> None:
    text = "large document content " * 7000  # ~154k characters
    chunks = chunk_document(
        _loaded([TextBlock(text=text)]),
        strategy="fixed",
        chunk_size=400,
        chunk_overlap=40,
    )

    assert len(chunks) > 300
    assert all(len(chunk.content) <= 400 for chunk in chunks)
    assert max(
        chunk.metadata["overlap_with_previous"] for chunk in chunks
    ) <= 40
    assert chunks[-1].metadata["char_end"] <= len(text)
