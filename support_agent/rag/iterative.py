"""Iterative retrieve → assess → refine RAG with ticket-history retrieval.

The existing :class:`~support_agent.rag.advanced.AdvancedRagPipeline` applies
one-shot transformations.  This module adds the missing closed loop:

1. retrieve from every configured authorized source;
2. assess retrieval sufficiency and query-term coverage;
3. refine the query from the missing terms and retrieve again;
4. stop on sufficiency, exhaustion, or a round with no new evidence.

Every hit is re-authorized on every iteration, so adding a second source or a
query rewrite can never widen the tenant/ACL boundary.  Citations remain normal
``RetrievalHit`` citations, which means the existing KB artifact contract and
front-end citation rendering work unchanged.
"""

from __future__ import annotations

import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from .access import (
    RETRIEVAL_POLICY_VERSION,
    DocumentAccess,
    RetrievalAccess,
    authorize_document,
    ensure_k,
    ensure_query,
    ensure_retrieval_access,
)
from .advanced import tokenize
from .models import RetrievalHit, RetrievalResult
from .retrieval import SearchRetriever

_TOKEN = re.compile(r"[a-z0-9][a-z0-9_-]{2,}", re.IGNORECASE)
_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "that",
    "this",
    "from",
    "into",
    "about",
    "what",
    "when",
    "where",
    "which",
    "how",
    "why",
    "does",
    "did",
    "can",
    "could",
    "should",
    "would",
    "my",
    "our",
    "your",
    "their",
    "have",
    "has",
    "was",
    "were",
    "are",
    "is",
    "not",
    "you",
    "help",
    "please",
    "tell",
    "need",
    "want",
    "vpn",
    "acme",
    "employee",
    "support",
    "issue",
    "problem",
}
_SYNONYMS = {
    "install": ("setup", "configure", "client"),
    "connection": ("connect", "network", "tunnel"),
    "error": ("failure", "troubleshoot", "diagnostic"),
    "access": ("permission", "account", "status"),
    "account": ("access", "user", "profile"),
    "password": ("credential", "login", "reset"),
    "mfa": ("authentication", "2fa", "prompt"),
    "windows": ("desktop", "pc"),
    "mac": ("macos", "macbook"),
}


@dataclass(frozen=True)
class RetrievalAssessment:
    sufficient: bool
    coverage: float
    hit_count: int
    unique_documents: int
    missing_terms: Tuple[str, ...]
    reasons: Tuple[str, ...]

    def public(self) -> Dict[str, Any]:
        return {
            "sufficient": self.sufficient,
            "coverage": round(self.coverage, 4),
            "hit_count": self.hit_count,
            "unique_documents": self.unique_documents,
            "missing_terms": list(self.missing_terms),
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True)
class IterativeRetrievalResult:
    hits: Tuple[RetrievalHit, ...]
    backend: str
    requested_k: int
    candidate_count: int
    denied_count: int
    policy_version: str = RETRIEVAL_POLICY_VERSION
    access_fingerprint: str = ""
    fallback_used: bool = False
    primary_error_category: str = ""
    iterations: Tuple[Dict[str, Any], ...] = ()
    assessments: Tuple[Dict[str, Any], ...] = ()
    queries: Tuple[str, ...] = ()
    stopping_reason: str = ""
    sources: Tuple[str, ...] = ()

    @property
    def zero_hit(self) -> bool:
        return not self.hits


@dataclass
class IterativeRagConfig:
    max_rounds: int = 3
    min_hits: int = 1
    coverage_threshold: float = 0.55
    max_hits_per_source: int = 8
    max_query_terms: int = 18


