"""Reservation queries and atomic cancellation for members and administrators."""

import sqlite3
from pathlib import Path
from unicodedata import category

from app.clock import now_iso
from app.db import read_connection, record_audit, write_transaction

MEMBER_CANCELLATION_REASON = "成员自主取消"
RECENT_AUDIT_LIMIT = 20


class CancellationError(Exception):
    """A rejected request to cancel a reservation."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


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


def list_admin_slots(
    *,
    equipment_id: int | None = None,
    username: str | None = None,
    slot_type: str | None = None,
    status: str | None = None,
    db_path: Path | str | None = None,
) -> list[sqlite3.Row]:
    filters = {
        "slot.equipment_id": equipment_id,
        "member.username": username,
        "slot.slot_type": slot_type,
        "slot.status": status,
    }
    active_filters = [(column, value) for column, value in filters.items() if value is not None]
    conditions = " AND ".join(f"{column} = ?" for column, _ in active_filters)
    where_clause = f"WHERE {conditions}" if conditions else ""
    with read_connection(db_path) as conn:
        return conn.execute(
            f"""
            SELECT slot.id, slot.equipment_id, equipment.code AS equipment_code,
                   equipment.name AS equipment_name, slot.slot_type, member.display_name AS member_name,
                   member.username AS member_username, slot.start_time, slot.end_time,
                   slot.purpose, slot.status, slot.cancel_reason, slot.cancelled_at,
                   actor.display_name AS cancelled_by_name
            FROM time_slots AS slot
            JOIN equipment ON equipment.id = slot.equipment_id
            JOIN users AS member ON member.id = slot.user_id
            LEFT JOIN users AS actor ON actor.id = slot.cancelled_by
            {where_clause}
            ORDER BY slot.start_time DESC, slot.id DESC
            """,
            [value for _, value in active_filters],
        ).fetchall()


def list_admin_booking_filter_options(
    db_path: Path | str | None = None,
) -> tuple[list[sqlite3.Row], list[sqlite3.Row]]:
    with read_connection(db_path) as conn:
        equipment = conn.execute("SELECT id, code, name FROM equipment ORDER BY code").fetchall()
        members = conn.execute("SELECT username, display_name FROM users ORDER BY username").fetchall()
    return equipment, members


def list_recent_admin_audit(db_path: Path | str | None = None) -> list[sqlite3.Row]:
    with read_connection(db_path) as conn:
        return conn.execute(
            """
            SELECT audit.id, audit.created_at, actor.display_name AS actor_name,
                   audit.action, audit.target_type, audit.target_id, audit.reason
            FROM audit_logs AS audit
            JOIN users AS actor ON actor.id = audit.actor_id
            ORDER BY audit.created_at DESC, audit.id DESC
            LIMIT ?
            """,
            (RECENT_AUDIT_LIMIT,),
        ).fetchall()


def cancel_reservation(booking_id: int, *, user_id: int, session_version: int) -> None:
    """Cancel a member's own future reservation."""
    _cancel_reservation(
        booking_id, actor_id=user_id, session_version=session_version,
        role="MEMBER", reason=MEMBER_CANCELLATION_REASON,
    )


def admin_cancel_reservation(
    booking_id: int,
    *,
    actor_id: int,
    session_version: int,
    reason: object,
    db_path: Path | str | None = None,
) -> None:
    """Cancel any future reservation with the administrator's reason."""
    _cancel_reservation(
        booking_id, actor_id=actor_id, session_version=session_version, role="ADMIN",
        reason=reason, db_path=db_path,
    )


def _cancel_reservation(
    booking_id: int,
    *,
    actor_id: int,
    session_version: int,
    role: str,
    reason: object,
    db_path: Path | str | None = None,
) -> None:
    """Authorize and cancel the reservation once, with its audit in the same write."""

    with write_transaction(db_path) as conn:
        actor = conn.execute(
            "SELECT role, is_active, session_version FROM users WHERE id = ?", (actor_id,)
        ).fetchone()
        if actor is None or actor["is_active"] != 1 or actor["session_version"] != session_version:
            raise CancellationError(401, "请重新登录后再取消预约。")
        if actor["role"] != role:
            message = "没有管理员权限。" if role == "ADMIN" else "此入口仅用于成员自主取消预约。"
            raise CancellationError(403, message)

        booking = conn.execute(
            "SELECT user_id, status, start_time FROM time_slots WHERE id = ? AND slot_type = 'RESERVATION'",
            (booking_id,),
        ).fetchone()
        if booking is None:
            raise CancellationError(404, "预约不存在。")
        is_owner = booking["user_id"] == actor_id
        if role == "MEMBER" and not is_owner:
            raise CancellationError(403, "只能取消自己的预约。")
        if booking["status"] == "CANCELLED":
            return

        clean_reason = reason.strip() if isinstance(reason, str) else ""
        if not clean_reason:
            raise CancellationError(400, "请填写取消原因。")
        if any(category(char) in ("Cc", "Cs") and char not in "\t\n\r" for char in clean_reason):
            raise CancellationError(400, "取消原因包含无效字符。")

        cancelled_at = now_iso()
        if booking["start_time"] <= cancelled_at:
            raise CancellationError(400, "预约已开始，无法取消。")

        conn.execute(
            """
            UPDATE time_slots
            SET status = 'CANCELLED', cancelled_at = ?, cancelled_by = ?, cancel_reason = ?
            WHERE id = ?
            """,
            (cancelled_at, actor_id, clean_reason, booking_id),
        )
        record_audit(
            conn,
            actor_id=actor_id,
            action="ADMIN_CANCEL_RESERVATION" if role == "ADMIN" else "CANCEL_RESERVATION",
            target_type="TIME_SLOT",
            target_id=booking_id,
            reason=clean_reason,
        )
