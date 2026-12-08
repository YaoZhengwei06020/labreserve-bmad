"""FastAPI SSR & JSON routes for Epic 3 equipment schedule, reservation creation & concurrency protection (US-07, US-08, US-09)."""

from __future__ import annotations

from datetime import datetime
import inspect
import json
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.params import Depends as DependsParam
from fastapi.responses import JSONResponse, RedirectResponse, Response

from app.booking.service import (
    SQLITE_MAX_INT64,
    BookingAuthError,
    BookingError,
    BookingValidationError,
    EquipmentNotFoundError,
    SlotConflictError,
    auto_end_datetime_local_for_start,
    booking_input_bounds_datetime_local,
    build_schedule_quick_dates,
    create_reservation,
    default_booking_slot_for_date,
    default_booking_slot_inputs,
    get_equipment_for_booking,
    get_equipment_schedule,
    parse_booking_datetime,
    parse_schedule_date,
)
from app.clock import now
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
SCHEDULE_NO_STORE_HEADERS = {"Cache-Control": "no-store"}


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


_MISSING = object()


def _resolve_request_db_path(request: Request) -> Path | str | None:
    """Support optional app.state.db_path override alongside LABRESERVE_DB_PATH (architecture.md §5)."""
    return getattr(request.app.state, "db_path", None)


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
            "is_active": getattr(candidate, "is_active", _MISSING),
            "session_version": getattr(candidate, "session_version", _MISSING),
        }
    else:
        return None

    uid = mapped.get("id")
    if not isinstance(uid, int) or isinstance(uid, bool) or uid <= 0:
        return None

    raw_active = mapped.get("is_active", _MISSING)
    if raw_active is not _MISSING:
        if raw_active is None or isinstance(raw_active, bool):
            return None
        try:
            if int(raw_active) != 1:
                return None
        except (TypeError, ValueError):
            return None

    raw_sv = mapped.get("session_version", _MISSING)
    normalized_sv: int | None = None
    if raw_sv is not _MISSING and raw_sv is not None:
        if not isinstance(raw_sv, int) or isinstance(raw_sv, bool) or raw_sv < 0:
            return None
        normalized_sv = raw_sv

    return {
        "id": uid,
        "username": str(mapped.get("username", "")),
        "display_name": str(mapped.get("display_name", "")),
        "role": str(mapped.get("role", "MEMBER")),
        "is_active": 1,
        "session_version": normalized_sv,
    }


def _load_active_session_user(
    user_id: int,
    token_sv: int | None,
    *,
    db_path: Path | str | None = None,
) -> dict[str, Any] | None:
    """Read authoritative active user record and verify session_version in SQLite (RULE-05)."""
    with read_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None or int(row["is_active"]) != 1:
        return None
    resolved_sv: int | None = None
    if "session_version" in row.keys():
        db_sv = int(row["session_version"])
        expected_sv = 0 if token_sv is None else token_sv
        if db_sv != expected_sv:
            return None
        resolved_sv = db_sv

    return {
        "id": int(row["id"]),
        "username": row["username"],
        "display_name": row["display_name"],
        "role": row["role"],
        "is_active": int(row["is_active"]),
        "session_version": resolved_sv,
    }


async def get_authenticated_user(request: Request) -> dict[str, Any] | None:
    """Resolve authoritative active user from signed session cookie + SQLite lookup (RULE-05).

    Delegates to app.auth.deps.get_current_user if Epic 1's auth guard module has been merged
    with a compatible signature, otherwise performs full standalone verification compatible
    with both legacy int and SessionPayload tokens. Blocking SQLite reads run via threadpool
    so concurrent requests never stall the ASGI event loop.
    """
    db_path = _resolve_request_db_path(request)
    if db_path is None:
        try:
            from app.auth import deps as auth_deps  # type: ignore[attr-defined]
        except ImportError:
            auth_deps = None

        if auth_deps is not None and hasattr(auth_deps, "get_current_user"):
            helper = auth_deps.get_current_user
            if _can_call_with_request_only(helper):
                try:
                    if inspect.iscoroutinefunction(helper):
                        candidate = await helper(request)
                    else:
                        candidate = await run_in_threadpool(helper, request)
                        if inspect.isawaitable(candidate):
                            candidate = await candidate
                except HTTPException as exc:
                    if exc.status_code in (401, 403):
                        return None
                    raise
                return _normalize_user_candidate(candidate)

    token = request.cookies.get(SESSION_COOKIE_NAME, "")
    identity = resolve_session_identity(unsign_session(token))
    if identity is None:
        return None
    user_id, token_sv = identity
    return await run_in_threadpool(_load_active_session_user, user_id, token_sv, db_path=db_path)


