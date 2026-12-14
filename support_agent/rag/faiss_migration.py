"""Offline metadata migration for the legacy FAISS index.

The original demo index stores PDF text and vectors but no tenant, ACL,
document, version, or chunk metadata.  This module builds a metadata-complete
candidate without changing the vector index, validates it against the original,
and optionally performs a journaled cutover with rollback.

It never loads an embedding provider and never calls the network.  The vector
file is copied byte-for-byte; only the pickle docstore is rewritten.
"""

from __future__ import annotations

import hashlib
import json
import os
import pickle
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import yaml
from langchain_community.docstore.in_memory import InMemoryDocstore
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from .access import RetrievalAccess
from .manifest import Manifest, ManifestError, load_manifest
from .models import DocumentSpec
from .retrieval import (
    FaissRetriever,
    _as_page,
    document_id_from_source,
    legacy_chunk_id,
)

INDEX_FILE = "index.faiss"
DOCSTORE_FILE = "index.pkl"
METADATA_SCHEMA_VERSION = 1
LEGACY_SECTION = "Knowledge base"
LEGACY_SECTION_SOURCE = "legacy_default"
DEFAULT_KS = (1, 3, 5, 10)
REQUIRED_METADATA = (
    "metadata_schema_version",
    "tenant_id",
    "acl_tags",
    "document_id",
    "document_version_id",
    "version",
    "chunk_id",
    "title",
    "source",
    "source_type",
    "source_checksum",
    "page",
    "page_label",
    "total_pages",
    "section",
    "section_source",
    "embedding_dim",
    "embedding_model_verified",
    "corpus_version",
    "synthetic",
    "owner",
    "language",
    "tags",
    "legacy_index",
    "metadata_provenance",
)
METADATA_CLASSES = {
    "verified_from_manifest": [
        "document_id",
        "tenant_id",
        "acl_tags",
        "title",
        "version",
        "source",
        "source_type",
        "synthetic",
        "source_checksum",
        "corpus_version",
        "owner",
        "language",
        "tags",
    ],
    "verified_from_legacy_index": [
        "page",
        "page_label",
        "total_pages",
        "embedding_dim",
    ],
    "derived": ["document_version_id", "chunk_id"],
    "legacy_default": ["section"],
    "inferred_not_verified": ["embedding_model"],
    "migration_constants": [
        "metadata_schema_version",
        "section_source",
        "embedding_model_verified",
        "legacy_index",
        "metadata_provenance",
    ],
}


class MigrationError(RuntimeError):
    """Raised when a migration cannot be built, validated, or rolled back safely."""


@dataclass(frozen=True)
class MigrationPlan:
    manifest: Manifest
    spec: DocumentSpec
    source_dir: Path
    candidate_dir: Path
    backup_dir: Path
    journal_path: Path
    provenance: Dict[str, str]
    source_hashes: Dict[str, str]
    source_index: Any
    source_docstore: InMemoryDocstore
    source_mapping: Dict[int, str]
    source_documents: Tuple[Document, ...]
    page_count: int
    embedding_model: Optional[str]


@dataclass(frozen=True)
class IndexSnapshot:
    directory: Path
    index: Any
    docstore: InMemoryDocstore
    mapping: Dict[int, str]
    documents: Tuple[Document, ...]
    hashes: Dict[str, str]

    @property
    def dimension(self) -> int:
        return int(self.index.d)

    @property
    def count(self) -> int:
        return int(self.index.ntotal)


class _NoopEmbeddings(Embeddings):
    """Embedding object used only to construct a FAISS wrapper, never called."""

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        raise AssertionError("embedding provider calls are forbidden during migration")

    def embed_query(self, text: str) -> List[float]:
        raise AssertionError("embedding provider calls are forbidden during migration")


class _StaticVectorStore:
    """Offline vectorstore stub for adapter-contract validation."""

    def __init__(self, documents: Sequence[Document]) -> None:
        self.documents = list(documents)

    def similarity_search_with_score(self, query: str, k: int = 4):
        return [(document, 0.5) for document in self.documents[:k]]


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _hashes(directory: Path) -> Dict[str, str]:
    return {
        "index_sha256": sha256_file(directory / INDEX_FILE),
        "docstore_sha256": sha256_file(directory / DOCSTORE_FILE),
    }


def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True, default=str)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _rename_path(source: Path, destination: Path) -> None:
    os.replace(source, destination)


def _read_raw_manifest(path: Path) -> Mapping[str, Any]:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise MigrationError(f"invalid manifest YAML: {exc}") from exc
    if not isinstance(raw, Mapping):
        raise MigrationError("manifest must be a mapping")
    return raw


def _raw_document(
    raw: Mapping[str, Any], document_id: str
) -> Mapping[str, Any]:
    documents = raw.get("documents")
    if not isinstance(documents, list):
        raise MigrationError("manifest documents must be a list")
    for item in documents:
        if isinstance(item, Mapping) and item.get("id") == document_id:
            return item
    raise MigrationError(f"document {document_id!r} is missing from the manifest")


def _field_source(
    raw: Mapping[str, Any],
    document: Mapping[str, Any],
    document_id: str,
    field: str,
    *,
    default_key: Optional[str] = None,
) -> Optional[str]:
    if field in document and document[field] is not None:
        return f"manifest.documents[{document_id}].{field}"
    defaults = raw.get("defaults")
    if default_key and isinstance(defaults, Mapping):
        if default_key in defaults and defaults[default_key] is not None:
            return f"manifest.defaults.{default_key}"
    return None


