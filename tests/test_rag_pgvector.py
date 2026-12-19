"""Opt-in pgvector integration tests.

Set ``TEST_DATABASE_URL`` to a disposable PostgreSQL database with the vector
extension available (for example the Docker Compose service). The test creates
an isolated schema and drops it afterwards. No provider calls are made.
"""

from __future__ import annotations

import os
import uuid
from typing import Iterator

import psycopg
import pytest
from psycopg import sql

from support_agent.rag.access import RetrievalAccess
from support_agent.rag.embeddings import FakeEmbeddingProvider
from support_agent.rag.models import (
    Chunk,
    DocumentSpec,
    LoadedDocument,
    TextBlock,
)
from support_agent.rag.store import PgVectorStore, StoreError

DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="TEST_DATABASE_URL is not configured"
)
DIMENSION = 8
MODEL = "fake-hash-v1"
STRATEGY = "recursive"

EMPLOYEE_ACCESS = RetrievalAccess(
    tenant_id="demo",
    principal_id="test:employee",
    acl_tags=("employee",),
)
ADMIN_ACCESS = RetrievalAccess(
    tenant_id="demo",
    principal_id="test:admin",
    acl_tags=("admin",),
)
BOTH_ACCESS = RetrievalAccess(
    tenant_id="demo",
    principal_id="test:both",
    acl_tags=("employee", "admin"),
)


@pytest.fixture()
def store() -> Iterator[PgVectorStore]:
    schema = f"nexus_test_{uuid.uuid4().hex[:10]}"
    try:
        conn = psycopg.connect(DATABASE_URL, connect_timeout=5)
    except Exception as exc:
        pytest.skip(f"test database unavailable: {type(exc).__name__}")
    conn.close()

    configured = PgVectorStore(DATABASE_URL, schema=schema, dimension=DIMENSION)
    try:
        yield configured
    finally:
        cleanup = psycopg.connect(DATABASE_URL, connect_timeout=5)
        with cleanup.cursor() as cursor:
            cursor.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(
                    sql.Identifier(schema)
                )
            )
        cleanup.commit()
        cleanup.close()


