"""SQLite connections, transactions and migrations."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def connect(path: str) -> sqlite3.Connection:
    # isolation_level=None: transactions are explicit, see transaction().
    # check_same_thread=False: FastAPI may open and use a request's connection on
    # different worker threads, but never on two at once.
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """Run a block atomically.

    IMMEDIATE takes the write lock up front, so anything read inside the block
    cannot be changed by another request before the block writes.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def migrate(path: str) -> None:
    """Apply numbered .sql files that this database has not seen yet."""
    conn = connect(path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        current = conn.execute("PRAGMA user_version").fetchone()[0]
        for file in sorted(MIGRATIONS_DIR.glob("*.sql")):
            version = int(file.name.split("_")[0])
            if version > current:
                conn.executescript(
                    f"BEGIN;\n{file.read_text()}\nPRAGMA user_version = {version};\nCOMMIT;"
                )
    finally:
        conn.close()


def timestamp(moment: datetime | None = None) -> str:
    """Fixed-width UTC timestamp, so string order is time order."""
    return (moment or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