def _manifest_provenance(
    manifest_path: Path,
    document_id: str,
) -> Dict[str, str]:
    raw = _read_raw_manifest(manifest_path)
    document = _raw_document(raw, document_id)

    tenant_source = _field_source(
        raw, document, document_id, "tenant_id", default_key="tenant_id"
    )
    acl_source = _field_source(
        raw, document, document_id, "acl_tags", default_key="acl_tags"
    )
    if tenant_source is None:
        raise MigrationError(
            "manifest must explicitly configure tenant_id at the document or "
            "defaults level; refusing to use an implicit fallback"
        )
    if acl_source is None:
        raise MigrationError(
            "manifest must explicitly configure acl_tags at the document or "
            "defaults level; refusing to use an implicit fallback"
        )

    required_sources = {}
    for field in (
        "id",
        "title",
        "version",
        "source",
        "type",
        "synthetic",
    ):
        source = _field_source(raw, document, document_id, field)
        if source is None:
            raise MigrationError(
                f"manifest document {document_id!r} must explicitly set {field}"
            )
        required_sources[field] = source

    provenance = {
        "document_id": required_sources["id"],
        "tenant_id": tenant_source,
        "acl_tags": acl_source,
        "title": required_sources["title"],
        "version": required_sources["version"],
        "source": required_sources["source"],
        "source_type": required_sources["type"],
        "synthetic": required_sources["synthetic"],
        "owner": _field_source(
            raw, document, document_id, "owner", default_key="owner"
        )
        or "manifest_loader_default:owner",
        "language": _field_source(
            raw, document, document_id, "language", default_key="language"
        )
        or "manifest_loader_default:language",
        "tags": _field_source(
            raw, document, document_id, "tags", default_key="tags"
        )
        or "manifest_loader_default:tags(empty)",
        "corpus_version": "manifest.version",
        "source_checksum": "manifest_loader:sha256(source_file)",
        "page": "legacy_index.document.metadata.page",
        "page_label": "legacy_index.document.metadata.page_label",
        "total_pages": "legacy_index.document.metadata.total_pages",
        "section": "legacy_default",
        "section_source": "migration_constant:legacy_default",
        "chunk_id": "derived:sha256(document_id|page_label|content)",
        "document_version_id": "derived:document_id@version",
        "embedding_dim": "legacy_index.index.d",
        "embedding_model": "not recorded in legacy index",
        "embedding_model_verified": "migration_constant:false",
        "metadata_schema_version": "migration_constant",
        "metadata_provenance": "migration_constant:field_sources",
        "legacy_index": "migration_constant",
    }
    return {key: value for key, value in provenance.items() if value is not None}


def _load_index_snapshot(directory: Path) -> IndexSnapshot:
    directory = Path(directory).resolve()
    index_path = directory / INDEX_FILE
    docstore_path = directory / DOCSTORE_FILE
    if not index_path.is_file() or not docstore_path.is_file():
        raise MigrationError(
            f"FAISS index files are missing from {directory}: "
            f"{INDEX_FILE}, {DOCSTORE_FILE}"
        )

    import faiss

    index = faiss.read_index(str(index_path))
    try:
        with docstore_path.open("rb") as handle:
            payload = pickle.load(handle)  # noqa: S301 - trusted local artifact
    except Exception as exc:
        raise MigrationError(
            f"could not deserialize FAISS docstore: {type(exc).__name__}"
        ) from exc
    if not isinstance(payload, tuple) or len(payload) != 2:
        raise MigrationError("FAISS docstore pickle must contain a 2-tuple")
    docstore, raw_mapping = payload
    if not isinstance(docstore, InMemoryDocstore):
        raise MigrationError(
            "FAISS docstore must be an InMemoryDocstore for this migration"
        )
    if not isinstance(raw_mapping, dict):
        raise MigrationError("FAISS index_to_docstore_id mapping must be a dict")
    mapping = {int(key): str(value) for key, value in raw_mapping.items()}

    count = int(index.ntotal)
    if count <= 0:
        raise MigrationError("FAISS index is empty")
    if int(index.d) <= 0:
        raise MigrationError("FAISS index dimension is invalid")
    if set(mapping) != set(range(count)):
        raise MigrationError(
            "FAISS index_to_docstore_id keys do not match the vector count"
        )
    if len(set(mapping.values())) != len(mapping):
        raise MigrationError("FAISS docstore mapping contains duplicate IDs")

    docstore_items = getattr(docstore, "_dict", None)
    if not isinstance(docstore_items, dict):
        raise MigrationError("InMemoryDocstore does not expose its document map")
    if set(docstore_items) != set(mapping.values()):
        raise MigrationError(
            "FAISS docstore contents do not exactly match the index mapping"
        )

    documents: List[Document] = []
    for position in range(count):
        document = docstore.search(mapping[position])
        if not isinstance(document, Document):
            raise MigrationError(
                f"FAISS docstore entry {mapping[position]!r} is not a Document"
            )
        documents.append(document)

    sources = {
        str(document.metadata.get("source") or "").strip()
        for document in documents
    }
    if len(sources) != 1 or "" in sources:
        raise MigrationError(
            "legacy index must contain exactly one non-empty source; "
            f"found {sorted(sources)}"
        )

    return IndexSnapshot(
        directory=directory,
        index=index,
        docstore=docstore,
        mapping=mapping,
        documents=tuple(documents),
        hashes=_hashes(directory),
    )


def _parsed_pdf_page_count(spec: DocumentSpec) -> int:
    if spec.source_type != "pdf":
        raise MigrationError(
            "P0-1 only migrates the single legacy PDF index; "
            f"found source type {spec.source_type!r}"
        )
    if spec.path is None or not spec.path.is_file():
        raise MigrationError(f"manifest source is missing: {spec.source}")
    from pypdf import PdfReader

    try:
        reader = PdfReader(str(spec.path))
    except Exception as exc:
        raise MigrationError(
            f"could not parse PDF {spec.source}: {type(exc).__name__}"
        ) from exc
    page_count = len(reader.pages)
    if page_count <= 0:
        raise MigrationError(f"PDF {spec.source} has no pages")
    return page_count


def _validate_page_metadata(
    document: Document, page_count: int, *, label: str
) -> Tuple[int, Any, int]:
    metadata = document.metadata
    page = metadata.get("page")
    page_label = metadata.get("page_label")
    total_pages = metadata.get("total_pages")
    if isinstance(page, bool) or not isinstance(page, int):
        raise MigrationError(f"{label}.page must be an integer")
    if page < 0 or page >= page_count:
        raise MigrationError(f"{label}.page {page} is outside 0..{page_count - 1}")
    if isinstance(total_pages, bool) or not isinstance(total_pages, int):
        raise MigrationError(f"{label}.total_pages must be an integer")
    if total_pages != page_count:
        raise MigrationError(
            f"{label}.total_pages {total_pages} does not match parsed PDF "
            f"page count {page_count}"
        )
    try:
        page_label_number = int(str(page_label).strip())
    except (TypeError, ValueError) as exc:
        raise MigrationError(f"{label}.page_label must be numeric") from exc
    if page_label_number != page + 1:
        raise MigrationError(
            f"{label}.page_label {page_label!r} does not match 1-based page "
            f"{page + 1}"
        )
    return page, page_label, total_pages