def assess_retrieval(
    query: str,
    hits: Sequence[RetrievalHit],
    *,
    coverage_threshold: float = 0.55,
    min_hits: int = 1,
) -> RetrievalAssessment:
    query_terms = [
        token
        for token in dict.fromkeys(tokenize(query))
        if token not in _STOPWORDS and len(token) > 2
    ]
    if not query_terms:
        query_terms = list(dict.fromkeys(tokenize(query)))[:8]
    corpus = " ".join(
        f"{hit.title} {hit.section} {hit.content}" for hit in hits
    ).casefold()
    present = [term for term in query_terms if term in corpus]
    missing = tuple(term for term in query_terms if term not in corpus)
    coverage = len(present) / max(1, len(query_terms))
    documents = {hit.document_id for hit in hits}
    reasons: List[str] = []
    if len(hits) < max(1, int(min_hits)):
        reasons.append("too_few_hits")
    if coverage < float(coverage_threshold):
        reasons.append("low_query_coverage")
    if not hits:
        reasons.append("no_evidence")
    sufficient = not reasons
    if sufficient:
        reasons.append("sufficient")
    return RetrievalAssessment(
        sufficient=sufficient,
        coverage=coverage,
        hit_count=len(hits),
        unique_documents=len(documents),
        missing_terms=missing[:8],
        reasons=tuple(reasons),
    )


def refine_query(
    original: str,
    assessment: RetrievalAssessment,
    *,
    round_number: int,
    max_terms: int = 18,
) -> str:
    """Build a bounded refinement query from missing concepts/synonyms."""

    terms = list(dict.fromkeys(tokenize(original)))
    missing = [term for term in assessment.missing_terms if term not in terms]
    expanded: List[str] = []
    for term in missing[:4]:
        expanded.append(term)
        expanded.extend(_SYNONYMS.get(term, ())[:2])
    if not expanded and round_number == 2:
        expanded = ["troubleshooting", "resolution", "steps"]
    if not expanded:
        return ""
    terms.extend(expanded)
    # Preserve the original phrase first, then the bounded expansion. This is
    # both a better lexical query and a hard limit on prompt/query growth.
    words = original.strip().split()
    words.extend(token for token in terms[len(tokenize(original)) :])
    return " ".join(words[:max_terms])


def _authorized(hit: RetrievalHit, access: RetrievalAccess) -> bool:
    return authorize_document(hit.document_access, access).allowed


def _dedupe(hits: Iterable[RetrievalHit]) -> List[RetrievalHit]:
    result: List[RetrievalHit] = []
    seen: set[str] = set()
    for hit in hits:
        key = f"{hit.chunk_id}|{hit.document_id}|{hit.section}|{hit.content[:120]}"
        if key in seen:
            continue
        seen.add(key)
        result.append(hit)
    return result


def _rank(hits: Sequence[RetrievalHit], query: str) -> List[RetrievalHit]:
    terms = set(tokenize(query))

    def score(hit: RetrievalHit) -> tuple:
        text = f"{hit.title} {hit.section} {hit.content}".casefold()
        overlap = sum(1 for term in terms if term in text)
        return (overlap, -(hit.rank or 0))

    ordered = sorted(hits, key=score, reverse=True)
    return [replace(hit, rank=index + 1) for index, hit in enumerate(ordered)]