def _document(
    document_id: str,
    *,
    content: str,
    acl_tags: tuple[str, ...],
) -> tuple[LoadedDocument, list[Chunk]]:
    spec = DocumentSpec(
        id=document_id,
        title=f"Title for {document_id}",
        source=f"corpus/{document_id}.md",
        source_type="markdown",
        version="1.0",
        acl_tags=acl_tags,
        checksum=f"checksum-{document_id}",
    )
    loaded = LoadedDocument(
        spec=spec,
        blocks=(TextBlock(text=content, section="Overview"),),
        checksum=spec.checksum,
    )
    chunks = [
        Chunk(
            chunk_id=f"chk_{document_id}",
            document_id=document_id,
            version="1.0",
            title=spec.title,
            ordinal=1,
            content=content,
            page=None,
            section="Overview",
            token_estimate=max(1, len(content) // 4),
            strategy=STRATEGY,
            metadata={"acl_tags": list(acl_tags)},
        )
    ]
    return loaded, chunks


def test_migration_is_idempotent_and_health_reports_counts(store: PgVectorStore) -> None:
    assert store.migrate() == ["001_initial", "002_upload_vectors", "003_vector_experiments"]
    assert store.migrate() == []

    status = store.status()
    assert status["initialized"] is True
    assert status["up_to_date"] is True
    assert status["pgvector_version"]

    health = store.health()
    assert health["ok"] is True
    assert health["documents"] == 0
    assert health["chunks"] == 0


def test_ingestion_search_and_acl_filtering_round_trip(store: PgVectorStore) -> None:
    store.migrate()
    provider = FakeEmbeddingProvider(dimensions=DIMENSION, model=MODEL)

    employee, employee_chunks = _document(
        "doc-vpn-windows",
        content="Install the VPN client and approve the MFA prompt.",
        acl_tags=("employee",),
    )
    admin, admin_chunks = _document(
        "doc-vpn-admin-runbook",
        content="Rotate the gateway certificate during a change window.",
        acl_tags=("admin",),
    )

    for loaded, chunks in ((employee, employee_chunks), (admin, admin_chunks)):
        embeddings = store.cached_embeddings(
            [chunk.content for chunk in chunks], provider
        )
        result = store.upsert_document(
            loaded,
            chunks,
            embeddings,
            strategy=STRATEGY,
            model=MODEL,
            dimension=DIMENSION,
            corpus_version="test-v1",
        )
        assert result["status"] == "inserted"
        assert result["chunks"] == 1

    # Re-ingesting an unchanged document is a no-op.
    embeddings = store.cached_embeddings(
        [chunk.content for chunk in employee_chunks], provider
    )
    unchanged = store.upsert_document(
        employee,
        employee_chunks,
        embeddings,
        strategy=STRATEGY,
        model=MODEL,
        dimension=DIMENSION,
    )
    assert unchanged["status"] == "unchanged"

    query = provider.embed_query("How do I install the VPN client?")
    employee_hits = store.search(
        query,
        access=EMPLOYEE_ACCESS,
        k=4,
        strategy=STRATEGY,
        model=MODEL,
        dimension=DIMENSION,
    )
    admin_hits = store.search(
        query,
        access=ADMIN_ACCESS,
        k=4,
        strategy=STRATEGY,
        model=MODEL,
        dimension=DIMENSION,
    )
    both_hits = store.search(
        query,
        access=BOTH_ACCESS,
        k=4,
        strategy=STRATEGY,
        model=MODEL,
        dimension=DIMENSION,
    )

    assert [hit.document_id for hit in employee_hits] == ["doc-vpn-windows"]
    assert [hit.document_id for hit in admin_hits] == ["doc-vpn-admin-runbook"]
    assert {hit.document_id for hit in both_hits} == {
        "doc-vpn-windows",
        "doc-vpn-admin-runbook",
    }
    assert employee_hits[0].backend == "pgvector"
    assert employee_hits[0].score is not None

    stats = store.stats()
    assert stats["documents"] == 2
    assert stats["chunks"] == 2
    assert stats["strategies"] == [
        {"strategy": STRATEGY, "embedding_dim": DIMENSION, "versions": 2}
    ]

    with pytest.raises(StoreError, match="query dimension"):
        store.search(
            [0.0] * 3,
            access=EMPLOYEE_ACCESS,
            dimension=DIMENSION,
        )


def test_upload_vector_persistence_update_delete_and_search(
    store: PgVectorStore,
) -> None:
    store.migrate()
    first = {
        "chunk_id": "chk_upload_1",
        "ordinal": 1,
        "content": "Reset the VPN profile from Settings.",
        "page": 2,
        "section": "Reset",
        "vector": [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8],
        "metadata": {"version": "1.0"},
    }
    second = {
        "chunk_id": "chk_upload_2",
        "ordinal": 2,
        "content": "Restart the VPN client after changing networks.",
        "page": 3,
        "section": "Troubleshooting",
        "vector": [0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2, 0.1],
        "metadata": {"version": "1.0"},
    }
    report = store.upsert_upload_vectors(
        EMPLOYEE_ACCESS,
        upload_id="upload-1",
        document_id="upload-1",
        document_name="vpn-upload.pdf",
        session_id="session-1",
        model=MODEL,
        provider="fake",
        provider_label="Offline hash probe",
        embeddings=[first, second],
    )
    assert report["persistent"] is True
    assert report["stored_total"] == 2
    assert report["dimensions"] == DIMENSION

    documents = store.list_upload_documents(EMPLOYEE_ACCESS)
    assert len(documents) == 1
    assert documents[0]["document_id"] == "upload-1"
    assert documents[0]["chunk_count"] == 2
    assert documents[0]["vector_count"] == 2
    assert documents[0]["embedding"]["backend"] == "pgvector"
    records = documents[0]["vectors"]
    assert {record["chunk_id"] for record in records} == {
        "chk_upload_1",
        "chk_upload_2",
    }
    assert all(len(record["vector_values"]) == DIMENSION for record in records)
    assert records[0]["content"]

    assert store.list_upload_documents(ADMIN_ACCESS) == []
    assert store.get_upload_document(ADMIN_ACCESS, "upload-1") is None

    hits = store.search_upload_vectors(
        [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8],
        access=EMPLOYEE_ACCESS,
        k=2,
        model=MODEL,
        dimensions=DIMENSION,
        document_id="upload-1",
    )
    assert len(hits) == 2
    assert hits[0].backend == "pgvector-upload"
    assert hits[0].chunk_id == "chk_upload_1"
    assert hits[0].score is not None

    updated = store.upsert_upload_vectors(
        EMPLOYEE_ACCESS,
        upload_id="upload-1",
        document_id="upload-1",
        document_name="vpn-upload.pdf",
        session_id="session-1",
        model=MODEL,
        provider="fake",
        provider_label="Offline hash probe",
        embeddings=[{**first, "content": "Updated reset instructions."}],
    )
    assert updated["deleted_obsolete"] == 1
    assert updated["stored_total"] == 1
    remaining = store.list_upload_vectors(EMPLOYEE_ACCESS)
    assert len(remaining) == 1
    assert remaining[0]["chunk_id"] == "chk_upload_1"
    assert remaining[0]["content"] == "Updated reset instructions."

    with pytest.raises(StoreError, match="expected 8"):
        store.upsert_upload_vectors(
            EMPLOYEE_ACCESS,
            upload_id="upload-1",
            document_id="upload-1",
            document_name="vpn-upload.pdf",
            model=MODEL,
            embeddings=[{**first, "vector": [0.1, 0.2]}],
        )

    assert store.delete_upload_vectors(ADMIN_ACCESS) == 0
    assert store.delete_upload_vectors(EMPLOYEE_ACCESS, upload_id="upload-1") == 1
    assert store.list_upload_documents(EMPLOYEE_ACCESS) == []


def test_playground_sql_metrics_experiments_and_isolation(
    store: PgVectorStore,
) -> None:
    store.migrate()
    upload_record = {
        "chunk_id": "chk_scope_employee",
        "ordinal": 1,
        "content": "Employee VPN reset instructions.",
        "page": 1,
        "section": "Reset",
        "vector": [0.1] * DIMENSION,
        "metadata": {"version": "1.0"},
    }
    store.upsert_upload_vectors(
        EMPLOYEE_ACCESS,
        upload_id="upload-employee",
        document_id="upload-employee",
        document_name="employee.pdf",
        model=MODEL,
        provider="fake",
        embeddings=[upload_record],
    )
    store.upsert_upload_vectors(
        ADMIN_ACCESS,
        upload_id="upload-admin",
        document_id="upload-admin",
        document_name="admin.pdf",
        model=MODEL,
        provider="fake",
        embeddings=[{**upload_record, "chunk_id": "chk_scope_admin"}],
    )

    schema = store.inspect_schema(EMPLOYEE_ACCESS)
    table_names = {table["name"] for table in schema["tables"]}
    assert {"upload_vectors", "vector_experiments"} <= table_names
    assert schema["indexes"]
    assert schema["pgvector_version"]

    experiment = store.create_vector_experiment(
        EMPLOYEE_ACCESS,
        label="first experiment",
        content="Experiment text for the VPN playground.",
        vector=[0.2] * DIMENSION,
        model=MODEL,
        provider="fake",
        provider_label="Offline hash probe",
    )
    assert experiment["label"] == "first experiment"
    assert store.list_vector_experiments(ADMIN_ACCESS) == []
    assert store.get_vector_experiment(ADMIN_ACCESS, experiment["id"]) is None

    updated = store.update_vector_experiment(
        EMPLOYEE_ACCESS,
        experiment["id"],
        label="updated experiment",
        content="Updated experiment text.",
        vector=[0.3] * DIMENSION,
    )
    assert updated is not None
    assert updated["label"] == "updated experiment"
    assert updated["content"] == "Updated experiment text."

    for metric in ("cosine", "l2", "inner_product"):
        hits = store.search_upload_vectors(
            [0.1] * DIMENSION,
            access=EMPLOYEE_ACCESS,
            k=5,
            model=MODEL,
            dimensions=DIMENSION,
            metric=metric,
            include_experiments=True,
        )
        assert hits
        assert {hit.backend for hit in hits} >= {
            "pgvector-upload",
            "pgvector-experiment",
        }
        assert all(
            hit.document_id != "upload-admin" for hit in hits
        )

    result = store.run_readonly_query(
        EMPLOYEE_ACCESS,
        "SELECT document_id, chunk_id FROM upload_vectors ORDER BY chunk_id",
    )
    assert result["read_only"] is True
    assert result["columns"] == ["document_id", "chunk_id"]
    assert result["rows"] == [
        {"document_id": "upload-employee", "chunk_id": "chk_scope_employee"}
    ]
    assert result["duration_ms"] >= 0

    experiment_rows = store.run_readonly_query(
        EMPLOYEE_ACCESS,
        "SELECT id, label FROM vector_experiments",
    )
    assert experiment_rows["rows"] == [
        {"id": experiment["id"], "label": "updated experiment"}
    ]

    with pytest.raises(StoreError, match="Only read-only SELECT"):
        store.run_readonly_query(EMPLOYEE_ACCESS, "DELETE FROM upload_vectors")
    with pytest.raises(StoreError, match="Only one SQL statement"):
        store.run_readonly_query(
            EMPLOYEE_ACCESS, "SELECT 1; SELECT 2"
        )
    with pytest.raises(StoreError, match="scoped temporary vector tables"):
        store.run_readonly_query(
            EMPLOYEE_ACCESS, "SELECT * FROM nexus.upload_vectors"
        )

    assert store.delete_vector_experiment(ADMIN_ACCESS, experiment["id"]) is False
    assert store.delete_vector_experiment(EMPLOYEE_ACCESS, experiment["id"]) is True
    second = store.create_vector_experiment(
        EMPLOYEE_ACCESS,
        label="second",
        content="Second experiment.",
        vector=[0.4] * DIMENSION,
        model=MODEL,
    )
    assert second["id"]
    assert store.reset_vector_experiments(EMPLOYEE_ACCESS) == 1
    assert store.list_vector_experiments(EMPLOYEE_ACCESS) == []


def test_table_browser_is_scoped_and_reports_real_schema(store: PgVectorStore) -> None:
    store.migrate()
    for access, upload_id, chunk_id, text in (
        (EMPLOYEE_ACCESS, "upload-employee", "chk_browse_employee", "employee reset steps"),
        (ADMIN_ACCESS, "upload-admin", "chk_browse_admin", "admin gateway rotation"),
    ):
        store.upsert_upload_vectors(
            access,
            upload_id=upload_id,
            document_id=upload_id,
            document_name=f"{upload_id}.pdf",
            model=MODEL,
            provider="fake",
            embeddings=[
                {
                    "chunk_id": chunk_id,
                    "ordinal": 1,
                    "content": text,
                    "page": 1,
                    "section": "Overview",
                    "vector": [0.1] * DIMENSION,
                }
            ],
        )

    tables = store.browse_tables(EMPLOYEE_ACCESS)
    assert {item["name"] for item in tables} == {
        "upload_vectors",
        "vector_experiments",
    }
    upload_summary = next(item for item in tables if item["name"] == "upload_vectors")
    assert upload_summary["row_count"] == 1
    assert upload_summary["row_count_exact"] is True

    metadata = store.table_metadata(EMPLOYEE_ACCESS, "upload_vectors")
    column_names = {item["column"] for item in metadata["columns"]}
    assert {"chunk_id", "content", "embedding", "tenant_id"} <= column_names
    assert metadata["indexes"]
    assert metadata["statistics"]["row_count_exact"] == 1
    assert metadata["statistics"]["vector_dimensions"] == [
        {"dimensions": DIMENSION, "records": 1}
    ]

    records = store.table_records(
        EMPLOYEE_ACCESS,
        "upload_vectors",
        page=1,
        page_size=5,
        search="employee reset",
        sort_column="chunk_id",
        sort_direction="asc",
    )
    assert records["total_rows"] == 1
    assert records["rows"][0]["chunk_id"] == "chk_browse_employee"
    embedding = records["rows"][0]["embedding"]
    assert embedding["type"] == "vector"
    assert embedding["dimensions"] == DIMENSION
    assert "vector_values" not in records["rows"][0]

    admin_records = store.table_records(ADMIN_ACCESS, "upload_vectors")
    assert admin_records["total_rows"] == 1
    assert admin_records["rows"][0]["chunk_id"] == "chk_browse_admin"

    detail = store.table_record_detail(
        EMPLOYEE_ACCESS,
        "upload_vectors",
        str(records["rows"][0]["_row_id"]),
    )
    assert detail["available"] is True
    assert len(detail["vector_values"]) == DIMENSION
    assert detail["vector_dimensions"] == DIMENSION

    denied = store.table_record_detail(
        EMPLOYEE_ACCESS,
        "upload_vectors",
        str(admin_records["rows"][0]["_row_id"]),
    )
    assert denied["available"] is False

    with pytest.raises(StoreError, match="not available"):
        store.table_records(EMPLOYEE_ACCESS, "chunks")
