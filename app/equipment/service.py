"""Domain validation, catalog queries, and atomic lifecycle service for Epic 2 (US-04, US-05, US-06)."""

from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import Any

from app.clock import now_iso
from app.db import read_connection, record_audit, write_transaction

VALID_EQUIPMENT_STATUSES = frozenset({"AVAILABLE", "DISABLED"})
MAX_CODE_LENGTH = 64
MAX_NAME_LENGTH = 120
MAX_LOCATION_LENGTH = 120
MAX_DESCRIPTION_LENGTH = 1000
MAX_REASON_LENGTH = 200


class EquipmentError(Exception):
    """Base domain error for equipment operations carrying an explicit HTTP status."""

    status_code: int = 400

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class EquipmentValidationError(EquipmentError):
    """Raised when equipment input fields are blank, malformed, or duplicate (HTTP 400, FR-05)."""

    status_code = 400


class EquipmentAuthError(EquipmentError):
    """Raised when the acting account is missing or deactivated (HTTP 401, RULE-05)."""

    status_code = 401


class EquipmentPermissionError(EquipmentError):
    """Raised when a non-ADMIN account attempts equipment writes (HTTP 403, FR-02, FR-05)."""

    status_code = 403


class EquipmentNotFoundError(EquipmentError):
    """Raised when the requested equipment ID does not exist (HTTP 404, FR-04)."""

    status_code = 404


def _has_illegal_control_chars(value: str, *, allow_newlines: bool = False) -> bool:
    allowed = ("\t", "\n", "\r") if allow_newlines else ()
    return any((ord(ch) < 32 and ch not in allowed) or ord(ch) == 127 for ch in value)


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def validate_equipment_fields(
    *,
    code: object,
    name: object,
    location: object = "",
    description: object = "",
) -> dict[str, str]:
    """Validate and normalize equipment metadata fields before acquiring SQLite write locks."""
    if not isinstance(code, str):
        raise EquipmentValidationError("设备编号不能为空")
    if _has_illegal_control_chars(code, allow_newlines=False):
        raise EquipmentValidationError("设备编号包含非法控制字符")
    clean_code = code.strip()
    if not clean_code:
        raise EquipmentValidationError("设备编号不能为空")
    if len(clean_code) > MAX_CODE_LENGTH:
        raise EquipmentValidationError(f"设备编号长度不能超过 {MAX_CODE_LENGTH} 个字符")

    if not isinstance(name, str):
        raise EquipmentValidationError("设备名称不能为空")
    if _has_illegal_control_chars(name, allow_newlines=False):
        raise EquipmentValidationError("设备名称包含非法控制字符")
    clean_name = name.strip()
    if not clean_name:
        raise EquipmentValidationError("设备名称不能为空")
    if len(clean_name) > MAX_NAME_LENGTH:
        raise EquipmentValidationError(f"设备名称长度不能超过 {MAX_NAME_LENGTH} 个字符")

    raw_location = "" if location is None else location
    if not isinstance(raw_location, str):
        raise EquipmentValidationError("存放位置格式无效")
    if _has_illegal_control_chars(raw_location, allow_newlines=False):
        raise EquipmentValidationError("存放位置包含非法控制字符")
    clean_location = raw_location.strip()
    if len(clean_location) > MAX_LOCATION_LENGTH:
        raise EquipmentValidationError(f"存放位置长度不能超过 {MAX_LOCATION_LENGTH} 个字符")

    raw_description = "" if description is None else description
    if not isinstance(raw_description, str):
        raise EquipmentValidationError("设备说明格式无效")
    if _has_illegal_control_chars(raw_description, allow_newlines=True):
        raise EquipmentValidationError("设备说明包含非法控制字符")
    clean_description = raw_description.strip()
    if len(clean_description) > MAX_DESCRIPTION_LENGTH:
        raise EquipmentValidationError(f"设备说明长度不能超过 {MAX_DESCRIPTION_LENGTH} 个字符")

    return {
        "code": clean_code,
        "name": clean_name,
        "location": clean_location,
        "description": clean_description,
    }


