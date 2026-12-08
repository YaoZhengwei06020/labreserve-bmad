"""Domain validation, equipment schedule query, and atomic reservation service for Epic 3 (US-07, US-08, US-09)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
import re
import sqlite3
from typing import Any

from app.clock import SHANGHAI_TZ, format_iso, now, parse_iso, to_shanghai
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
_STRICT_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_WEEKDAY_LABELS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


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


def parse_schedule_date(
    date_raw: object = None,
    *,
    current_time: datetime | None = None,
    equipment: dict[str, Any] | None = None,
) -> date:
    """Resolve optional YYYY-MM-DD schedule date or default to app.clock.now() Beijing date (RULE-02)."""
    if date_raw is None:
        ref_now = to_shanghai(current_time) if current_time is not None else now()
        target_date = ref_now.date()
        try:
            _ = target_date + timedelta(days=1)
        except OverflowError as exc:
            raise BookingValidationError("当前日期超出日程查询支持范围", equipment=equipment) from exc
        return target_date

    if isinstance(date_raw, (list, tuple)):
        raise BookingValidationError("查询日期参数不允许重复提交多个值", equipment=equipment)
    if not isinstance(date_raw, str):
        raise BookingValidationError("查询日期格式无效，请使用 YYYY-MM-DD 格式", equipment=equipment)

    candidate = date_raw.strip()
    if not candidate:
        raise BookingValidationError("查询日期不能为空，请使用 YYYY-MM-DD 格式", equipment=equipment)
    if not _STRICT_ISO_DATE_RE.match(candidate):
        raise BookingValidationError(
            "查询日期格式无效，请使用 YYYY-MM-DD 格式（如 2026-12-06）",
            equipment=equipment,
        )
    try:
        parsed_date = date.fromisoformat(candidate)
        # Ensure the half-open day upper bound [YYYY-MM-DD, next_day) never overflows date.max.
        _ = parsed_date + timedelta(days=1)
    except (ValueError, OverflowError) as exc:
        raise BookingValidationError(
            "查询日期不是合法的公历日期或超出支持范围",
            equipment=equipment,
        ) from exc
    return parsed_date


def build_schedule_quick_dates(
    *,
    selected_date: date | None = None,
    current_time: datetime | None = None,
    days: int = MAX_ADVANCE_DAYS,
) -> list[dict[str, Any]]:
    """Build 7-day quick-switch date metadata starting from controllable Beijing today (FR-07, RULE-02)."""
    ref_now = to_shanghai(current_time) if current_time is not None else now()
    today = ref_now.date()
    items: list[dict[str, Any]] = []
    for offset in range(max(1, days)):
        try:
            candidate_date = today + timedelta(days=offset)
            _ = candidate_date + timedelta(days=1)
        except OverflowError:
            break
        iso_str = candidate_date.isoformat()
        short_md = candidate_date.strftime("%m-%d")
        weekday_str = _WEEKDAY_LABELS[candidate_date.weekday()]
        relative_tag = "今日" if offset == 0 else ("明日" if offset == 1 else weekday_str)
        items.append(
            {
                "date": iso_str,
                "short_md": short_md,
                "weekday": weekday_str,
                "label": f"{short_md}（{relative_tag}）",
                "is_today": offset == 0,
                "is_selected": selected_date == candidate_date if selected_date is not None else False,
            }
        )
    return items


def get_equipment_schedule(
    equipment_id: int,
    date_raw: object = None,
    *,
    viewer_role: str = "MEMBER",
    viewer_user_id: int | None = None,
    current_time: datetime | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Query single-day ACTIVE reservations & maintenance windows using RULE-03 half-open bounds (US-07, FR-07, NFR-02).

    Uses [YYYY-MM-DDT00:00:00+08:00, next_dayT00:00:00+08:00) with `status = 'ACTIVE' AND start_time < ? AND end_time > ?`
    so SQLite range-scans `idx_time_slots_equip_active_range` without function-prefix scans and captures cross-midnight
    maintenance windows. Strictly projects `users.display_name` (never exposing `username` / `password_hash` / `user_id`),
    while hiding other members' private reservation notes from ordinary `MEMBER` viewers (members see public maintenance
    notes and their own reservation notes; `ADMIN` viewers see all notes).
    """
    if (
        not isinstance(equipment_id, int)
        or isinstance(equipment_id, bool)
        or equipment_id <= 0
        or equipment_id > SQLITE_MAX_INT64
    ):
        raise EquipmentNotFoundError("设备不存在")
    if viewer_role not in ("MEMBER", "ADMIN"):
        raise BookingValidationError("无效的查看者角色")
    if viewer_user_id is not None and (
        not isinstance(viewer_user_id, int)
        or isinstance(viewer_user_id, bool)
        or viewer_user_id <= 0
        or viewer_user_id > SQLITE_MAX_INT64
    ):
        raise BookingValidationError("无效的查看者用户身份")

    ref_now = to_shanghai(current_time) if current_time is not None else now()

    with read_connection(db_path) as conn:
        # Hold a single consistent SQLite WAL read snapshot across equipment + time_slots queries.
        conn.execute("BEGIN;")
        try:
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

            target_date = parse_schedule_date(
                date_raw,
                current_time=ref_now,
                equipment=equipment_snapshot,
            )
            next_date = target_date + timedelta(days=1)
            window_start_iso = format_iso(
                datetime(target_date.year, target_date.month, target_date.day, 0, 0, 0, tzinfo=SHANGHAI_TZ)
            )
            window_end_iso = format_iso(
                datetime(next_date.year, next_date.month, next_date.day, 0, 0, 0, tzinfo=SHANGHAI_TZ)
            )

            rows = conn.execute(
                """
                SELECT
                    ts.id,
                    ts.user_id,
                    ts.slot_type,
                    ts.status,
                    ts.start_time,
                    ts.end_time,
                    ts.purpose,
                    u.display_name AS owner_display_name
                FROM time_slots AS ts
                JOIN users AS u ON u.id = ts.user_id
                WHERE ts.equipment_id = ?
                  AND ts.status = 'ACTIVE'
                  AND ts.start_time < ?
                  AND ts.end_time > ?
                ORDER BY ts.start_time ASC, ts.id ASC
                """,
                (equipment_id, window_end_iso, window_start_iso),
            ).fetchall()
        finally:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")

    is_admin_viewer = viewer_role == "ADMIN"
    selected_date_iso = target_date.isoformat()
    slots: list[dict[str, Any]] = []
    reservation_count = 0
    maintenance_count = 0

    for row in rows:
        slot_type = str(row["slot_type"])
        is_maintenance = slot_type == "MAINTENANCE"
        if is_maintenance:
            maintenance_count += 1
            type_label = "维护"
        else:
            reservation_count += 1
            type_label = "预约"

        start_iso = str(row["start_time"])
        end_iso = str(row["end_time"])
        start_date_part = start_iso[:10]
        end_date_part = end_iso[:10]
        start_hm = start_iso[11:16]
        end_hm = end_iso[11:16]
        # Half-open [start_iso, end_iso) crosses outside [window_start_iso, window_end_iso) only when it strictly
        # extends before 00:00 of selected_date or strictly past 00:00 of next_date (BR-03: [22:00, next 00:00) is single-day).
        is_cross_day = (start_iso < window_start_iso) or (end_iso > window_end_iso)
        display_start = f"{start_date_part} {start_hm}" if is_cross_day else start_hm
        display_end = f"{end_date_part} {end_hm}" if (is_cross_day or end_date_part != selected_date_iso) else end_hm

        is_owner = viewer_user_id is not None and int(row["user_id"]) == viewer_user_id
        raw_purpose = str(row["purpose"] or "").strip()
        projected_note = raw_purpose if (is_maintenance or is_admin_viewer or is_owner) else ""

        slots.append(
            {
                "id": int(row["id"]),
                "slot_type": slot_type,
                "type_label": type_label,
                "status": str(row["status"]),
                "start_time": start_iso,
                "end_time": end_iso,
                "start_hm": start_hm,
                "end_hm": end_hm,
                "display_start": display_start,
                "display_end": display_end,
                "is_cross_day": is_cross_day,
                "display_name": str(row["owner_display_name"]),
                "note": projected_note,
            }
        )

    prev_date_iso = (target_date - timedelta(days=1)).isoformat() if target_date > date.min else None
    next_date_iso = next_date.isoformat() if next_date < date.max else None
    quick_dates = build_schedule_quick_dates(selected_date=target_date, current_time=ref_now)
    can_book_selected_date = (
        equipment_snapshot["status"] == "AVAILABLE"
        and default_booking_slot_for_date(target_date, current_time=ref_now) is not None
    )

    return {
        "equipment": equipment_snapshot,
        "selected_date": selected_date_iso,
        "today_date": ref_now.date().isoformat(),
        "prev_date": prev_date_iso,
        "next_date": next_date_iso,
        "window_start": window_start_iso,
        "window_end": window_end_iso,
        "quick_dates": quick_dates,
        "can_book_selected_date": can_book_selected_date,
        "slots": slots,
        "total_active_count": len(slots),
        "reservation_count": reservation_count,
        "maintenance_count": maintenance_count,
    }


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


