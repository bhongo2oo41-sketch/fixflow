"""SQLite storage for tenant requests and the tickets created from them."""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(
    os.environ.get("FIXFLOW_DB", Path(__file__).resolve().parent.parent / "fixflow.db")
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_message         TEXT NOT NULL,
    unit                TEXT,
    building            TEXT,
    tenant_availability TEXT,
    source              TEXT NOT NULL,
    created_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS tickets (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id     INTEGER NOT NULL REFERENCES requests(id),
    description    TEXT NOT NULL,
    category       TEXT NOT NULL,
    urgency        TEXT NOT NULL,
    urgency_reason TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'needs_review',
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    reviewed_at    TEXT
);
"""


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(SCHEMA)


@contextmanager
def get_conn():
    """Open a connection, commit on success, always close."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()
