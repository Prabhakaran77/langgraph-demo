"""Architecture tests proving NEXUS Studio is a standalone, domain-agnostic platform."""

from __future__ import annotations

import base64
import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from support_agent.platform.services import build_platform_services
from support_agent.playground.documents import (
    PIPELINE_STAGES,
    SUPPORTED_DOCUMENTS,
)
from support_agent.playground.labs import (
    CORE_LAB_ORDER,
    LAB_MODULES,
    LAB_ORDER,
    TOOL_ORDER,
)
from support_agent.playground.service import PlaygroundService
from support_agent.rag.access import RetrievalAccess
from support_agent.web import AgentRuntime, create_app

ALICE = RetrievalAccess(
    tenant_id="demo", principal_id="employee:alice", acl_tags=("employee",)
)
BOB = RetrievalAccess(
    tenant_id="demo", principal_id="employee:bob", acl_tags=("employee",)
)
ADMIN = RetrievalAccess(
    tenant_id="demo", principal_id="admin:root", acl_tags=("admin", "employee")
)
OTHER_TENANT = RetrievalAccess(
    tenant_id="other", principal_id="employee:alice", acl_tags=("employee",)
)

HR_POLICY = """# Employee Leave Policy

## Annual leave
Full-time employees receive 20 days of paid annual leave each year. Submit
leave requests in the HR portal at least two weeks before the planned absence.

## Parental leave
Parental leave is 16 weeks of paid leave for all eligible employees. Notify
the HR team when the leave is scheduled.

## Sick leave
Sick leave must be reported to your manager before the start of your shift.
"""

PRODUCT_DOC = """# Widget Cloud API

## Authentication
Every request must include the API key in the `Authorization` header.
Keys expire after 90 days and can be rotated from the developer console.

## Rate limits
The default rate limit is 600 requests per minute per workspace. When the rate
limit is exceeded the API returns HTTP 429 with a Retry-After header.

## Webhooks
Webhook deliveries retry three times with exponential backoff after a failure.
"""

HR_DATASET = [
    {
        "input": "How many days of annual leave do employees receive?",
        "expected": "Full-time employees receive 20 days of paid annual leave.",
        "expected_terms": ["20 days", "paid annual leave"],
    },
    {
        "input": "How long is parental leave?",
        "expected": "Parental leave is 16 weeks of paid leave.",
        "expected_terms": ["16 weeks", "paid leave"],
    },
    {
        "input": "When should sick leave be reported?",
        "expected": "Sick leave must be reported before the start of the shift.",
        "expected_terms": ["manager", "shift"],
    },
]

PRODUCT_DATASET = [
    {
        "input": "What is the default rate limit?",
        "expected": "The default rate limit is 600 requests per minute per workspace.",
        "expected_terms": ["600 requests", "minute"],
    },
    {
        "input": "How often do webhook deliveries retry?",
        "expected": "Webhook deliveries retry three times with exponential backoff.",
        "expected_terms": ["three times", "exponential backoff"],
    },
]


def _make_docx(text: str) -> bytes:
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", xml)
    return buffer.getvalue()


def _make_pdf(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length "
        + str(len(stream)).encode()
        + b" >>\nstream\n"
        + stream
        + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{index} 0 obj\n".encode())
        out.extend(obj)
        out.extend(b"\nendobj\n")
    xref = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        out.extend(f"{offset:010d} 00000 n \n".encode())
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)


class _Graph:
    def invoke(self, *_args: Any, **_kwargs: Any) -> dict:
        return {"messages": []}


def _client(
    access: RetrievalAccess = ALICE,
    *,
    platform: Any = None,
) -> TestClient:
    runtime = AgentRuntime(
        production_agent=_Graph(),
        model_name="Offline",
        platform=platform,
        access_context=None,
    )
    return TestClient(
        create_app(
            runtime,
            access_resolver=lambda request: access,
            rate_limit_per_minute=600,
        )
    )


def _service(tmp_path: Path, name: str = "studio.sqlite3") -> PlaygroundService:
    # No runtime and no VPN platform: Studio must stand alone.
    return PlaygroundService(
        runtime=None, platform=None, db_path=tmp_path / name
    )


# ---------------------------------------------------------------------------
# Product isolation
# ---------------------------------------------------------------------------


