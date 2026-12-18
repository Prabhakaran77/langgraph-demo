"""Build, fingerprint, and refresh the runtime FAISS knowledge-base index.

The runtime loads one static FAISS directory. That index used to be built from
the PDF alone, so edits to the rest of the corpus were invisible until someone
rebuilt it by hand. This module builds the index from the full manifest, records
a corpus fingerprint beside it, and lets startup detect a stale index instead of
silently serving old content.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from langchain_core.documents import Document

from .chunking import chunk_document
from .embeddings import validate_embedding_vector
from .loaders import load_document
from .manifest import Manifest, load_manifest
from .models import Chunk, DocumentSpec, LoadedDocument

INDEX_METADATA_FILENAME = "nexus_index.json"
DEFAULT_INDEX_DIR = "faiss_index"
DEFAULT_MANIFEST_PATH = "corpus/manifest.yaml"
DEFAULT_EMBEDDING_MODEL = "gemini-embedding-2"
DEFAULT_STRATEGY = "recursive"
DEFAULT_BATCH_SIZE = 16
GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
_FINGERPRINT_VERSION = "nexus-faiss-index-v1"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def build_runtime_embeddings(
    *,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
) -> Any:
    """Build the exact embedding object used for both ingestion and queries.

    The runtime and the index builder must share this configuration: FAISS
    stores one embedding function and uses it for query vectors, so a different
    model or dimension at build time would silently corrupt retrieval.
    """

    from langchain_openai import OpenAIEmbeddings

    key = (
        api_key
        or os.getenv("GEMINI_API_KEY")
        or os.getenv("GOOGLE_API_KEY")
        or ""
    ).strip()
    if not key:
        raise RuntimeError(
            "GEMINI_API_KEY is required to embed the knowledge base"
        )
    resolved_model = (
        model
        or os.getenv("GEMINI_EMBEDDING_MODEL")
        or DEFAULT_EMBEDDING_MODEL
    ).strip()
    base_url = (
        os.getenv("GEMINI_EMBEDDING_BASE_URL") or GEMINI_OPENAI_BASE_URL
    ).strip()
    return OpenAIEmbeddings(
        model=resolved_model,
        base_url=base_url,
        api_key=key,
        check_embedding_ctx_length=False,
        model_kwargs={"encoding_format": "float"},
    )


def _chunk_metadata(
    spec: DocumentSpec,
    loaded: LoadedDocument,
    chunk: Chunk,
    corpus_version: str,
    strategy: str,
) -> Dict[str, Any]:
    metadata: Dict[str, Any] = {
        "source": spec.source,
        "source_type": spec.source_type,
        "title": spec.title,
        "document_id": spec.id,
        "document_version_id": spec.version_id,
        "version": spec.version,
        "tenant_id": spec.tenant_id,
        "acl_tags": list(spec.acl_tags),
        "metadata_schema_version": 1,
        "chunk_id": chunk.chunk_id,
        "chunk_ordinal": chunk.ordinal,
        "section": chunk.section or "Document",
        "strategy": strategy,
        "corpus_version": corpus_version,
        "synthetic": spec.synthetic,
        "owner": spec.owner,
        "language": spec.language,
        "tags": list(spec.tags),
        "source_checksum": spec.checksum or loaded.checksum,
        "metadata_provenance": {
            "document_id": "manifest.documents[].id",
            "tenant_id": "manifest.documents[].tenant_id",
            "acl_tags": "manifest.documents[].acl_tags",
            "title": "manifest.documents[].title",
            "version": "manifest.documents[].version",
            "source": "manifest.documents[].source",
            "chunk_id": "chunking.deterministic_sha256",
            "metadata_schema_version": "runtime_faiss_builder",
        },
    }
    if chunk.page is not None:
        # Retrieval adapters expose page_label first; page itself is 0-based.
        metadata["page"] = max(0, int(chunk.page) - 1)
        metadata["page_label"] = str(int(chunk.page))
    for key, value in (chunk.metadata or {}).items():
        metadata.setdefault(key, value)
    return metadata


def build_corpus_documents(
    manifest_path: str | Path = DEFAULT_MANIFEST_PATH,
    *,
    strategy: str = DEFAULT_STRATEGY,
    chunk_size: Optional[int] = None,
    chunk_overlap: Optional[int] = None,
) -> Tuple[List[Document], Manifest]:
    """Load every manifest document and return its chunks as FAISS documents."""

    manifest = load_manifest(manifest_path)
    documents: List[Document] = []
    for spec in manifest.active_documents:
        loaded = load_document(spec)
        chunks = chunk_document(
            loaded,
            strategy=strategy,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )
        for chunk in chunks:
            documents.append(
                Document(
                    page_content=chunk.content,
                    metadata=_chunk_metadata(
                        spec, loaded, chunk, manifest.version, strategy
                    ),
                )
            )
    return documents, manifest


def corpus_fingerprint(
    manifest_path: str | Path = DEFAULT_MANIFEST_PATH,
    *,
    embedding_model: str,
    strategy: str = DEFAULT_STRATEGY,
    chunk_size: Optional[int] = None,
    chunk_overlap: Optional[int] = None,
) -> str:
    """Hash the manifest, every source file, the chunker, and the model."""

    manifest = load_manifest(manifest_path)
    digest = hashlib.sha256()
    digest.update(_FINGERPRINT_VERSION.encode("utf-8"))
    digest.update(str(manifest.version).encode("utf-8"))
    digest.update(str(embedding_model).encode("utf-8"))
    digest.update(
        f"{strategy}|{chunk_size}|{chunk_overlap}".encode("utf-8")
    )
    for spec in manifest.active_documents:
        digest.update(spec.id.encode("utf-8"))
        digest.update(str(spec.version).encode("utf-8"))
        path = spec.path
        if path is not None:
            digest.update(path.read_bytes())
    return digest.hexdigest()


def read_index_metadata(
    index_dir: str | Path = DEFAULT_INDEX_DIR,
) -> Optional[Dict[str, Any]]:
    path = Path(index_dir) / INDEX_METADATA_FILENAME
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def index_freshness(
    index_dir: str | Path = DEFAULT_INDEX_DIR,
    manifest_path: str | Path = DEFAULT_MANIFEST_PATH,
    *,
    embedding_model: str,
) -> Tuple[bool, str]:
    """Return whether the saved index matches the corpus and runtime model."""

    metadata = read_index_metadata(index_dir)
    if metadata is None:
        return (
            False,
            "The FAISS index has no NEXUS build metadata; rebuild it from the corpus.",
        )
    indexed_model = str(metadata.get("embedding_model") or "")
    if indexed_model != str(embedding_model):
        return (
            False,
            f"The FAISS index was built with {indexed_model or 'an unknown model'}, "
            f"but the runtime uses {embedding_model}.",
        )
    try:
        expected = corpus_fingerprint(
            manifest_path,
            embedding_model=embedding_model,
            strategy=str(metadata.get("strategy") or DEFAULT_STRATEGY),
            chunk_size=metadata.get("chunk_size"),
            chunk_overlap=metadata.get("chunk_overlap"),
        )
    except Exception as exc:  # noqa: BLE001 - startup must report, not crash
        return (
            False,
            f"The corpus fingerprint could not be verified ({type(exc).__name__}).",
        )
    if expected != metadata.get("corpus_fingerprint"):
        return (
            False,
            "Corpus resource files changed after the FAISS index was built.",
        )
    return True, ""


def _embed_documents(
    embeddings: Any,
    documents: Sequence[Document],
    *,
    batch_size: int,
) -> Tuple[List[List[float]], int]:
    texts = [document.page_content for document in documents]
    vectors: List[List[float]] = []
    for start in range(0, len(texts), batch_size):
        batch = texts[start : start + batch_size]
        batch_vectors = embeddings.embed_documents(batch)
        if len(batch_vectors) != len(batch):
            raise RuntimeError(
                "The embedding provider returned an unexpected number of vectors."
            )
        vectors.extend(batch_vectors)
    validated = [
        validate_embedding_vector(vector, provider="The embedding provider")
        for vector in vectors
    ]
    lengths = {len(vector) for vector in validated}
    if not lengths or 0 in lengths or len(lengths) != 1:
        raise RuntimeError(
            "The embedding provider returned inconsistent vector dimensions."
        )
    return validated, lengths.pop()


def refresh_faiss_index(
    *,
    manifest_path: str | Path = DEFAULT_MANIFEST_PATH,
    index_dir: str | Path = DEFAULT_INDEX_DIR,
    strategy: str = DEFAULT_STRATEGY,
    chunk_size: Optional[int] = None,
    chunk_overlap: Optional[int] = None,
    embeddings: Any = None,
    batch_size: int = DEFAULT_BATCH_SIZE,
    backup: bool = True,
) -> Dict[str, Any]:
    """Rebuild the FAISS index from the manifest and swap it in safely.

    The previous index is copied to a timestamped backup before it is replaced.
    If the swap fails, the backup is restored.
    """

    manifest_path = Path(manifest_path)
    index_dir = Path(index_dir)
    batch = max(1, int(batch_size))
    documents, manifest = build_corpus_documents(
        manifest_path,
        strategy=strategy,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
    if not documents:
        raise RuntimeError("The corpus produced no chunks to index.")

    embedder = embeddings or build_runtime_embeddings()
    embedding_model = str(
        getattr(embedder, "model", "") or DEFAULT_EMBEDDING_MODEL
    )
    vectors, dimensions = _embed_documents(
        embedder, documents, batch_size=batch
    )

    from langchain_community.vectorstores import FAISS

    pairs = [
        (document.page_content, vector)
        for document, vector in zip(documents, vectors)
    ]
    metadatas = [document.metadata for document in documents]
    ids = [str(document.metadata["chunk_id"]) for document in documents]
    store = FAISS.from_embeddings(
        pairs,
        embedder,
        metadatas=metadatas,
        ids=ids,
    )

    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    temp_dir = index_dir.with_name(
        f"{index_dir.name}.build-{stamp}-{os.getpid()}"
    )
    if temp_dir.exists():
        shutil.rmtree(temp_dir)
    store.save_local(str(temp_dir))
    fingerprint = corpus_fingerprint(
        manifest_path,
        embedding_model=embedding_model,
        strategy=strategy,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
    metadata = {
        "built_at": _now_iso(),
        "manifest_version": manifest.version,
        "manifest_path": str(manifest_path),
        "document_count": len(manifest.active_documents),
        "active_document_ids": [
            document.id for document in manifest.active_documents
        ],
        "chunk_count": len(documents),
        "embedding_model": embedding_model,
        "embedding_dimensions": dimensions,
        "strategy": strategy,
        "chunk_size": chunk_size,
        "chunk_overlap": chunk_overlap,
        "corpus_fingerprint": fingerprint,
        "fingerprint_version": _FINGERPRINT_VERSION,
    }
    (temp_dir / INDEX_METADATA_FILENAME).write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
    )

    backup_dir: Optional[Path] = None
    if index_dir.exists():
        if backup:
            backup_dir = index_dir.with_name(
                f"{index_dir.name}.backup-{stamp}"
            )
            suffix = 1
            while backup_dir.exists():
                backup_dir = index_dir.with_name(
                    f"{index_dir.name}.backup-{stamp}-{suffix}"
                )
                suffix += 1
            shutil.copytree(index_dir, backup_dir)
        try:
            shutil.rmtree(index_dir)
            temp_dir.rename(index_dir)
        except Exception:
            if backup_dir is not None and not index_dir.exists():
                shutil.copytree(backup_dir, index_dir)
            raise
    else:
        temp_dir.rename(index_dir)

    return {
        **metadata,
        "index_dir": str(index_dir),
        "backup_dir": str(backup_dir) if backup_dir else None,
        "vector_count": int(getattr(store.index, "ntotal", len(documents))),
    }