def normalize_status_filter(raw_status: str | None) -> str:
    """Return canonical AVAILABLE/DISABLED filter value, or empty string for all."""
    if not raw_status:
        return ""
    candidate = raw_status.strip().upper()
    return candidate if candidate in VALID_EQUIPMENT_STATUSES else ""


def validate_status_change(*, status: object, reason: object = "") -> tuple[str, str]:
    """Validate explicit target equipment status (AVAILABLE/DISABLED) and optional reason (FR-06)."""
    if not isinstance(status, str):
        raise EquipmentValidationError("目标状态无效，仅支持 AVAILABLE 或 DISABLED")
    if _has_illegal_control_chars(status, allow_newlines=False):
        raise EquipmentValidationError("目标状态包含非法控制字符")
    target_status = status.strip().upper()
    if target_status not in VALID_EQUIPMENT_STATUSES:
        raise EquipmentValidationError("目标状态无效，仅支持 AVAILABLE 或 DISABLED")

    raw_reason = "" if reason is None else reason
    if not isinstance(raw_reason, str):
        raise EquipmentValidationError("状态变更说明格式无效")
    if _has_illegal_control_chars(raw_reason, allow_newlines=False):
        raise EquipmentValidationError("状态变更说明包含非法控制字符")
    clean_reason = raw_reason.strip()
    if len(clean_reason) > MAX_REASON_LENGTH:
        raise EquipmentValidationError(f"状态变更说明长度不能超过 {MAX_REASON_LENGTH} 个字符")

    return target_status, clean_reason


def _count_future_active_slots(
    conn: sqlite3.Connection,
    equipment_id: int,
    current_iso: str,
) -> tuple[int, int, int]:
    """Count future ACTIVE occupancies (reservations + maintenances) ending strictly after now_iso()."""
    counts = conn.execute(
        """
        SELECT
            COUNT(*) AS total_future,
            COALESCE(SUM(CASE WHEN slot_type = 'RESERVATION' THEN 1 ELSE 0 END), 0) AS future_reservations,
            COALESCE(SUM(CASE WHEN slot_type = 'MAINTENANCE' THEN 1 ELSE 0 END), 0) AS future_maintenances
        FROM time_slots
        WHERE equipment_id = ?
          AND status = 'ACTIVE'
          AND end_time > ?
        """,
        (equipment_id, current_iso),
    ).fetchone()
    if counts is None:
        return 0, 0, 0
    return (
        int(counts["total_future"]),
        int(counts["future_reservations"]),
        int(counts["future_maintenances"]),
    )


