"""Personal reservation queries and atomic member cancellation."""

import sqlite3

from app.clock import now_iso
from app.db import read_connection, record_audit, write_transaction

MEMBER_CANCELLATION_REASON = "成员自主取消"


class CancellationError(Exception):
    """A rejected request to cancel a personal reservation."""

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