def _authoritative_spec(
    manifest: Manifest,
    source: str,
    document_id: Optional[str],
) -> DocumentSpec:
    if document_id:
        spec = manifest.document(document_id)
        if spec is None:
            raise MigrationError(
                f"document {document_id!r} is missing from the manifest"
            )
    else:
        matches = [
            document for document in manifest.documents if document.source == source
        ]
        if len(matches) != 1:
            raise MigrationError(
                "legacy source must map to exactly one manifest document; "
                f"found {len(matches)} for {source!r}; pass --document-id"
            )
        spec = matches[0]

    if spec.source != source:
        raise MigrationError(
            f"manifest document {spec.id!r} source {spec.source!r} does not "
            f"match legacy index source {source!r}"
        )
    if spec.source_type != "pdf":
        raise MigrationError(
            f"manifest document {spec.id!r} is not a PDF; P0-1 only migrates "
            "the legacy PDF index"
        )
    if spec.path is None or not spec.path.is_file():
        raise MigrationError(f"manifest source file is missing: {spec.source}")
    if spec.checksum != sha256_file(spec.path):
        raise MigrationError(
            f"manifest checksum does not match source file {spec.source}"
        )
    legacy_document_id = document_id_from_source(spec.source)
    if spec.id != legacy_document_id:
        raise MigrationError(
            f"manifest document_id {spec.id!r} does not match the legacy "
            f"adapter identity {legacy_document_id!r} for {spec.source!r}; "
            "refusing to change document identity during this migration"
        )
    if not spec.tenant_id.strip():
        raise MigrationError("authoritative manifest tenant_id is empty")
    if not spec.acl_tags:
        raise MigrationError("authoritative manifest acl_tags is empty")
    return spec


def load_migration_plan(
    *,
    manifest_path: str | Path,
    source_dir: str | Path,
    candidate_dir: str | Path,
    backup_dir: str | Path,
    journal_path: str | Path,
    document_id: Optional[str] = None,
    embedding_model: Optional[str] = None,
) -> MigrationPlan:
    manifest_path = Path(manifest_path).resolve()
    source_dir = Path(source_dir).resolve()
    candidate_dir = Path(candidate_dir).resolve()
    backup_dir = Path(backup_dir).resolve()
    journal_path = Path(journal_path).resolve()

    if candidate_dir == source_dir or backup_dir == source_dir:
        raise MigrationError("candidate and backup paths must differ from source")
    if candidate_dir.exists():
        raise MigrationError(f"candidate path already exists: {candidate_dir}")
    if backup_dir.exists():
        raise MigrationError(f"backup path already exists: {backup_dir}")
    if journal_path.exists():
        raise MigrationError(f"journal path already exists: {journal_path}")

    try:
        manifest = load_manifest(manifest_path)
    except ManifestError as exc:
        raise MigrationError(str(exc)) from exc

    snapshot = _load_index_snapshot(source_dir)
    source = next(
        str(document.metadata.get("source") or "").strip()
        for document in snapshot.documents
    )
    spec = _authoritative_spec(manifest, source, document_id)
    provenance = _manifest_provenance(manifest_path, spec.id)
    page_count = _parsed_pdf_page_count(spec)

    for position, document in enumerate(snapshot.documents):
        _validate_page_metadata(
            document,
            page_count,
            label=f"legacy_index[{position}]",
        )

    if embedding_model is not None:
        provenance["embedding_model"] = (
            "operator-supplied legacy model; not stored in the index"
        )

    return MigrationPlan(
        manifest=manifest,
        spec=spec,
        source_dir=source_dir,
        candidate_dir=candidate_dir,
        backup_dir=backup_dir,
        journal_path=journal_path,
        provenance=provenance,
        source_hashes=snapshot.hashes,
        source_index=snapshot.index,
        source_docstore=snapshot.docstore,
        source_mapping=snapshot.mapping,
        source_documents=snapshot.documents,
        page_count=page_count,
        embedding_model=embedding_model,
    )


def _migrated_documents(
    plan: MigrationPlan,
) -> Tuple[InMemoryDocstore, Dict[int, str], Tuple[Document, ...]]:
    documents: Dict[str, Document] = {}
    migrated: List[Document] = []
    seen_chunk_ids: set[str] = set()

    for position in range(plan.source_index.ntotal):
        docstore_id = plan.source_mapping[position]
        original = plan.source_docstore.search(docstore_id)
        if not isinstance(original, Document):
            raise MigrationError(f"missing document at vector position {position}")

        page, page_label, total_pages = _validate_page_metadata(
            original,
            plan.page_count,
            label=f"legacy_index[{position}]",
        )
        adapter_page = int(str(page_label).strip())
        chunk_id = legacy_chunk_id(
            plan.spec.id, adapter_page, original.page_content
        )
        if chunk_id in seen_chunk_ids:
            raise MigrationError(
                f"duplicate derived chunk_id {chunk_id!r}; refusing migration"
            )
        seen_chunk_ids.add(chunk_id)

        metadata = dict(original.metadata)
        legacy_title = str(metadata.get("title") or "")
        if legacy_title and legacy_title != plan.spec.title:
            metadata["legacy_pdf_title"] = legacy_title
        metadata.update(
            {
                "metadata_schema_version": METADATA_SCHEMA_VERSION,
                "tenant_id": plan.spec.tenant_id,
                "acl_tags": list(plan.spec.acl_tags),
                "document_id": plan.spec.id,
                "document_version_id": plan.spec.version_id,
                "version": plan.spec.version,
                "chunk_id": chunk_id,
                "title": plan.spec.title,
                "source": plan.spec.source,
                "source_type": plan.spec.source_type,
                "source_checksum": plan.spec.checksum,
                "page": page,
                "page_label": page_label,
                "total_pages": total_pages,
                "section": LEGACY_SECTION,
                "section_source": LEGACY_SECTION_SOURCE,
                "embedding_dim": int(plan.source_index.d),
                "corpus_version": plan.manifest.version,
                "synthetic": plan.spec.synthetic,
                "owner": plan.spec.owner,
                "language": plan.spec.language,
                "tags": list(plan.spec.tags),
                "legacy_index": True,
                "metadata_provenance": dict(plan.provenance),
            }
        )
        if plan.embedding_model:
            metadata["embedding_model"] = plan.embedding_model
            metadata["embedding_model_verified"] = False
        else:
            metadata["embedding_model_verified"] = False

        migrated_document = Document(
            page_content=original.page_content,
            metadata=metadata,
        )
        documents[docstore_id] = migrated_document
        migrated.append(migrated_document)

    return InMemoryDocstore(documents), dict(plan.source_mapping), tuple(migrated)


