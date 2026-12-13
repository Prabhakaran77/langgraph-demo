"""OKF v0.3 packaging, validation, retrieval, and E-13 experiment tests."""

from __future__ import annotations

from pathlib import Path

import yaml

from experiments.rag.okf_e13 import run_experiment
from support_agent.rag.access import DocumentAccess, RetrievalAccess
from support_agent.rag.iterative import IterativeRagPipeline
from support_agent.rag.models import DocumentSpec, LoadedDocument, TextBlock
from support_agent.rag.okf import (
    OKF_VERSION,
    OKFRetriever,
    bundle_checksum,
    export_documents,
    load_bundle,
    validate_bundle,
)
from support_agent.rag.retrieval import InMemoryRetriever
from support_agent.rag.tool import build_iterative_kb_tool
from support_agent.tool_contract import execute_tool

EMPLOYEE = RetrievalAccess(
    tenant_id="demo", principal_id="employee:alice", acl_tags=("employee",)
)
ADMIN = RetrievalAccess(
    tenant_id="demo", principal_id="admin:root", acl_tags=("admin", "employee")
)
OTHER = RetrievalAccess(
    tenant_id="other", principal_id="employee:alice", acl_tags=("employee",)
)


def _document(
    document_id: str,
    *,
    title: str,
    section: str,
    text: str,
    page: int | None = None,
    tags: tuple[str, ...] = ("employee",),
    tenant_id: str = "demo",
) -> LoadedDocument:
    spec = DocumentSpec(
        id=document_id,
        title=title,
        source=f"corpus/{document_id}.md",
        source_type="markdown",
        version="1.0",
        tenant_id=tenant_id,
        acl_tags=tags,
        tags=("vpn",),
        synthetic=True,
    )
    return LoadedDocument(
        spec=spec,
        blocks=(TextBlock(text=text, page=page, section=section),),
        checksum="a" * 64,
    )


def _bundle(tmp_path: Path) -> Path:
    root = tmp_path / "bundle"
    export_documents(
        [
            _document(
                "doc-windows",
                title="Windows VPN setup",
                section="Installing the client",
                text="Download the VPN client and approve the MFA prompt.",
                page=2,
            ),
            _document(
                "doc-admin",
                title="Admin gateway runbook",
                section="Certificate rotation",
                text="Rotate the gateway certificate in the admin console.",
                tags=("admin",),
            ),
        ],
        root,
        generated_at="2026-12-13T00:00:00Z",
    )
    return root


def test_okf_export_is_conformant_and_preserves_unknown_extensions(
    tmp_path: Path,
) -> None:
    root = _bundle(tmp_path)
    validation = validate_bundle(root)
    assert validation.conformant is True
    assert validation.okf_version == OKF_VERSION
    assert validation.concept_count == 2
    assert validation.metadata_completeness == 1.0

    index = yaml.safe_load((root / "index.md").read_text().split("---", 2)[1])
    assert index["okf_version"] == OKF_VERSION
    concept_text = (root / "concepts/doc-windows.md").read_text()
    frontmatter = yaml.safe_load(concept_text.split("---", 2)[1])
    assert frontmatter["x-nexus-tenant-id"] == "demo"
    assert frontmatter["x-nexus-acl-tags"] == ["employee"]
    assert frontmatter["generated"]["by"] == "process:nexus-okf-exporter"
    assert "verified" not in frontmatter

    # Consumers must tolerate and preserve producer-specific extensions.
    frontmatter["x-acme-future-field"] = {"nested": True}
    body = concept_text.split("---", 2)[2]
    (root / "concepts/doc-windows.md").write_text(
        "---\n"
        + yaml.safe_dump(frontmatter, sort_keys=False)
        + "---\n"
        + body
    )
    bundle = load_bundle(root)
    loaded = bundle.concept("concepts/doc-windows")
    assert loaded is not None
    assert loaded.frontmatter["x-acme-future-field"] == {"nested": True}
    assert bundle_checksum(root) == bundle_checksum(root)


