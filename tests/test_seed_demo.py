"""SQLite 演示数据验收。"""

import sqlite3
from contextlib import closing
from datetime import date, datetime

import pytest

from app.clock import frozen_clock
from app.db import SCHEMA_PATH, read_connection, write_transaction
from app.security import verify_password
from scripts import seed_demo as seed_demo_module
from scripts.seed_demo import seed_demo


NOW = datetime(2026, 12, 4, 9)
FIRST_DAY = date(2026, 12, 5)
PASSWORD = "local-demo-test-password"


def _create_legacy_database(db_path, *, wal):
    legacy_schema = "\n".join(
        line for line in SCHEMA_PATH.read_text(encoding="utf-8").splitlines() if "session_version" not in line
    )
    with closing(sqlite3.connect(db_path)) as conn, conn:
        if wal:
            conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(legacy_schema)
        conn.execute(
            """
            INSERT INTO users (username, display_name, password_hash, role, created_at)
            VALUES ('existing-user', '已有用户', 'legacy-fixture', 'MEMBER', '2026-12-04T09:00:00+08:00')
            """
        )


@pytest.mark.parametrize("wal", [False, True], ids=["rollback-journal", "wal"])
def test_seed_rejects_legacy_database_before_changing_it(tmp_path, wal):
    db_path = tmp_path / "旧演示库 #1.db"
    _create_legacy_database(db_path, wal=wal)
    original = db_path.read_bytes()

    with frozen_clock(NOW), pytest.raises(ValueError, match=r"users\.session_version.*--db-path"):
        seed_demo(db_path, start_date=FIRST_DAY, password=PASSWORD)

    assert db_path.read_bytes() == original