def build_candidate(plan: MigrationPlan) -> Dict[str, Any]:
    if plan.candidate_dir.exists():
        raise MigrationError(f"candidate path already exists: {plan.candidate_dir}")
    plan.candidate_dir.mkdir(parents=True)
    try:
        shutil.copy2(plan.source_dir / INDEX_FILE, plan.candidate_dir / INDEX_FILE)
        docstore, mapping, documents = _migrated_documents(plan)
        with (plan.candidate_dir / DOCSTORE_FILE).open("wb") as handle:
            pickle.dump((docstore, mapping), handle)
        return {
            "path": str(plan.candidate_dir),
            "documents": len(documents),
            "dimension": int(plan.source_index.d),
            "hashes": _hashes(plan.candidate_dir),
        }
    except Exception:
        shutil.rmtree(plan.candidate_dir, ignore_errors=True)
        raise


def _validate_candidate_metadata(
    plan: MigrationPlan,
    snapshot: IndexSnapshot,
) -> Dict[str, Any]:
    seen_chunk_ids: set[str] = set()
    for position, document in enumerate(snapshot.documents):
        metadata = document.metadata
        missing = [field for field in REQUIRED_METADATA if field not in metadata]
        if missing:
            raise MigrationError(
                f"candidate[{position}] is missing metadata: {missing}"
            )
        if metadata["metadata_schema_version"] != METADATA_SCHEMA_VERSION:
            raise MigrationError(
                f"candidate[{position}] has an unexpected metadata schema version"
            )
        if metadata["tenant_id"] != plan.spec.tenant_id:
            raise MigrationError(
                f"candidate[{position}] tenant_id does not match the manifest"
            )
        if list(metadata["acl_tags"]) != list(plan.spec.acl_tags):
            raise MigrationError(
                f"candidate[{position}] acl_tags do not match the manifest"
            )
        if metadata["document_id"] != plan.spec.id:
            raise MigrationError(
                f"candidate[{position}] document_id does not match the manifest"
            )
        if metadata["version"] != plan.spec.version:
            raise MigrationError(
                f"candidate[{position}] version does not match the manifest"
            )
        if metadata["document_version_id"] != plan.spec.version_id:
            raise MigrationError(
                f"candidate[{position}] document_version_id is inconsistent"
            )
        if metadata["title"] != plan.spec.title:
            raise MigrationError(
                f"candidate[{position}] title does not match the manifest"
            )
        if metadata["source"] != plan.spec.source:
            raise MigrationError(
                f"candidate[{position}] source does not match the manifest"
            )
        if metadata["source_type"] != plan.spec.source_type:
            raise MigrationError(
                f"candidate[{position}] source_type does not match the manifest"
            )
        if metadata["source_checksum"] != plan.spec.checksum:
            raise MigrationError(
                f"candidate[{position}] source_checksum does not match the manifest"
            )
        if metadata["section"] != LEGACY_SECTION:
            raise MigrationError(
                f"candidate[{position}] section must remain the legacy default"
            )
        if metadata["section_source"] != LEGACY_SECTION_SOURCE:
            raise MigrationError(
                f"candidate[{position}] section_source must be "
                f"{LEGACY_SECTION_SOURCE!r}"
            )
        if metadata["embedding_dim"] != snapshot.dimension:
            raise MigrationError(
                f"candidate[{position}] embedding_dim does not match the index"
            )
        if metadata["embedding_model_verified"] is not False:
            raise MigrationError(
                f"candidate[{position}] embedding_model_verified must be false"
            )
        if plan.embedding_model:
            if metadata.get("embedding_model") != plan.embedding_model:
                raise MigrationError(
                    f"candidate[{position}] embedding_model is inconsistent"
                )
        elif "embedding_model" in metadata:
            raise MigrationError(
                f"candidate[{position}] must not claim an embedding model"
            )
        if metadata["legacy_index"] is not True:
            raise MigrationError(
                f"candidate[{position}] must be marked as a legacy index entry"
            )
        if bool(metadata["synthetic"]) != bool(plan.spec.synthetic):
            raise MigrationError(
                f"candidate[{position}] synthetic flag does not match the manifest"
            )
        if metadata["owner"] != plan.spec.owner:
            raise MigrationError(
                f"candidate[{position}] owner does not match the manifest"
            )
        if metadata["language"] != plan.spec.language:
            raise MigrationError(
                f"candidate[{position}] language does not match the manifest"
            )
        if list(metadata["tags"]) != list(plan.spec.tags):
            raise MigrationError(
                f"candidate[{position}] tags do not match the manifest"
            )

        _, page_label, _ = _validate_page_metadata(
            document,
            plan.page_count,
            label=f"candidate[{position}]",
        )
        expected_chunk_id = legacy_chunk_id(
            plan.spec.id,
            int(str(page_label).strip()),
            document.page_content,
        )
        if metadata["chunk_id"] != expected_chunk_id:
            raise MigrationError(
                f"candidate[{position}] chunk_id is not the stable derived ID"
            )
        if metadata["chunk_id"] in seen_chunk_ids:
            raise MigrationError(
                f"candidate contains duplicate chunk_id {metadata['chunk_id']!r}"
            )
        seen_chunk_ids.add(metadata["chunk_id"])

        provenance = metadata["metadata_provenance"]
        if not isinstance(provenance, Mapping):
            raise MigrationError(
                f"candidate[{position}] metadata_provenance must be a mapping"
            )
        if dict(provenance) != plan.provenance:
            raise MigrationError(
                f"candidate[{position}] metadata_provenance does not match "
                "the migration plan"
            )

    sample_keys = (
        "tenant_id",
        "acl_tags",
        "document_id",
        "document_version_id",
        "version",
        "chunk_id",
        "title",
        "source",
        "source_checksum",
        "page",
        "page_label",
        "section",
        "section_source",
        "embedding_dim",
        "embedding_model_verified",
        "synthetic",
        "legacy_index",
    )
    sample = {
        key: snapshot.documents[0].metadata.get(key) for key in sample_keys
    }
    return {
        "required_fields": list(REQUIRED_METADATA),
        "coverage": 1.0,
        "documents": snapshot.count,
        "unique_chunk_ids": len(seen_chunk_ids),
        "tenant_id": plan.spec.tenant_id,
        "acl_tags": list(plan.spec.acl_tags),
        "tenant_id_source": plan.provenance["tenant_id"],
        "acl_tags_source": plan.provenance["acl_tags"],
        "section": LEGACY_SECTION,
        "section_source": LEGACY_SECTION_SOURCE,
        "embedding_dim": snapshot.dimension,
        "embedding_model": plan.embedding_model,
        "embedding_model_verified": False,
        "sample": sample,
    }


