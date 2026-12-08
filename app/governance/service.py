"""个人预约与设备维护查询及事务操作。"""

from pathlib import Path
import re
import sqlite3

from app.clock import normalize_iso, now_iso
from app.db import read_connection, record_audit, write_transaction

MEMBER_CANCELLATION_REASON = "成员自主取消"
MAINTENANCE_DATETIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt ][0-9]{2}:[0-9]{2}(?::[0-9]{2})?(?:[Zz]|[+-][0-9]{2}:[0-9]{2})?"
)


class CancellationError(Exception):
    """A rejected request to cancel a personal reservation."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


class MaintenanceError(Exception):
    """维护操作的业务错误及可返回的设备页面。"""

    def __init__(self, status_code: int, message: str, *, equipment_id: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.equipment_id = equipment_id


def list_my_reservations(user_id: int) -> list[sqlite3.Row]:
    with read_connection() as conn:
        return conn.execute(
            """
            SELECT slot.id, slot.equipment_id, equipment.code AS equipment_code,
                   equipment.name AS equipment_name, slot.start_time, slot.end_time,
                   slot.status, slot.cancel_reason, slot.cancelled_at
            FROM time_slots AS slot
            JOIN equipment ON equipment.id = slot.equipment_id
            WHERE slot.user_id = ? AND slot.slot_type = 'RESERVATION'
            ORDER BY slot.start_time DESC, slot.id DESC
            """,
            (user_id,),
        ).fetchall()


def cancel_reservation(booking_id: int, *, user_id: int, session_version: int) -> None:
    """Cancel an owner's future reservation once, with its audit in the same write."""

    with write_transaction() as conn:
        actor = conn.execute(
            "SELECT role, is_active, session_version FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if actor is None or actor["is_active"] != 1 or actor["session_version"] != session_version:
            raise CancellationError(401, "请重新登录后再取消预约。")
        if actor["role"] != "MEMBER":
            raise CancellationError(403, "此入口仅用于成员自主取消预约。")

        booking = conn.execute(
            "SELECT user_id, status, start_time FROM time_slots WHERE id = ? AND slot_type = 'RESERVATION'",
            (booking_id,),
        ).fetchone()
        if booking is None:
            raise CancellationError(404, "预约不存在。")
        if booking["user_id"] != user_id:
            raise CancellationError(403, "只能取消自己的预约。")
        if booking["status"] == "CANCELLED":
            return

        cancelled_at = now_iso()
        if booking["start_time"] <= cancelled_at:
            raise CancellationError(400, "预约已开始，无法取消。")

        conn.execute(
            """
            UPDATE time_slots
            SET status = 'CANCELLED', cancelled_at = ?, cancelled_by = ?, cancel_reason = ?
            WHERE id = ?
            """,
            (cancelled_at, user_id, MEMBER_CANCELLATION_REASON, booking_id),
        )
        record_audit(
            conn,
            actor_id=user_id,
            action="CANCEL_RESERVATION",
            target_type="TIME_SLOT",
            target_id=booking_id,
            reason=MEMBER_CANCELLATION_REASON,
        )


def _maintenance_equipment(conn: sqlite3.Connection, equipment_id: int) -> sqlite3.Row:
    equipment = conn.execute(
        "SELECT id, code, name, status FROM equipment WHERE id = ?",
        (equipment_id,),
    ).fetchone()
    if equipment is None:
        raise MaintenanceError(404, "设备不存在。")
    return equipment


def list_equipment_maintenance(
    equipment_id: int, *, db_path: Path | str | None = None
) -> tuple[sqlite3.Row, list[sqlite3.Row]]:
    with read_connection(db_path) as conn:
        equipment = _maintenance_equipment(conn, equipment_id)
        slots = conn.execute(
            """
            SELECT id, status, start_time, end_time, purpose, cancel_reason, cancelled_at
            FROM time_slots
            WHERE equipment_id = ? AND slot_type = 'MAINTENANCE'
            ORDER BY start_time DESC, id DESC
            """,
            (equipment_id,),
        ).fetchall()
    return equipment, slots


def _check_maintenance_admin(conn: sqlite3.Connection, user_id: int, session_version: int) -> None:
    actor = conn.execute(
        "SELECT role, is_active, session_version FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    if actor is None or actor["is_active"] != 1 or actor["session_version"] != session_version:
        raise MaintenanceError(401, "登录会话已失效，请重新登录。")
    if actor["role"] != "ADMIN":
        raise MaintenanceError(403, "只有管理员可以管理维护时段。")


def _maintenance_time(raw: object, label: str) -> str:
    value = raw.strip() if isinstance(raw, str) else ""
    if MAINTENANCE_DATETIME.fullmatch(value):
        try:
            return normalize_iso(value.removesuffix("z") + "Z" if value.endswith("z") else value)
        except (ValueError, OverflowError):
            pass
    raise MaintenanceError(400, f"请输入有效的{label}，时间精确到秒。")


def _maintenance_text(raw: object, label: str, *, equipment_id: int) -> str:
    value = raw.strip() if isinstance(raw, str) else ""
    if not value:
        raise MaintenanceError(400, f"请填写{label}。", equipment_id=equipment_id)
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise MaintenanceError(400, f"{label}包含无效字符。", equipment_id=equipment_id) from exc
    if any((ord(char) < 32 and char not in "\t\n\r") or ord(char) == 127 for char in value):
        raise MaintenanceError(400, f"{label}包含无效字符。", equipment_id=equipment_id)
    return value


def create_maintenance(
    equipment_id: int,
    *,
    user_id: int,
    session_version: int,
    start_time: object,
    end_time: object,
    purpose: object,
    db_path: Path | str | None = None,
) -> int:
    with write_transaction(db_path) as conn:
        _check_maintenance_admin(conn, user_id, session_version)
        equipment = _maintenance_equipment(conn, equipment_id)
        if equipment["status"] != "AVAILABLE":
            raise MaintenanceError(409, "设备已停用，无法新增维护时段。")

        start_iso = _maintenance_time(start_time, "开始时间")
        end_iso = _maintenance_time(end_time, "结束时间")
        created_at = now_iso()
        if start_iso <= created_at or end_iso <= start_iso:
            raise MaintenanceError(400, "开始时间必须晚于当前时间，结束时间必须晚于开始时间。")
        description = _maintenance_text(purpose, "维护说明", equipment_id=equipment_id)

        conflict = conn.execute(
            """
            SELECT slot_type, start_time, end_time FROM time_slots
            WHERE equipment_id = ? AND status = 'ACTIVE'
              AND start_time < ? AND end_time > ?
            ORDER BY start_time, id
            LIMIT 1
            """,
            (equipment_id, end_iso, start_iso),
        ).fetchone()
        if conflict is not None:
            kind = "预约" if conflict["slot_type"] == "RESERVATION" else "维护"
            start = conflict["start_time"].replace("T", " ")
            end = conflict["end_time"].replace("T", " ")
            raise MaintenanceError(409, f"维护时段与现有{kind}重叠（{start} 至 {end}），请调整起止时间。")

        cursor = conn.execute(
            """
            INSERT INTO time_slots (
                equipment_id, user_id, slot_type, status, start_time, end_time, purpose, created_at
            )
            VALUES (?, ?, 'MAINTENANCE', 'ACTIVE', ?, ?, ?, ?)
            """,
            (equipment_id, user_id, start_iso, end_iso, description, created_at),
        )
        maintenance_id = int(cursor.lastrowid)
        record_audit(
            conn,
            actor_id=user_id,
            action="CREATE_MAINTENANCE",
            target_type="TIME_SLOT",
            target_id=maintenance_id,
            reason=description,
        )
        return maintenance_id


def cancel_maintenance(
    maintenance_id: int,
    *,
    user_id: int,
    session_version: int,
    reason: object,
    db_path: Path | str | None = None,
) -> int:
    """取消未开始的维护并返回所属设备 ID。"""
    with write_transaction(db_path) as conn:
        _check_maintenance_admin(conn, user_id, session_version)
        slot = conn.execute(
            """
            SELECT equipment_id, status, start_time
            FROM time_slots WHERE id = ? AND slot_type = 'MAINTENANCE'
            """,
            (maintenance_id,),
        ).fetchone()
        if slot is None:
            raise MaintenanceError(404, "维护时段不存在。")
        equipment_id = slot["equipment_id"]
        if slot["status"] == "CANCELLED":
            return equipment_id

        cancelled_at = now_iso()
        if slot["start_time"] <= cancelled_at:
            raise MaintenanceError(400, "维护已开始，无法取消。", equipment_id=equipment_id)
        cancel_reason = _maintenance_text(reason, "取消原因", equipment_id=equipment_id)
        conn.execute(
            """
            UPDATE time_slots
            SET status = 'CANCELLED', cancelled_at = ?, cancelled_by = ?, cancel_reason = ?
            WHERE id = ?
            """,
            (cancelled_at, user_id, cancel_reason, maintenance_id),
        )
        record_audit(
            conn,
            actor_id=user_id,
            action="CANCEL_MAINTENANCE",
            target_type="TIME_SLOT",
            target_id=maintenance_id,
            reason=cancel_reason,
        )
        return equipment_id
