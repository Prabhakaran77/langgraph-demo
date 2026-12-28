"""Offline advanced-RAG building blocks.

The module implements the retrieval techniques that do not require a paid
provider: BM25, hybrid fusion, reranking, query rewriting/decomposition,
sentence-window expansion, auto-merging, parent-context expansion, context
compression, a lightweight knowledge graph, a context cache (CAG), and an
agentic retrieval router.

Every stage only receives :class:`RetrievalHit` objects that have already passed
the M4 authorization boundary.  Each stage re-checks tenant/ACL access before a
hit is returned, so a bug in one transformation cannot bypass P0-2.
"""

from __future__ import annotations

import math
import re
from collections import Counter, OrderedDict
from dataclasses import dataclass, replace
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .access import (
    RETRIEVAL_POLICY_VERSION,
    RetrievalAccess,
    authorize_document,
    ensure_k,
    ensure_query,
    ensure_retrieval_access,
)
from .models import RetrievalHit, RetrievalResult
from .retrieval import SearchRetriever

_WORD = re.compile(r"[a-z0-9][a-z0-9_-]{1,}", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "that",
    "this",
    "from",
    "into",
    "your",
    "you",
    "are",
    "was",
    "were",
    "has",
    "have",
    "had",
    "not",
    "but",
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
    "a",
    "an",
    "is",
    "it",
    "of",
    "to",
    "in",
    "on",
    "or",
    "my",
    "me",
    "i",
    "we",
    "our",
}
_SYNONYMS = {
    "vpn": ("vpn", "virtual", "private", "network", "tunnel"),
    "wifi": ("wifi", "wireless", "network"),
    "password": ("password", "credential", "login"),
    "login": ("login", "signin", "credential"),
    "install": ("install", "setup", "configure"),
    "error": ("error", "failure", "issue", "problem"),
    "slow": ("slow", "latency", "performance"),
}
_FOLLOW_UP = {"it", "its", "that", "this", "they", "them", "those", "there"}


def tokenize(text: str) -> List[str]:
    """Return deterministic lowercase content tokens."""

    return [
        token.casefold()
        for token in _WORD.findall(str(text or ""))
        if token.casefold() not in _STOPWORDS and len(token) > 1
    ]


def _authorized(hit: RetrievalHit, access: RetrievalAccess) -> bool:
    document_access = getattr(hit, "document_access", None)
    if document_access is None:
        return False
    try:
        return authorize_document(document_access, access).allowed
    except Exception:
        return False


def _dedupe(hits: Iterable[RetrievalHit]) -> List[RetrievalHit]:
    seen: set[str] = set()
    result: List[RetrievalHit] = []
    for hit in hits:
        key = hit.chunk_id or f"{hit.document_id}|{hit.page}|{hit.section}"
        if key in seen:
            continue
        seen.add(key)
        result.append(hit)
    return result


def _renumber(hits: Iterable[RetrievalHit]) -> Tuple[RetrievalHit, ...]:
    return tuple(replace(hit, rank=index) for index, hit in enumerate(hits, 1))


# ---------------------------------------------------------------------------
# BM25 and hybrid retrieval
# ---------------------------------------------------------------------------


