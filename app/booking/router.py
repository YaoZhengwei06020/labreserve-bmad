"""FastAPI SSR & JSON routes for Epic 3 reservation creation (US-08)."""

from __future__ import annotations

import inspect
import json
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.params import Depends as DependsParam
from fastapi.responses import JSONResponse, RedirectResponse, Response

from app.booking.service import (
    BookingAuthError,
    BookingError,
    BookingValidationError,
    EquipmentNotFoundError,
    create_reservation,
    default_booking_slot_inputs,
    get_equipment_for_booking,
    parse_booking_datetime,
    window_bounds_datetime_local,
)
from app.config import (
    MAX_ADVANCE_DAYS,
    MAX_BOOKING_MINUTES,
    MIN_BOOKING_MINUTES,
    SESSION_COOKIE_NAME,
    SLOT_GRANULARITY_MINUTES,
)
from app.db import read_connection
from app.security import is_safe_next_url, unsign_session
from app.templating import templates

router = APIRouter(tags=["booking"])


def resolve_session_identity(decoded: object) -> tuple[int, int | None] | None:
    """Normalize unsign_session output across legacy int and SessionPayload return contracts.

    - Legacy int: returns (uid, None) for positive non-bool ints.
    - SessionPayload / dict: requires BOTH positive non-bool user_id AND non-negative non-bool session_version.
    """
    if decoded is None:
        return None
    if isinstance(decoded, int) and not isinstance(decoded, bool):
        return (decoded, None) if decoded > 0 else None

    if isinstance(decoded, dict):
        uid = decoded.get("user_id", decoded.get("uid"))
        session_version = decoded.get("session_version", decoded.get("sv"))
    else:
        uid = getattr(decoded, "user_id", None)
        session_version = getattr(decoded, "session_version", None)

    if not isinstance(uid, int) or isinstance(uid, bool) or uid <= 0:
        return None
    if (
        not isinstance(session_version, int)
        or isinstance(session_version, bool)
        or session_version < 0
    ):
        return None
    return uid, session_version


def _can_call_with_request_only(fn: Any) -> bool:
    """Check whether an external auth helper can be invoked as fn(request) without FastAPI DI."""
    try:
        params = list(inspect.signature(fn).parameters.values())
    except (TypeError, ValueError):
        return False
    if not params:
        return False
    for extra in params[1:]:
        if extra.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        if extra.default is inspect.Parameter.empty or isinstance(extra.default, DependsParam):
            return False
    return True


def _normalize_user_candidate(candidate: Any) -> dict[str, Any] | None:
    """Validate and normalize a user record from Epic 1's auth guard, enforcing is_active == 1."""
    if candidate is None:
        return None
    if isinstance(candidate, dict):
        mapped = dict(candidate)
    elif hasattr(candidate, "keys"):
        mapped = dict(candidate)
    elif hasattr(candidate, "id"):
        mapped = {
            "id": getattr(candidate, "id", None),
            "username": getattr(candidate, "username", ""),
            "display_name": getattr(candidate, "display_name", ""),
            "role": getattr(candidate, "role", "MEMBER"),
            "is_active": getattr(candidate, "is_active", 0),
        }
    else:
        return None

    uid = mapped.get("id")
    is_active = mapped.get("is_active", 0)
    if not isinstance(uid, int) or isinstance(uid, bool) or uid <= 0:
        return None
    if int(is_active) != 1:
        return None
    return {
        "id": uid,
        "username": str(mapped.get("username", "")),
        "display_name": str(mapped.get("display_name", "")),
        "role": str(mapped.get("role", "MEMBER")),
        "is_active": 1,
    }


async def get_authenticated_user(request: Request) -> dict[str, Any] | None:
    """Resolve authoritative active user from signed session cookie + SQLite lookup (RULE-05).

    Delegates to app.auth.deps.get_current_user if Epic 1's auth guard module has been merged
    with a compatible signature, otherwise performs full standalone verification compatible
    with both legacy int and SessionPayload tokens.
    """
    try:
        from app.auth import deps as auth_deps  # type: ignore[attr-defined]
    except ImportError:
        auth_deps = None

    if auth_deps is not None and hasattr(auth_deps, "get_current_user"):
        helper = auth_deps.get_current_user
        if _can_call_with_request_only(helper):
            try:
                candidate = helper(request)
                if inspect.isawaitable(candidate):
                    candidate = await candidate
            except HTTPException:
                return None
            return _normalize_user_candidate(candidate)

    token = request.cookies.get(SESSION_COOKIE_NAME, "")
    identity = resolve_session_identity(unsign_session(token))
    if identity is None:
        return None
    user_id, token_sv = identity

    with read_connection() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None or int(row["is_active"]) != 1:
        return None
    if "session_version" in row.keys():
        db_sv = int(row["session_version"])
        expected_sv = 0 if token_sv is None else token_sv
        if db_sv != expected_sv:
            return None

    return {
        "id": int(row["id"]),
        "username": row["username"],
        "display_name": row["display_name"],
        "role": row["role"],
        "is_active": int(row["is_active"]),
    }


