"""Plain-SQL migration runner for the M4 pgvector schema."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable, List

from psycopg import Connection, sql

SCHEMA_PATTERN = re.compile(r"^[a-z_][a-z0-9_]*$")
MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"
EXPECTED_VERSION = "003_vector_experiments"
MAX_VECTOR_DIM = 2000


class MigrationError(RuntimeError):
    """Raised when the M4 schema cannot be applied safely."""


def validate_schema_name(schema: str) -> str:
    if not SCHEMA_PATTERN.match(schema or ""):
        raise MigrationError(f"invalid schema name: {schema!r}")
    return schema


def migration_files(directory: Path | None = None) -> List[Path]:
    root = directory or MIGRATIONS_DIR
    return sorted(path for path in root.glob("*.sql") if path.is_file())


def _render(sql_text: str, *, schema: str, dimension: int) -> str:
    if dimension <= 0 or dimension > MAX_VECTOR_DIM:
        raise MigrationError(
            f"vector dimension must be between 1 and {MAX_VECTOR_DIM}; "
            "3072-dimensional halfvec is deferred"
        )
    return (
        sql_text.replace("__SCHEMA__", validate_schema_name(schema))
        .replace("__VECTOR_TYPE__", f"vector({dimension})")
    )


def apply_migrations(
    conn: Connection,
    *,
    schema: str = "nexus",
    dimension: int = 1536,
    directory: Path | None = None,
) -> List[str]:
    validate_schema_name(schema)
    files = migration_files(directory)
    if not files:
        raise MigrationError("no migration files found")
    applied: List[str] = []
    with conn.cursor() as cursor:
        cursor.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
        cursor.execute(
            sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(
                sql.Identifier(schema)
            )
        )
        cursor.execute(
            sql.SQL(
                "CREATE TABLE IF NOT EXISTS {}.schema_migrations ("
                "version text PRIMARY KEY, "
                "applied_at timestamptz NOT NULL DEFAULT now()"
                ")"
            ).format(sql.Identifier(schema))
        )
        cursor.execute(
            sql.SQL("SELECT version FROM {}.schema_migrations").format(
                sql.Identifier(schema)
            )
        )
        already = {row[0] for row in cursor.fetchall()}
        for path in files:
            if path.stem in already:
                continue
            rendered = _render(
                path.read_text(encoding="utf-8"),
                schema=schema,
                dimension=dimension,
            )
            cursor.execute(rendered)
            cursor.execute(
                sql.SQL(
                    "INSERT INTO {}.schema_migrations (version) VALUES (%s)"
                ).format(sql.Identifier(schema)),
                (path.stem,),
            )
            applied.append(path.stem)
    conn.commit()
    return applied


def schema_status(
    conn: Connection,
    *,
    schema: str = "nexus",
) -> dict[str, object]:
    validate_schema_name(schema)
    with conn.cursor() as cursor:
        cursor.execute(
            sql.SQL("SELECT to_regclass(%s)").format(),
            (f"{schema}.schema_migrations",),
        )
        exists = cursor.fetchone()[0] is not None
        if not exists:
            return {"schema": schema, "initialized": False, "versions": []}
        cursor.execute(
            sql.SQL("SELECT version FROM {}.schema_migrations ORDER BY version").format(
                sql.Identifier(schema)
            )
        )
        versions = [row[0] for row in cursor.fetchall()]
    return {
        "schema": schema,
        "initialized": True,
        "versions": versions,
        "expected": EXPECTED_VERSION,
        "up_to_date": EXPECTED_VERSION in versions,
    }


def expected_versions() -> Iterable[str]:
    return (path.stem for path in migration_files())
