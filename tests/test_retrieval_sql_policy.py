"""SQL-level authorization policy for the pgvector store (no database needed)."""

from __future__ import annotations

from typing import Any, List, Sequence

import pytest

from support_agent.rag.access import (
    AccessContextError,
    RetrievalAccess,
    RetrievalSchemaError,
)
from support_agent.rag.retrieval import RetrievalAuthorizationError
from support_agent.rag.store import PgVectorStore

ACCESS = RetrievalAccess(
    tenant_id="demo",
    principal_id="test:employee",
    acl_tags=("employee", "contractor"),
)


class RecordingCursor:
    def __init__(self, rows: Sequence[Sequence[Any]]) -> None:
        self.rows = list(rows)
        self.sql = ""
        self.params: tuple[Any, ...] = ()

    def __enter__(self) -> "RecordingCursor":
        return self

    def __exit__(self, *exc: Any) -> None:
        return None

    def execute(self, sql: str, params: Sequence[Any]) -> None:
        self.sql = str(sql)
        self.params = tuple(params)

    def fetchall(self) -> List[Sequence[Any]]:
        return list(self.rows)


class FakeConnection:
    def __init__(self, cursor: RecordingCursor) -> None:
        self._cursor = cursor

    def __enter__(self) -> "FakeConnection":
        return self

    def __exit__(self, *exc: Any) -> None:
        return None

    def cursor(self) -> RecordingCursor:
        return self._cursor


def _row(*, tenant_id: str = "demo", acl_tags: Sequence[str] = ("employee",)):
    return (
        "chk_1",
        "Authorized content",
        1,
        "Overview",
        {"acl_tags": list(acl_tags)},
        "doc-guide",
        "VPN Guide",
        "1.0",
        tenant_id,
        list(acl_tags),
        0.91,
    )


def _store_with(cursor: RecordingCursor) -> PgVectorStore:
    store = PgVectorStore(
        "postgresql://nexus:nexus@127.0.0.1:5432/nexus", dimension=8
    )
    store._connect = lambda: FakeConnection(cursor)  # type: ignore[method-assign]
    return store


def test_pgvector_filters_tenant_and_acl_before_ordering_and_limiting() -> None:
    cursor = RecordingCursor([_row()])
    store = _store_with(cursor)

    hits = store.search(
        [0.1] * 8,
        access=ACCESS,
        k=3,
        strategy="recursive",
        model="fake-model",
        dimension=8,
    )

    assert [hit.chunk_id for hit in hits] == ["chk_1"]
    assert "d.tenant_id = %s" in cursor.sql
    assert "d.acl_tags && %s" in cursor.sql
    assert cursor.sql.index("d.tenant_id = %s") < cursor.sql.index("ORDER BY")
    assert cursor.sql.index("d.acl_tags && %s") < cursor.sql.index("ORDER BY")
    assert cursor.sql.index("ORDER BY") < cursor.sql.index("LIMIT")
    assert cursor.params[4] == "demo"
    assert list(cursor.params[5]) == ["employee", "contractor"]


def test_pgvector_post_check_rejects_unauthorized_rows_without_leaking() -> None:
    cursor = RecordingCursor([_row(tenant_id="other", acl_tags=("employee",))])
    store = _store_with(cursor)

    with pytest.raises(RetrievalAuthorizationError) as excinfo:
        store.search(
            [0.1] * 8,
            access=ACCESS,
            k=1,
            strategy="recursive",
            model="fake-model",
            dimension=8,
        )

    message = str(excinfo.value)
    assert "Authorized content" not in message
    assert "doc-guide" not in message
    assert "retrieval row failed authorization" in message


def test_pgvector_post_check_rejects_malformed_row_metadata() -> None:
    row = list(_row())
    row[8] = ""
    cursor = RecordingCursor([tuple(row)])
    store = _store_with(cursor)

    with pytest.raises(RetrievalSchemaError, match="malformed document access"):
        store.search(
            [0.1] * 8,
            access=ACCESS,
            k=1,
            strategy="recursive",
            model="fake-model",
            dimension=8,
        )


def test_pgvector_requires_an_explicit_access_context() -> None:
    cursor = RecordingCursor([_row()])
    store = _store_with(cursor)

    with pytest.raises(AccessContextError):
        store.search(
            [0.1] * 8,
            access=None,  # type: ignore[arg-type]
            k=1,
            strategy="recursive",
            model="fake-model",
            dimension=8,
        )
