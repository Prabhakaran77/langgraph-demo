"""Offline tests for the legacy FAISS metadata migration and rollback."""

from __future__ import annotations

import json
import pickle
import socket
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence

import faiss
import numpy as np
import pytest
import yaml
from langchain_community.docstore.in_memory import InMemoryDocstore
from langchain_core.documents import Document
from pypdf import PdfWriter

from support_agent.rag import faiss_migration
from support_agent.rag.faiss_migration import (
    MigrationError,
    build_candidate,
    load_migration_plan,
    migrate,
    perform_cutover,
    recover_migration,
    rollback_migration,
    sha256_file,
)
from support_agent.rag.retrieval import legacy_chunk_id

SOURCE = "corpus/test-guide.pdf"
DOCUMENT_ID = "doc-test-guide"
TENANT_ID = "tenant-alpha"
ACL_TAGS = ("employee", "reviewer")


def _write_pdf(path: Path, *, pages: int = 2) -> None:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=612, height=792)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as handle:
        writer.write(handle)


def _write_manifest(
    root: Path,
    *,
    source: str = SOURCE,
    document_id: str = DOCUMENT_ID,
    tenant_id: str = TENANT_ID,
    acl_tags: Sequence[str] = ACL_TAGS,
    tenant_in_defaults: bool = True,
    acl_in_document: bool = True,
    omit_tenant: bool = False,
    omit_acl: bool = False,
) -> Path:
    defaults: Dict[str, Any] = {"owner": "IT Support", "language": "en"}
    if tenant_in_defaults and not omit_tenant:
        defaults["tenant_id"] = tenant_id
    if not acl_in_document and not omit_acl:
        defaults["acl_tags"] = list(acl_tags)

    document: Dict[str, Any] = {
        "id": document_id,
        "title": "Test VPN Guide",
        "source": source,
        "type": "pdf",
        "version": "1.0",
        "owner": "IT Support",
        "tags": ["setup", "test"],
        "synthetic": False,
    }
    if acl_in_document and not omit_acl:
        document["acl_tags"] = list(acl_tags)

    manifest = {
        "version": "test-corpus-v1",
        "defaults": defaults,
        "documents": [document],
    }
    path = root / "corpus" / "manifest.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(manifest, sort_keys=False),
        encoding="utf-8",
    )
    return path


def _default_documents(source: str) -> List[Document]:
    metadata = {
        "source": source,
        "title": "Legacy PDF Title",
        "total_pages": 2,
    }
    return [
        Document(
            page_content="Install the VPN client as an administrator.",
            metadata={**metadata, "page": 0, "page_label": 1},
        ),
        Document(
            page_content="Connect to the preconfigured gateway.",
            metadata={**metadata, "page": 1, "page_label": 2},
        ),
        Document(
            page_content="Collect diagnostics before opening a ticket.",
            metadata={**metadata, "page": 1, "page_label": 2},
        ),
    ]


def _write_index(
    source_dir: Path,
    documents: Sequence[Document],
    *,
    dimension: int = 4,
) -> np.ndarray:
    vectors = np.zeros((len(documents), dimension), dtype="float32")
    for position in range(len(documents)):
        vectors[position, position % dimension] = float(position + 1)

    index = faiss.IndexFlatL2(dimension)
    index.add(vectors)
    docstore = {
        f"docstore-{position}": document
        for position, document in enumerate(documents)
    }
    mapping = {
        position: f"docstore-{position}" for position in range(len(documents))
    }
    source_dir.mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(source_dir / "index.faiss"))
    with (source_dir / "index.pkl").open("wb") as handle:
        pickle.dump((InMemoryDocstore(docstore), mapping), handle)
    return vectors


def _hashes(directory: Path) -> Dict[str, str]:
    return {
        "index_sha256": sha256_file(directory / "index.faiss"),
        "docstore_sha256": sha256_file(directory / "index.pkl"),
    }


def _setup(
    tmp_path: Path,
    *,
    documents: Sequence[Document] | None = None,
    manifest_kwargs: Mapping[str, Any] | None = None,
) -> Dict[str, Any]:
    manifest_kwargs = dict(manifest_kwargs or {})
    source = str(manifest_kwargs.get("source", SOURCE))
    _write_pdf(tmp_path / source, pages=2)
    manifest_path = _write_manifest(tmp_path, **manifest_kwargs)
    index_documents = list(documents or _default_documents(source))
    source_dir = tmp_path / "faiss_index"
    vectors = _write_index(source_dir, index_documents)
    paths = {
        "source_dir": source_dir,
        "manifest_path": manifest_path,
        "candidate_dir": tmp_path / "candidate",
        "backup_dir": tmp_path / "backup",
        "journal_path": tmp_path / "journal.json",
        "report_path": tmp_path / "reports" / "migration.json",
        "vectors": vectors,
        "documents": index_documents,
    }
    return paths