def _vector_parity(
    reference: IndexSnapshot, candidate: IndexSnapshot
) -> Dict[str, Any]:
    if reference.count != candidate.count:
        raise MigrationError("candidate vector count differs from the reference")
    if reference.dimension != candidate.dimension:
        raise MigrationError("candidate vector dimension differs from the reference")
    reference_vectors = reference.index.reconstruct_n(0, reference.count)
    candidate_vectors = candidate.index.reconstruct_n(0, candidate.count)
    equal = np.array_equal(reference_vectors, candidate_vectors)
    if not equal:
        raise MigrationError("candidate vector values differ from the reference")
    return {
        "vectors_equal": True,
        "vectors": int(candidate.count),
        "dimension": candidate.dimension,
        "max_abs_delta": 0.0,
    }


def _content_parity(
    reference: IndexSnapshot, candidate: IndexSnapshot
) -> Dict[str, Any]:
    if reference.mapping != candidate.mapping:
        raise MigrationError(
            "candidate docstore IDs differ from the reference mapping"
        )
    for position in range(reference.count):
        if (
            reference.documents[position].page_content
            != candidate.documents[position].page_content
        ):
            raise MigrationError(
                f"candidate[{position}] page content differs from the reference"
            )
    return {
        "page_content_equal": True,
        "docstore_ids_equal": True,
        "documents": int(candidate.count),
    }


def _faiss_wrapper(snapshot: IndexSnapshot):
    from langchain_community.vectorstores import FAISS

    return FAISS(
        _NoopEmbeddings(),
        snapshot.index,
        snapshot.docstore,
        snapshot.mapping,
    )


def _retrieval_parity(
    reference: IndexSnapshot,
    candidate: IndexSnapshot,
) -> Dict[str, Any]:
    reference_store = _faiss_wrapper(reference)
    candidate_store = _faiss_wrapper(candidate)
    probe_count = reference.count
    mismatches: List[Dict[str, Any]] = []
    max_score_delta = 0.0

    for position in range(probe_count):
        vector = reference.index.reconstruct(position).tolist()
        for k in DEFAULT_KS:
            old_hits = reference_store.similarity_search_with_score_by_vector(
                vector, k=k
            )
            new_hits = candidate_store.similarity_search_with_score_by_vector(
                vector, k=k
            )
            if len(old_hits) != len(new_hits):
                mismatches.append(
                    {
                        "probe": position,
                        "k": k,
                        "reason": "hit_count",
                        "old": len(old_hits),
                        "new": len(new_hits),
                    }
                )
                continue
            for rank, ((old_doc, old_score), (new_doc, new_score)) in enumerate(
                zip(old_hits, new_hits), start=1
            ):
                score_delta = abs(float(old_score) - float(new_score))
                max_score_delta = max(max_score_delta, score_delta)
                old_metadata = old_doc.metadata
                new_metadata = new_doc.metadata
                if (
                    old_doc.page_content != new_doc.page_content
                    or old_metadata.get("page") != new_metadata.get("page")
                    or old_metadata.get("page_label")
                    != new_metadata.get("page_label")
                    or score_delta > 1e-6
                ):
                    mismatches.append(
                        {
                            "probe": position,
                            "k": k,
                            "rank": rank,
                            "reason": "document_or_score",
                            "score_delta": score_delta,
                        }
                    )
            if len(mismatches) >= 10:
                break
        if len(mismatches) >= 10:
            break

    if mismatches:
        raise MigrationError(
            f"retrieval parity failed with {len(mismatches)} mismatches"
        )
    return {
        "probe_count": probe_count,
        "k_values": list(DEFAULT_KS),
        "comparisons": probe_count * len(DEFAULT_KS),
        "all_match": True,
        "mismatches": 0,
        "max_score_delta": max_score_delta,
    }


def _adapter_contract(
    candidate: IndexSnapshot, access: RetrievalAccess
) -> Dict[str, Any]:
    retriever = FaissRetriever(
        vectorstore=_StaticVectorStore(candidate.documents)
    )
    result = retriever.search(
        "migration contract probe",
        access=access,
        k=min(3, candidate.count),
    )
    hits = list(result.hits)
    if not hits:
        raise MigrationError("adapter contract check returned no hits")
    citations = [hit.citation() for hit in hits]
    for hit, citation in zip(hits, citations):
        if not citation.get("document_id") or not citation.get("chunk_id"):
            raise MigrationError("adapter citation is missing document or chunk ID")
        if citation.get("version") != hit.version:
            raise MigrationError("adapter citation version is inconsistent")
        if citation.get("section") != LEGACY_SECTION:
            raise MigrationError("adapter citation section is not the legacy default")
    return {
        "ok": True,
        "sample": citations[0],
    }


