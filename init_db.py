"""Create/upgrade the local SQLite database used by the support agent.

Run this once (or any time you want to ensure the schema is current):

    python init_db.py

Existing tickets and VPN users are preserved. The improvement analytics tables
are additive.
"""

import sqlite3

from dotenv import load_dotenv

load_dotenv(override=True)

from support_agent.db import ensure_base_schema, get_db_path
from support_agent.improvement import ensure_improvement_schema

DB_PATH = get_db_path()

# Demo users so you can exercise all three paths:
#   Alice -> active, Bob -> inactive (gets reactivated), anyone else -> not found
SEED_USERS = [
    ("Alice Johnson", "active"),
    ("Bob Smith", "inactive"),
]


def main() -> None:
    conn = sqlite3.connect(DB_PATH)
    try:
        ensure_base_schema(conn)
        ensure_improvement_schema(conn)
        conn.executemany(
            "INSERT OR IGNORE INTO vpn_user_access (employee_name, status) VALUES (?, ?)",
            SEED_USERS,
        )
        conn.commit()
    finally:
        conn.close()
    print(f"Database ready at {DB_PATH}")


if __name__ == "__main__":
    main()