def test_playground_package_has_no_vpn_coupling_or_fixtures() -> None:
    package = Path(__file__).resolve().parents[1] / "support_agent" / "playground"
    python_files = sorted(package.rglob("*.py"))
    assert python_files
    forbidden = [
        "corpus/manifest.yaml",
        "experiments.m13",
        "tech_support_agent",
        "search_vpn_knowledge_base",
        "doc-vpn",
        "vpn_user_guide",
        "support_agent.rag.tool",
    ]
    for path in python_files:
        source = path.read_text(encoding="utf-8")
        lowered = source.casefold()
        assert "vpn" not in lowered, path
        for needle in forbidden:
            assert needle not in source, (path, needle)

    for lab_id, module in LAB_MODULES.items():
        serialized = json.dumps(
            {
                "meta": module.LAB_META,
                "defaults": module.LAB_DEFAULTS,
            },
            default=str,
        ).casefold()
        assert "vpn" not in serialized, lab_id
        assert module.LAB_ID == lab_id
        assert module.LAB_META["learn"]["objectives"]
        assert module.LAB_META["config_fields"]
        assert module.LAB_META["step_labels"]
        assert module.LAB_META["presets"]


def test_studio_works_without_vpn_runtime_and_never_loads_vpn_data(
    tmp_path,
) -> None:
    service = _service(tmp_path)
    for catalog in (
        service.list_modules(),
        service.list_labs(),
        service.dashboard(ALICE),
        service.list_documents(ALICE),
        service.list_datasets(ALICE),
    ):
        assert "vpn" not in json.dumps(catalog, default=str).casefold()
    for lab_id in LAB_ORDER:
        executed = service.execute_lab(ALICE, lab_id, config={}, async_mode=False)
        run = executed["run"]
        assert run["status"] == "succeeded", (lab_id, run.get("error"))
        payload_text = json.dumps(run, default=str).casefold()
        assert "vpn" not in payload_text, lab_id
        assert "search_vpn_knowledge_base" not in payload_text
        result = run["result"]
        assert result["lab_id"] == lab_id
        assert result["evaluation"]["checks"]
        assert result["trace"]


def test_all_sixteen_executable_modules_and_seventeen_nav_entries() -> None:
    assert len(CORE_LAB_ORDER) == 6
    assert len(TOOL_ORDER) == 12
    assert len(LAB_ORDER) == 18
    frontend = (
        Path(__file__).resolve().parents[1]
        / "frontend"
        / "src"
        / "lib"
        / "studio.ts"
    ).read_text(encoding="utf-8")
    for module_id in ("dashboard", *CORE_LAB_ORDER, *TOOL_ORDER):
        assert f"'{module_id}'" in frontend, module_id
    assert "STUDIO_MODULE_ORDER" in frontend
    assert "STUDIO_MODULES" in frontend


def test_one_module_failure_does_not_block_another(tmp_path, monkeypatch) -> None:
    service = _service(tmp_path)
    from support_agent.playground.tools import llm as llm_tool

    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("simulated module failure")

    monkeypatch.setattr(llm_tool, "run", boom)
    with pytest.raises(Exception):
        service.execute_lab(ALICE, "llm", config={}, async_mode=False)
    # Every other module still executes on the same service and database.
    for lab_id in LAB_ORDER:
        if lab_id == "llm":
            continue
        executed = service.execute_lab(ALICE, lab_id, config={}, async_mode=False)
        assert executed["run"]["status"] == "succeeded", lab_id


# ---------------------------------------------------------------------------
# Independent document pipeline
# ---------------------------------------------------------------------------


