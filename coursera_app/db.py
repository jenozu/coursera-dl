"""sqlite3 access (roadmap 2.5). Standard library only; WAL mode; schema in schema.sql.

A connection never crosses threads: every operation opens its own through ``transaction``.
"""

from __future__ import annotations

import contextlib
import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def open_connection(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def connect(path: str = "data/app.db") -> sqlite3.Connection:
    """Open the database, enable WAL and foreign keys, apply schema.sql if needed."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    conn = open_connection(path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        _migrate(conn)
    except BaseException:
        conn.close()
        raise
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns that databases from earlier versions lack."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(jobs)")}
    if "items_json" not in columns:
        conn.execute("ALTER TABLE jobs ADD COLUMN items_json TEXT")


@contextlib.contextmanager
def transaction(path: str) -> Iterator[sqlite3.Connection]:
    """A short write transaction on its own connection: commit, or roll back on any error."""
    conn = open_connection(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
    finally:
        conn.close()