@dataclass
class BM25Index:
    """In-memory BM25 over an authorized offline corpus."""

    documents: Sequence[RetrievalHit]
    k1: float = 1.5
    b: float = 0.75

    def __post_init__(self) -> None:
        self._tokens: List[List[str]] = [tokenize(hit.content) for hit in self.documents]
        self._lengths = [len(tokens) for tokens in self._tokens]
        self._avg_length = (
            sum(self._lengths) / len(self._lengths) if self._lengths else 0.0
        )
        self._df: Counter[str] = Counter()
        for tokens in self._tokens:
            self._df.update(set(tokens))
        self._n = len(self.documents)

    def _idf(self, term: str) -> float:
        df = self._df.get(term, 0)
        return math.log(1.0 + (self._n - df + 0.5) / (df + 0.5))

    def score(self, query: str, index: int) -> float:
        tokens = tokenize(query)
        if not tokens or not self._lengths:
            return 0.0
        frequencies = Counter(self._tokens[index])
        length = self._lengths[index] or 1
        score = 0.0
        for term in tokens:
            tf = frequencies.get(term, 0)
            if not tf:
                continue
            denominator = tf + self.k1 * (
                1.0 - self.b + self.b * length / (self._avg_length or 1.0)
            )
            score += self._idf(term) * tf * (self.k1 + 1.0) / denominator
        return score

    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
    ) -> List[RetrievalHit]:
        access = ensure_retrieval_access(access)
        query = ensure_query(query)
        k = ensure_k(k)
        ranked: List[Tuple[float, RetrievalHit]] = []
        for index, hit in enumerate(self.documents):
            if not _authorized(hit, access):
                continue
            score = self.score(query, index)
            if score <= 0:
                continue
            ranked.append((score, hit))
        ranked.sort(key=lambda item: item[0], reverse=True)
        return [
            replace(
                hit,
                score=round(min(1.0, score / (score + 1.0)), 4),
                rank=rank,
                backend="bm25",
            )
            for rank, (score, hit) in enumerate(ranked[:k], start=1)
        ]


def reciprocal_rank_fusion(
    vector_hits: Sequence[RetrievalHit],
    keyword_hits: Sequence[RetrievalHit],
    *,
    access: RetrievalAccess,
    k: int = 4,
    rank_constant: int = 60,
) -> List[RetrievalHit]:
    """Fuse two ranked lists with reciprocal-rank fusion (RRF)."""

    access = ensure_retrieval_access(access)
    k = ensure_k(k)
    scores: Dict[str, float] = {}
    by_key: Dict[str, RetrievalHit] = {}
    for hits, weight in ((vector_hits, 1.0), (keyword_hits, 1.0)):
        for position, hit in enumerate(hits, start=1):
            if not _authorized(hit, access):
                continue
            key = hit.chunk_id or f"{hit.document_id}|{hit.page}|{hit.section}"
            scores[key] = scores.get(key, 0.0) + weight / (rank_constant + position)
            by_key.setdefault(key, hit)
    ordered = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    return [
        replace(
            by_key[key],
            score=round(min(1.0, score * 100.0), 4),
            rank=rank,
            backend="hybrid",
        )
        for rank, (key, score) in enumerate(ordered[:k], start=1)
    ]


@dataclass
class HybridRetriever:
    """Combine any :class:`SearchRetriever` with a local BM25 index."""

    base: SearchRetriever
    index: BM25Index
    candidate_multiplier: int = 3

    @property
    def backend(self) -> str:
        return "hybrid"

    @property
    def last_backend(self) -> str:
        return getattr(self, "_last_backend", "hybrid")

    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
    ) -> RetrievalResult:
        access = ensure_retrieval_access(access)
        query = ensure_query(query)
        k = ensure_k(k)
        candidate_k = min(20, max(k, k * max(1, self.candidate_multiplier)))
        vector = self.base.search(query, access=access, k=candidate_k)
        keyword = self.index.search(query, access=access, k=candidate_k)
        fused = reciprocal_rank_fusion(
            vector.hits, keyword, access=access, k=k
        )
        self._last_backend = "hybrid"
        return RetrievalResult(
            hits=_renumber(fused),
            backend="hybrid",
            requested_k=k,
            candidate_count=vector.candidate_count + len(keyword),
            denied_count=vector.denied_count,
            policy_version=RETRIEVAL_POLICY_VERSION,
            access_fingerprint=access.fingerprint(),
            fallback_used=vector.fallback_used,
            primary_error_category=vector.primary_error_category,
        )


# ---------------------------------------------------------------------------
# Query processing and reranking
# ---------------------------------------------------------------------------


def rewrite_query(query: str) -> str:
    """Normalize filler words and expand domain synonyms deterministically."""

    query = ensure_query(query)
    tokens = tokenize(query)
    if not tokens:
        return query.strip()
    expanded: List[str] = []
    for token in tokens:
        expanded.append(token)
        for synonym in _SYNONYMS.get(token, ()):
            if synonym not in expanded:
                expanded.append(synonym)
    return " ".join(dict.fromkeys(expanded))


