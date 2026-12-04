"""Tests for frozen Phase 3 shared core foundation (db, WAL, BEGIN IMMEDIATE, clock, security)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import threading

import pytest

from app.clock import SHANGHAI_TZ, format_iso, frozen_clock, now, now_iso, parse_iso
from app.db import create_user, init_db, read_connection, record_audit, write_transaction
from app.security import (
    SessionPayload,
    hash_password,
    is_safe_next_url,
    sign_session,
    unsign_session,
    verify_password,
)


def test_init_db_creates_frozen_tables_and_wal(db_path: Path) -> None:
    # Re-running init_db must remain idempotent.
    init_db(db_path)
    with read_connection(db_path) as conn:
        tables = {
            row["name"]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert {"users", "equipment", "time_slots", "audit_logs"}.issubset(tables)
        user_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()
        }
        assert "session_version" in user_columns
        assert conn.execute("PRAGMA journal_mode;").fetchone()[0].lower() == "wal"
        assert conn.execute("PRAGMA foreign_keys;").fetchone()[0] == 1


def test_write_transaction_rolls_back_business_and_audit_atomically(db_path: Path) -> None:
    with write_transaction(db_path) as conn:
        uid = create_user(conn, username="alice", display_name="Alice", password="Secret123!")
        eq_id = conn.execute(
            "INSERT INTO equipment (code, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
            ("E001", "荧光显微镜", now_iso(), now_iso()),
        ).lastrowid

    with pytest.raises(RuntimeError, match="forced failure"):
        with write_transaction(db_path) as conn:
            slot_id = conn.execute(
                """
                INSERT INTO time_slots (equipment_id, user_id, slot_type, status, start_time, end_time, created_at)
                VALUES (?, ?, 'RESERVATION', 'ACTIVE', ?, ?, ?)
                """,
                (eq_id, uid, "2026-12-06T10:00:00+08:00", "2026-12-06T11:00:00+08:00", now_iso()),
            ).lastrowid
            record_audit(
                conn,
                actor_id=uid,
                action="CREATE_RESERVATION",
                target_type="TIME_SLOT",
                target_id=int(slot_id),
            )
            raise RuntimeError("forced failure")

    with read_connection(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM time_slots").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0] == 0


def test_begin_immediate_serializes_20_concurrent_writers_without_double_booking(db_path: Path) -> None:
    with write_transaction(db_path) as conn:
        uid = create_user(conn, username="member1", display_name="Member 1", password="Secret123!")
        eq_id = conn.execute(
            "INSERT INTO equipment (code, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
            ("E001", "高速冷冻离心机", now_iso(), now_iso()),
        ).lastrowid

    start = "2026-12-06T14:00:00+08:00"
    end = "2026-12-06T15:00:00+08:00"
    barrier = threading.Barrier(20)

    def attempt_book() -> str:
        barrier.wait()
        with write_transaction(db_path) as conn:
            conflict = conn.execute(
                """
                SELECT id FROM time_slots
                WHERE equipment_id = ? AND status = 'ACTIVE'
                  AND start_time < ? AND end_time > ?
                LIMIT 1
                """,
                (eq_id, end, start),
            ).fetchone()
            if conflict is not None:
                return "CONFLICT"
            slot_id = conn.execute(
                """
                INSERT INTO time_slots (equipment_id, user_id, slot_type, status, start_time, end_time, created_at)
                VALUES (?, ?, 'RESERVATION', 'ACTIVE', ?, ?, ?)
                """,
                (eq_id, uid, start, end, now_iso()),
            ).lastrowid
            record_audit(
                conn,
                actor_id=uid,
                action="CREATE_RESERVATION",
                target_type="TIME_SLOT",
                target_id=int(slot_id),
            )
            return "CREATED"

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(lambda _: attempt_book(), range(20)))

    assert results.count("CREATED") == 1
    assert results.count("CONFLICT") == 19
    with read_connection(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM time_slots WHERE status = 'ACTIVE'").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'CREATE_RESERVATION'").fetchone()[0] == 1


def test_clock_freeze_and_iso_helpers() -> None:
    target = datetime(2026, 12, 8, 9, 30, 0, tzinfo=SHANGHAI_TZ)
    with frozen_clock(target):
        assert now() == target
        assert now_iso() == "2026-12-08T09:30:00+08:00"
        assert parse_iso(format_iso(target)) == target


def test_time_slots_enforce_canonical_shanghai_iso_and_reject_malformed_strings(db_path: Path) -> None:
    import sqlite3
    from app.clock import normalize_iso

    assert normalize_iso("2026-12-08T09:30") == "2026-12-08T09:30:00+08:00"
    assert normalize_iso("2026-12-08T01:30:00Z") == "2026-12-08T09:30:00+08:00"
    with pytest.raises(ValueError):
        parse_iso("2026-12-08")
    with pytest.raises(ValueError):
        normalize_iso("2026-12-08T09:30:00.123456+08:00")

    with write_transaction(db_path) as conn:
        uid = create_user(conn, username="iso-user", display_name="ISO User", password="Secret123!")
        eq_id = conn.execute(
            "INSERT INTO equipment (code, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
            ("E-ISO", "紫外分光光度计", now_iso(), now_iso()),
        ).lastrowid

    for bad_start, bad_end in (
        ("2026-12-08 10:00:00+08:00", "2026-12-08 11:00:00+08:00"),
        ("2026-12-08T10:00", "2026-12-08T11:00"),
        ("2026-12-08T02:00:00Z", "2026-12-08T03:00:00Z"),
    ):
        with pytest.raises(sqlite3.IntegrityError):
            with write_transaction(db_path) as conn:
                conn.execute(
                    """
                    INSERT INTO time_slots (equipment_id, user_id, slot_type, status, start_time, end_time, created_at)
                    VALUES (?, ?, 'RESERVATION', 'ACTIVE', ?, ?, ?)
                    """,
                    (eq_id, uid, bad_start, bad_end, now_iso()),
                )


def test_security_scrypt_session_and_safe_next_url() -> None:
    hashed = hash_password("LabPass#2026")
    assert hashed.startswith("scrypt$")
    assert "LabPass#2026" not in hashed
    assert verify_password("LabPass#2026", hashed) is True
    assert verify_password("wrong", hashed) is False

    token = sign_session(42, 3)
    assert unsign_session(token) == SessionPayload(user_id=42, session_version=3)
    assert unsign_session(token + "tampered") is None

    assert is_safe_next_url("/equipment?status=AVAILABLE") is True
    assert is_safe_next_url("https://evil.example/login") is False
    assert is_safe_next_url("//evil.example/login") is False
    assert is_safe_next_url("javascript:alert(1)") is False


def test_logout_session_version_invalidates_replayed_cookie(db_path: Path) -> None:
    with write_transaction(db_path) as conn:
        uid = create_user(conn, username="session-user", display_name="Session User", password="Secret123!")

    with read_connection(db_path) as conn:
        current_version = conn.execute(
            "SELECT session_version FROM users WHERE id = ?", (uid,)
        ).fetchone()["session_version"]
    replayed_token = sign_session(uid, current_version)

    with write_transaction(db_path) as conn:
        conn.execute(
            "UPDATE users SET session_version = session_version + 1 WHERE id = ?",
            (uid,),
        )

    with read_connection(db_path) as conn:
        current_version = conn.execute(
            "SELECT session_version FROM users WHERE id = ?", (uid,)
        ).fetchone()["session_version"]
    payload = unsign_session(replayed_token)
    assert payload is not None
    assert payload.session_version != current_version