class TicketHistoryRetriever:
    """Authorized retrieval over prior support tickets.

    Ticket rows are tenant-scoped to the demo tenant and row-filtered to the
    caller's own employee name unless the caller holds the ``admin`` tag.  The
    document ACL is still checked by the normal retrieval boundary.
    """

    backend = "ticket_history"

    def __init__(self, db_path: Optional[Path | str] = None):
        self.db_path = Path(db_path) if db_path is not None else None
        self.last_backend = self.backend

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        if self.db_path is not None:
            conn = sqlite3.connect(str(self.db_path), timeout=10.0)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
            finally:
                conn.close()
            return
        from ..db import db_connection

        with db_connection() as conn:
            yield conn

    @staticmethod
    def _employee_key(value: str) -> str:
        cleaned = "".join(char for char in str(value or "").casefold() if char.isalnum())
        return cleaned

    def _principal_employee(self, access: RetrievalAccess) -> str:
        principal = access.principal_id.casefold()
        for separator in (":", "/", "@"):
            if separator in principal:
                principal = principal.rsplit(separator, 1)[-1]
                break
        return self._employee_key(principal)

    def _ownership_key(self, access: RetrievalAccess) -> str:
        return self._principal_employee(access)

    @staticmethod
    def _employee_aliases(employee_name: str) -> set[str]:
        """Return the normalized full name plus its individual name tokens.

        The trusted identity boundary only supplies a principal id.  For the
        local demo the convention is ``employee:<first-name>`` while tickets
        store a full name such as ``Alice Smith``.  Matching either the full
        normalized name or one of its name tokens keeps the filter useful
        without accepting a substring match (``al`` must not match ``alice``).
        """

        key = "".join(
            char for char in str(employee_name or "").casefold() if char.isalnum()
        )
        tokens = {
            "".join(char for char in token.casefold() if char.isalnum())
            for token in str(employee_name or "").replace(",", " ").split()
        }
        tokens.discard("")
        if key:
            tokens.add(key)
        return tokens

    def _owns_ticket(self, employee_name: str, owner_key: str) -> bool:
        if not owner_key:
            return False
        return owner_key in self._employee_aliases(employee_name)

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
        if access.tenant_id != "demo":
            return RetrievalResult(
                hits=(),
                backend=self.backend,
                requested_k=k,
                candidate_count=0,
                denied_count=0,
                access_fingerprint=access.fingerprint(),
            )
        is_admin = "admin" in set(access.acl_tags)
        owner_key = self._ownership_key(access)
        try:
            with self._connection() as conn:
                rows = conn.execute(
                    "SELECT ticket_id, employee_name, issue_type, description, "
                    "reported_time, status, updated_at FROM tickets "
                    "ORDER BY reported_time DESC LIMIT 500"
                ).fetchall()
        except Exception:
            return RetrievalResult(
                hits=(),
                backend=self.backend,
                requested_k=k,
                candidate_count=0,
                denied_count=0,
                access_fingerprint=access.fingerprint(),
                primary_error_category="ticket_history_unavailable",
            )

        terms = set(tokenize(query))
        candidates: List[RetrievalHit] = []
        denied = 0
        for row in rows:
            if not is_admin and not self._owns_ticket(row["employee_name"], owner_key):
                denied += 1
                continue
            text = " ".join(
                str(row[key] or "")
                for key in (
                    "ticket_id",
                    "employee_name",
                    "issue_type",
                    "description",
                    "status",
                )
            )
            overlap = sum(1 for term in terms if term in text.casefold())
            if terms and overlap == 0:
                continue
            document = DocumentAccess(tenant_id="demo", acl_tags=("employee",))
            if not authorize_document(document, access).allowed:
                denied += 1
                continue
            content = (
                f"Ticket {row['ticket_id']} · {row['issue_type']} · "
                f"status={row['status']} · reported={row['reported_time']}\n"
                f"{row['description']}"
            )
            candidates.append(
                RetrievalHit(
                    chunk_id=f"ticket-{row['ticket_id']}",
                    document_id=f"ticket:{row['ticket_id']}",
                    title=f"Ticket history {row['ticket_id']}",
                    version="1",
                    content=content,
                    document_access=document,
                    section="Ticket history",
                    score=float(overlap),
                    metadata={"status": row["status"], "issue_type": row["issue_type"]},
                    backend=self.backend,
                )
            )
        candidates.sort(key=lambda hit: hit.score or 0, reverse=True)
        hits = tuple(
            replace(hit, rank=index + 1) for index, hit in enumerate(candidates[:k])
        )
        return RetrievalResult(
            hits=hits,
            backend=self.backend,
            requested_k=k,
            candidate_count=len(candidates),
            denied_count=denied,
            policy_version=RETRIEVAL_POLICY_VERSION,
            access_fingerprint=access.fingerprint(),
        )


