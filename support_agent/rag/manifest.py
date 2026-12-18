"""Manifest validation and path-safe corpus loading."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple

import yaml

from .models import DocumentSpec, ManifestDefaults

MAX_DOCUMENTS = 100
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_CHUNKS = 10_000
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")
EXTENSION_TYPES = {
    ".pdf": "pdf",
    ".md": "markdown",
    ".markdown": "markdown",
    ".html": "html",
    ".htm": "html",
}
SUPPORTED_TYPES = set(EXTENSION_TYPES.values())


class ManifestError(ValueError):
    """Raised when a corpus manifest is invalid or unsafe."""


@dataclass(frozen=True)
class Manifest:
    version: str
    path: Path
    base_dir: Path
    defaults: ManifestDefaults
    documents: Tuple[DocumentSpec, ...]
    active_document_ids: Tuple[str, ...] = ()

    @property
    def active_documents(self) -> Tuple[DocumentSpec, ...]:
        """Documents enabled for the active knowledge base.

        The manifest keeps the full corpus inventory for loaders and
        experiments; ``active_documents`` is the subset that ingestion and
        runtime retrieval may use.
        """

        if not self.active_document_ids:
            return self.documents
        active = set(self.active_document_ids)
        return tuple(doc for doc in self.documents if doc.id in active)

    def document(self, document_id: str) -> Optional[DocumentSpec]:
        return next(
            (doc for doc in self.documents if doc.id == document_id),
            None,
        )

    def active_document(self, document_id: str) -> Optional[DocumentSpec]:
        return next(
            (doc for doc in self.active_documents if doc.id == document_id),
            None,
        )


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _string(value: Any, field: str, default: str = "") -> str:
    if value is None:
        return default
    if not isinstance(value, str) or not value.strip():
        raise ManifestError(f"{field} must be a non-empty string")
    return value.strip()


def _string_list(value: Any, field: str, default: Iterable[str] = ()) -> Tuple[str, ...]:
    if value is None:
        return tuple(default)
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ManifestError(f"{field} must be a list of strings")
    cleaned = tuple(item.strip() for item in value if item.strip())
    return cleaned or tuple(default)


def _resolve_source(
    base_dir: Path,
    source: str,
    source_type: str,
    field: str,
) -> Path:
    candidate = Path(source)
    if candidate.is_absolute():
        raise ManifestError(f"{field} must be relative to the repository root")
    resolved = (base_dir / candidate).resolve()
    try:
        resolved.relative_to(base_dir.resolve())
    except ValueError as exc:
        raise ManifestError(f"{field} escapes the repository root") from exc
    if not resolved.exists() or not resolved.is_file():
        raise ManifestError(f"{field} does not exist: {source}")
    extension = resolved.suffix.lower()
    if extension not in EXTENSION_TYPES:
        raise ManifestError(
            f"{field} has an unsupported extension {extension!r}; "
            f"allowed: {sorted(EXTENSION_TYPES)}"
        )
    expected = EXTENSION_TYPES[extension]
    if expected != source_type:
        raise ManifestError(
            f"{field} type {source_type!r} does not match extension {extension!r}"
        )
    if resolved.stat().st_size > MAX_FILE_BYTES:
        raise ManifestError(f"{field} exceeds the 10 MB limit")
    return resolved


def load_manifest(
    path: str | Path,
    *,
    base_dir: Optional[str | Path] = None,
) -> Manifest:
    manifest_path = Path(path).resolve()
    if not manifest_path.exists():
        raise ManifestError(f"manifest not found: {path}")
    try:
        raw = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ManifestError(f"invalid YAML in {path}: {exc}") from exc
    if not isinstance(raw, Mapping):
        raise ManifestError("manifest must be a mapping")

    root = Path(base_dir).resolve() if base_dir else manifest_path.parent.parent
    version = _string(raw.get("version"), "version")
    defaults_raw = raw.get("defaults") or {}
    if not isinstance(defaults_raw, Mapping):
        raise ManifestError("defaults must be a mapping")
    defaults = ManifestDefaults(
        tenant_id=_string(defaults_raw.get("tenant_id"), "defaults.tenant_id", "demo"),
        acl_tags=_string_list(
            defaults_raw.get("acl_tags"), "defaults.acl_tags", ("employee",)
        ),
        owner=_string(defaults_raw.get("owner"), "defaults.owner", "IT Support"),
        language=_string(
            defaults_raw.get("language"), "defaults.language", "en"
        ),
    )

    documents_raw = raw.get("documents")
    if not isinstance(documents_raw, list) or not documents_raw:
        raise ManifestError("documents must be a non-empty list")
    if len(documents_raw) > MAX_DOCUMENTS:
        raise ManifestError(f"manifest exceeds the {MAX_DOCUMENTS}-document limit")

    documents = []
    seen_ids: set[str] = set()
    for index, item in enumerate(documents_raw):
        field = f"documents[{index}]"
        if not isinstance(item, Mapping):
            raise ManifestError(f"{field} must be a mapping")
        document_id = _string(item.get("id"), f"{field}.id")
        if not ID_PATTERN.match(document_id):
            raise ManifestError(
                f"{field}.id must match {ID_PATTERN.pattern!r}"
            )
        if document_id in seen_ids:
            raise ManifestError(f"duplicate document id: {document_id}")
        seen_ids.add(document_id)
        source = _string(item.get("source"), f"{field}.source")
        source_type = _string(item.get("type"), f"{field}.type").lower()
        if source_type not in SUPPORTED_TYPES:
            raise ManifestError(
                f"{field}.type must be one of {sorted(SUPPORTED_TYPES)}"
            )
        resolved = _resolve_source(root, source, source_type, f"{field}.source")
        title = _string(item.get("title"), f"{field}.title")
        doc_version = str(item.get("version") or "").strip()
        if not doc_version:
            raise ManifestError(f"{field}.version must be a non-empty string")
        checksum = sha256_bytes(resolved.read_bytes())
        documents.append(
            DocumentSpec(
                id=document_id,
                title=title,
                source=source,
                source_type=source_type,
                version=doc_version,
                owner=_string(
                    item.get("owner"), f"{field}.owner", defaults.owner
                ),
                tenant_id=_string(
                    item.get("tenant_id"),
                    f"{field}.tenant_id",
                    defaults.tenant_id,
                ),
                acl_tags=_string_list(
                    item.get("acl_tags"), f"{field}.acl_tags", defaults.acl_tags
                ),
                tags=_string_list(item.get("tags"), f"{field}.tags", ()),
                synthetic=bool(item.get("synthetic", True)),
                language=_string(
                    item.get("language"), f"{field}.language", defaults.language
                ),
                checksum=checksum,
                path=resolved,
            )
        )

    if len(documents) > MAX_DOCUMENTS:
        raise ManifestError(f"manifest exceeds the {MAX_DOCUMENTS}-document limit")

    active_raw = raw.get("active_documents")
    if active_raw is None:
        active_ids = tuple(document.id for document in documents)
    else:
        if not isinstance(active_raw, list) or not active_raw:
            raise ManifestError("active_documents must be a non-empty list")
        active_list: list[str] = []
        for index, item in enumerate(active_raw):
            if not isinstance(item, str) or not item.strip():
                raise ManifestError(
                    f"active_documents[{index}] must be a document id"
                )
            document_id = item.strip()
            if document_id not in seen_ids:
                raise ManifestError(
                    f"active_documents[{index}] references an unknown document: "
                    f"{document_id}"
                )
            if document_id in active_list:
                raise ManifestError(
                    f"active_documents contains a duplicate: {document_id}"
                )
            active_list.append(document_id)
        active_ids = tuple(active_list)

    return Manifest(
        version=version,
        path=manifest_path,
        base_dir=root,
        defaults=defaults,
        documents=tuple(documents),
        active_document_ids=active_ids,
    )


def manifest_summary(manifest: Manifest) -> Dict[str, Any]:
    by_type: Dict[str, int] = {}
    for document in manifest.documents:
        by_type[document.source_type] = by_type.get(document.source_type, 0) + 1
    active_by_type: Dict[str, int] = {}
    for document in manifest.active_documents:
        active_by_type[document.source_type] = (
            active_by_type.get(document.source_type, 0) + 1
        )
    return {
        "version": manifest.version,
        "documents": len(manifest.documents),
        "documents_by_type": by_type,
        "active_documents": len(manifest.active_documents),
        "active_document_ids": [doc.id for doc in manifest.active_documents],
        "active_documents_by_type": active_by_type,
        "synthetic_documents": sum(
            1 for document in manifest.documents if document.synthetic
        ),
        "restricted_documents": sum(
            1
            for document in manifest.documents
            if "employee" not in document.acl_tags
        ),
    }