def _parse_equipment_id(raw_equipment_id: str) -> int:
    """Parse path parameter into a positive SQLite-valid integer equipment ID, or raise 404."""
    stripped = raw_equipment_id.strip()
    if not stripped.isdigit():
        raise EquipmentNotFoundError("设备不存在")
    try:
        parsed = int(stripped)
    except ValueError as exc:
        raise EquipmentNotFoundError("设备不存在") from exc
    if parsed <= 0 or parsed > SQLITE_MAX_INT64:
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
        safe_next = request.url.path if is_safe_next_url(request.url.path) else "/equipment"
        return templates.TemplateResponse(
            request=request,
            name="booking/create.html",
            context={
                "current_user": None,
                "equipment": None,
                "unauthenticated": True,
                "login_url": f"/login?next={quote(safe_next, safe='/')}",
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

    try:
        for key, label in (("start_time", "开始时间"), ("end_time", "结束时间"), ("purpose", "预约用途")):
            values = form.getlist(key)
            if len(values) > 1:
                raise BookingValidationError(f"{label}参数不允许重复提交多个值")

        start_val = form.get("start_time")
        end_val = form.get("end_time")
        purpose_val = form.get("purpose", "")
        return start_val, end_val, purpose_val, False
    finally:
        await form.close()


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
    current_time: datetime | None = None,
) -> Response:
    bounds = booking_input_bounds_datetime_local(current_time)
    return templates.TemplateResponse(
        request=request,
        name="booking/create.html",
        context={
            "current_user": current_user,
            "equipment": equipment,
            "unauthenticated": False,
            "form_start_time": format_datetime_local_value(form_start_time),
            "form_end_time": format_datetime_local_value(form_end_time),
            "form_purpose": form_purpose if isinstance(form_purpose, str) else "",
            "min_datetime_local": bounds["min_start"],
            "max_start_datetime_local": bounds["max_start"],
            "min_end_datetime_local": bounds["min_end"],
            "max_datetime_local": bounds["max_end"],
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


def _render_schedule_page(
    request: Request,
    *,
    current_user: dict[str, Any] | None,
    equipment: dict[str, Any] | None,
    selected_date: str = "",
    today_date: str = "",
    prev_date: str | None = None,
    next_date: str | None = None,
    quick_dates: list[dict[str, Any]] | None = None,
    can_book_selected_date: bool = False,
    slots: list[dict[str, Any]] | None = None,
    total_active_count: int = 0,
    reservation_count: int = 0,
    maintenance_count: int = 0,
    error: str | None = None,
    status_code: int = 200,
) -> Response:
    return templates.TemplateResponse(
        request=request,
        name="booking/schedule.html",
        context={
            "current_user": current_user,
            "equipment": equipment,
            "selected_date": selected_date,
            "today_date": today_date,
            "prev_date": prev_date,
            "next_date": next_date,
            "quick_dates": quick_dates if quick_dates is not None else [],
            "can_book_selected_date": can_book_selected_date,
            "slots": slots if slots is not None else [],
            "total_active_count": total_active_count,
            "reservation_count": reservation_count,
            "maintenance_count": maintenance_count,
            "max_advance_days": MAX_ADVANCE_DAYS,
            "error": error,
        },
        status_code=status_code,
        headers=SCHEDULE_NO_STORE_HEADERS,
    )


@router.get("/equipment/{equipment_id}/schedule")
async def equipment_schedule_page(request: Request, equipment_id: str) -> Response:
    """Render single-equipment daily reservation & maintenance schedule (US-07, FR-07, NFR-02)."""
    current_user = await get_authenticated_user(request)
    if current_user is None:
        return _unauthenticated_response(request)

    request_now = now()
    db_path = _resolve_request_db_path(request)
    date_params = request.query_params.getlist("date")
    if not date_params:
        date_raw: object = None
    elif len(date_params) == 1:
        date_raw = date_params[0]
    else:
        date_raw = list(date_params)

    try:
        parsed_equipment_id = _parse_equipment_id(equipment_id)
        schedule_data = await run_in_threadpool(
            get_equipment_schedule,
            parsed_equipment_id,
            date_raw,
            viewer_role=str(current_user.get("role", "MEMBER")),
            viewer_user_id=int(current_user["id"]),
            current_time=request_now,
            db_path=db_path,
        )
    except EquipmentNotFoundError as exc:
        if _wants_json(request):
            return JSONResponse({"detail": exc.message}, status_code=404, headers=SCHEDULE_NO_STORE_HEADERS)
        return _render_schedule_page(
            request,
            current_user=current_user,
            equipment=None,
            error=exc.message,
            status_code=404,
        )
    except BookingValidationError as exc:
        if _wants_json(request):
            return JSONResponse({"detail": exc.message}, status_code=400, headers=SCHEDULE_NO_STORE_HEADERS)
        quick_dates = build_schedule_quick_dates(selected_date=None, current_time=request_now)
        today_iso = quick_dates[0]["date"] if quick_dates else ""
        return _render_schedule_page(
            request,
            current_user=current_user,
            equipment=exc.equipment,
            selected_date="",
            today_date=today_iso,
            quick_dates=quick_dates,
            slots=[],
            error=exc.message,
            status_code=400,
        )

    if _wants_json(request):
        eq = schedule_data["equipment"]
        return JSONResponse(
            {
                "equipment": {
                    "id": eq["id"],
                    "code": eq["code"],
                    "name": eq["name"],
                    "location": eq["location"],
                    "description": eq["description"],
                    "status": eq["status"],
                },
                "date": schedule_data["selected_date"],
                "today_date": schedule_data["today_date"],
                "prev_date": schedule_data["prev_date"],
                "next_date": schedule_data["next_date"],
                "window_start": schedule_data["window_start"],
                "window_end": schedule_data["window_end"],
                "quick_dates": schedule_data["quick_dates"],
                "can_book_selected_date": schedule_data["can_book_selected_date"],
                "total_active_count": schedule_data["total_active_count"],
                "reservation_count": schedule_data["reservation_count"],
                "maintenance_count": schedule_data["maintenance_count"],
                "slots": [
                    {
                        "id": slot["id"],
                        "slot_type": slot["slot_type"],
                        "type_label": slot["type_label"],
                        "status": slot["status"],
                        "start_time": slot["start_time"],
                        "end_time": slot["end_time"],
                        "start_hm": slot["start_hm"],
                        "end_hm": slot["end_hm"],
                        "display_start": slot["display_start"],
                        "display_end": slot["display_end"],
                        "is_cross_day": slot["is_cross_day"],
                        "display_name": slot["display_name"],
                        "note": slot["note"],
                    }
                    for slot in schedule_data["slots"]
                ],
            },
            status_code=200,
            headers=SCHEDULE_NO_STORE_HEADERS,
        )

    return _render_schedule_page(
        request,
        current_user=current_user,
        equipment=schedule_data["equipment"],
        selected_date=schedule_data["selected_date"],
        today_date=schedule_data["today_date"],
        prev_date=schedule_data["prev_date"],
        next_date=schedule_data["next_date"],
        quick_dates=schedule_data["quick_dates"],
        can_book_selected_date=schedule_data["can_book_selected_date"],
        slots=schedule_data["slots"],
        total_active_count=schedule_data["total_active_count"],
        reservation_count=schedule_data["reservation_count"],
        maintenance_count=schedule_data["maintenance_count"],
        status_code=200,
    )


@router.get("/equipment/{equipment_id}/book")
async def booking_form_page(request: Request, equipment_id: str) -> Response:
    """Render SSR reservation creation page for an equipment item."""
    current_user = await get_authenticated_user(request)
    if current_user is None:
        return _unauthenticated_response(request)

    request_now = now()
    db_path = _resolve_request_db_path(request)
    try:
        parsed_equipment_id = _parse_equipment_id(equipment_id)
        equipment = await run_in_threadpool(get_equipment_for_booking, parsed_equipment_id, db_path=db_path)
    except EquipmentNotFoundError as exc:
        if _wants_json(request):
            return JSONResponse({"detail": exc.message}, status_code=404)
        return _render_booking_page(
            request,
            current_user=current_user,
            equipment=None,
            error=exc.message,
            status_code=404,
            current_time=request_now,
        )

    default_start, default_end = default_booking_slot_inputs(request_now)
    query_start = request.query_params.get("start_time")
    query_end = request.query_params.get("end_time")
    query_date = request.query_params.get("date")

    if query_start is None and query_end is None and query_date is not None:
        try:
            parsed_q_date = parse_schedule_date(query_date, current_time=request_now)
            date_slot = default_booking_slot_for_date(parsed_q_date, current_time=request_now)
        except BookingValidationError:
            date_slot = None
        chosen_start, chosen_end = date_slot if date_slot is not None else (default_start, default_end)
    else:
        chosen_start = query_start if query_start is not None else default_start
        if query_end is not None:
            chosen_end = query_end
        elif query_start is not None:
            try:
                parsed_q_start = parse_booking_datetime(query_start, field_label="开始时间")
                chosen_end = auto_end_datetime_local_for_start(parsed_q_start, current_time=request_now)
            except (BookingValidationError, OverflowError):
                chosen_end = default_end
        else:
            chosen_end = default_end

    initial_error = "设备已停用，暂不可预约" if equipment["status"] != "AVAILABLE" else None
    return _render_booking_page(
        request,
        current_user=current_user,
        equipment=equipment,
        form_start_time=chosen_start,
        form_end_time=chosen_end,
        error=initial_error,
        status_code=200,
        current_time=request_now,
    )


@router.post("/equipment/{equipment_id}/book")
async def submit_booking(request: Request, equipment_id: str) -> Response:
    """Validate and atomically create an equipment reservation (FR-08, FR-09, FR-10)."""
    content_type = request.headers.get("content-type", "").lower()
    is_json_hint = "application/json" in content_type

    current_user = await get_authenticated_user(request)
    if current_user is None:
        return _unauthenticated_response(request, is_json_body=is_json_hint)

    db_path = _resolve_request_db_path(request)
    start_raw: object = ""
    end_raw: object = ""
    purpose_raw: object = ""
    is_json_body = is_json_hint
    parsed_equipment_id: int | None = None

    try:
        parsed_equipment_id = _parse_equipment_id(equipment_id)
        start_raw, end_raw, purpose_raw, is_json_body = await _extract_booking_payload(request)
        # Authoritative user_id & session_version come strictly from verified session + DB lookup (BR-01, RULE-05).
        # Offload blocking SQLite BEGIN IMMEDIATE transaction to worker threadpool so concurrent
        # HTTP requests genuinely contend at SQLite lock level without blocking the ASGI event loop.
        reservation = await run_in_threadpool(
            create_reservation,
            equipment_id=parsed_equipment_id,
            user_id=int(current_user["id"]),
            start_time=start_raw,
            end_time=end_raw,
            purpose=purpose_raw,
            expected_session_version=current_user.get("session_version"),
            db_path=db_path,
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
        equipment = exc.equipment
        if equipment is None and parsed_equipment_id is not None:
            try:
                equipment = await run_in_threadpool(
                    get_equipment_for_booking,
                    parsed_equipment_id,
                    db_path=db_path,
                )
            except EquipmentNotFoundError as not_found_exc:
                if _wants_json(request, is_json_body=is_json_body):
                    return JSONResponse({"detail": not_found_exc.message}, status_code=404)
                return _render_booking_page(
                    request,
                    current_user=current_user,
                    equipment=None,
                    error=not_found_exc.message,
                    status_code=404,
                )
        if _wants_json(request, is_json_body=is_json_body):
            payload: dict[str, Any] = {"detail": exc.message}
            if isinstance(exc, SlotConflictError) and exc.conflict_slot is not None:
                payload["conflict_slot_type"] = exc.conflict_slot["slot_type"]
                payload["conflict_start_time"] = exc.conflict_slot["start_time"]
                payload["conflict_end_time"] = exc.conflict_slot["end_time"]
            return JSONResponse(payload, status_code=exc.status_code)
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
            headers=SCHEDULE_NO_STORE_HEADERS,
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
