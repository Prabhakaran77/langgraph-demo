"""Small SQLite helpers shared by the tools and the improvement pipeline."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "support_demo.db"

BASE_SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id      TEXT PRIMARY KEY,
    employee_name  TEXT NOT NULL,
    issue_type     TEXT NOT NULL,
    description    TEXT NOT NULL,
    reported_time  TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'open',
    updated_at     TEXT
);

CREATE TABLE IF NOT EXISTS vpn_user_access (
    employee_name  TEXT PRIMARY KEY,
    status         TEXT NOT NULL DEFAULT 'inactive'
);
"""


def get_db_path() -> Path:
    """Return the configured database path.

    ``SUPPORT_DB_PATH`` is intentionally read at call time so tests and demos
    can point the existing tools at a temporary database without touching the
    production demo data.
    """

    configured = os.getenv("SUPPORT_DB_PATH")
    if configured:
        return Path(configured).expanduser().resolve()
    return DEFAULT_DB_PATH


def connect(db_path: Optional[Path] = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path is not None else get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def db_connection(db_path: Optional[Path] = None) -> Iterator[sqlite3.Connection]:
    conn = connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def ensure_base_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(BASE_SCHEMA)
    conn.commit()


def init_database(db_path: Optional[Path] = None) -> Path:
    path = Path(db_path) if db_path is not None else get_db_path()
    with db_connection(path) as conn:
        ensure_base_schema(conn)
    return path