def list_equipment(
    *,
    status: str | None = None,
    query: str | None = None,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Return shared equipment catalog filtered by optional status and keyword (FR-04, NFR-02)."""
    status_filter = normalize_status_filter(status)
    keyword = (query or "").strip()

    clauses: list[str] = []
    params: list[Any] = []
    if status_filter:
        clauses.append("status = ?")
        params.append(status_filter)
    if keyword:
        escaped = f"%{_escape_like(keyword)}%"
        clauses.append("(code LIKE ? ESCAPE '\\' OR name LIKE ? ESCAPE '\\' OR location LIKE ? ESCAPE '\\')")
        params.extend([escaped, escaped, escaped])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"""
        SELECT id, code, name, location, description, status, created_at, updated_at
        FROM equipment
        {where_sql}
        ORDER BY code ASC, id ASC
    """
    with read_connection(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]


def get_equipment_detail(
    equipment_id: int,
    *,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Fetch full equipment details plus future ACTIVE occupancy counts using app.clock.now_iso() (FR-04, RULE-02)."""
    if equipment_id <= 0:
        raise EquipmentNotFoundError("设备不存在")

    current_iso = now_iso()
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

        total_future, future_reservations, future_maintenances = _count_future_active_slots(
            conn, equipment_id, current_iso
        )

    detail = dict(row)
    detail["future_active_count"] = total_future
    detail["future_reservation_count"] = future_reservations
    detail["future_maintenance_count"] = future_maintenances
    return detail


def _require_active_admin_in_tx(conn: sqlite3.Connection, actor_id: int) -> None:
    if not isinstance(actor_id, int) or isinstance(actor_id, bool) or actor_id <= 0:
        raise EquipmentAuthError("无效的操作人身份")
    actor = conn.execute(
        "SELECT id, role, is_active FROM users WHERE id = ?",
        (actor_id,),
    ).fetchone()
    if actor is None or int(actor["is_active"]) != 1:
        raise EquipmentAuthError("当前登录账号不存在或已被禁用")
    if actor["role"] != "ADMIN":
        raise EquipmentPermissionError("仅设备管理员可执行设备档案管理操作")


def create_equipment(
    *,
    actor_id: int,
    code: object,
    name: object,
    location: object = "",
    description: object = "",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Create a new AVAILABLE equipment item and CREATE_EQUIPMENT audit log atomically (FR-05, RULE-01, RULE-07)."""
    cleaned = validate_equipment_fields(
        code=code,
        name=name,
        location=location,
        description=description,
    )

    with write_transaction(db_path) as conn:
        _require_active_admin_in_tx(conn, actor_id)

        existing = conn.execute(
            "SELECT id FROM equipment WHERE code = ? LIMIT 1",
            (cleaned["code"],),
        ).fetchone()
        if existing is not None:
            raise EquipmentValidationError(f"设备编号 {cleaned['code']} 已存在，请使用唯一编号")

        ts = now_iso()
        try:
            cursor = conn.execute(
                """
                INSERT INTO equipment (code, name, location, description, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'AVAILABLE', ?, ?)
                """,
                (
                    cleaned["code"],
                    cleaned["name"],
                    cleaned["location"],
                    cleaned["description"],
                    ts,
                    ts,
                ),
            )
        except sqlite3.IntegrityError as exc:
            if "UNIQUE constraint failed: equipment.code" in str(exc):
                raise EquipmentValidationError(f"设备编号 {cleaned['code']} 已存在，请使用唯一编号") from exc
            raise

        equipment_id = int(cursor.lastrowid)
        audit_id = record_audit(
            conn,
            actor_id=actor_id,
            action="CREATE_EQUIPMENT",
            target_type="EQUIPMENT",
            target_id=equipment_id,
            reason=f"新增设备 {cleaned['code']} {cleaned['name']}",
        )

    return {
        "id": equipment_id,
        "audit_id": audit_id,
        "code": cleaned["code"],
        "name": cleaned["name"],
        "location": cleaned["location"],
        "description": cleaned["description"],
        "status": "AVAILABLE",
        "created_at": ts,
        "updated_at": ts,
    }


def update_equipment(
    *,
    equipment_id: int,
    actor_id: int,
    code: object,
    name: object,
    location: object = "",
    description: object = "",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Update equipment metadata and record UPDATE_EQUIPMENT atomically without touching status (FR-05, US-05 AC3)."""
    if equipment_id <= 0:
        raise EquipmentNotFoundError("设备不存在")

    cleaned = validate_equipment_fields(
        code=code,
        name=name,
        location=location,
        description=description,
    )

    with write_transaction(db_path) as conn:
        _require_active_admin_in_tx(conn, actor_id)

        current = conn.execute(
            "SELECT id, status, created_at FROM equipment WHERE id = ?",
            (equipment_id,),
        ).fetchone()
        if current is None:
            raise EquipmentNotFoundError("设备不存在")

        conflict = conn.execute(
            "SELECT id FROM equipment WHERE code = ? AND id != ? LIMIT 1",
            (cleaned["code"], equipment_id),
        ).fetchone()
        if conflict is not None:
            raise EquipmentValidationError(f"设备编号 {cleaned['code']} 已被其他设备使用")

        ts = now_iso()
        try:
            # Intentionally omit `status` so editing equipment metadata can never bypass US-06 (FR-06).
            conn.execute(
                """
                UPDATE equipment
                SET code = ?, name = ?, location = ?, description = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    cleaned["code"],
                    cleaned["name"],
                    cleaned["location"],
                    cleaned["description"],
                    ts,
                    equipment_id,
                ),
            )
        except sqlite3.IntegrityError as exc:
            if "UNIQUE constraint failed: equipment.code" in str(exc):
                raise EquipmentValidationError(f"设备编号 {cleaned['code']} 已被其他设备使用") from exc
            raise

        audit_id = record_audit(
            conn,
            actor_id=actor_id,
            action="UPDATE_EQUIPMENT",
            target_type="EQUIPMENT",
            target_id=equipment_id,
            reason=f"编辑设备 {cleaned['code']} {cleaned['name']}",
        )
        preserved_status = str(current["status"])
        created_at = str(current["created_at"])

    return {
        "id": equipment_id,
        "audit_id": audit_id,
        "code": cleaned["code"],
        "name": cleaned["name"],
        "location": cleaned["location"],
        "description": cleaned["description"],
        "status": preserved_status,
        "created_at": created_at,
        "updated_at": ts,
    }


def set_equipment_status(
    *,
    equipment_id: int,
    actor_id: int,
    status: object,
    reason: object = "",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Atomically enable or disable an equipment item without cancelling existing slots (FR-06, RULE-01/04/07/08).

    Uses explicit target status (`AVAILABLE` or `DISABLED`) rather than a blind toggle.
    Repeated requests targeting the current status return idempotently without writing
    duplicate audit log entries.
    """
    if equipment_id <= 0:
        raise EquipmentNotFoundError("设备不存在")

    target_status, clean_reason = validate_status_change(status=status, reason=reason)

    with write_transaction(db_path) as conn:
        _require_active_admin_in_tx(conn, actor_id)

        current = conn.execute(
            """
            SELECT id, code, name, location, description, status, created_at, updated_at
            FROM equipment
            WHERE id = ?
            """,
            (equipment_id,),
        ).fetchone()
        if current is None:
            raise EquipmentNotFoundError("设备不存在")

        ts = now_iso()
        total_future, future_reservations, future_maintenances = _count_future_active_slots(
            conn, equipment_id, ts
        )

        # Idempotent no-op: already at target_status -> preserve updated_at and avoid duplicate audit logs.
        if str(current["status"]) == target_status:
            snapshot = dict(current)
            snapshot["changed"] = False
            snapshot["audit_id"] = None
            snapshot["future_active_count"] = total_future
            snapshot["future_reservation_count"] = future_reservations
            snapshot["future_maintenance_count"] = future_maintenances
            return snapshot

        # Intentionally update ONLY `equipment` — NEVER touch or auto-cancel `time_slots` (RULE-04, BR-06).
        conn.execute(
            """
            UPDATE equipment
            SET status = ?, updated_at = ?
            WHERE id = ?
            """,
            (target_status, ts, equipment_id),
        )

        if target_status == "DISABLED":
            action = "DISABLE_EQUIPMENT"
            default_note = f"停用设备 {current['code']}（保留未来有效占用 {total_future} 条）"
        else:
            action = "ENABLE_EQUIPMENT"
            default_note = f"重新启用设备 {current['code']}"

        audit_reason = f"{default_note}：{clean_reason}" if clean_reason else default_note
        audit_id = record_audit(
            conn,
            actor_id=actor_id,
            action=action,
            target_type="EQUIPMENT",
            target_id=equipment_id,
            reason=audit_reason,
        )

        result = dict(current)
        result["status"] = target_status
        result["updated_at"] = ts
        result["changed"] = True
        result["audit_id"] = audit_id
        result["future_active_count"] = total_future
        result["future_reservation_count"] = future_reservations
        result["future_maintenance_count"] = future_maintenances
        return result
