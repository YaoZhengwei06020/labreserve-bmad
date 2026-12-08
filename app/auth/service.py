"""Authentication services for credential verification and session lifecycle (US-01)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.db import read_connection, write_transaction
from app.security import (
    SessionPayload,
    hash_password,
    sign_session,
    unsign_session,
    verify_password,
)

# Perform the same scrypt work for unknown usernames to avoid an obvious timing oracle.
_DUMMY_PASSWORD_HASH = hash_password("labreserve-dummy-password")


def _public_user(row: Any) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "username": str(row["username"]),
        "display_name": str(row["display_name"]),
        "role": str(row["role"]),
        "is_active": int(row["is_active"]),
        "session_version": int(row["session_version"]),
    }


def authenticate_user(username: object, password: object) -> dict[str, Any] | None:
    """Return an active user for valid credentials, otherwise None with a uniform result."""
    username_text = username.strip() if isinstance(username, str) else ""
    password_text = password if isinstance(password, str) else ""

    with read_connection() as conn:
        row = conn.execute(
            """
            SELECT id, username, display_name, password_hash, role, is_active, session_version
            FROM users
            WHERE username = ?
            """,
            (username_text,),
        ).fetchone()

    stored_hash = str(row["password_hash"]) if row is not None else _DUMMY_PASSWORD_HASH
    password_matches = verify_password(password_text, stored_hash)
    if row is None or not password_matches or int(row["is_active"]) != 1:
        return None
    return _public_user(row)


def resolve_session_user(token: str | None, *, db_path: Path | str | None = None) -> dict[str, Any] | None:
    """Resolve an active user from a signed token and authoritative database state."""
    payload = unsign_session(token or "")
    if payload is None:
        return None

    with read_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT id, username, display_name, role, is_active, session_version
            FROM users
            WHERE id = ?
            """,
            (payload.user_id,),
        ).fetchone()

    if (
        row is None
        or int(row["is_active"]) != 1
        or int(row["session_version"]) != payload.session_version
    ):
        return None
    return _public_user(row)


def issue_session_token(user: dict[str, Any]) -> str:
    """Issue a signed token bound to the user's current session generation."""
    return sign_session(int(user["id"]), int(user["session_version"]))


def invalidate_session(user_id: int, token_session_version: int) -> bool:
    """Increment the session generation so the presented old token cannot be replayed."""
    with write_transaction() as conn:
        cursor = conn.execute(
            """
            UPDATE users
            SET session_version = session_version + 1
            WHERE id = ? AND session_version = ? AND is_active = 1
            """,
            (user_id, token_session_version),
        )
        return cursor.rowcount == 1


def resolve_session_payload(token: str | None) -> SessionPayload | None:
    """Expose the verified token payload for logout without trusting client identity fields."""
    return unsign_session(token or "")


def get_active_reservation_count(user_id: int) -> int:
    """Return the current user's non-cancelled reservation count."""
    with read_connection() as conn:
        row = conn.execute(
            """
            SELECT COUNT(*) AS count
            FROM time_slots
            WHERE user_id = ?
              AND slot_type = 'RESERVATION'
              AND status = 'ACTIVE'
            """,
            (user_id,),
        ).fetchone()
    return int(row["count"]) if row is not None else 0
