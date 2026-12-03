"""SQLite WAL connection pool-free helpers and BEGIN IMMEDIATE transactions (ADR-002, ADR-004, ADR-006)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
import sqlite3

from app.clock import now_iso
from app.config import get_db_path
from app.security import hash_password

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
BUSY_TIMEOUT_MS = 5000


def _resolve_path(db_path: Path | str | None) -> Path:
    return Path(db_path) if db_path is not None else get_db_path()


def connect(db_path: Path | str | None = None) -> sqlite3.Connection:
    """Open a configured SQLite connection with WAL mode, foreign keys, and busy_timeout."""
    target = _resolve_path(db_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        str(target),
        timeout=BUSY_TIMEOUT_MS / 1000.0,
        isolation_level=None,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS};")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: Path | str | None = None) -> Path:
    """Initialize all frozen LabReserve tables and indexes idempotently."""
    target = _resolve_path(db_path)
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    conn = connect(target)
    try:
        conn.executescript(schema_sql)
        conn.execute("PRAGMA foreign_keys = ON;")
    finally:
        conn.close()
    return target


@contextmanager
def read_connection(db_path: Path | str | None = None) -> Iterator[sqlite3.Connection]:
    """Provide a short-lived SQLite connection for read-only queries."""
    conn = connect(db_path)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def write_transaction(db_path: Path | str | None = None) -> Iterator[sqlite3.Connection]:
    """Execute an atomic BEGIN IMMEDIATE write transaction (ADR-004, RULE-01).

    Acquiring the SQLite RESERVED lock up-front prevents check-then-insert double
    bookings and avoids DEFERRED upgrade deadlocks under concurrent requests.
    """
    conn = connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE;")
        yield conn
        conn.execute("COMMIT;")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK;")
        raise
    finally:
        conn.close()


def record_audit(
    conn: sqlite3.Connection,
    *,
    actor_id: int,
    action: str,
    target_type: str,
    target_id: int,
    reason: str = "",
) -> int:
    """Insert an audit log record within the caller's active transaction (ADR-006, RULE-07)."""
    cursor = conn.execute(
        """
        INSERT INTO audit_logs (actor_id, action, target_type, target_id, reason, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (actor_id, action, target_type, target_id, reason, now_iso()),
    )
    return int(cursor.lastrowid)


def create_user(
    conn: sqlite3.Connection,
    *,
    username: str,
    display_name: str,
    password: str,
    role: str = "MEMBER",
    is_active: int = 1,
) -> int:
    """Insert a user with a salted scrypt password hash within an active connection/transaction."""
    cursor = conn.execute(
        """
        INSERT INTO users (username, display_name, password_hash, role, is_active, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (username.strip(), display_name.strip(), hash_password(password), role, is_active, now_iso()),
    )
    return int(cursor.lastrowid)
