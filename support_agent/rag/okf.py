"""Google Open Knowledge Format (OKF) v0.3 packaging and retrieval.

OKF is a packaging format, not a replacement for retrieval.  A bundle is a
directory of markdown files with YAML frontmatter; every non-reserved ``.md``
file with a non-empty ``type`` is a concept.  This module implements the parts
NEXUS needs:

* export the existing corpus into a conformant, git-friendly OKF bundle;
* validate and load bundles (including unknown extension fields);
* expose a fail-closed OKF retriever that can be composed with the normal RAG
  loop and still enforces the tenant/ACL boundary from ``rag.access``.

NEXUS-specific metadata uses the OKF extension-key convention
(``x-nexus-*``), so other OKF consumers can ignore it and still read the same
bundle.  The exporter never claims human verification: it records a
``process:`` generator and leaves ``verified`` absent.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import yaml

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
from .manifest import Manifest, load_manifest
from .models import LoadedDocument, RetrievalHit, RetrievalResult, TextBlock

OKF_VERSION = "0.3"
RESERVED_FILENAMES = {"index.md", "log.md"}
MAX_CONCEPTS = 5_000
MAX_CONCEPT_BYTES = 2 * 1024 * 1024
_SLUG = re.compile(r"[^a-z0-9]+")
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


class OKFError(ValueError):
    """Raised when an OKF bundle is unreadable or unsafe."""


@dataclass(frozen=True)
class OKFSection:
    heading: str
    text: str
    page: Optional[int] = None
    level: int = 1


@dataclass(frozen=True)
class OKFConcept:
    concept_id: str
    path: Path
    concept_type: str
    title: str
    description: str
    resource: str
    tags: Tuple[str, ...]
    body: str
    frontmatter: Mapping[str, Any]
    sections: Tuple[OKFSection, ...] = ()
    links: Tuple[str, ...] = ()

    @property
    def tenant_id(self) -> str:
        return str(self.frontmatter.get("x-nexus-tenant-id") or "")

    @property
    def acl_tags(self) -> Tuple[str, ...]:
        raw = self.frontmatter.get("x-nexus-acl-tags")
        if not isinstance(raw, (list, tuple)) or isinstance(raw, str):
            return ()
        return tuple(str(item) for item in raw if str(item).strip())

    @property
    def document_id(self) -> str:
        return str(
            self.frontmatter.get("x-nexus-document-id") or self.concept_id
        )

    @property
    def version(self) -> str:
        return str(self.frontmatter.get("x-nexus-version") or "okf")

    def document_access(self) -> DocumentAccess:
        """Return the authorization metadata or fail closed on malformed data."""

        return DocumentAccess(tenant_id=self.tenant_id, acl_tags=self.acl_tags)


@dataclass(frozen=True)
class OKFBundle:
    root: Path
    concepts: Tuple[OKFConcept, ...]
    index: Mapping[str, Any] = field(default_factory=dict)
    warnings: Tuple[str, ...] = ()

    @property
    def okf_version(self) -> str:
        return str(self.index.get("okf_version") or "")

    def concept(self, concept_id: str) -> Optional[OKFConcept]:
        return next(
            (item for item in self.concepts if item.concept_id == concept_id),
            None,
        )


@dataclass(frozen=True)
class OKFValidation:
    conformant: bool
    concept_count: int
    errors: Tuple[str, ...]
    warnings: Tuple[str, ...]
    okf_version: str = ""
    metadata_completeness: float = 0.0


def _slug(value: str, fallback: str = "concept") -> str:
    cleaned = _SLUG.sub("-", str(value or "").casefold()).strip("-")
    return cleaned or fallback


def _frontmatter_block(frontmatter: Mapping[str, Any]) -> str:
    payload = yaml.safe_dump(
        dict(frontmatter),
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    )
    return f"---\n{payload}---\n"


def _parse_frontmatter(text: str) -> tuple[Dict[str, Any], str]:
    if not text.startswith("---"):
        return {}, text
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    closing = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            closing = index
            break
    if closing is None:
        return {}, text
    raw = "\n".join(lines[1:closing])
    try:
        parsed = yaml.safe_load(raw) if raw.strip() else {}
    except yaml.YAMLError as exc:
        raise OKFError(f"invalid YAML frontmatter: {exc}") from exc
    if parsed is None:
        parsed = {}
    if not isinstance(parsed, Mapping):
        raise OKFError("frontmatter must be a YAML mapping")
    body = "\n".join(lines[closing + 1 :]).lstrip("\n")
    return dict(parsed), body


def _plain_description(blocks: Sequence[TextBlock], limit: int = 220) -> str:
    for block in blocks:
        text = " ".join(block.text.split())
        if text:
            return text[: max(0, limit - 1)].rstrip() + "…" if len(text) > limit else text
    return ""


def _document_sections(doc: LoadedDocument) -> List[OKFSection]:
    sections: List[OKFSection] = []
    for block in doc.blocks:
        heading = str(block.section or "Document").strip() or "Document"
        sections.append(
            OKFSection(
                heading=heading,
                text=str(block.text or "").strip(),
                page=block.page,
                level=1,
            )
        )
    return sections


def _concept_body(title: str, sections: Sequence[OKFSection], source: str) -> str:
    lines = [f"# {title}", ""]
    for section in sections:
        heading = section.heading or "Document"
        lines.append(f"## {heading}")
        lines.append("")
        if section.text:
            lines.append(section.text)
            lines.append("")
    lines.append("# Citations")
    lines.append("")
    lines.append(f"[1] {source}")
    lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _concept_from_document(
    doc: LoadedDocument,
    *,
    generated_at: str,
) -> tuple[str, str]:
    spec = doc.spec
    sections = _document_sections(doc)
    description = _plain_description(doc.blocks)
    pages: Dict[str, int] = {}
    for section in sections:
        if section.page is not None and section.heading not in pages:
            pages[section.heading] = int(section.page)
    frontmatter: Dict[str, Any] = {
        "type": "VPN Support Knowledge",
        "title": spec.title,
        "description": description,
        "resource": spec.source,
        "tags": list(spec.tags),
        "generated": {
            "by": "process:nexus-okf-exporter",
            "at": generated_at,
        },
        "sources": [
            {
                "id": spec.id,
                "title": spec.title,
                "resource": spec.source,
            }
        ],
        "x-nexus-tenant-id": spec.tenant_id,
        "x-nexus-acl-tags": list(spec.acl_tags),
        "x-nexus-document-id": spec.id,
        "x-nexus-version": spec.version,
        "x-nexus-owner": spec.owner,
        "x-nexus-source": spec.source,
        "x-nexus-source-type": spec.source_type,
        "x-nexus-checksum": doc.checksum,
        "x-nexus-synthetic": bool(spec.synthetic),
        "x-nexus-language": spec.language,
        "x-nexus-metadata-schema-version": 1,
    }
    if pages:
        frontmatter["x-nexus-section-pages"] = pages
    body = _concept_body(spec.title, sections, spec.source)
    concept_id = _slug(spec.id, fallback="concept")
    return concept_id, _frontmatter_block(frontmatter) + "\n" + body


def export_documents(
    documents: Sequence[LoadedDocument],
    output_dir: str | Path,
    *,
    title: str = "Acme VPN Support Knowledge",
    description: str = "Portable VPN support knowledge packaged as an OKF bundle.",
    license_name: str = "Proprietary",
    generated_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Write a conformant OKF v0.3 bundle from loaded corpus documents."""

    root = Path(output_dir)
    concepts_dir = root / "concepts"
    concepts_dir.mkdir(parents=True, exist_ok=True)
    stamp = generated_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    written: List[Dict[str, Any]] = []
    total_bytes = 0
    for doc in documents:
        concept_id, content = _concept_from_document(doc, generated_at=stamp)
        path = concepts_dir / f"{concept_id}.md"
        encoded = content.encode("utf-8")
        total_bytes += len(encoded)
        path.write_bytes(encoded)
        written.append(
            {
                "concept_id": f"concepts/{concept_id}",
                "document_id": doc.spec.id,
                "path": str(path),
                "bytes": len(encoded),
            }
        )

    index_frontmatter = {
        "okf_version": OKF_VERSION,
        "title": title,
        "description": description,
        "license": license_name,
    }
    lines = ["# " + title, "", description, ""]
    for item, doc in zip(written, documents):
        lines.append(
            f"* [{doc.spec.title}]({item['concept_id']}.md) - "
            f"{_plain_description(doc.blocks, limit=160)}"
        )
    lines.append("")
    index_text = (
        _frontmatter_block(index_frontmatter) + "\n" + "\n".join(lines)
    )
    (root / "index.md").write_text(index_text, encoding="utf-8")

    report = {
        "okf_version": OKF_VERSION,
        "bundle": str(root),
        "concept_count": len(written),
        "document_count": len(documents),
        "bundle_bytes": total_bytes + len(index_text.encode("utf-8")),
        "generated_at": stamp,
        "concepts": written,
        "index": "index.md",
    }
    (root / "okf-report.json").write_text(
        yaml.safe_dump(report, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return report


def export_manifest(
    manifest_path: str | Path,
    output_dir: str | Path,
    **kwargs: Any,
) -> Dict[str, Any]:
    """Load a corpus manifest and export every document into an OKF bundle."""

    from .loaders import load_document

    manifest: Manifest = load_manifest(manifest_path)
    documents = [load_document(spec) for spec in manifest.documents]
    return export_documents(documents, output_dir, **kwargs)


def _section_chunks(concept: OKFConcept) -> List[OKFSection]:
    """Split a concept body into heading-delimited sections."""

    pages = concept.frontmatter.get("x-nexus-section-pages") or {}
    if not isinstance(pages, Mapping):
        pages = {}
    sections: List[OKFSection] = []
    current_heading = concept.title or concept.concept_id
    current_level = 2
    buffer: List[str] = []

    def flush() -> None:
        text = "\n".join(buffer).strip()
        if text and current_heading.casefold() not in {"citations"}:
            page_value = pages.get(current_heading)
            try:
                page = int(page_value) if page_value is not None else None
            except (TypeError, ValueError):
                page = None
            sections.append(
                OKFSection(
                    heading=current_heading,
                    text=text,
                    page=page,
                    level=current_level,
                )
            )

    for line in concept.body.splitlines():
        match = _HEADING.match(line)
        if match:
            flush()
            buffer = []
            current_level = len(match.group(1))
            current_heading = match.group(2).strip()
            continue
        buffer.append(line)
    flush()
    if not sections:
        sections.append(
            OKFSection(heading=concept.title or "Concept", text=concept.body, level=1)
        )
    return sections


def load_bundle(bundle_dir: str | Path) -> OKFBundle:
    """Parse every concept in an OKF directory without rejecting extensions."""

    root = Path(bundle_dir).expanduser().resolve()
    if not root.is_dir():
        raise OKFError(f"OKF bundle not found: {bundle_dir}")
    index: Dict[str, Any] = {}
    index_path = root / "index.md"
    if index_path.is_file():
        index_raw = index_path.read_text(encoding="utf-8")
        if index_raw.startswith("---"):
            try:
                index, _ = _parse_frontmatter(index_raw)
            except OKFError:
                index = {}
    warnings: List[str] = []
    concepts: List[OKFConcept] = []
    for path in sorted(root.rglob("*.md")):
        try:
            relative = path.relative_to(root)
        except ValueError as exc:  # pragma: no cover - rglob cannot escape
            raise OKFError("bundle path escaped its root") from exc
        if path.name in RESERVED_FILENAMES:
            continue
        if any(part.startswith(".") for part in relative.parts):
            continue
        try:
            raw_bytes = path.read_bytes()
        except OSError as exc:
            raise OKFError(f"could not read concept {relative}: {exc}") from exc
        if len(raw_bytes) > MAX_CONCEPT_BYTES:
            raise OKFError(f"concept {relative} exceeds the size limit")
        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise OKFError(f"concept {relative} is not UTF-8") from exc
        frontmatter, body = _parse_frontmatter(text)
        concept_type = str(frontmatter.get("type") or "").strip()
        if not concept_type:
            # v0.3: a markdown file without frontmatter/type is not a concept.
            warnings.append(f"{relative}: ignored (no type)")
            continue
        concept_id = relative.with_suffix("").as_posix()
        title = str(frontmatter.get("title") or concept_id)
        resource = str(frontmatter.get("resource") or "")
        raw_tags = frontmatter.get("tags")
        tags = (
            tuple(str(item) for item in raw_tags)
            if isinstance(raw_tags, (list, tuple))
            else ()
        )
        description = str(frontmatter.get("description") or "")
        links = tuple(
            match.group(2)
            for match in re.finditer(r"\[[^\]]+\]\((/[^)\s]+|[^)\s#]+\.md)\)", body)
        )
        concept = OKFConcept(
            concept_id=concept_id,
            path=path,
            concept_type=concept_type,
            title=title,
            description=description,
            resource=resource,
            tags=tags,
            body=body,
            frontmatter=frontmatter,
            links=links,
        )
        object.__setattr__(
            concept,
            "sections",
            tuple(_section_chunks(concept)),
        )
        concepts.append(concept)
        if len(concepts) > MAX_CONCEPTS:
            raise OKFError("bundle exceeds the concept limit")
    return OKFBundle(
        root=root,
        concepts=tuple(concepts),
        index=index,
        warnings=tuple(warnings),
    )


def validate_bundle(bundle_dir: str | Path) -> OKFValidation:
    """Validate OKF conformance and NEXUS metadata completeness."""

    errors: List[str] = []
    warnings: List[str] = []
    try:
        bundle = load_bundle(bundle_dir)
    except OKFError as exc:
        return OKFValidation(
            conformant=False,
            concept_count=0,
            errors=(str(exc),),
            warnings=(),
        )
    required = (
        "type",
        "title",
        "x-nexus-tenant-id",
        "x-nexus-acl-tags",
        "x-nexus-document-id",
        "x-nexus-version",
    )
    present = 0
    total = 0
    for concept in bundle.concepts:
        total += len(required)
        present += sum(
            1
            for key in required
            if concept.frontmatter.get(key) not in (None, "", [])
        )
        if not concept.frontmatter.get("x-nexus-tenant-id") or not concept.acl_tags:
            errors.append(
                f"{concept.concept_id}: missing fail-closed Nexus tenant/ACL metadata"
            )
        if concept.frontmatter.get("generated") is not None and not isinstance(
            concept.frontmatter.get("generated"), Mapping
        ):
            errors.append(f"{concept.concept_id}: generated must be a mapping")
    if not bundle.concepts:
        errors.append("bundle contains no OKF concepts")
    if bundle.concepts and not bundle.okf_version:
        warnings.append("root index.md does not declare okf_version")
    elif bundle.okf_version and bundle.okf_version != OKF_VERSION:
        warnings.append(
            f"bundle declares okf_version {bundle.okf_version!r}; "
            f"consumer supports {OKF_VERSION}"
        )
    # Validate reserved index/log shapes at a permissive level.
    root_index = bundle.root / "index.md"
    if root_index.is_file():
        text = root_index.read_text(encoding="utf-8")
        if text.startswith("---"):
            try:
                _parse_frontmatter(text)
            except OKFError as exc:
                errors.append(f"index.md: {exc}")
    log_path = bundle.root / "log.md"
    if log_path.is_file():
        log_text = log_path.read_text(encoding="utf-8")
        if log_text.startswith("---"):
            errors.append("log.md must not contain frontmatter")
    for warning in bundle.warnings:
        warnings.append(warning)
    completeness = present / total if total else 0.0
    return OKFValidation(
        conformant=not errors,
        concept_count=len(bundle.concepts),
        errors=tuple(errors),
        warnings=tuple(warnings),
        okf_version=bundle.okf_version,
        metadata_completeness=round(completeness, 4),
    )


class OKFRetriever:
    """Lexical, fail-closed retrieval over an OKF bundle.

    The retriever treats each heading-delimited section as a search unit while
    keeping the original Nexus document id, version, section, and page.  ACLs
    are checked on load and again on every query; malformed authorization
    metadata is denied rather than defaulted.
    """

    backend = "okf"

    def __init__(self, bundle_dir: str | Path):
        self.bundle = load_bundle(bundle_dir)
        self.bundle_dir = self.bundle.root
        self.last_backend = self.backend
        self._chunks: List[RetrievalHit] = []
        self._load_chunks()

    def _load_chunks(self) -> None:
        chunks: List[RetrievalHit] = []
        for concept in self.bundle.concepts:
            try:
                document_access = concept.document_access()
            except Exception:
                continue
            if not document_access.tenant_id or not document_access.acl_tags:
                continue
            for index, section in enumerate(concept.sections):
                text = section.text.strip()
                if not text:
                    continue
                chunks.append(
                    RetrievalHit(
                        chunk_id=f"{concept.concept_id}#{_slug(section.heading, 'section')}-{index}",
                        document_id=concept.document_id,
                        title=concept.title,
                        version=concept.version,
                        content=text,
                        document_access=document_access,
                        page=section.page,
                        section=section.heading,
                        score=None,
                        rank=0,
                        metadata={
                            "okf_concept": concept.concept_id,
                            "okf_type": concept.concept_type,
                            "okf_tags": list(concept.tags),
                            "okf_resource": concept.resource,
                        },
                        backend=self.backend,
                    )
                )
        self._chunks = chunks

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
        self.last_backend = self.backend
        terms = list(dict.fromkeys(tokenize(query)))
        if not terms:
            return RetrievalResult(
                hits=(),
                backend=self.backend,
                requested_k=k,
                candidate_count=len(self._chunks),
                denied_count=0,
                access_fingerprint=access.fingerprint(),
            )
        allowed: List[RetrievalHit] = []
        denied = 0
        for chunk in self._chunks:
            try:
                decision = authorize_document(chunk.document_access, access)
            except Exception:
                denied += 1
                continue
            if not decision.allowed:
                denied += 1
                continue
            allowed.append(chunk)
        if not allowed:
            return RetrievalResult(
                hits=(),
                backend=self.backend,
                requested_k=k,
                candidate_count=len(self._chunks),
                denied_count=denied,
                access_fingerprint=access.fingerprint(),
            )
        document_frequency: Dict[str, int] = {}
        for chunk in allowed:
            for term in set(tokenize(f"{chunk.title} {chunk.section} {chunk.content}")):
                if term in terms:
                    document_frequency[term] = document_frequency.get(term, 0) + 1
        import math

        total = max(1, len(allowed))
        scored: List[Tuple[float, RetrievalHit]] = []
        for chunk in allowed:
            haystack = f"{chunk.title} {chunk.section} {chunk.content}".casefold()
            score = 0.0
            for term in terms:
                if term not in haystack:
                    continue
                tf = haystack.count(term)
                idf = math.log(1.0 + total / max(1, document_frequency.get(term, 1)))
                boost = 2.0 if term in chunk.title.casefold() else 1.0
                score += (1.0 + math.log(1.0 + tf)) * idf * boost
            if score > 0:
                scored.append((score, chunk))
        scored.sort(key=lambda item: (-item[0], item[1].rank or 0, item[1].chunk_id))
        hits = tuple(
            RetrievalHit(
                chunk_id=chunk.chunk_id,
                document_id=chunk.document_id,
                title=chunk.title,
                version=chunk.version,
                content=chunk.content,
                document_access=chunk.document_access,
                page=chunk.page,
                section=chunk.section,
                score=round(score, 6),
                rank=rank,
                metadata=chunk.metadata,
                backend=self.backend,
            )
            for rank, (score, chunk) in enumerate(scored[:k], start=1)
        )
        return RetrievalResult(
            hits=hits,
            backend=self.backend,
            requested_k=k,
            candidate_count=len(self._chunks),
            denied_count=denied,
            policy_version=RETRIEVAL_POLICY_VERSION,
            access_fingerprint=access.fingerprint(),
        )


def bundle_checksum(bundle_dir: str | Path) -> str:
    """Return a deterministic checksum over concept paths and bytes."""

    root = Path(bundle_dir)
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*.md")):
        digest.update(path.relative_to(root).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def export_date_slug(value: Optional[date] = None) -> str:
    return (value or date.today()).isoformat()