def test_seed_rechecks_schema_if_legacy_database_appears_after_preflight(tmp_path, monkeypatch):
    db_path = tmp_path / "seed.db"
    original_check = seed_demo_module._check_existing_schema

    def initialize_legacy_after_check(path):
        original_check(path)
        _create_legacy_database(path, wal=True)

    monkeypatch.setattr(seed_demo_module, "_check_existing_schema", initialize_legacy_after_check)
    with frozen_clock(NOW), pytest.raises(ValueError, match=r"users\.session_version"):
        seed_demo(db_path, start_date=FIRST_DAY, password=PASSWORD)

    with read_connection(db_path) as conn:
        assert [row[0] for row in conn.execute("SELECT username FROM users")] == ["existing-user"]
        for table in ("equipment", "time_slots", "audit_logs"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_seed_creates_frozen_dataset_and_rerun_keeps_rows_and_audit(tmp_path):
    db_path = tmp_path / "seed.db"
    with frozen_clock(NOW):
        assert seed_demo(db_path, start_date=FIRST_DAY, password=PASSWORD) == {
            "users": 50, "equipment": 30, "reservations": 1000,
        }
        with read_connection(db_path) as conn:
            user_before = conn.execute("SELECT * FROM users WHERE username = 'user'").fetchone()
        assert seed_demo(db_path, start_date=FIRST_DAY, password="a different input") == {
            "users": 0, "equipment": 0, "reservations": 0,
        }

    with read_connection(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 50
        assert conn.execute("SELECT COUNT(*) FROM equipment").fetchone()[0] == 30
        assert conn.execute("SELECT COUNT(*) FROM time_slots WHERE status = 'ACTIVE' AND slot_type = 'RESERVATION'").fetchone()[0] == 1000
        for username, role in (("user", "MEMBER"), ("admin", "ADMIN")):
            account = conn.execute("SELECT role, password_hash FROM users WHERE username = ?", (username,)).fetchone()
            assert account["role"] == role and verify_password(PASSWORD, account["password_hash"])
        assert conn.execute("SELECT password_hash FROM users WHERE username = 'user'").fetchone()[0] == user_before["password_hash"]
        assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'CREATE_EQUIPMENT'").fetchone()[0] == 30
        assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'CREATE_RESERVATION'").fetchone()[0] == 1000
        assert conn.execute(
            """
            SELECT COUNT(*) FROM time_slots a JOIN time_slots b
            ON a.equipment_id = b.equipment_id AND a.id < b.id AND a.start_time < b.end_time AND a.end_time > b.start_time
            """
        ).fetchone()[0] == 0
        assert tuple(conn.execute("SELECT MIN(start_time), MAX(end_time) FROM time_slots").fetchone()) == (
            "2026-12-05T09:00:00+08:00", "2026-12-06T17:30:00+08:00",
        )

    with write_transaction(db_path) as conn:
        first = conn.execute(
            "SELECT id, equipment_id, start_time, end_time FROM time_slots ORDER BY id LIMIT 1"
        ).fetchone()
        conn.execute("UPDATE time_slots SET status = 'CANCELLED' WHERE id = ?", (first["id"],))

    with frozen_clock(NOW):
        assert seed_demo(db_path, start_date=FIRST_DAY, password=PASSWORD)["reservations"] == 0

    with write_transaction(db_path) as conn:
        admin_id = conn.execute("SELECT id FROM users WHERE username = 'admin'").fetchone()[0]
        conn.execute(
            """
            INSERT INTO time_slots (equipment_id, user_id, slot_type, start_time, end_time, created_at)
            VALUES (?, ?, 'MAINTENANCE', ?, ?, ?)
            """,
            (first["equipment_id"], admin_id, first["start_time"], first["end_time"], first["start_time"]),
        )

    with frozen_clock(NOW), pytest.raises(ValueError, match="已有占用"):
        seed_demo(db_path, start_date=FIRST_DAY, password=PASSWORD)

    with read_connection(db_path) as conn:
        assert [tuple(row) for row in conn.execute(
            """
            SELECT slot_type, status FROM time_slots
            WHERE equipment_id = ? AND start_time = ? ORDER BY id
            """,
            (first["equipment_id"], first["start_time"]),
        )] == [("RESERVATION", "CANCELLED"), ("MAINTENANCE", "ACTIVE")]
        assert conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0] == 1030

    with write_transaction(db_path) as conn:
        conn.execute("DELETE FROM time_slots WHERE slot_type = 'MAINTENANCE'")
        conn.execute("UPDATE time_slots SET status = 'ACTIVE' WHERE id = ?", (first["id"],))
        conn.execute(
            "UPDATE audit_logs SET reason = '' WHERE action = 'CREATE_RESERVATION' AND target_id = ?",
            (first["id"],),
        )

    with frozen_clock(NOW), pytest.raises(ValueError, match="已有占用"):
        seed_demo(db_path, start_date=FIRST_DAY, password=PASSWORD)


def test_conflicting_existing_slot_rolls_back_all_new_seed_data(db_path):
    with write_transaction(db_path) as conn:
        owner = conn.execute(
            "INSERT INTO users (username, display_name, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
            ("existing-admin", "已有管理员", "unusable-test-value", "ADMIN", "2026-12-04T09:00:00+08:00"),
        ).lastrowid
        equipment = conn.execute(
            "INSERT INTO equipment (code, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
            ("DEMO-E002", "已有设备", "2026-12-04T09:00:00+08:00", "2026-12-04T09:00:00+08:00"),
        ).lastrowid
        conn.execute(
            """
            INSERT INTO time_slots (equipment_id, user_id, slot_type, start_time, end_time, created_at)
            VALUES (?, ?, 'MAINTENANCE', ?, ?, ?)
            """,
            (equipment, owner, "2026-12-05T09:15:00+08:00", "2026-12-05T09:45:00+08:00", "2026-12-04T09:00:00+08:00"),
        )

    with frozen_clock(NOW), pytest.raises(ValueError, match="已有占用"):
        seed_demo(db_path, start_date=FIRST_DAY, password=PASSWORD)

    with read_connection(db_path) as conn:
        assert [row[0] for row in conn.execute("SELECT username FROM users")] == ["existing-admin"]
        assert [row[0] for row in conn.execute("SELECT code FROM equipment")] == ["DEMO-E002"]
        assert [tuple(row) for row in conn.execute("SELECT slot_type, status FROM time_slots")] == [("MAINTENANCE", "ACTIVE")]
        assert conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0] == 0