def decompose_query(query: str) -> List[str]:
    """Split compound questions into independently retrievable sub-queries."""

    query = ensure_query(query)
    parts = re.split(r"\b(?:and|also|plus|then)\b|[?;]", query, flags=re.IGNORECASE)
    cleaned = [part.strip(" ,.") for part in parts if len(tokenize(part)) >= 2]
    if len(cleaned) <= 1:
        return [query.strip()]
    return cleaned


def rerank_hits(
    query: str,
    hits: Sequence[RetrievalHit],
    *,
    access: RetrievalAccess,
    k: int = 4,
) -> List[RetrievalHit]:
    """Lexical cross-encoder proxy: title/section/content overlap + prior score."""

    access = ensure_retrieval_access(access)
    k = ensure_k(k)
    query_tokens = set(tokenize(query))
    if not query_tokens:
        return list(hits[:k])
    scored: List[Tuple[float, RetrievalHit]] = []
    for hit in hits:
        if not _authorized(hit, access):
            continue
        content_tokens = set(tokenize(hit.content))
        title_tokens = set(tokenize(hit.title))
        section_tokens = set(tokenize(hit.section))
        overlap = len(query_tokens & content_tokens) / len(query_tokens)
        title_overlap = len(query_tokens & title_tokens) / len(query_tokens)
        section_overlap = len(query_tokens & section_tokens) / len(query_tokens)
        prior = float(hit.score or 0.0)
        score = (
            0.45 * overlap
            + 0.25 * title_overlap
            + 0.15 * section_overlap
            + 0.15 * prior
        )
        scored.append((score, hit))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [
        replace(
            hit,
            score=round(min(1.0, score), 4),
            rank=rank,
            backend="reranked",
        )
        for rank, (score, hit) in enumerate(scored[:k], start=1)
    ]


# ---------------------------------------------------------------------------
# Context shaping
# ---------------------------------------------------------------------------


def _sentences(text: str) -> List[str]:
    return [part.strip() for part in _SENTENCE.split(str(text or "")) if part.strip()]


def compress_hits(
    query: str,
    hits: Sequence[RetrievalHit],
    *,
    access: RetrievalAccess,
    max_chars: int = 1200,
) -> List[RetrievalHit]:
    """Keep the sentences most relevant to the query, bounded by ``max_chars``."""

    access = ensure_retrieval_access(access)
    query_tokens = set(tokenize(query))
    budget = max(80, int(max_chars))
    compressed: List[RetrievalHit] = []
    for hit in hits:
        if not _authorized(hit, access):
            continue
        sentences = _sentences(hit.content)
        if not sentences:
            continue
        scored = []
        for position, sentence in enumerate(sentences):
            tokens = set(tokenize(sentence))
            overlap = len(query_tokens & tokens) / max(1, len(query_tokens))
            scored.append((overlap, -position, sentence))
        scored.sort(reverse=True)
        selected: List[Tuple[int, str]] = []
        used = 0
        for _overlap, neg_position, sentence in scored:
            if used + len(sentence) + 1 > budget and selected:
                continue
            selected.append((-neg_position, sentence))
            used += len(sentence) + 1
        selected.sort()
        content = " ".join(sentence for _position, sentence in selected)
        if content:
            compressed.append(replace(hit, content=content))
    return compressed


def sentence_window(
    hits: Sequence[RetrievalHit],
    corpus: Sequence[RetrievalHit],
    *,
    access: RetrievalAccess,
    max_chars: int = 1800,
) -> List[RetrievalHit]:
    """Expand a hit with adjacent same-document chunks from the local corpus."""

    access = ensure_retrieval_access(access)
    by_document: Dict[str, List[RetrievalHit]] = {}
    for hit in corpus:
        if _authorized(hit, access):
            by_document.setdefault(hit.document_id, []).append(hit)
    for value in by_document.values():
        value.sort(key=lambda item: (item.page or 0, item.chunk_id))
    expanded: List[RetrievalHit] = []
    for hit in hits:
        if not _authorized(hit, access):
            continue
        neighbors = by_document.get(hit.document_id, [hit])
        try:
            index = next(
                position
                for position, item in enumerate(neighbors)
                if item.chunk_id == hit.chunk_id
            )
        except StopIteration:
            expanded.append(hit)
            continue
        start = max(0, index - 1)
        end = min(len(neighbors), index + 2)
        content = "\n\n".join(item.content for item in neighbors[start:end])
        if len(content) > max_chars:
            content = content[: max_chars - 1].rstrip() + "…"
        expanded.append(replace(hit, content=content))
    return expanded