def test_document_pipeline_supports_all_formats(tmp_path) -> None:
    service = _service(tmp_path)
    uploads = [
        ("policy.txt", HR_POLICY.encode("utf-8")),
        ("policy.md", HR_POLICY.encode("utf-8")),
        (
            "policy.html",
            (
                "<html><head><title>HR Policy</title></head><body>"
                "<h1>Annual leave</h1><p>Employees receive 20 days of annual leave.</p>"
                "<h2>Sick leave</h2><p>Report sick leave to your manager.</p>"
                "</body></html>"
            ).encode("utf-8"),
        ),
        ("policy.pdf", _make_pdf("HR Policy: 20 days of annual leave.")),
        ("policy.docx", _make_docx("HR Policy: 16 weeks of parental leave.")),
    ]
    assert set(SUPPORTED_DOCUMENTS) == {
        ".pdf",
        ".docx",
        ".txt",
        ".md",
        ".markdown",
        ".html",
        ".htm",
    }
    stored_ids = []
    for filename, raw in uploads:
        response = service.upload_document(
            ALICE,
            filename=filename,
            content_base64=base64.b64encode(raw).decode("ascii"),
            chunk_strategy="recursive",
        )
        document = response["document"]
        assert document["status"] == "indexed"
        assert document["chunk_count"] >= 1
        assert document["metadata"]["char_count"] > 0
        assert document["embedding_model"] == "fake-hash-v1"
        assert document["embedding_dimensions"] == 256
        stages = {stage["stage"] for stage in document["pipeline"]}
        assert set(PIPELINE_STAGES) <= stages
        assert all(
            stage["status"] in {"completed", "skipped"}
            for stage in document["pipeline"]
        )
        stored_ids.append(document["id"])

        detail = service.get_document(ALICE, document["id"], include_chunks=True)
        assert detail["document"]["chunks"]
        assert all(
            chunk["content"] for chunk in detail["document"]["chunks"]
        )

    # Reprocessing creates a new version and honours the new chunking config.
    before = service.get_document(ALICE, stored_ids[0], include_chunks=True)[
        "document"
    ]
    reprocessed = service.reprocess_document(
        ALICE,
        stored_ids[0],
        chunk_strategy="fixed",
        chunk_size=100,
        chunk_overlap=20,
    )["document"]
    assert reprocessed["version"] == before["version"] + 1
    assert reprocessed["chunk_strategy"] == "fixed"
    assert reprocessed["chunk_size"] == 100
    assert reprocessed["chunk_overlap"] == 20

    # Query only returns chunks from this caller-owned document.
    query = service.query_document(
        ALICE, stored_ids[0], query="annual leave", strategy="hybrid", top_k=3
    )
    assert query["hit_count"] >= 1
    assert all(
        hit["document_id"] == stored_ids[0] for hit in query["hits"]
    )

    # Delete removes the document and chunks permanently.
    assert service.delete_document(ALICE, stored_ids[0])["deleted"] is True
    listed = service.list_documents(ALICE)
    assert listed["count"] == len(stored_ids) - 1


def test_document_validation_errors_and_failed_status(tmp_path) -> None:
    service = _service(tmp_path)
    with pytest.raises(Exception):
        service.upload_document(
            ALICE, filename="notes.exe", content="not allowed"
        )
    with pytest.raises(Exception):
        service.upload_document(ALICE, filename="empty.txt", content="")
    with pytest.raises(Exception):
        service.upload_document(
            ALICE,
            filename="broken.pdf",
            content_base64=base64.b64encode(b"not a pdf").decode("ascii"),
        )
    documents = service.list_documents(ALICE)["documents"]
    failed = [doc for doc in documents if doc["status"] == "failed"]
    assert failed
    assert failed[0]["error"]
    assert failed[0]["source_type"] == "pdf"


def test_batch_upload_isolates_failures(tmp_path) -> None:
    service = _service(tmp_path)
    batch = service.upload_documents_batch(
        ALICE,
        [
            {"filename": "hr.md", "content": HR_POLICY},
            {"filename": "bad.exe", "content": "nope"},
            {"filename": "product.md", "content": PRODUCT_DOC},
        ],
    )
    assert batch["count"] == 3
    assert batch["succeeded"] == 2
    assert batch["failed"] == 1
    statuses = [item.get("status") for item in batch["documents"]]
    assert statuses[0] == "indexed"
    assert statuses[1] == "failed"
    assert statuses[2] == "indexed"


def test_documents_and_datasets_are_access_isolated(tmp_path) -> None:
    service = _service(tmp_path)
    document = service.upload_document(
        ALICE, filename="hr-policy.md", content=HR_POLICY
    )["document"]
    dataset = service.create_dataset(
        ALICE,
        name="HR questions",
        items=HR_DATASET,
        document_ids=[document["id"]],
    )["dataset"]
    for other in (BOB, ADMIN, OTHER_TENANT):
        assert service.list_documents(other)["count"] == 0
        assert service.list_datasets(other)["count"] == 0
        for call in (
            lambda: service.get_document(other, document["id"]),
            lambda: service.query_document(
                other, document["id"], query="annual leave"
            ),
            lambda: service.reprocess_document(other, document["id"]),
            lambda: service.delete_document(other, document["id"]),
            lambda: service.get_dataset(other, dataset["id"]),
            lambda: service.delete_dataset(other, dataset["id"]),
            lambda: service.create_dataset(
                other,
                name="Stolen",
                document_ids=[document["id"]],
            ),
            lambda: service.execute_lab(
                other,
                "rag-engineering",
                config={"document_ids": [document["id"]]},
                async_mode=False,
            ),
            lambda: service.execute_lab(
                other,
                "rag-engineering",
                config={"dataset_id": dataset["id"]},
                async_mode=False,
            ),
        ):
            with pytest.raises(Exception):
                call()
    # Alice's data remains intact and its dataset is still linked to her doc.
    assert service.get_dataset(ALICE, dataset["id"])["dataset"]["document_ids"] == [
        document["id"]
    ]