def _chunk_id_parity(
    reference: IndexSnapshot, candidate: IndexSnapshot
) -> Dict[str, Any]:
    legacy_ids = []
    for document in reference.documents:
        metadata = dict(document.metadata or {})
        source = str(metadata.get("source") or "vpn_user_guide.pdf")
        document_id = str(
            metadata.get("document_id") or document_id_from_source(source)
        )
        legacy_ids.append(
            legacy_chunk_id(
                document_id,
                _as_page(metadata),
                str(document.page_content or ""),
            )
        )
    migrated_ids = [
        str(document.metadata.get("chunk_id") or "")
        for document in candidate.documents
    ]
    if legacy_ids != migrated_ids:
        mismatch = next(
            (
                {
                    "position": position,
                    "legacy": legacy_id,
                    "migrated": migrated_id,
                }
                for position, (legacy_id, migrated_id) in enumerate(
                    zip(legacy_ids, migrated_ids)
                )
                if legacy_id != migrated_id
            ),
            {"legacy_count": len(legacy_ids), "migrated_count": len(migrated_ids)},
        )
        raise MigrationError(
            f"migrated chunk IDs do not match the legacy adapter: {mismatch}"
        )
    return {
        "matches": True,
        "documents": len(legacy_ids),
        "sample": legacy_ids[0],
    }


