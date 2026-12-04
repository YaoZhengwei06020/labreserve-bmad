"""向指定的 SQLite 演示库写入可复现的测试数据。"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
from contextlib import closing
from datetime import date, datetime, time, timedelta
from pathlib import Path

from app.clock import SHANGHAI_TZ, format_iso, now
from app.config import MAX_ADVANCE_DAYS, SLOT_GRANULARITY_MINUTES
from app.db import create_user, init_db, record_audit, write_transaction


MEMBER_COUNT = 49
EQUIPMENT_COUNT = 30
RESERVATION_COUNT = 1000
SLOTS_PER_DAY = 17
PURPOSE = "LabReserve 演示预约"
AUDIT_REASON = "seed_demo"
DAY_START = time(9, tzinfo=SHANGHAI_TZ)


def _ensure_user(conn, username: str, display_name: str, password: str, role: str) -> tuple[int, bool]:
    user = conn.execute(
        "SELECT id, display_name, role, is_active FROM users WHERE username = ?", (username,)
    ).fetchone()
    if user is None:
        return create_user(conn, username=username, display_name=display_name, password=password, role=role), True
    if user["display_name"] != display_name or user["role"] != role or not user["is_active"]:
        raise ValueError(f"账号 {username} 已存在且与演示账号不匹配")
    return user["id"], False


def _ensure_equipment(conn, code: str, name: str, admin_id: int, timestamp: str) -> tuple[int, bool]:
    equipment = conn.execute("SELECT id, status FROM equipment WHERE code = ?", (code,)).fetchone()
    if equipment is not None:
        if equipment["status"] != "AVAILABLE":
            raise ValueError(f"演示设备 {code} 不可预约")
        return equipment["id"], False

    cursor = conn.execute(
        "INSERT INTO equipment (code, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
        (code, name, timestamp, timestamp),
    )
    equipment_id = cursor.lastrowid
    record_audit(conn, actor_id=admin_id, action="CREATE_EQUIPMENT", target_type="EQUIPMENT", target_id=equipment_id)
    return equipment_id, True


def _ensure_reservation(conn, equipment_id: int, member_id: int, start: datetime, now_at: datetime) -> bool:
    end = start + timedelta(minutes=SLOT_GRANULARITY_MINUTES)
    start_iso, end_iso = format_iso(start), format_iso(end)
    existing = conn.execute(
        """
        SELECT slot.id FROM time_slots AS slot
        WHERE slot.equipment_id = ? AND slot.user_id = ? AND slot.start_time = ? AND slot.end_time = ?
          AND slot.slot_type = 'RESERVATION'
          AND EXISTS (
              SELECT 1 FROM audit_logs AS audit
              WHERE audit.target_type = 'TIME_SLOT' AND audit.target_id = slot.id
                AND audit.actor_id = slot.user_id AND audit.action = 'CREATE_RESERVATION' AND audit.reason = ?
          )
        """,
        (equipment_id, member_id, start_iso, end_iso, AUDIT_REASON),
    ).fetchone()
    existing_id = existing["id"] if existing is not None else None
    conflict = conn.execute(
        """
        SELECT 1 FROM time_slots
        WHERE equipment_id = ? AND status = 'ACTIVE' AND start_time < ? AND end_time > ?
          AND (? IS NULL OR id <> ?)
        """,
        (equipment_id, end_iso, start_iso, existing_id, existing_id),
    ).fetchone()
    if conflict is not None:
        raise ValueError(f"设备 {equipment_id} 在 {start_iso} 至 {end_iso} 已有占用")
    if existing is not None:
        return False
    if start <= now_at or end > now_at + timedelta(days=MAX_ADVANCE_DAYS):
        raise ValueError("新演示预约必须在项目规定的未来预约窗口内，请调整开始日期")

    cursor = conn.execute(
        """
        INSERT INTO time_slots (equipment_id, user_id, slot_type, start_time, end_time, purpose, created_at)
        VALUES (?, ?, 'RESERVATION', ?, ?, ?, ?)
        """,
        (equipment_id, member_id, start_iso, end_iso, PURPOSE, format_iso(now_at)),
    )
    record_audit(
        conn, actor_id=member_id, action="CREATE_RESERVATION", target_type="TIME_SLOT",
        target_id=cursor.lastrowid, reason=AUDIT_REASON,
    )
    return True


def _require_session_version(conn: sqlite3.Connection) -> None:
    columns = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
    if columns and "session_version" not in columns:
        raise ValueError("已有 SQLite 库缺少 users.session_version。请用 --db-path 指定新的演示数据库。")


def _check_existing_schema(db_path: Path) -> None:
    if not db_path.exists():
        return

    uri = f"{db_path.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        _require_session_version(conn)


def seed_demo(db_path: Path | str, *, start_date: date, password: str) -> dict[str, int]:
    """填充演示数据，并返回各表本轮新增记录数。"""
    if not password.strip():
        raise ValueError("请提供非空的演示账号密码")
    db_path = Path(db_path)
    _check_existing_schema(db_path)
    current_time = now()
    timestamp = format_iso(current_time)
    first_start = datetime.combine(start_date, DAY_START)
    init_db(db_path)

    inserted = {"users": 0, "equipment": 0, "reservations": 0}
    with write_transaction(db_path) as conn:
        _require_session_version(conn)
        admin_id, created = _ensure_user(conn, "admin", "演示管理员", password, "ADMIN")
        inserted["users"] += created
        member_ids = []
        for index in range(1, MEMBER_COUNT + 1):
            username = "user" if index == 1 else f"DEMO-M{index:03d}"
            user_id, created = _ensure_user(conn, username, f"演示成员 {index:02d}", password, "MEMBER")
            member_ids.append(user_id)
            inserted["users"] += created

        equipment_ids = []
        for index in range(1, EQUIPMENT_COUNT + 1):
            equipment_id, created = _ensure_equipment(
                conn, f"DEMO-E{index:03d}", f"演示设备 {index:02d}", admin_id, timestamp,
            )
            equipment_ids.append(equipment_id)
            inserted["equipment"] += created

        for index in range(RESERVATION_COUNT):
            day_offset, slot_offset = divmod(index // EQUIPMENT_COUNT, SLOTS_PER_DAY)
            start = first_start + timedelta(days=day_offset, minutes=slot_offset * SLOT_GRANULARITY_MINUTES)
            inserted["reservations"] += _ensure_reservation(
                conn, equipment_ids[index % EQUIPMENT_COUNT], member_ids[index % MEMBER_COUNT], start, current_time,
            )

    return inserted


def main() -> None:
    parser = argparse.ArgumentParser(description="初始化 SQLite 演示账号、设备和预约数据")
    parser.add_argument("--db-path", required=True, type=Path, help="演示 SQLite 数据库路径")
    parser.add_argument("--start-date", required=True, type=date.fromisoformat, help="演示预约起始日，格式 YYYY-MM-DD")
    args = parser.parse_args()
    try:
        inserted = seed_demo(
            args.db_path, start_date=args.start_date, password=os.environ.get("LABRESERVE_DEMO_PASSWORD", ""),
        )
    except (ValueError, OverflowError, sqlite3.Error) as exc:
        parser.exit(1, f"演示数据初始化失败：{exc}\n")
    print(json.dumps({"database": str(args.db_path), "start_date": args.start_date.isoformat(), "inserted": inserted}))


if __name__ == "__main__":
    main()