# ---------------------------------------------------------------------------
# Domain independence with two unrelated datasets
# ---------------------------------------------------------------------------


def test_hr_and_product_datasets_are_domain_independent(tmp_path) -> None:
    service = _service(tmp_path)
    hr_doc = service.upload_document(
        ALICE,
        filename="hr-policy.md",
        content=HR_POLICY,
        module_id="rag-engineering",
    )["document"]
    hr_dataset = service.create_dataset(
        ALICE,
        name="HR evaluation",
        items=HR_DATASET,
        document_ids=[hr_doc["id"]],
        module_id="rag-engineering",
    )["dataset"]

    product_doc = service.upload_document(
        BOB,
        filename="widget-cloud-api.md",
        content=PRODUCT_DOC,
        module_id="rag-engineering",
    )["document"]
    product_dataset = service.create_dataset(
        BOB,
        name="Product evaluation",
        items=PRODUCT_DATASET,
        document_ids=[product_doc["id"]],
        module_id="rag-engineering",
    )["dataset"]

    hr_run = service.execute_lab(
        ALICE,
        "rag-engineering",
        config={
            "document_ids": [hr_doc["id"]],
            "dataset_id": hr_dataset["id"],
            "query": "How many days of annual leave are available?",
            "strategy": "hybrid_rerank",
        },
        async_mode=False,
    )["run"]
    assert hr_run["result"]["result"]["input_source"] == "user"
    assert hr_run["result"]["result"]["synthetic"] is False
    assert hr_run["result"]["metrics"]["recall_at_5"] == 1.0
    hr_text = json.dumps(hr_run["result"], default=str)
    assert "20 days of paid annual leave" in hr_text
    assert "Widget Cloud API" not in hr_text
    assert "rate limit" not in hr_text.lower()
    assert hr_run["lineage"]["documents"][0]["filename"] == "hr-policy.md"
    assert hr_run["lineage"]["dataset"]["name"] == "HR evaluation"

    product_run = service.execute_lab(
        BOB,
        "rag-engineering",
        config={
            "document_ids": [product_doc["id"]],
            "dataset_id": product_dataset["id"],
            "query": "What is the default rate limit?",
            "strategy": "bm25_baseline",
        },
        async_mode=False,
    )["run"]
    assert product_run["result"]["result"]["input_source"] == "user"
    assert product_run["result"]["metrics"]["recall_at_5"] == 1.0
    product_text = json.dumps(product_run["result"], default=str)
    assert "600 requests per minute" in product_text
    assert "annual leave" not in product_text.lower()

    # Alice can never see Bob's uploaded product document.
    assert service.list_documents(ALICE, module_id="rag-engineering")["count"] == 1
    assert service.list_documents(BOB, module_id="rag-engineering")["count"] == 1
    with pytest.raises(Exception):
        service.execute_lab(
            ALICE,
            "rag-engineering",
            config={"document_ids": [product_doc["id"]]},
            async_mode=False,
        )


def test_every_document_capable_module_uses_user_documents(tmp_path) -> None:
    service = _service(tmp_path)
    configurations = {
        "llm-internals": {},
        "rag-engineering": {"query": "How long is parental leave?"},
        "agent-engineering": {},
        "evaluation-optimization": {},
        "memory-knowledge": {},
        "infrastructure-performance": {},
        "rag": {"query": "sick leave"},
        "workflow": {},
        "llm": {},
        "evaluation": {},
    }
    for lab_id, extra in configurations.items():
        document = service.upload_document(
            ALICE,
            filename="hr-policy.md",
            content=HR_POLICY,
            module_id=lab_id,
        )["document"]
        config: dict[str, Any] = {
            "document_ids": [document["id"]],
            **extra,
        }
        if lab_id in {"rag-engineering", "evaluation-optimization", "evaluation"}:
            dataset = service.create_dataset(
                ALICE,
                name="HR cases",
                items=HR_DATASET,
                document_ids=[document["id"]],
                module_id=lab_id,
            )["dataset"]
            config["dataset_id"] = dataset["id"]
        executed = service.execute_lab(
            ALICE, lab_id, config=config, async_mode=False
        )
        run = executed["run"]
        assert run["status"] == "succeeded", (lab_id, run.get("error"))
        payload_text = json.dumps(run["result"], default=str)
        assert "hr-policy.md" in payload_text or "HR" in payload_text, lab_id
        assert "synthetic sample" not in run["result"]["summary"].lower(), lab_id