def _plan(
    context: Mapping[str, Any],
    *,
    document_id: str | None = None,
):
    return load_migration_plan(
        manifest_path=context["manifest_path"],
        source_dir=context["source_dir"],
        candidate_dir=context["candidate_dir"],
        backup_dir=context["backup_dir"],
        journal_path=context["journal_path"],
        document_id=document_id,
    )


def _run_migration(
    context: Mapping[str, Any],
    *,
    apply: bool,
):
    return migrate(
        manifest_path=context["manifest_path"],
        source_dir=context["source_dir"],
        candidate_dir=context["candidate_dir"],
        backup_dir=context["backup_dir"],
        journal_path=context["journal_path"],
        report_path=context["report_path"],
        apply=apply,
    )


def test_dry_run_preserves_source_and_records_validated_metadata(
    tmp_path: Path,
) -> None:
    context = _setup(tmp_path)
    original_hashes = _hashes(context["source_dir"])

    report = _run_migration(context, apply=False)

    assert report["dry_run"] is True
    assert report["not_quality_evidence"] is True
    assert report["live_provider_calls"] is False
    assert report["embedding_calls"] == 0
    assert report["vector_values_modified"] is False
    assert _hashes(context["source_dir"]) == original_hashes
    assert not context["candidate_dir"].exists()
    assert not context["backup_dir"].exists()
    assert not context["journal_path"].exists()

    metadata = report["metadata"]
    assert metadata["coverage"] == 1.0
    assert metadata["tenant_id"] == TENANT_ID
    assert list(metadata["acl_tags"]) == list(ACL_TAGS)
    assert metadata["tenant_id_source"] == "manifest.defaults.tenant_id"
    assert metadata["acl_tags_source"] == (
        f"manifest.documents[{DOCUMENT_ID}].acl_tags"
    )
    assert metadata["provenance"]["section"] == "legacy_default"
    assert metadata["provenance"]["source_checksum"] == (
        "manifest_loader:sha256(source_file)"
    )
    assert metadata["sample"]["section"] == "Knowledge base"
    assert metadata["sample"]["section_source"] == "legacy_default"
    assert metadata["sample"]["embedding_model_verified"] is False
    assert "embedding_model" not in metadata["sample"]

    validation = report["validation"]
    assert validation["content_parity"]["page_content_equal"] is True
    assert validation["content_parity"]["docstore_ids_equal"] is True
    assert validation["vector_values"]["vectors_equal"] is True
    assert validation["retrieval_parity"]["all_match"] is True
    assert validation["chunk_id_parity"]["matches"] is True
    assert validation["adapter_contract"]["ok"] is True
    assert (
        report["candidate"]["hashes"]["index_sha256"]
        == original_hashes["index_sha256"]
    )

    saved = json.loads(context["report_path"].read_text(encoding="utf-8"))
    assert saved["not_quality_evidence"] is True
    assert saved["metadata"]["tenant_id"] == TENANT_ID


def test_apply_cuts_over_to_metadata_complete_index_and_keeps_backup(
    tmp_path: Path,
) -> None:
    context = _setup(tmp_path)
    original_hashes = _hashes(context["source_dir"])

    report = _run_migration(context, apply=True)

    assert report["cutover"]["state"] == "complete"
    assert _hashes(context["backup_dir"]) == original_hashes
    assert report["backup"]["hashes"] == original_hashes
    assert (
        report["source"]["hashes"]["index_sha256"]
        == original_hashes["index_sha256"]
    )
    journal = json.loads(context["journal_path"].read_text(encoding="utf-8"))
    assert journal["state"] == "complete"
    assert journal["source_hashes"] == original_hashes

    backup_record = context["backup_dir"].parent / (
        f"{context['backup_dir'].name}.json"
    )
    assert backup_record.is_file()
    record = json.loads(backup_record.read_text(encoding="utf-8"))
    assert record["hashes"] == original_hashes
    assert record["document_id"] == DOCUMENT_ID

    snapshot = faiss_migration._load_index_snapshot(context["source_dir"])
    assert snapshot.hashes["index_sha256"] == original_hashes["index_sha256"]
    assert snapshot.count == len(context["documents"])
    for position, document in enumerate(snapshot.documents):
        metadata = document.metadata
        assert metadata["tenant_id"] == TENANT_ID
        assert list(metadata["acl_tags"]) == list(ACL_TAGS)
        assert metadata["document_id"] == DOCUMENT_ID
        assert metadata["version"] == "1.0"
        assert metadata["document_version_id"] == f"{DOCUMENT_ID}@1.0"
        assert metadata["chunk_id"] == legacy_chunk_id(
            DOCUMENT_ID,
            int(str(metadata["page_label"]).strip()),
            document.page_content,
        )
        assert metadata["section"] == "Knowledge base"
        assert metadata["section_source"] == "legacy_default"
        assert metadata["embedding_model_verified"] is False
        assert metadata["legacy_index"] is True
        assert metadata["source_checksum"]
        assert metadata["legacy_pdf_title"] == "Legacy PDF Title"
        assert metadata["metadata_provenance"] == (
            report["metadata"]["provenance"]
        )
        assert document.page_content == context["documents"][position].page_content

    assert report["validation"]["retrieval_parity"]["all_match"] is True
    assert report["validation"]["chunk_id_parity"]["matches"] is True
    assert report["rollback_command"].startswith("python migrate_faiss_index.py")


