"""Create the local SQLite database used by tech_support_agent.py.

Run this once (or any time you want to reset the demo data):

    python init_db.py
"""

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "support_demo.db"

SCHEMA = """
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

# Demo users so you can exercise all three paths:
#   Alice -> active, Bob -> inactive (gets reactivated), anyone else -> not found
SEED_USERS = [
    ("Alice Johnson", "active"),
    ("Bob Smith", "inactive"),
]


def main() -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)
    conn.executemany(
        "INSERT OR IGNORE INTO vpn_user_access (employee_name, status) VALUES (?, ?)",
        SEED_USERS,
    )
    conn.commit()
    conn.close()
    print(f"Database ready at {DB_PATH}")


if __name__ == "__main__":
    main()