def _parse_equipment_id(raw_equipment_id: str) -> int:
    """Parse path parameter into a positive integer equipment ID, or raise 404."""
    stripped = raw_equipment_id.strip()
    if not stripped.isdigit():
        raise EquipmentNotFoundError("设备不存在")
    parsed = int(stripped)
    if parsed <= 0:
        raise EquipmentNotFoundError("设备不存在")
    return parsed


def format_datetime_local_value(raw: object) -> str:
    """Convert valid ISO/+08:00 timestamps to HTML datetime-local YYYY-MM-DDTHH:MM format."""
    if not isinstance(raw, str):
        return ""
    stripped = raw.strip()
    if not stripped:
        return ""
    try:
        dt = parse_booking_datetime(stripped, field_label="时间")
    except BookingValidationError:
        return stripped
    if dt.second == 0 and dt.microsecond == 0:
        return dt.strftime("%Y-%m-%dT%H:%M")
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def _wants_json(request: Request, *, is_json_body: bool = False) -> bool:
    """Detect whether the caller expects JSON rather than SSR HTML."""
    if is_json_body:
        return True
    accept = request.headers.get("accept", "").lower()
    return "application/json" in accept and "text/html" not in accept


def _unauthenticated_response(request: Request, *, is_json_body: bool = False) -> Response:
    """Redirect GET page navigation to /login?next=... (302) and return 401 for API/POST requests (FR-02, NFR-03)."""
    if _wants_json(request, is_json_body=is_json_body):
        return JSONResponse({"detail": "请先登录后再访问"}, status_code=401)

    if request.method == "GET":
        raw_next = request.url.path
        if request.url.query:
            raw_next = f"{raw_next}?{request.url.query}"
        safe_next = raw_next if is_safe_next_url(raw_next) else "/equipment"
        return RedirectResponse(url=f"/login?next={quote(safe_next, safe='/')}", status_code=302)

    accept = request.headers.get("accept", "").lower()
    if "text/html" in accept:
        return templates.TemplateResponse(
            request=request,
            name="booking/create.html",
            context={
                "current_user": None,
                "equipment": None,
                "error": "登录状态已失效或尚未登录，请先登录后再提交预约",
            },
            status_code=401,
        )

    return JSONResponse({"detail": "请先登录后再提交预约"}, status_code=401)


async def _extract_booking_payload(request: Request) -> tuple[object, object, object, bool]:
    """Extract (start_time, end_time, purpose, is_json_body) without triggering FastAPI 422 responses."""
    raw_ct = request.headers.get("content-type", "")
    media_type = raw_ct.split(";", 1)[0].strip().lower()

    if media_type == "application/json":
        try:
            body = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise BookingValidationError("请求 JSON 格式无效") from exc
        if not isinstance(body, dict):
            raise BookingValidationError("请求体必须为 JSON 对象")
        return body.get("start_time"), body.get("end_time"), body.get("purpose", ""), True

    if media_type not in ("", "application/x-www-form-urlencoded", "multipart/form-data"):
        raise BookingValidationError("不支持的请求内容类型，请使用表单或 JSON 提交")

    try:
        form = await request.form()
    except Exception as exc:
        raise BookingValidationError("表单请求体格式无效") from exc

    for key, label in (("start_time", "开始时间"), ("end_time", "结束时间"), ("purpose", "预约用途")):
        values = form.getlist(key)
        if len(values) > 1:
            raise BookingValidationError(f"{label}参数不允许重复提交多个值")

    start_val = form.get("start_time")
    end_val = form.get("end_time")
    purpose_val = form.get("purpose", "")
    return start_val, end_val, purpose_val, False


def _render_booking_page(
    request: Request,
    *,
    current_user: dict[str, Any] | None,
    equipment: dict[str, Any] | None,
    form_start_time: object = "",
    form_end_time: object = "",
    form_purpose: object = "",
    created_reservation: dict[str, Any] | None = None,
    message: str | None = None,
    error: str | None = None,
    status_code: int = 200,
) -> Response:
    min_local, max_local = window_bounds_datetime_local()
    return templates.TemplateResponse(
        request=request,
        name="booking/create.html",
        context={
            "current_user": current_user,
            "equipment": equipment,
            "form_start_time": format_datetime_local_value(form_start_time),
            "form_end_time": format_datetime_local_value(form_end_time),
            "form_purpose": form_purpose if isinstance(form_purpose, str) else "",
            "min_datetime_local": min_local,
            "max_datetime_local": max_local,
            "created_reservation": created_reservation,
            "min_booking_minutes": MIN_BOOKING_MINUTES,
            "max_booking_minutes": MAX_BOOKING_MINUTES,
            "max_advance_days": MAX_ADVANCE_DAYS,
            "slot_granularity_minutes": SLOT_GRANULARITY_MINUTES,
            "message": message,
            "error": error,
        },
        status_code=status_code,
    )