def default_booking_slot_for_date(
    target_date: date,
    *,
    current_time: datetime | None = None,
) -> tuple[str, str] | None:
    """Compute a valid prefilled (start, end) slot on target_date if within the 7-day booking window."""
    ref_now = to_shanghai(current_time) if current_time is not None else now()
    today = ref_now.date()
    if target_date < today:
        return None
    max_end_dt = _aligned_window_max_end(ref_now)
    if target_date == today:
        start_str, end_str = default_booking_slot_inputs(ref_now)
        if not start_str.startswith(today.isoformat()):
            return None
        return start_str, end_str

    preferred_start = datetime(target_date.year, target_date.month, target_date.day, 9, 0, 0, tzinfo=SHANGHAI_TZ)
    earliest_start = datetime(target_date.year, target_date.month, target_date.day, 0, 0, 0, tzinfo=SHANGHAI_TZ)
    min_delta = timedelta(minutes=MIN_BOOKING_MINUTES)
    if preferred_start > ref_now and preferred_start + min_delta <= max_end_dt:
        chosen_start = preferred_start
    elif earliest_start > ref_now and earliest_start + min_delta <= max_end_dt:
        chosen_start = earliest_start
    else:
        return None
    end_str = auto_end_datetime_local_for_start(chosen_start, current_time=ref_now)
    return chosen_start.strftime("%Y-%m-%dT%H:%M"), end_str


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