def expand_parent_context(
    hits: Sequence[RetrievalHit],
    *,
    access: RetrievalAccess,
    max_chars: int = 2400,
) -> List[RetrievalHit]:
    """Replace child chunks with their stored parent context.

    Chunks produced by the ``parent_child`` strategy carry ``parent_content``
    and ``parent_id`` in their metadata. Authorization is re-checked before a
    hit is expanded, repeated children of one parent are deduplicated, and
    every expanded hit stays within ``max_chars``.
    """

    access = ensure_retrieval_access(access)
    budget = max(80, int(max_chars))
    expanded: List[RetrievalHit] = []
    seen_parents: set[str] = set()
    for hit in hits:
        if not _authorized(hit, access):
            continue
        metadata = dict(hit.metadata or {})
        parent_content = metadata.get("parent_content")
        if not isinstance(parent_content, str) or not parent_content.strip():
            expanded.append(hit)
            continue
        parent_id = str(metadata.get("parent_id") or "")
        if parent_id:
            if parent_id in seen_parents:
                continue
            seen_parents.add(parent_id)
        content = parent_content.strip()
        if len(content) > budget:
            content = content[: max(0, budget - 1)].rstrip() + "…"
        metadata["parent_expanded"] = True
        expanded.append(replace(hit, content=content, metadata=metadata))
    return expanded


def auto_merge(
    hits: Sequence[RetrievalHit],
    corpus: Sequence[RetrievalHit],
    *,
    access: RetrievalAccess,
    max_chars: int = 2400,
) -> List[RetrievalHit]:
    """Merge adjacent chunks from the same document into one context block."""

    access = ensure_retrieval_access(access)
    by_document: Dict[str, List[RetrievalHit]] = {}
    for hit in corpus:
        if _authorized(hit, access):
            by_document.setdefault(hit.document_id, []).append(hit)
    for value in by_document.values():
        value.sort(key=lambda item: (item.page or 0, item.chunk_id))
    merged: List[RetrievalHit] = []
    for hit in hits:
        if not _authorized(hit, access):
            continue
        neighbors = by_document.get(hit.document_id, [hit])
        adjacent = [
            item
            for item in neighbors
            if item.chunk_id == hit.chunk_id
            or (
                item.page is not None
                and hit.page is not None
                and abs(item.page - hit.page) <= 1
            )
        ]
        content = "\n\n".join(dict.fromkeys(item.content for item in adjacent))
        if len(content) > max_chars:
            content = content[: max_chars - 1].rstrip() + "…"
        merged.append(replace(hit, content=content))
    return merged


# ---------------------------------------------------------------------------
# Lightweight GraphRAG / KAG
# ---------------------------------------------------------------------------