@pytest.mark.parametrize("omit", ["tenant", "acl"])
def test_manifest_without_explicit_tenant_or_acl_is_rejected(
    tmp_path: Path, omit: str
) -> None:
    context = _setup(
        tmp_path,
        manifest_kwargs={
            "omit_tenant": omit == "tenant",
            "omit_acl": omit == "acl",
            "acl_in_document": omit != "acl",
        },
    )
    original_hashes = _hashes(context["source_dir"])

    with pytest.raises(MigrationError, match="must explicitly configure"):
        _plan(context)

    assert _hashes(context["source_dir"]) == original_hashes
    assert not context["candidate_dir"].exists()


def test_unknown_legacy_source_is_rejected(tmp_path: Path) -> None:
    context = _setup(
        tmp_path,
        documents=_default_documents("corpus/unlisted.pdf"),
    )
    original_hashes = _hashes(context["source_dir"])

    with pytest.raises(MigrationError, match="exactly one manifest document"):
        _plan(context)

    assert _hashes(context["source_dir"]) == original_hashes


def test_manifest_document_id_must_match_legacy_adapter_identity(
    tmp_path: Path,
) -> None:
    context = _setup(
        tmp_path,
        manifest_kwargs={"document_id": "doc-other-name"},
    )
    original_hashes = _hashes(context["source_dir"])

    with pytest.raises(MigrationError, match="legacy adapter identity"):
        _plan(context)

    assert _hashes(context["source_dir"]) == original_hashes


def test_missing_page_metadata_is_rejected_before_writing_candidate(
    tmp_path: Path,
) -> None:
    documents = _default_documents(SOURCE)
    del documents[1].metadata["page"]
    context = _setup(tmp_path, documents=documents)
    original_hashes = _hashes(context["source_dir"])

    with pytest.raises(MigrationError, match="page must be an integer"):
        _plan(context)

    assert _hashes(context["source_dir"]) == original_hashes
    assert not context["candidate_dir"].exists()


def test_duplicate_derived_chunk_ids_are_rejected(tmp_path: Path) -> None:
    documents = _default_documents(SOURCE)
    documents.append(
        Document(
            page_content=documents[0].page_content,
            metadata=dict(documents[0].metadata),
        )
    )
    context = _setup(tmp_path, documents=documents)
    original_hashes = _hashes(context["source_dir"])
    plan = _plan(context)

    with pytest.raises(MigrationError, match="duplicate derived chunk_id"):
        build_candidate(plan)

    assert _hashes(context["source_dir"]) == original_hashes
    assert not context["candidate_dir"].exists()
    assert not context["backup_dir"].exists()


def test_rollback_restores_verified_backup_and_discards_target(
    tmp_path: Path,
) -> None:
    context = _setup(tmp_path)
    original_hashes = _hashes(context["source_dir"])
    _run_migration(context, apply=True)
    migrated_hashes = _hashes(context["source_dir"])

    result = rollback_migration(
        backup_dir=context["backup_dir"],
        target_dir=context["source_dir"],
        journal_path=context["journal_path"],
    )

    assert result["rolled_back"] is True
    assert result["restored_hashes"] == original_hashes
    assert _hashes(context["source_dir"]) == original_hashes
    assert not context["backup_dir"].exists()
    discarded = Path(result["discarded_target"])
    assert discarded.is_dir()
    assert _hashes(discarded) == migrated_hashes
    journal = json.loads(context["journal_path"].read_text(encoding="utf-8"))
    assert journal["state"] == "rolled_back"


def test_rollback_refuses_a_tampered_backup(tmp_path: Path) -> None:
    context = _setup(tmp_path)
    _run_migration(context, apply=True)
    migrated_hashes = _hashes(context["source_dir"])
    with (context["backup_dir"] / "index.faiss").open("ab") as handle:
        handle.write(b"tampered")

    with pytest.raises(MigrationError, match="backup hashes do not match"):
        rollback_migration(
            backup_dir=context["backup_dir"],
            target_dir=context["source_dir"],
            journal_path=context["journal_path"],
        )

    assert _hashes(context["source_dir"]) == migrated_hashes


