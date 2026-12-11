"""Citation construction and LLM-facing context formatting."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Sequence

from .models import RetrievalHit

MAX_CITATIONS = 8
SNIPPET_CHARS = 240


def citation_key(citation: Dict[str, Any]) -> str:
    chunk_id = str(citation.get("chunk_id") or "")
    if chunk_id:
        return f"chunk:{chunk_id}"
    return "doc:{document_id}|page:{page}|section:{section}".format(
        document_id=citation.get("document_id") or "",
        page=citation.get("page") or "",
        section=citation.get("section") or "",
    )


def build_citations(
    hits: Sequence[RetrievalHit],
    *,
    limit: int = MAX_CITATIONS,
    snippet_chars: int = SNIPPET_CHARS,
) -> List[Dict[str, Any]]:
    citations: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for hit in hits:
        citation = hit.citation(snippet_chars=snippet_chars)
        key = citation_key(citation)
        if key in seen:
            continue
        seen.add(key)
        citations.append(citation)
        if len(citations) >= limit:
            break
    return citations


def format_context(hits: Sequence[RetrievalHit]) -> str:
    if not hits:
        return "No relevant internal documentation was found."
    sections: List[str] = []
    for index, hit in enumerate(hits, start=1):
        location = [hit.section, f"p. {hit.page}" if hit.page else ""]
        location_text = " · ".join(part for part in location if part)
        header = f"[S{index}] {hit.title}"
        if location_text:
            header += f" — {location_text}"
        sections.append(f"{header}\n{hit.content.strip()}")
    return "\n\n".join(sections)


def retrieval_summary(
    hits: Iterable[RetrievalHit],
    *,
    backend: str,
    k: int,
    latency_ms: float,
) -> Dict[str, Any]:
    hit_list = list(hits)
    return {
        "backend": backend,
        "k": int(k),
        "latency_ms": round(float(latency_ms), 2),
        "hit_count": len(hit_list),
        "zero_hit": len(hit_list) == 0,
        "top_score": (
            round(float(hit_list[0].score), 4)
            if hit_list and hit_list[0].score is not None
            else None
        ),
    }