@router.get("/equipment/{equipment_id}/book")
async def booking_form_page(request: Request, equipment_id: str) -> Response:
    """Render SSR reservation creation page for an equipment item."""
    current_user = await get_authenticated_user(request)
    if current_user is None:
        return _unauthenticated_response(request)

    try:
        parsed_equipment_id = _parse_equipment_id(equipment_id)
        equipment = get_equipment_for_booking(parsed_equipment_id)
    except EquipmentNotFoundError as exc:
        if _wants_json(request):
            return JSONResponse({"detail": exc.message}, status_code=404)
        return _render_booking_page(
            request,
            current_user=current_user,
            equipment=None,
            error=exc.message,
            status_code=404,
        )

    default_start, default_end = default_booking_slot_inputs()
    initial_error = "设备已停用，暂不可预约" if equipment["status"] != "AVAILABLE" else None
    return _render_booking_page(
        request,
        current_user=current_user,
        equipment=equipment,
        form_start_time=request.query_params.get("start_time", default_start),
        form_end_time=request.query_params.get("end_time", default_end),
        error=initial_error,
        status_code=200,
    )


@router.post("/equipment/{equipment_id}/book")
async def submit_booking(request: Request, equipment_id: str) -> Response:
    """Validate and atomically create an equipment reservation (FR-08, FR-09, FR-10)."""
    content_type = request.headers.get("content-type", "").lower()
    is_json_hint = "application/json" in content_type

    current_user = await get_authenticated_user(request)
    if current_user is None:
        return _unauthenticated_response(request, is_json_body=is_json_hint)

    start_raw: object = ""
    end_raw: object = ""
    purpose_raw: object = ""
    is_json_body = is_json_hint
    parsed_equipment_id: int | None = None

    try:
        parsed_equipment_id = _parse_equipment_id(equipment_id)
        start_raw, end_raw, purpose_raw, is_json_body = await _extract_booking_payload(request)
        # Authoritative user_id comes strictly from verified session + DB lookup (BR-01, RULE-05).
        reservation = create_reservation(
            equipment_id=parsed_equipment_id,
            user_id=int(current_user["id"]),
            start_time=start_raw,
            end_time=end_raw,
            purpose=purpose_raw,
        )
    except BookingAuthError:
        return _unauthenticated_response(request, is_json_body=is_json_body)
    except EquipmentNotFoundError as exc:
        if _wants_json(request, is_json_body=is_json_body):
            return JSONResponse({"detail": exc.message}, status_code=404)
        return _render_booking_page(
            request,
            current_user=current_user,
            equipment=None,
            error=exc.message,
            status_code=404,
        )
    except BookingError as exc:
        if _wants_json(request, is_json_body=is_json_body):
            return JSONResponse({"detail": exc.message}, status_code=exc.status_code)
        try:
            equipment = (
                get_equipment_for_booking(parsed_equipment_id)
                if parsed_equipment_id is not None
                else None
            )
        except EquipmentNotFoundError as not_found_exc:
            return _render_booking_page(
                request,
                current_user=current_user,
                equipment=None,
                error=not_found_exc.message,
                status_code=404,
            )
        return _render_booking_page(
            request,
            current_user=current_user,
            equipment=equipment,
            form_start_time=start_raw,
            form_end_time=end_raw,
            form_purpose=purpose_raw,
            error=exc.message,
            status_code=exc.status_code,
        )

    success_msg = (
        f"预约创建成功！预约编号：#{reservation['id']}"
        f"（{reservation['start_time']} 至 {reservation['end_time']}）"
    )
    if _wants_json(request, is_json_body=is_json_body):
        return JSONResponse(
            {
                "id": reservation["id"],
                "reservation_id": reservation["id"],
                "equipment_id": reservation["equipment_id"],
                "user_id": reservation["user_id"],
                "slot_type": reservation["slot_type"],
                "status": reservation["status"],
                "start_time": reservation["start_time"],
                "end_time": reservation["end_time"],
                "purpose": reservation["purpose"],
                "message": success_msg,
            },
            status_code=200,
        )

    default_start, default_end = default_booking_slot_inputs()
    return _render_booking_page(
        request,
        current_user=current_user,
        equipment=reservation["equipment"],
        form_start_time=default_start,
        form_end_time=default_end,
        form_purpose="",
        created_reservation=reservation,
        message=success_msg,
        status_code=200,
    )