def test_okf_retriever_enforces_tenant_acl_and_preserves_sections_pages(
    tmp_path: Path,
) -> None:
    retriever = OKFRetriever(_bundle(tmp_path))

    employee = retriever.search("install the VPN client", access=EMPLOYEE, k=5)
    assert [hit.document_id for hit in employee.hits] == ["doc-windows"]
    assert employee.hits[0].section == "Installing the client"
    assert employee.hits[0].page == 2
    assert employee.hits[0].document_access == DocumentAccess(
        tenant_id="demo", acl_tags=("employee",)
    )
    assert employee.denied_count >= 1

    admin = retriever.search("rotate gateway certificate", access=ADMIN, k=5)
    assert [hit.document_id for hit in admin.hits] == ["doc-admin"]

    foreign = retriever.search("install the VPN client", access=OTHER, k=5)
    assert foreign.hits == ()
    assert foreign.denied_count == retriever.search(
        "install the VPN client", access=EMPLOYEE, k=5
    ).candidate_count


def test_okf_retrieval_composes_with_iterative_rag(tmp_path: Path) -> None:
    retriever = OKFRetriever(_bundle(tmp_path))
    pipeline = IterativeRagPipeline([retriever])
    result = pipeline.search(
        "How do I install the VPN client and approve MFA?",
        access=EMPLOYEE,
        k=3,
    )
    assert result.hits
    assert result.sources == ("okf",)
    assert result.access_fingerprint == EMPLOYEE.fingerprint()
    assert result.hits[0].document_id == "doc-windows"


def test_okf_bundle_can_be_added_to_the_runtime_kb_tool(tmp_path: Path) -> None:
    tool = build_iterative_kb_tool(
        InMemoryRetriever([]),
        include_ticket_history=False,
        okf_bundle=_bundle(tmp_path),
    )
    run = execute_tool(
        tool,
        {"query": "install VPN client MFA"},
        tool_call_id="call_okf",
        config={"configurable": {"access_context": EMPLOYEE}},
    )
    assert run.success is True
    artifact = run.artifact
    assert artifact is not None
    assert artifact["retrieval"]["backend"] == "iterative"
    assert "okf" in artifact["retrieval"]["iterative"]["sources"]
    assert artifact["citations"]
    assert artifact["citations"][0]["document_id"] == "doc-windows"


def test_okf_validation_fails_closed_without_nexus_access_metadata(
    tmp_path: Path,
) -> None:
    root = _bundle(tmp_path)
    path = root / "concepts/doc-windows.md"
    _, frontmatter, body = path.read_text().split("---", 2)
    parsed = yaml.safe_load(frontmatter)
    parsed.pop("x-nexus-tenant-id")
    parsed.pop("x-nexus-acl-tags")
    path.write_text("---\n" + yaml.safe_dump(parsed, sort_keys=False) + "---" + body)

    validation = validate_bundle(root)
    assert validation.conformant is False
    assert any("tenant/ACL" in error for error in validation.errors)

    retriever = OKFRetriever(root)
    result = retriever.search("install the VPN client", access=EMPLOYEE, k=5)
    assert all(hit.document_id != "doc-windows" for hit in result.hits)


def test_e13_okf_experiment_runs_offline_and_writes_artifacts(
    tmp_path: Path,
) -> None:
    report = run_experiment(
        output_dir=tmp_path / "e13",
        generated_at="2026-12-13T00:00:00Z",
    )
    assert report["experiment"] == "E-13"
    assert report["not_live_evidence"] is True
    assert report["live_provider_calls"] is False
    assert report["validation"]["conformant"] is True
    assert report["validation"]["declared_version"] == OKF_VERSION
    assert report["corpus"]["documents"] == 9
    assert report["corpus"]["traditional_chunks"] > 0
    assert report["corpus"]["okf_concepts"] == 9
    assert report["traditional"]["requires_embeddings"] is True
    assert report["okf"]["requires_embeddings"] is False
    assert report["okf"]["retrieval"]["leakage_cases"] == 0
    assert (
        report["okf"]["restricted_access"]["employee_admin_document_returned"]
        is False
    )
    assert report["okf"]["restricted_access"]["admin_admin_document_returned"] is True
    assert report["comparison"]["metadata_coverage_delta"] > 0
    assert (tmp_path / "e13" / "e13_okf_report.json").exists()
    assert (tmp_path / "e13" / "E13_OKF_EXPERIMENT.md").exists()
    assert (tmp_path / "e13" / "bundle" / "index.md").exists()