def test_cutover_validation_failure_restores_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    context = _setup(tmp_path)
    original_hashes = _hashes(context["source_dir"])
    plan = _plan(context)
    candidate_info = build_candidate(plan)
    candidate_hashes = _hashes(context["candidate_dir"])

    def fail_validation(*args: Any, **kwargs: Any) -> Dict[str, Any]:
        raise MigrationError("simulated post-cutover validation failure")

    monkeypatch.setattr(faiss_migration, "validate_candidate", fail_validation)

    with pytest.raises(MigrationError, match="simulated post-cutover"):
        perform_cutover(plan, candidate_info)

    assert _hashes(context["source_dir"]) == original_hashes
    assert not context["backup_dir"].exists()
    journal = json.loads(context["journal_path"].read_text(encoding="utf-8"))
    assert journal["state"] == "rolled_back"
    assert journal["failed_cutover_state"] == "candidate_moved"
    failed_dir = Path(journal["failed_candidate_dir"])
    assert failed_dir.is_dir()
    assert _hashes(failed_dir) == candidate_hashes


def test_cutover_interruption_after_source_moved_restores_original(
    tmp_path: Path,
) -> None:
    context = _setup(tmp_path)
    original_hashes = _hashes(context["source_dir"])
    plan = _plan(context)
    candidate_info = build_candidate(plan)
    candidate_hashes = _hashes(context["candidate_dir"])

    def interrupt_second_rename(source: Path, destination: Path) -> None:
        if Path(destination) == plan.source_dir:
            raise OSError("simulated interruption after source move")
        faiss_migration._rename_path(Path(source), Path(destination))

    with pytest.raises(OSError, match="simulated interruption"):
        perform_cutover(plan, candidate_info, rename=interrupt_second_rename)

    assert _hashes(context["source_dir"]) == original_hashes
    assert not context["backup_dir"].exists()
    assert context["candidate_dir"].is_dir()
    assert _hashes(context["candidate_dir"]) == candidate_hashes
    journal = json.loads(context["journal_path"].read_text(encoding="utf-8"))
    assert journal["state"] == "rolled_back"
    assert journal["failed_cutover_state"] == "backup_verified"


def test_recovery_handles_crash_before_source_moved_journal_update(
    tmp_path: Path,
) -> None:
    context = _setup(tmp_path)
    original_hashes = _hashes(context["source_dir"])
    plan = _plan(context)
    candidate_info = build_candidate(plan)

    journal = faiss_migration._journal_payload(
        plan, candidate_info, state="prepared"
    )
    faiss_migration._write_journal(plan, journal)
    faiss_migration._rename_path(plan.source_dir, plan.backup_dir)

    result = recover_migration(context["journal_path"])

    assert result["state"] == "rolled_back"
    assert result["action"] == "restored_original"
    assert _hashes(context["source_dir"]) == original_hashes
    assert not context["backup_dir"].exists()
    saved = json.loads(context["journal_path"].read_text(encoding="utf-8"))
    assert saved["state"] == "rolled_back"
    assert "journal state was updated" in saved["recovery_note"]


def test_recovery_handles_journal_lag_after_candidate_moved(
    tmp_path: Path,
) -> None:
    context = _setup(tmp_path)
    original_hashes = _hashes(context["source_dir"])
    plan = _plan(context)
    candidate_info = build_candidate(plan)
    candidate_hashes = _hashes(context["candidate_dir"])

    journal = faiss_migration._journal_payload(
        plan, candidate_info, state="prepared"
    )
    faiss_migration._write_journal(plan, journal)
    faiss_migration._rename_path(plan.source_dir, plan.backup_dir)
    faiss_migration._rename_path(plan.candidate_dir, plan.source_dir)

    result = recover_migration(context["journal_path"])

    assert result["state"] == "complete"
    assert result["action"] == "completed"
    assert _hashes(context["source_dir"]) == candidate_hashes
    assert _hashes(context["backup_dir"]) == original_hashes
    saved = json.loads(context["journal_path"].read_text(encoding="utf-8"))
    assert saved["state"] == "complete"


def test_migration_makes_no_network_or_embedding_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def blocked(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("network access is forbidden during migration")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)

    context = _setup(tmp_path)
    original_hashes = _hashes(context["source_dir"])

    report = _run_migration(context, apply=True)

    assert report["live_provider_calls"] is False
    assert report["embedding_calls"] == 0
    assert _hashes(context["source_dir"])["index_sha256"] == (
        original_hashes["index_sha256"]
    )


def test_existing_candidate_path_is_rejected_without_touching_source(
    tmp_path: Path,
) -> None:
    context = _setup(tmp_path)
    context["candidate_dir"].mkdir()
    original_hashes = _hashes(context["source_dir"])

    with pytest.raises(MigrationError, match="candidate path already exists"):
        _plan(context)

    assert _hashes(context["source_dir"]) == original_hashes