@dataclass
class KnowledgeGraph:
    """Entity/co-occurrence graph built from authorized retrieval content."""

    edges: Dict[str, Counter[str]]
    documents: Dict[str, List[RetrievalHit]]

    @classmethod
    def from_hits(
        cls, hits: Sequence[RetrievalHit], *, access: RetrievalAccess
    ) -> "KnowledgeGraph":
        access = ensure_retrieval_access(access)
        edges: Dict[str, Counter[str]] = {}
        documents: Dict[str, List[RetrievalHit]] = {}
        for hit in hits:
            if not _authorized(hit, access):
                continue
            entities = list(dict.fromkeys(tokenize(hit.content) + tokenize(hit.title)))
            for entity in entities:
                edges.setdefault(entity, Counter())
                for other in entities:
                    if other != entity:
                        edges[entity][other] += 1
            documents.setdefault(hit.document_id, []).append(hit)
        return cls(edges=edges, documents=documents)

    def related_terms(self, query: str, *, limit: int = 8) -> List[str]:
        scores: Counter[str] = Counter()
        query_tokens = tokenize(query)
        for token in query_tokens:
            if token in self.edges:
                scores[token] += 1
            scores.update(self.edges.get(token, Counter()))
        return [term for term, _count in scores.most_common(max(1, limit))]

    def expand(
        self,
        query: str,
        hits: Sequence[RetrievalHit],
        *,
        access: RetrievalAccess,
        limit: int = 4,
    ) -> List[RetrievalHit]:
        access = ensure_retrieval_access(access)
        existing = {hit.chunk_id for hit in hits}
        related = set(self.related_terms(query, limit=limit * 3))
        candidates: List[Tuple[int, RetrievalHit]] = []
        for documents in self.documents.values():
            for hit in documents:
                if hit.chunk_id in existing or not _authorized(hit, access):
                    continue
                overlap = len(related & set(tokenize(hit.content)))
                if overlap:
                    candidates.append((overlap, hit))
        candidates.sort(key=lambda item: item[0], reverse=True)
        extra = [replace(hit, backend="graph") for _score, hit in candidates[:limit]]
        return list(hits) + extra


# ---------------------------------------------------------------------------
# Context cache (CAG) and agentic router
# ---------------------------------------------------------------------------


class ContextCache:
    """Bounded LRU cache keyed by access fingerprint, query, and k."""

    def __init__(self, max_entries: int = 128):
        self.max_entries = max(1, int(max_entries))
        self._entries: "OrderedDict[Tuple[str, str, int], RetrievalResult]" = (
            OrderedDict()
        )
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key(access: RetrievalAccess, query: str, k: int) -> Tuple[str, str, int]:
        return (access.fingerprint(), " ".join(query.casefold().split()), int(k))

    def get(self, access: RetrievalAccess, query: str, k: int) -> Optional[RetrievalResult]:
        key = self.key(access, query, k)
        result = self._entries.pop(key, None)
        if result is None:
            self.misses += 1
            return None
        self.hits += 1
        self._entries[key] = result
        return result

    def put(
        self,
        access: RetrievalAccess,
        query: str,
        k: int,
        result: RetrievalResult,
    ) -> None:
        key = self.key(access, query, k)
        self._entries.pop(key, None)
        self._entries[key] = result
        while len(self._entries) > self.max_entries:
            self._entries.popitem(last=False)

    def clear(self) -> None:
        self._entries.clear()


@dataclass(frozen=True)
class RetrievalPlan:
    original: str
    queries: Tuple[str, ...]
    rewritten: bool
    decomposed: bool
    use_graph: bool


class AgenticRagRouter:
    """Deterministic retrieval policy that can be swapped for an LLM planner."""

    def __init__(self, *, graph_enabled: bool = True):
        self.graph_enabled = graph_enabled

    def plan(self, query: str, *, history: Sequence[str] = ()) -> RetrievalPlan:
        query = ensure_query(query)
        rewritten = False
        use_graph = False
        working = query
        tokens = set(tokenize(query))
        if history and tokens & _FOLLOW_UP:
            working = f"{history[-1]} {query}" if history[-1] else query
            rewritten = True
        if len(tokenize(working)) > 14 or len(decompose_query(working)) > 1:
            queries = tuple(decompose_query(working))
            decomposed = len(queries) > 1
        else:
            queries = (working,)
            decomposed = False
        if "related" in tokens or "similar" in tokens or "other" in tokens:
            use_graph = self.graph_enabled
        return RetrievalPlan(
            original=query,
            queries=queries,
            rewritten=rewritten,
            decomposed=decomposed,
            use_graph=use_graph and self.graph_enabled,
        )


# ---------------------------------------------------------------------------
# Composed pipeline
# ---------------------------------------------------------------------------


@dataclass
class AdvancedRagConfig:
    hybrid: bool = False
    rerank: bool = True
    rewrite: bool = True
    decompose: bool = True
    compress: bool = True
    sentence_window: bool = False
    auto_merge: bool = False
    parent_context: bool = False
    graph: bool = False
    cache: bool = True
    max_context_chars: int = 1200
    candidate_multiplier: int = 3


