"""Domain validation and atomic reservation service for Epic 3 (US-08, US-09)."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
import re
import sqlite3
from typing import Any

from app.clock import format_iso, now, parse_iso, to_shanghai
from app.config import (
    MAX_ADVANCE_DAYS,
    MAX_BOOKING_MINUTES,
    MIN_BOOKING_MINUTES,
    SLOT_GRANULARITY_MINUTES,
)
from app.db import read_connection, record_audit, write_transaction

MAX_PURPOSE_LENGTH = 500
SQLITE_MAX_INT64 = (1 << 63) - 1

# Require explicit YYYY-MM-DD date AND HH:MM(:SS) time; reject date-only strings,
# week dates, compact ISO strings, and fractional sub-second timestamps.
_EXPLICIT_ISO_DATETIME_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}(?::\d{2})?(?:[Zz]|[+-]\d{2}:\d{2})?$"
)
_SUBSECOND_ISO_DATETIME_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}:\d{2}\.\d+(?:[Zz]|[+-]\d{2}:\d{2})?$"
)


class BookingError(Exception):
    """Base domain exception carrying an explicit HTTP status code and optional equipment snapshot."""

    status_code: int = 400

    def __init__(
        self,
        message: str,
        *,
        equipment: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.equipment = equipment


class BookingValidationError(BookingError):
    """Raised when reservation parameters violate FR-09 / BR-03 / BR-04 rules (HTTP 400)."""

    status_code = 400


class BookingAuthError(BookingError):
    """Raised when the booking actor is missing or deactivated at commit time (HTTP 401, BR-02, RULE-05)."""

    status_code = 401


class EquipmentNotFoundError(BookingError):
    """Raised when the target equipment ID does not exist (HTTP 404)."""

    status_code = 404


class EquipmentDisabledError(BookingError):
    """Raised when attempting to book a DISABLED equipment item (HTTP 409, FR-08, BR-06)."""

    status_code = 409


class SlotConflictError(BookingError):
    """Raised when the requested slot overlaps an existing ACTIVE reservation or maintenance (HTTP 409, FR-10)."""

    status_code = 409

    def __init__(
        self,
        message: str,
        *,
        equipment: dict[str, Any] | None = None,
        conflict_slot: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, equipment=equipment)
        self.conflict_slot = conflict_slot


def parse_booking_datetime(raw: object, *, field_label: str) -> datetime:
    """Parse an input datetime string with explicit date+time into Asia/Shanghai (+08:00)."""
    if not isinstance(raw, str):
        raise BookingValidationError(f"请提供有效的{field_label}")
    candidate = raw.strip()
    if not candidate:
        raise BookingValidationError(f"{field_label}不能为空")
    if _SUBSECOND_ISO_DATETIME_RE.match(candidate):
        raise BookingValidationError(f"{field_label}不支持亚秒精度，秒与微秒必须为 00")
    if not _EXPLICIT_ISO_DATETIME_RE.match(candidate):
        raise BookingValidationError(
            f"{field_label}格式无效，须包含完整日期与时间（如 YYYY-MM-DDTHH:MM 或带 +08:00 的 ISO 时间）"
        )
    try:
        normalized_candidate = (
            f"{candidate[:-1]}+00:00" if candidate.endswith(("Z", "z")) else candidate
        )
        parsed = parse_iso(normalized_candidate)
        shanghai_dt = to_shanghai(parsed)
    except (ValueError, OverflowError) as exc:
        raise BookingValidationError(f"{field_label}不是合法的日期时间") from exc
    return shanghai_dt


def validate_purpose(raw: object) -> str:
    """Normalize and validate optional reservation purpose text."""
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise BookingValidationError("预约用途格式无效")
    try:
        raw.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise BookingValidationError("预约用途包含非法 Unicode 代理字符") from exc
    if any((ord(ch) < 32 and ch not in ("\t", "\n", "\r")) or ord(ch) == 127 for ch in raw):
        raise BookingValidationError("预约用途包含非法控制字符")
    cleaned = raw.strip()
    if len(cleaned) > MAX_PURPOSE_LENGTH:
        raise BookingValidationError(f"预约用途长度不能超过 {MAX_PURPOSE_LENGTH} 个字符")
    return cleaned


def validate_booking_slot_static(start_raw: object, end_raw: object) -> tuple[datetime, datetime]:
    """Validate clock-independent FR-09 rules (format, ordering, seconds, duration, 30-min granularity)."""
    start_dt = parse_booking_datetime(start_raw, field_label="开始时间")
    end_dt = parse_booking_datetime(end_raw, field_label="结束时间")

    # 1. Ordering check (FR-09 rule 1: reject zero or negative duration)
    if end_dt <= start_dt:
        raise BookingValidationError("结束时间必须晚于开始时间")

    # 2a. Seconds & microseconds check (FR-09 rule 2)
    if start_dt.second != 0 or end_dt.second != 0 or start_dt.microsecond != 0 or end_dt.microsecond != 0:
        raise BookingValidationError("预约起止时间的秒与微秒必须为 00")

    # 3. Duration bounds check (FR-09 rule 3: 30 min <= duration <= 240 min)
    duration = end_dt - start_dt
    min_duration = timedelta(minutes=MIN_BOOKING_MINUTES)
    max_duration = timedelta(minutes=MAX_BOOKING_MINUTES)
    if duration < min_duration or duration > max_duration:
        raise BookingValidationError(
            f"单次预约时长须在 {MIN_BOOKING_MINUTES} 分钟至 {MAX_BOOKING_MINUTES} 分钟之间"
        )

    # 2b. 30-minute minute-hand alignment check (FR-09 rule 2: minutes in {00, 30})
    if (
        start_dt.minute % SLOT_GRANULARITY_MINUTES != 0
        or end_dt.minute % SLOT_GRANULARITY_MINUTES != 0
    ):
        raise BookingValidationError("预约起止时间分钟必须为 00 或 30（30 分钟整点/半点粒度）")

    return start_dt, end_dt


def validate_booking_window(
    start_raw: object,
    end_raw: object,
    *,
    current_time: datetime | None = None,
) -> tuple[str, str]:
    """Validate all FR-09 / BR-03 / BR-04 time window rules and return canonical +08:00 ISO strings."""
    start_dt, end_dt = validate_booking_slot_static(start_raw, end_raw)

    # 4 & 5. Future window check against controllable Beijing clock (RULE-02, FR-09 rules 4 & 5)
    ref_now = to_shanghai(current_time) if current_time is not None else now()
    if start_dt <= ref_now:
        raise BookingValidationError("预约开始时间必须晚于当前北京时间（不可预约过去或当前已开始时段）")
    if end_dt > ref_now + timedelta(days=MAX_ADVANCE_DAYS):
        raise BookingValidationError(f"预约结束时间不得超过当前北京时间起 {MAX_ADVANCE_DAYS} 天")

    return format_iso(start_dt), format_iso(end_dt)


def get_equipment_for_booking(
    equipment_id: int,
    *,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Fetch equipment metadata for rendering the booking page or raise 404."""
    if (
        not isinstance(equipment_id, int)
        or isinstance(equipment_id, bool)
        or equipment_id <= 0
        or equipment_id > SQLITE_MAX_INT64
    ):
        raise EquipmentNotFoundError("设备不存在")
    with read_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT id, code, name, location, description, status, created_at, updated_at
            FROM equipment
            WHERE id = ?
            """,
            (equipment_id,),
        ).fetchone()
    if row is None:
        raise EquipmentNotFoundError("设备不存在")
    return dict(row)


def _aligned_window_max_end(ref_now: datetime) -> datetime:
    """Return the latest 30-minute aligned end_time <= ref_now + MAX_ADVANCE_DAYS."""
    max_dt = (ref_now + timedelta(days=MAX_ADVANCE_DAYS)).replace(second=0, microsecond=0)
    return max_dt - timedelta(minutes=max_dt.minute % SLOT_GRANULARITY_MINUTES)


def auto_end_datetime_local_for_start(
    parsed_start: datetime,
    *,
    current_time: datetime | None = None,
) -> str:
    """Compute default end_time (+60m) for a given start_time, clamped to the 7-day booking ceiling."""
    ref_now = to_shanghai(current_time) if current_time is not None else now()
    start_sh = to_shanghai(parsed_start)
    max_end_dt = _aligned_window_max_end(ref_now)
    min_valid_end = start_sh + timedelta(minutes=MIN_BOOKING_MINUTES)
    preferred_end = start_sh + timedelta(minutes=60)
    if preferred_end > max_end_dt and max_end_dt >= min_valid_end:
        chosen_end = max_end_dt
    else:
        chosen_end = preferred_end
    return chosen_end.strftime("%Y-%m-%dT%H:%M")


def default_booking_slot_inputs(current_time: datetime | None = None) -> tuple[str, str]:
    """Compute next aligned 60-minute slot in YYYY-MM-DDTHH:MM format with >=5 min lead buffer."""
    ref_now = to_shanghai(current_time) if current_time is not None else now()
    buffered = ref_now + timedelta(minutes=5)
    base = buffered.replace(second=0, microsecond=0)
    remainder = base.minute % SLOT_GRANULARITY_MINUTES
    delta_minutes = SLOT_GRANULARITY_MINUTES - remainder if remainder != 0 else 0
    start_dt = base + timedelta(minutes=delta_minutes)
    if start_dt <= ref_now:
        start_dt += timedelta(minutes=SLOT_GRANULARITY_MINUTES)
    end_str = auto_end_datetime_local_for_start(start_dt, current_time=ref_now)
    return start_dt.strftime("%Y-%m-%dT%H:%M"), end_str


def window_bounds_datetime_local(current_time: datetime | None = None) -> tuple[str, str]:
    """Return (min_str, max_str) in YYYY-MM-DDTHH:MM format for HTML datetime-local bounds."""
    ref_now = to_shanghai(current_time) if current_time is not None else now()
    base = ref_now.replace(second=0, microsecond=0)
    remainder = base.minute % SLOT_GRANULARITY_MINUTES
    delta_minutes = SLOT_GRANULARITY_MINUTES - remainder if remainder != 0 else SLOT_GRANULARITY_MINUTES
    min_dt = base + timedelta(minutes=delta_minutes)
    max_dt = (ref_now + timedelta(days=MAX_ADVANCE_DAYS)).replace(second=0, microsecond=0)
    max_dt -= timedelta(minutes=max_dt.minute % SLOT_GRANULARITY_MINUTES)
    return min_dt.strftime("%Y-%m-%dT%H:%M"), max_dt.strftime("%Y-%m-%dT%H:%M")


def booking_input_bounds_datetime_local(current_time: datetime | None = None) -> dict[str, str]:
    """Return start/end min/max HTML datetime-local bounds accounting for MIN_BOOKING_MINUTES."""
    min_str, max_str = window_bounds_datetime_local(current_time)
    min_dt = datetime.strptime(min_str, "%Y-%m-%dT%H:%M")
    max_dt = datetime.strptime(max_str, "%Y-%m-%dT%H:%M")
    max_start_dt = max(min_dt, max_dt - timedelta(minutes=MIN_BOOKING_MINUTES))
    min_end_dt = min(max_dt, min_dt + timedelta(minutes=MIN_BOOKING_MINUTES))
    return {
        "min_start": min_str,
        "max_start": max_start_dt.strftime("%Y-%m-%dT%H:%M"),
        "min_end": min_end_dt.strftime("%Y-%m-%dT%H:%M"),
        "max_end": max_str,
    }


def _raise_slot_conflict(
    conflict_row: sqlite3.Row | dict[str, Any],
    *,
    equipment_snapshot: dict[str, Any],
) -> None:
    conflict_snapshot = dict(conflict_row)
    conflict_range = f"{conflict_snapshot['start_time']} 至 {conflict_snapshot['end_time']}"
    if conflict_snapshot["slot_type"] == "MAINTENANCE":
        raise SlotConflictError(
            f"所选时段处于设备维护窗口（{conflict_range}）内，暂不可预约",
            equipment=equipment_snapshot,
            conflict_slot=conflict_snapshot,
        )
    raise SlotConflictError(
        f"所选时段已被其他有效预约（{conflict_range}）占用，请更换空闲时段",
        equipment=equipment_snapshot,
        conflict_slot=conflict_snapshot,
    )


def create_reservation(
    *,
    equipment_id: int,
    user_id: int,
    start_time: object,
    end_time: object,
    purpose: object = "",
    expected_session_version: int | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Atomically validate and create an ACTIVE reservation plus audit log (RULE-01, RULE-02, RULE-03, RULE-07).

    Designed to be called both by the HTTP router (US-08) and directly by concurrent
    worker threads in US-09 / NFR-01 tests.
    """
    if (
        not isinstance(equipment_id, int)
        or isinstance(equipment_id, bool)
        or equipment_id <= 0
        or equipment_id > SQLITE_MAX_INT64
    ):
        raise EquipmentNotFoundError("设备不存在")
    if (
        not isinstance(user_id, int)
        or isinstance(user_id, bool)
        or user_id <= 0
        or user_id > SQLITE_MAX_INT64
    ):
        raise BookingValidationError("无效的预约用户身份")
    if expected_session_version is not None and (
        not isinstance(expected_session_version, int)
        or isinstance(expected_session_version, bool)
        or expected_session_version < 0
    ):
        raise BookingAuthError("登录会话已失效，请重新登录")

    # Validate all clock-independent rules before acquiring SQLite BEGIN IMMEDIATE write lock
    # so malformed timestamps, invalid granularity, or invalid durations never contend on writes.
    clean_purpose = validate_purpose(purpose)
    start_dt, end_dt = validate_booking_slot_static(start_time, end_time)

    with write_transaction(db_path) as conn:
        actor = conn.execute(
            "SELECT * FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if actor is None or int(actor["is_active"]) != 1:
            raise BookingAuthError("当前登录账号不存在或已被禁用")
        if expected_session_version is not None and "session_version" in actor.keys():
            if int(actor["session_version"]) != expected_session_version:
                raise BookingAuthError("登录会话已失效，请重新登录")

        equipment_row = conn.execute(
            """
            SELECT id, code, name, location, description, status, created_at, updated_at
            FROM equipment
            WHERE id = ?
            """,
            (equipment_id,),
        ).fetchone()
        if equipment_row is None:
            raise EquipmentNotFoundError("设备不存在")
        equipment_snapshot = dict(equipment_row)

        current_now = now()
        if start_dt <= current_now:
            raise BookingValidationError(
                "预约开始时间必须晚于当前北京时间（不可预约过去或当前已开始时段）",
                equipment=equipment_snapshot,
            )
        if end_dt > current_now + timedelta(days=MAX_ADVANCE_DAYS):
            raise BookingValidationError(
                f"预约结束时间不得超过当前北京时间起 {MAX_ADVANCE_DAYS} 天",
                equipment=equipment_snapshot,
            )

        start_iso = format_iso(start_dt)
        end_iso = format_iso(end_dt)

        if equipment_snapshot["status"] != "AVAILABLE":
            raise EquipmentDisabledError("设备已停用，暂不可预约", equipment=equipment_snapshot)

        # Strict half-open interval overlap check [start_time, end_time) per RULE-03:
        # Adjacent intervals (e.g. [10:00, 11:00) and [11:00, 12:00)) do NOT match.
        conflict = conn.execute(
            """
            SELECT id, slot_type, start_time, end_time
            FROM time_slots
            WHERE equipment_id = ?
              AND status = 'ACTIVE'
              AND start_time < ?
              AND end_time > ?
            ORDER BY start_time ASC, id ASC
            LIMIT 1
            """,
            (equipment_id, end_iso, start_iso),
        ).fetchone()
        if conflict is not None:
            _raise_slot_conflict(conflict, equipment_snapshot=equipment_snapshot)

        created_iso = format_iso(current_now)
        try:
            cursor = conn.execute(
                """
                INSERT INTO time_slots (
                    equipment_id, user_id, slot_type, status, start_time, end_time, purpose, created_at
                )
                VALUES (?, ?, 'RESERVATION', 'ACTIVE', ?, ?, ?, ?)
                """,
                (equipment_id, user_id, start_iso, end_iso, clean_purpose, created_iso),
            )
        except sqlite3.IntegrityError as exc:
            if "uq_time_slots_active_exact" in str(exc) or "UNIQUE constraint failed: time_slots" in str(exc):
                exact_conflict = conn.execute(
                    """
                    SELECT id, slot_type, start_time, end_time
                    FROM time_slots
                    WHERE equipment_id = ?
                      AND status = 'ACTIVE'
                      AND start_time < ?
                      AND end_time > ?
                    ORDER BY start_time ASC, id ASC
                    LIMIT 1
                    """,
                    (equipment_id, end_iso, start_iso),
                ).fetchone()
                if exact_conflict is not None:
                    _raise_slot_conflict(exact_conflict, equipment_snapshot=equipment_snapshot)
                raise SlotConflictError(
                    "所选时段已被占用，请更换空闲时段",
                    equipment=equipment_snapshot,
                ) from exc
            raise

        slot_id = int(cursor.lastrowid)
        # Prefix non-empty user purpose so ordinary reservations never collide with seed_demo's internal marker.
        audit_reason = f"预约用途：{clean_purpose}" if clean_purpose else ""
        audit_id = record_audit(
            conn,
            actor_id=user_id,
            action="CREATE_RESERVATION",
            target_type="TIME_SLOT",
            target_id=slot_id,
            reason=audit_reason,
        )

    return {
        "id": slot_id,
        "audit_id": audit_id,
        "equipment_id": int(equipment_snapshot["id"]),
        "equipment_code": equipment_snapshot["code"],
        "equipment_name": equipment_snapshot["name"],
        "equipment": equipment_snapshot,
        "user_id": user_id,
        "slot_type": "RESERVATION",
        "status": "ACTIVE",
        "start_time": start_iso,
        "end_time": end_iso,
        "purpose": clean_purpose,
        "created_at": created_iso,
    }