class IterativeRagPipeline:
    """Bounded agentic retrieval loop across one or more authorized sources."""

    backend = "iterative"

    def __init__(
        self,
        sources: Sequence[SearchRetriever],
        *,
        config: Optional[IterativeRagConfig] = None,
    ):
        if not sources:
            raise ValueError("at least one retrieval source is required")
        self.sources = list(sources)
        self.config = config or IterativeRagConfig()
        self.last_backend = self.backend

    @property
    def _source_names(self) -> Tuple[str, ...]:
        return tuple(
            str(getattr(source, "backend", type(source).__name__))
            for source in self.sources
        )

    def _search_sources(
        self, query: str, *, access: RetrievalAccess, k: int
    ) -> tuple[List[RetrievalHit], Dict[str, Any]]:
        collected: List[RetrievalHit] = []
        candidate_count = 0
        denied_count = 0
        failures: List[str] = []
        fallback = False
        error_category = ""
        for source in self.sources:
            try:
                result = source.search(
                    query, access=access, k=min(k, self.config.max_hits_per_source)
                )
            except Exception as exc:  # one source must not take down the loop
                failures.append(type(exc).__name__)
                error_category = error_category or type(exc).__name__
                continue
            candidate_count += int(getattr(result, "candidate_count", 0) or 0)
            denied_count += int(getattr(result, "denied_count", 0) or 0)
            fallback = fallback or bool(getattr(result, "fallback_used", False))
            error_category = error_category or str(
                getattr(result, "primary_error_category", "") or ""
            )
            for hit in result.hits:
                if _authorized(hit, access):
                    collected.append(hit)
                else:
                    denied_count += 1
        return collected, {
            "candidate_count": candidate_count,
            "denied_count": denied_count,
            "failures": failures,
            "fallback_used": fallback,
            "primary_error_category": error_category,
        }

    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
        history: Sequence[str] = (),
    ) -> IterativeRetrievalResult:
        access = ensure_retrieval_access(access)
        query = ensure_query(query)
        k = ensure_k(k)
        if history:
            query = f"{history[-1]} {query}".strip() if history[-1] else query

        queries: List[str] = []
        assessments: List[Dict[str, Any]] = []
        iterations: List[Dict[str, Any]] = []
        collected: List[RetrievalHit] = []
        seen: set[str] = set()
        stopping_reason = "max_rounds"
        totals = {
            "candidate_count": 0,
            "denied_count": 0,
            "fallback_used": False,
            "primary_error_category": "",
        }
        current_query = query
        for round_number in range(1, max(1, int(self.config.max_rounds)) + 1):
            if not current_query:
                stopping_reason = "no_refinement_query"
                break
            queries.append(current_query)
            hits, stats = self._search_sources(current_query, access=access, k=k * 2)
            totals["candidate_count"] += stats["candidate_count"]
            totals["denied_count"] += stats["denied_count"]
            totals["fallback_used"] = totals["fallback_used"] or stats["fallback_used"]
            totals["primary_error_category"] = (
                totals["primary_error_category"] or stats["primary_error_category"]
            )
            new_hits = 0
            for hit in hits:
                key = f"{hit.document_id}|{hit.chunk_id}|{hit.section}"
                if key in seen:
                    continue
                seen.add(key)
                collected.append(hit)
                new_hits += 1
            assessment = assess_retrieval(
                query,
                collected,
                coverage_threshold=self.config.coverage_threshold,
                min_hits=self.config.min_hits,
            )
            assessments.append(assessment.public())
            iterations.append(
                {
                    "round": round_number,
                    "query": current_query,
                    "new_hits": new_hits,
                    "total_hits": len(collected),
                    "coverage": round(assessment.coverage, 4),
                    "sufficient": assessment.sufficient,
                    "source_failures": stats["failures"],
                }
            )
            if assessment.sufficient:
                stopping_reason = "sufficient"
                break
            if round_number >= int(self.config.max_rounds):
                stopping_reason = "max_rounds"
                break
            if new_hits == 0 and round_number > 1:
                stopping_reason = "no_new_evidence"
                break
            candidate_query = refine_query(
                query,
                assessment,
                round_number=round_number + 1,
                max_terms=self.config.max_query_terms,
            )
            if not candidate_query or candidate_query in queries:
                stopping_reason = "no_refinement_query"
                break
            current_query = candidate_query

        ranked = _rank(_dedupe(collected), query)[:k]
        final = tuple(
            replace(hit, rank=index + 1) for index, hit in enumerate(ranked)
        )
        self.last_backend = self.backend
        return IterativeRetrievalResult(
            hits=final,
            backend=self.backend,
            requested_k=k,
            candidate_count=totals["candidate_count"],
            denied_count=totals["denied_count"],
            policy_version=RETRIEVAL_POLICY_VERSION,
            access_fingerprint=access.fingerprint(),
            fallback_used=bool(totals["fallback_used"]),
            primary_error_category=str(totals["primary_error_category"] or ""),
            iterations=tuple(iterations),
            assessments=tuple(assessments),
            queries=tuple(queries),
            stopping_reason=stopping_reason,
            sources=self._source_names,
        )