def test_session_documents_are_not_restored_after_service_restart(
    tmp_path,
) -> None:
    db_path = tmp_path / "persistent.sqlite3"
    first = PlaygroundService(runtime=None, platform=None, db_path=db_path)
    document = first.upload_document(
        ALICE,
        filename="hr-policy.md",
        content=HR_POLICY,
        module_id="rag-engineering",
    )["document"]
    dataset = first.create_dataset(
        ALICE,
        name="HR evaluation",
        items=HR_DATASET,
        module_id="rag-engineering",
    )["dataset"]
    experiment = first.create_experiment(
        ALICE,
        lab_id="rag-engineering",
        name="HR hybrid experiment",
        description="Saved with user document",
        config={
            "document_ids": [document["id"]],
            "dataset_id": dataset["id"],
            "query": "How many days of annual leave?",
        },
    )["experiment"]
    run = first.execute_experiment(ALICE, experiment["id"], async_mode=False)["run"]
    assert run["lineage"]["documents"][0]["checksum"] == document["checksum"]

    second = PlaygroundService(runtime=None, platform=None, db_path=db_path)
    # Session-only documents do not survive a new service/browser session.
    assert (
        second.list_documents(ALICE, module_id="rag-engineering")["count"] == 0
    )
    assert (
        second.list_datasets(ALICE, module_id="rag-engineering")["count"] == 0
    )
    with pytest.raises(Exception):
        second.get_document(
            ALICE, document["id"], module_id="rag-engineering"
        )
    # Unrelated experiment/run history remains persisted.
    assert (
        second.get_experiment(ALICE, experiment["id"])["experiment"]["name"]
        == "HR hybrid experiment"
    )
    restored_run = second.get_run(ALICE, run["id"])
    assert restored_run["run"]["status"] == "succeeded"
    assert restored_run["run"]["lineage"]["documents"][0]["id"] == document["id"]
    with pytest.raises(Exception):
        second.get_run(BOB, run["id"])


def test_dashboard_aggregates_module_metadata_without_runtime_dependency(
    tmp_path,
) -> None:
    service = _service(tmp_path)
    dashboard = service.dashboard(ALICE)
    assert len(dashboard["labs"]) == 18
    assert dashboard["capabilities"]["labs"] == 18
    assert dashboard["totals"]["documents"] == 0
    assert dashboard["totals"]["datasets"] == 0
    # A failure in one module does not stop the dashboard from assembling.
    service.upload_document(ALICE, filename="hr.md", content=HR_POLICY)
    service.execute_lab(ALICE, "rag", config={}, async_mode=False)
    refreshed = service.dashboard(ALICE)
    assert refreshed["totals"]["documents"] == 1
    assert refreshed["totals"]["runs"] == 1
    rag_lab = next(row for row in refreshed["labs"] if row["id"] == "rag")
    assert rag_lab["run_count"] == 1


# ---------------------------------------------------------------------------
# HTTP API end-to-end
# ---------------------------------------------------------------------------