class AdvancedRagPipeline:
    """Apply advanced RAG stages while preserving the authorization contract."""

    def __init__(
        self,
        base: SearchRetriever,
        *,
        corpus: Sequence[RetrievalHit] = (),
        config: Optional[AdvancedRagConfig] = None,
        cache: Optional[ContextCache] = None,
    ):
        self.base = base
        self.corpus = list(corpus)
        self.config = config or AdvancedRagConfig()
        self.cache = cache or ContextCache()
        self.bm25 = BM25Index(self.corpus) if self.corpus else None
        self.router = AgenticRagRouter(graph_enabled=self.config.graph)
        self._last_backend = "advanced"

    @property
    def backend(self) -> str:
        return "advanced"

    @property
    def last_backend(self) -> str:
        return self._last_backend

    def _retrieve(
        self, query: str, *, access: RetrievalAccess, k: int
    ) -> RetrievalResult:
        if self.config.hybrid and self.bm25 is not None:
            base = HybridRetriever(self.base, self.bm25)
            return base.search(query, access=access, k=k)
        return self.base.search(query, access=access, k=k)

    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
        history: Sequence[str] = (),
    ) -> RetrievalResult:
        access = ensure_retrieval_access(access)
        query = ensure_query(query)
        k = ensure_k(k)
        cached = self.cache.get(access, query, k) if self.config.cache else None
        if cached is not None:
            self._last_backend = "cache"
            return replace(cached, backend="cache")

        plan = self.router.plan(query, history=history)
        collected: List[RetrievalHit] = []
        candidate_count = 0
        denied_count = 0
        fallback_used = False
        primary_error_category = ""
        queries: List[str] = []
        for subquery in plan.queries:
            search_query = (
                rewrite_query(subquery) if self.config.rewrite else subquery
            )
            queries.append(search_query)
            result = self._retrieve(search_query, access=access, k=max(k, k * 2))
            candidate_count += result.candidate_count
            denied_count += result.denied_count
            fallback_used = fallback_used or result.fallback_used
            primary_error_category = (
                primary_error_category or result.primary_error_category
            )
            collected.extend(result.hits)

        hits = _dedupe(hit for hit in collected if _authorized(hit, access))
        if self.config.graph and self.corpus:
            graph = KnowledgeGraph.from_hits(self.corpus, access=access)
            hits = graph.expand(query, hits, access=access, limit=k)
        if self.config.rerank:
            hits = rerank_hits(query, hits, access=access, k=max(k, k * 2))
        if self.config.sentence_window and self.corpus:
            hits = sentence_window(
                hits,
                self.corpus,
                access=access,
                max_chars=self.config.max_context_chars * 2,
            )
        if self.config.auto_merge and self.corpus:
            hits = auto_merge(
                hits,
                self.corpus,
                access=access,
                max_chars=self.config.max_context_chars * 2,
            )
        if self.config.parent_context:
            hits = expand_parent_context(
                hits,
                access=access,
                max_chars=self.config.max_context_chars * 2,
            )
        if self.config.compress:
            hits = compress_hits(
                query,
                hits,
                access=access,
                max_chars=self.config.max_context_chars,
            )
        final_hits = _renumber(hits[:k])
        result = RetrievalResult(
            hits=final_hits,
            backend="advanced",
            requested_k=k,
            candidate_count=candidate_count,
            denied_count=denied_count,
            policy_version=RETRIEVAL_POLICY_VERSION,
            access_fingerprint=access.fingerprint(),
            fallback_used=fallback_used,
            primary_error_category=primary_error_category,
        )
        if self.config.cache:
            self.cache.put(access, query, k, result)
        self._last_backend = "advanced"
        return result


def build_advanced_pipeline(
    base: SearchRetriever,
    *,
    corpus: Sequence[RetrievalHit] = (),
    config: Optional[AdvancedRagConfig] = None,
) -> AdvancedRagPipeline:
    return AdvancedRagPipeline(base, corpus=corpus, config=config)