def validate_candidate(
    plan: MigrationPlan,
    *,
    candidate_dir: Optional[Path] = None,
    reference_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    candidate_path = Path(candidate_dir or plan.candidate_dir).resolve()
    reference_path = Path(reference_dir or plan.source_dir).resolve()
    reference = _load_index_snapshot(reference_path)
    candidate = _load_index_snapshot(candidate_path)

    if candidate.hashes["index_sha256"] != reference.hashes["index_sha256"]:
        raise MigrationError(
            "candidate index.faiss is not byte-identical to the reference"
        )
    if candidate.count != reference.count:
        raise MigrationError("candidate document count differs from the reference")
    if candidate.dimension != reference.dimension:
        raise MigrationError("candidate dimension differs from the reference")

    metadata = _validate_candidate_metadata(plan, candidate)
    content = _content_parity(reference, candidate)
    vectors = _vector_parity(reference, candidate)
    parity = _retrieval_parity(reference, candidate)
    chunk_ids = _chunk_id_parity(reference, candidate)
    access = RetrievalAccess(
        tenant_id=plan.spec.tenant_id,
        principal_id="svc:faiss-migration",
        acl_tags=tuple(plan.spec.acl_tags),
    )
    adapter = _adapter_contract(candidate, access)

    return {
        "ok": True,
        "candidate": {
            "path": str(candidate_path),
            "documents": candidate.count,
            "dimension": candidate.dimension,
            "hashes": candidate.hashes,
        },
        "metadata": metadata,
        "content_parity": content,
        "vector_values": vectors,
        "retrieval_parity": parity,
        "chunk_id_parity": chunk_ids,
        "adapter_contract": adapter,
    }


def _journal_payload(
    plan: MigrationPlan,
    candidate_info: Mapping[str, Any],
    *,
    state: str,
) -> Dict[str, Any]:
    return {
        "version": 1,
        "kind": "legacy_faiss_metadata_migration",
        "state": state,
        "created_at": _utc_iso(),
        "manifest_path": str(plan.manifest.path),
        "document_id": plan.spec.id,
        "source_dir": str(plan.source_dir),
        "candidate_dir": str(plan.candidate_dir),
        "backup_dir": str(plan.backup_dir),
        "source_hashes": dict(plan.source_hashes),
        "candidate_hashes": dict(candidate_info["hashes"]),
    }


def _write_journal(plan: MigrationPlan, payload: Mapping[str, Any]) -> None:
    _atomic_write_json(plan.journal_path, payload)


def _write_backup_record(
    plan: MigrationPlan, *, backup_hashes: Mapping[str, str]
) -> Path:
    record_path = plan.backup_dir.parent / f"{plan.backup_dir.name}.json"
    _atomic_write_json(
        record_path,
        {
            "kind": "legacy_faiss_backup",
            "created_at": _utc_iso(),
            "backup_dir": str(plan.backup_dir),
            "original_source_dir": str(plan.source_dir),
            "document_id": plan.spec.id,
            "manifest_path": str(plan.manifest.path),
            "hashes": dict(backup_hashes),
        },
    )
    return record_path


def _verify_backup(plan: MigrationPlan) -> Dict[str, str]:
    backup_hashes = _hashes(plan.backup_dir)
    if backup_hashes != plan.source_hashes:
        raise MigrationError("backup hashes do not match the original index")
    return backup_hashes


def _restore_after_failure(
    plan: MigrationPlan,
    candidate_info: Mapping[str, Any],
    *,
    state_before_failure: str,
) -> str:
    failed_path = plan.source_dir.parent / (
        f"{plan.source_dir.name}.failed-{_utc_stamp()}"
    )
    try:
        if plan.source_dir.exists() and plan.backup_dir.exists():
            _rename_path(plan.source_dir, failed_path)
        if not plan.source_dir.exists() and plan.backup_dir.exists():
            _rename_path(plan.backup_dir, plan.source_dir)
        restored_hashes = _hashes(plan.source_dir)
        if restored_hashes != plan.source_hashes:
            raise MigrationError("restored index hashes do not match the original")
        _write_journal(
            plan,
            {
                **_journal_payload(
                    plan,
                    candidate_info,
                    state="rolled_back",
                ),
                "failed_cutover_state": state_before_failure,
                "failed_candidate_dir": str(failed_path)
                if failed_path.exists()
                else None,
            },
        )
        return "rolled_back"
    except Exception as exc:
        try:
            _write_journal(
                plan,
                {
                    **_journal_payload(
                        plan,
                        candidate_info,
                        state="manual_recovery_required",
                    ),
                    "failed_cutover_state": state_before_failure,
                    "error": f"{type(exc).__name__}: {exc}",
                },
            )
        except Exception:
            pass
        raise MigrationError(
            "cutover failed and automatic rollback also failed; use "
            f"--recover {plan.journal_path} or restore {plan.backup_dir}"
        ) from exc


def perform_cutover(
    plan: MigrationPlan,
    candidate_info: Mapping[str, Any],
    *,
    rename: Callable[[Path, Path], None] = _rename_path,
) -> Dict[str, Any]:
    if plan.backup_dir.exists() or plan.journal_path.exists():
        raise MigrationError("backup or journal path already exists")
    if not plan.candidate_dir.is_dir():
        raise MigrationError(f"candidate directory is missing: {plan.candidate_dir}")

    _write_journal(plan, _journal_payload(plan, candidate_info, state="prepared"))
    state = "prepared"
    try:
        rename(plan.source_dir, plan.backup_dir)
        state = "source_moved"
        _write_journal(
            plan,
            _journal_payload(plan, candidate_info, state="source_moved"),
        )
        backup_hashes = _verify_backup(plan)
        backup_record = _write_backup_record(
            plan, backup_hashes=backup_hashes
        )
        state = "backup_verified"
        _write_journal(
            plan,
            _journal_payload(plan, candidate_info, state="backup_verified"),
        )

        rename(plan.candidate_dir, plan.source_dir)
        state = "candidate_moved"
        _write_journal(
            plan,
            _journal_payload(plan, candidate_info, state="candidate_moved"),
        )

        post_cutover = validate_candidate(
            plan,
            candidate_dir=plan.source_dir,
            reference_dir=plan.backup_dir,
        )
        _write_journal(
            plan,
            {
                **_journal_payload(plan, candidate_info, state="complete"),
                "backup_record": str(backup_record),
                "post_cutover_validation": post_cutover,
            },
        )
        return {
            "applied": True,
            "state": "complete",
            "backup_dir": str(plan.backup_dir),
            "backup_record": str(backup_record),
            "journal": str(plan.journal_path),
            "backup_hashes": backup_hashes,
            "post_cutover_validation": post_cutover,
        }
    except Exception:
        if state == "prepared":
            _write_journal(
                plan,
                _journal_payload(plan, candidate_info, state="failed_no_cutover"),
            )
            raise
        _restore_after_failure(plan, candidate_info, state_before_failure=state)
        raise


def recover_migration(journal_path: str | Path) -> Dict[str, Any]:
    journal_path = Path(journal_path).resolve()
    if not journal_path.is_file():
        raise MigrationError(f"journal not found: {journal_path}")
    payload = json.loads(journal_path.read_text(encoding="utf-8"))
    state = str(payload.get("state") or "")
    source_dir = Path(payload["source_dir"])
    backup_dir = Path(payload["backup_dir"])
    source_hashes = dict(payload.get("source_hashes") or {})
    candidate_hashes = dict(payload.get("candidate_hashes") or {})
    if not source_hashes or not candidate_hashes:
        raise MigrationError("journal is missing source or candidate hashes")

    if state in {"complete", "rolled_back"}:
        return {"state": state, "action": "none", "journal": str(journal_path)}

    if state in {"prepared", "failed_no_cutover"}:
        if source_dir.is_dir():
            if _hashes(source_dir) == source_hashes:
                return {
                    "state": state,
                    "action": "none",
                    "journal": str(journal_path),
                    "note": "candidate was validated but cutover had not started",
                }
            if (
                backup_dir.is_dir()
                and _hashes(backup_dir) == source_hashes
                and _hashes(source_dir) == candidate_hashes
            ):
                _atomic_write_json(
                    journal_path,
                    {**payload, "state": "complete", "recovered_at": _utc_iso()},
                )
                return {
                    "state": "complete",
                    "action": "completed",
                    "journal": str(journal_path),
                    "note": "journal lagged behind the completed cutover",
                }
            raise MigrationError(
                "journal is prepared but the source index has unexpected hashes"
            )
        if not backup_dir.is_dir():
            raise MigrationError(
                "journal is prepared but the source index and backup are missing"
            )
        if _hashes(backup_dir) != source_hashes:
            raise MigrationError("backup hashes do not match the journal")
        _rename_path(backup_dir, source_dir)
        if _hashes(source_dir) != source_hashes:
            raise MigrationError("restored source hashes do not match the journal")
        _atomic_write_json(
            journal_path,
            {
                **payload,
                "state": "rolled_back",
                "recovered_at": _utc_iso(),
                "recovery_note": (
                    "source move completed before the journal state was updated"
                ),
            },
        )
        return {
            "state": "rolled_back",
            "action": "restored_original",
            "journal": str(journal_path),
            "note": "source move completed before the journal state was updated",
        }

    if state in {"source_moved", "backup_verified"}:
        if source_dir.is_dir():
            if _hashes(source_dir) == candidate_hashes:
                _atomic_write_json(
                    journal_path,
                    {**payload, "state": "complete", "recovered_at": _utc_iso()},
                )
                return {
                    "state": "complete",
                    "action": "completed",
                    "journal": str(journal_path),
                }
            return _recover_rollback(payload, journal_path)
        if not backup_dir.is_dir():
            raise MigrationError("backup directory is missing during recovery")
        if _hashes(backup_dir) != source_hashes:
            raise MigrationError("backup hashes do not match the journal")
        _rename_path(backup_dir, source_dir)
        if _hashes(source_dir) != source_hashes:
            raise MigrationError("restored source hashes do not match the journal")
        _atomic_write_json(
            journal_path,
            {**payload, "state": "rolled_back", "recovered_at": _utc_iso()},
        )
        return {
            "state": "rolled_back",
            "action": "restored_original",
            "journal": str(journal_path),
        }

    if state == "candidate_moved":
        if not source_dir.is_dir():
            return _recover_rollback(payload, journal_path)
        if _hashes(source_dir) == candidate_hashes:
            _atomic_write_json(
                journal_path,
                {**payload, "state": "complete", "recovered_at": _utc_iso()},
            )
            return {
                "state": "complete",
                "action": "completed",
                "journal": str(journal_path),
            }
        return _recover_rollback(payload, journal_path)

    raise MigrationError(f"journal state is not recoverable: {state!r}")


def _recover_rollback(
    payload: Mapping[str, Any], journal_path: Path
) -> Dict[str, Any]:
    source_dir = Path(payload["source_dir"])
    backup_dir = Path(payload["backup_dir"])
    source_hashes = dict(payload.get("source_hashes") or {})
    if not backup_dir.is_dir():
        raise MigrationError("backup directory is missing during recovery")
    if _hashes(backup_dir) != source_hashes:
        raise MigrationError("backup hashes do not match the journal")

    discarded = None
    if source_dir.exists():
        discarded = source_dir.parent / (
            f"{source_dir.name}.failed-{_utc_stamp()}"
        )
        _rename_path(source_dir, discarded)
    _rename_path(backup_dir, source_dir)
    if _hashes(source_dir) != source_hashes:
        raise MigrationError("restored source hashes do not match the journal")
    _atomic_write_json(
        journal_path,
        {
            **payload,
            "state": "rolled_back",
            "recovered_at": _utc_iso(),
            "discarded_candidate": str(discarded) if discarded else None,
        },
    )
    return {
        "state": "rolled_back",
        "action": "restored_original",
        "journal": str(journal_path),
        "discarded_candidate": str(discarded) if discarded else None,
    }


def migrate(
    *,
    manifest_path: str | Path,
    source_dir: str | Path,
    document_id: Optional[str] = None,
    candidate_dir: Optional[str | Path] = None,
    backup_dir: Optional[str | Path] = None,
    journal_path: Optional[str | Path] = None,
    report_path: Optional[str | Path] = None,
    embedding_model: Optional[str] = None,
    apply: bool = False,
) -> Dict[str, Any]:
    """Build and validate a candidate; optionally cut over with rollback."""

    stamp = _utc_stamp()
    source_path = Path(source_dir)
    candidate_path = (
        Path(candidate_dir)
        if candidate_dir is not None
        else source_path.parent / f"{source_path.name}.candidate-{stamp}"
    )
    backup_path = (
        Path(backup_dir)
        if backup_dir is not None
        else source_path.parent / f"{source_path.name}.backup-{stamp}"
    )
    journal_file = (
        Path(journal_path)
        if journal_path is not None
        else source_path.parent / f"{source_path.name}.migration-{stamp}.json"
    )

    plan = load_migration_plan(
        manifest_path=manifest_path,
        source_dir=source_path,
        candidate_dir=candidate_path,
        backup_dir=backup_path,
        journal_path=journal_file,
        document_id=document_id,
        embedding_model=embedding_model,
    )
    candidate_info = build_candidate(plan)
    try:
        validation = validate_candidate(plan)
    except Exception:
        shutil.rmtree(plan.candidate_dir, ignore_errors=True)
        raise

    report: Dict[str, Any] = {
        "kind": "legacy_faiss_metadata_migration",
        "not_quality_evidence": True,
        "live_provider_calls": False,
        "embedding_calls": 0,
        "vector_values_modified": False,
        "generated_at": _utc_iso(),
        "dry_run": not apply,
        "manifest": {
            "path": str(plan.manifest.path),
            "version": plan.manifest.version,
            "document_id": plan.spec.id,
            "source": plan.spec.source,
            "source_type": plan.spec.source_type,
            "synthetic": plan.spec.synthetic,
        },
        "source": {
            "path": str(plan.source_dir),
            "documents": len(plan.source_documents),
            "dimension": int(plan.source_index.d),
            "source": plan.spec.source,
            "page_count": plan.page_count,
            "hashes": dict(plan.source_hashes),
        },
        "candidate": {
            "path": str(plan.candidate_dir),
            "documents": candidate_info["documents"],
            "dimension": candidate_info["dimension"],
            "hashes": dict(candidate_info["hashes"]),
        },
        "metadata": {
            **validation["metadata"],
            "classes": METADATA_CLASSES,
            "provenance": dict(plan.provenance),
        },
        "validation": validation,
        "cutover": {
            "applied": False,
            "candidate_removed_after_validation": not apply,
        },
        "caveats": [
            "This migration proves metadata and retrieval plumbing, not retrieval quality.",
            "The legacy index does not record its embedding model; only dimension 3072 is verified.",
            "The section label remains the legacy default 'Knowledge base'; it is not a parsed heading.",
            "The vector index file is copied byte-for-byte; no embeddings or provider calls are made.",
        ],
    }

    if apply:
        cutover = perform_cutover(plan, candidate_info)
        report["cutover"] = cutover
        report["backup"] = {
            "path": str(plan.backup_dir),
            "record": cutover["backup_record"],
            "hashes": cutover["backup_hashes"],
        }
        report["rollback_command"] = (
            "python migrate_faiss_index.py "
            f"--rollback {plan.backup_dir} --journal {plan.journal_path}"
        )
    else:
        shutil.rmtree(plan.candidate_dir, ignore_errors=True)

    if report_path is not None:
        _atomic_write_json(Path(report_path), report)
    return report


def rollback_migration(
    *,
    backup_dir: str | Path,
    target_dir: str | Path,
    journal_path: Optional[str | Path] = None,
) -> Dict[str, Any]:
    backup_dir = Path(backup_dir).resolve()
    target_dir = Path(target_dir).resolve()
    if not backup_dir.is_dir():
        raise MigrationError(f"backup directory not found: {backup_dir}")
    if backup_dir == target_dir:
        raise MigrationError("backup and target paths must differ")

    expected_hashes: Optional[Dict[str, str]] = None
    journal_payload: Optional[Dict[str, Any]] = None
    if journal_path is not None:
        journal_path = Path(journal_path).resolve()
        if not journal_path.is_file():
            raise MigrationError(f"journal not found: {journal_path}")
        journal_payload = json.loads(journal_path.read_text(encoding="utf-8"))
        if Path(journal_payload["backup_dir"]).resolve() != backup_dir:
            raise MigrationError("journal backup path does not match --backup")
        expected_hashes = dict(journal_payload.get("source_hashes") or {})
    else:
        record_path = backup_dir.parent / f"{backup_dir.name}.json"
        if record_path.is_file():
            record = json.loads(record_path.read_text(encoding="utf-8"))
            expected_hashes = dict(record.get("hashes") or {})
    if not expected_hashes:
        raise MigrationError(
            "cannot verify backup hashes; provide --journal or a backup record"
        )

    backup_hashes = _hashes(backup_dir)
    if backup_hashes != expected_hashes:
        raise MigrationError("backup hashes do not match the recorded original")

    discarded = None
    if target_dir.exists():
        discarded = target_dir.parent / (
            f"{target_dir.name}.rollback-discard-{_utc_stamp()}"
        )
        _rename_path(target_dir, discarded)

    _rename_path(backup_dir, target_dir)
    restored_hashes = _hashes(target_dir)
    if restored_hashes != expected_hashes:
        raise MigrationError("restored index hashes do not match the backup")

    if journal_path is not None and journal_payload is not None:
        _atomic_write_json(
            journal_path,
            {
                **journal_payload,
                "state": "rolled_back",
                "rolled_back_at": _utc_iso(),
                "rollback_discarded_target": str(discarded) if discarded else None,
            },
        )
    return {
        "rolled_back": True,
        "restored_dir": str(target_dir),
        "backup_dir": str(backup_dir),
        "discarded_target": str(discarded) if discarded else None,
        "restored_hashes": restored_hashes,
    }