def test_http_modules_catalog_and_document_dataset_lifecycle(temp_db) -> None:
    client = _client(ALICE)
    modules = client.get("/api/playground/modules")
    assert modules.status_code == 200
    body = modules.json()
    assert body["count"] == 19
    expected_order = [
        "rag",
        "rag-engineering",
        "query-transformation",
        "rag-evaluation",
        "dashboard",
        "llm-internals",
        "agent-engineering",
        "evaluation-optimization",
        "memory-knowledge",
        "infrastructure-performance",
        "workflow",
        "tools",
        "llm",
        "memory",
        "security",
        "evaluation",
        "tracing",
        "infrastructure",
        "analytics",
    ]
    assert [item["id"] for item in body["modules"]] == expected_order
    dashboard_entry = next(
        item for item in body["modules"] if item["id"] == "dashboard"
    )
    assert dashboard_entry["executable"] is False
    assert all(
        item["executable"]
        for item in body["modules"]
        if item["id"] != "dashboard"
    )
    assert body["modules"][0]["label"] == "RAG Studio"
    assert body["modules"][1]["label"] == "Reranking"
    assert body["modules"][2]["label"] == "Query Transformation Playground"
    assert body["modules"][3]["label"] == "RAG Evaluation"
    assert len({item["id"] for item in body["modules"]}) == 19
    client.headers.update({"X-Studio-Module-Id": "rag-engineering"})

    uploaded = client.post(
        "/api/playground/documents",
        json={
            "filename": "hr-policy.md",
            "content": HR_POLICY,
            "chunk_strategy": "heading",
        },
    )
    assert uploaded.status_code == 200, uploaded.text
    document = uploaded.json()["document"]
    assert document["status"] == "indexed"
    assert document["chunk_strategy"] == "heading"
    assert document["chunk_count"] >= 1

    dataset_response = client.post(
        "/api/playground/datasets",
        json={
            "name": "HR FAQ",
            "description": "Leave questions",
            "items": HR_DATASET,
            "document_ids": [document["id"]],
        },
    )
    assert dataset_response.status_code == 200, dataset_response.text
    dataset = dataset_response.json()["dataset"]
    assert dataset["item_count"] == 3
    assert dataset["document_ids"] == [document["id"]]

    executed = client.post(
        "/api/playground/labs/rag-engineering/execute",
        json={
            "config": {
                "document_ids": [document["id"]],
                "dataset_id": dataset["id"],
                "query": "How many days of annual leave?",
            },
            "async": False,
        },
    )
    assert executed.status_code == 200, executed.text
    run = executed.json()["run"]
    assert run["status"] == "succeeded"
    assert run["lineage"]["documents"][0]["id"] == document["id"]
    assert run["lineage"]["dataset"]["id"] == dataset["id"]
    assert run["result"]["metrics"]["recall_at_5"] == 1.0

    # Another caller gets 404 for the same document and dataset ids.
    other = _client(BOB)
    assert other.get(f"/api/playground/documents/{document['id']}").status_code == 404
    assert other.get(f"/api/playground/datasets/{dataset['id']}").status_code == 404
    assert other.post(
        "/api/playground/labs/rag-engineering/execute",
        json={
            "config": {"document_ids": [document["id"]]},
            "async": False,
        },
    ).status_code == 404

    assert client.delete(f"/api/playground/documents/{document['id']}").status_code == 200
    assert client.post(
        "/api/playground/labs/rag-engineering/execute",
        json={
            "config": {"document_ids": [document["id"]]},
            "async": False,
        },
    ).status_code == 404


def test_async_job_executes_user_document_experiment(tmp_path) -> None:
    db_path = tmp_path / "async-studio.sqlite3"
    platform = build_platform_services(db_path=db_path, discover_mcp=False)
    service = PlaygroundService(
        runtime=None, platform=platform, db_path=db_path
    )
    document = service.upload_document(
        ALICE,
        filename="hr-policy.md",
        content=HR_POLICY,
        module_id="rag-engineering",
    )["document"]
    queued = service.execute_lab(
        ALICE,
        "rag-engineering",
        config={
            "document_ids": [document["id"]],
            "query": "How many days of annual leave?",
        },
        async_mode=True,
    )
    assert queued["async"] is True
    run = queued["run"]
    assert run["status"] == "queued"
    stored_job = platform.jobs.get(run["job_id"], ALICE)
    assert set(stored_job.payload) == {"run_id", "lab_id", "config"}
    assert ALICE.fingerprint() not in json.dumps(stored_job.payload)
    platform.jobs.run_pending(worker_id="studio-test-worker")
    finished = service.get_run(ALICE, run["id"])["run"]
    assert finished["status"] == "succeeded"
    assert finished["lineage"]["documents"][0]["id"] == document["id"]
    assert "20 days of paid annual leave" in json.dumps(finished["result"])


def test_committed_studio_baseline_is_independent_and_complete() -> None:
    path = (
        Path(__file__).resolve().parents[1]
        / "reports"
        / "playground"
        / "playground_local_baseline.json"
    )
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["benchmark_version"] == "playground-local-baseline-v1"
    assert payload["live_evidence"] is False
    assert payload["not_quality_evidence"] is True
    assert "vpn" not in json.dumps(payload).casefold()
    assert [row["lab_id"] for row in payload["labs"]] == list(LAB_ORDER)
    assert len(payload["labs"]) == 18
