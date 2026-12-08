"""个人预约、维护时段与管理员治理页面和端点。"""

from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from starlette.exceptions import HTTPException as StarletteHTTPException

from app.auth.deps import get_current_user, require_admin, require_user
from app.auth.service import resolve_session_user
from app.clock import normalize_iso, now_iso
from app.config import SESSION_COOKIE_NAME
from app.governance.service import (
    CancellationError,
    MaintenanceError,
    admin_cancel_reservation,
    cancel_maintenance,
    cancel_reservation,
    create_maintenance,
    list_admin_booking_filter_options,
    list_admin_slots,
    list_equipment_maintenance,
    list_my_reservations,
    list_recent_admin_audit,
)
from app.templating import templates

router = APIRouter()
SQLITE_MAX_ID = 2**63 - 1
BOOKING_STATUS_LABELS = {"ACTIVE": "有效", "CANCELLED": "已取消"}
SLOT_TYPE_LABELS = {"RESERVATION": "预约", "MAINTENANCE": "维护"}


def _render_my_bookings(
    request: Request,
    user: dict[str, Any],
    *,
    error: str | None = None,
    status_code: int = 200,
) -> Response:
    return templates.TemplateResponse(
        request=request,
        name="governance/my_bookings.html",
        context={
            "current_user": user,
            "reservations": list_my_reservations(user["id"]),
            "current_time": now_iso(),
            "error": error,
        },
        status_code=status_code,
        headers={"Cache-Control": "no-store"},
    )


def _parse_sqlite_id(value: str) -> int | None:
    if not value.isascii() or not value.isdecimal() or len(value) > 19:
        return None
    parsed = int(value)
    return parsed if 0 < parsed <= SQLITE_MAX_ID else None


def _parse_booking_id(value: str) -> int:
    booking_id = _parse_sqlite_id(value)
    if booking_id is None:
        raise CancellationError(404, "预约不存在。")
    return booking_id


def _login_required(wants_json: bool, *, next_url: str = "/my-bookings") -> Response:
    if wants_json:
        return JSONResponse({"detail": "请先登录后再取消预约。"}, status_code=401)
    return RedirectResponse(f"/login?next={quote(next_url, safe='/')}", status_code=302)


def _is_json_body(request: Request) -> bool:
    return request.headers.get("content-type", "").partition(";")[0].strip().lower() == "application/json"


@router.get("/my-bookings", response_class=HTMLResponse)
def my_bookings(
    request: Request,
    current_user: Annotated[dict[str, Any], Depends(require_user)],
) -> Response:
    return _render_my_bookings(request, current_user)


@router.post("/bookings/{booking_id}/cancel")
def cancel_my_booking(
    request: Request,
    booking_id: str,
    current_user: Annotated[dict[str, Any] | None, Depends(get_current_user)],
) -> Response:
    accepts_json = "application/json" in request.headers.get("accept", "").lower()
    wants_json = _is_json_body(request) or accepts_json
    if current_user is None:
        return _login_required(wants_json)

    try:
        reservation_id = _parse_booking_id(booking_id)
        cancel_reservation(
            reservation_id,
            user_id=current_user["id"],
            session_version=current_user["session_version"],
        )
    except CancellationError as exc:
        if exc.status_code == 401:
            return _login_required(wants_json)
        if wants_json:
            return JSONResponse({"detail": str(exc)}, status_code=exc.status_code)
        return _render_my_bookings(request, current_user, error=str(exc), status_code=exc.status_code)

    if wants_json:
        return JSONResponse({"reservation_id": reservation_id, "status": "CANCELLED"})
    return RedirectResponse(f"/my-bookings#booking-{reservation_id}", status_code=303)


def _accepts_json(request: Request) -> bool:
    accept = request.headers.get("accept", "").lower()
    return "application/json" in accept and "text/html" not in accept


def _admin_db_path(request: Request) -> Path | str | None:
    return getattr(request.app.state, "db_path", None)


def _get_admin_booking_session(request: Request) -> dict[str, Any] | None:
    return resolve_session_user(
        request.cookies.get(SESSION_COOKIE_NAME), db_path=_admin_db_path(request),
    )


def _parse_admin_filters(request: Request) -> dict[str, int | str]:
    filters: dict[str, int | str] = {}
    raw_id = request.query_params.get("equipment_id", "").strip()
    if raw_id:
        equipment_id = _parse_sqlite_id(raw_id)
        if equipment_id is None:
            raise ValueError("设备筛选条件无效。")
        filters["equipment_id"] = equipment_id

    username = request.query_params.get("username", "").strip()
    if username:
        filters["username"] = username
    for field, labels, error in (
        ("slot_type", SLOT_TYPE_LABELS, "占用类型筛选条件无效。"),
        ("status", BOOKING_STATUS_LABELS, "预约状态筛选条件无效。"),
    ):
        value = request.query_params.get(field, "").strip().upper()
        if value:
            if value not in labels:
                raise ValueError(error)
            filters[field] = value
    return filters


def _render_admin_bookings(
    request: Request,
    user: dict[str, Any],
    filters: dict[str, int | str] | None,
    *,
    error: str | None = None,
    status_code: int = 200,
    editing_booking_id: int | None = None,
) -> Response:
    db_path = _admin_db_path(request)
    equipment, members = list_admin_booking_filter_options(db_path)
    cancelled = status_code == 200 and request.query_params.get("cancelled") == "1"
    return templates.TemplateResponse(
        request=request,
        name="governance/admin_bookings.html",
        context={
            "current_user": user,
            "current_time": now_iso(),
            "slots": list_admin_slots(**filters, db_path=db_path) if filters is not None else [],
            "audit_logs": list_recent_admin_audit(db_path),
            "equipment_options": equipment,
            "member_options": members,
            "status_labels": BOOKING_STATUS_LABELS,
            "slot_type_labels": SLOT_TYPE_LABELS,
            "filters": filters or {},
            "filter_query": f"?{urlencode(filters)}" if filters else "",
            "editing_booking_id": editing_booking_id,
            "error": error,
            "message": "预约已取消。" if cancelled else None,
        },
        status_code=status_code,
        headers={"Cache-Control": "no-store"},
    )


@router.get("/admin/bookings", response_class=HTMLResponse)
def admin_bookings(
    request: Request,
    current_user: Annotated[dict[str, Any] | None, Depends(_get_admin_booking_session)],
) -> Response:
    if current_user is None:
        next_url = f"/admin/bookings?{request.url.query}" if request.url.query else "/admin/bookings"
        return _login_required(_accepts_json(request), next_url=next_url)
    require_admin(current_user)

    try:
        filters = _parse_admin_filters(request)
    except ValueError as exc:
        return _render_admin_bookings(request, current_user, None, error=str(exc), status_code=400)
    return _render_admin_bookings(request, current_user, filters)


async def _read_cancellation_reason(request: Request, *, is_json: bool) -> object:
    if is_json:
        try:
            payload = await request.json()
        except ValueError as exc:
            raise CancellationError(400, "取消请求格式无效。") from exc
        if not isinstance(payload, dict):
            raise CancellationError(400, "取消请求必须为 JSON 对象。")
        return payload.get("reason")

    try:
        async with request.form() as form:
            reasons = form.getlist("reason")
    except Exception as exc:
        raise CancellationError(400, "取消表单格式无效。") from exc
    return reasons[0] if len(reasons) == 1 else None


@router.post("/admin/bookings/{booking_id}/cancel")
async def cancel_admin_booking(
    request: Request,
    booking_id: str,
    current_user: Annotated[dict[str, Any] | None, Depends(_get_admin_booking_session)],
) -> Response:
    is_json = _is_json_body(request)
    wants_json = is_json or _accepts_json(request)
    if current_user is None:
        return _login_required(wants_json, next_url="/admin/bookings")
    require_admin(current_user)

    try:
        filters = _parse_admin_filters(request)
    except ValueError as exc:
        if wants_json:
            return JSONResponse({"detail": str(exc)}, status_code=400)
        return await run_in_threadpool(
            _render_admin_bookings, request, current_user, None, error=str(exc), status_code=400,
        )

    reservation_id = None
    try:
        reservation_id = _parse_booking_id(booking_id)
        reason = await _read_cancellation_reason(request, is_json=is_json)
        await run_in_threadpool(
            admin_cancel_reservation,
            reservation_id,
            actor_id=current_user["id"],
            session_version=current_user["session_version"],
            reason=reason,
            db_path=_admin_db_path(request),
        )
    except CancellationError as exc:
        if exc.status_code == 401:
            return _login_required(wants_json, next_url="/admin/bookings")
        if wants_json or exc.status_code == 403:
            return JSONResponse({"detail": str(exc)}, status_code=exc.status_code)
        return await run_in_threadpool(
            _render_admin_bookings, request, current_user, filters, error=str(exc),
            status_code=exc.status_code, editing_booking_id=reservation_id,
        )

    if wants_json:
        return JSONResponse({"reservation_id": reservation_id, "status": "CANCELLED"})
    query = urlencode({**filters, "cancelled": "1"})
    return RedirectResponse(f"/admin/bookings?{query}#booking-{reservation_id}", status_code=303)


def _maintenance_wants_json(request: Request) -> bool:
    return _is_json_body(request) or _accepts_json(request)


def _maintenance_login_required(request: Request) -> HTTPException:
    if _maintenance_wants_json(request):
        return HTTPException(401, "请先登录后再管理维护时段。")
    next_path = request.url.path if request.method == "GET" else "/equipment"
    return HTTPException(302, headers={"Location": f"/login?next={quote(next_path, safe='/')}"})


def _maintenance_admin(request: Request) -> dict[str, Any]:
    current_user = resolve_session_user(
        request.cookies.get(SESSION_COOKIE_NAME), db_path=_admin_db_path(request)
    )
    if current_user is None:
        raise _maintenance_login_required(request)
    if current_user["role"] != "ADMIN":
        raise HTTPException(403, "只有管理员可以管理维护时段。")
    return current_user


async def _maintenance_fields(request: Request, *fields: str) -> dict[str, Any]:
    try:
        if _is_json_body(request):
            payload = await request.json()
            if not isinstance(payload, dict):
                raise MaintenanceError(400, "请求体必须为 JSON 对象。")
            return {field: payload.get(field) for field in fields}
        async with request.form() as form:
            payload = {}
            for field in fields:
                values = form.getlist(field)
                payload[field] = values if len(values) > 1 else form.get(field)
            return payload
    except (ValueError, StarletteHTTPException) as exc:
        raise MaintenanceError(400, "无法读取维护表单。") from exc


def _render_maintenance(
    request: Request,
    current_user: dict[str, Any],
    equipment_id: int | None,
    *,
    error: str | None = None,
    status_code: int = 200,
    form_values: dict[str, str] | None = None,
) -> Response:
    equipment, slots = None, []
    if equipment_id is not None:
        equipment, slots = list_equipment_maintenance(equipment_id, db_path=_admin_db_path(request))
    return templates.TemplateResponse(
        request=request,
        name="governance/maintenance.html",
        context={
            "current_user": current_user,
            "current_time": now_iso(),
            "equipment": equipment,
            "slots": slots,
            "error": error,
            "form_values": form_values or {},
        },
        status_code=status_code,
        headers={"Cache-Control": "no-store"},
    )


def _maintenance_error(
    request: Request,
    current_user: dict[str, Any],
    exc: MaintenanceError,
    *,
    equipment_id: int | None = None,
    payload: dict[str, Any] | None = None,
) -> Response:
    if exc.status_code == 401:
        raise _maintenance_login_required(request)
    if exc.status_code == 403 or _maintenance_wants_json(request):
        raise HTTPException(exc.status_code, str(exc))
    page_id = (exc.equipment_id or equipment_id) if exc.status_code != 404 else None
    form_values = {field: value for field, value in (payload or {}).items() if isinstance(value, str)}
    for field in ("start_time", "end_time"):
        if field in form_values:
            value = form_values[field].strip()
            if value.endswith("z"):
                value = value[:-1] + "Z"
            try:
                form_values[field] = normalize_iso(value).removesuffix("+08:00")
            except (ValueError, OverflowError):
                pass
    try:
        return _render_maintenance(
            request, current_user, page_id, error=str(exc), status_code=exc.status_code,
            form_values=form_values,
        )
    except MaintenanceError as not_found:
        return _render_maintenance(request, current_user, None, error=str(not_found), status_code=404)


@router.get("/equipment/{equipment_id}/maintenance", response_class=HTMLResponse)
def equipment_maintenance(
    request: Request,
    equipment_id: str,
    current_user: Annotated[dict[str, Any], Depends(_maintenance_admin)],
) -> Response:
    try:
        parsed_id = _parse_sqlite_id(equipment_id)
        if parsed_id is None:
            raise MaintenanceError(404, "设备不存在。")
        return _render_maintenance(request, current_user, parsed_id)
    except MaintenanceError as exc:
        return _maintenance_error(request, current_user, exc)


@router.post("/equipment/{equipment_id}/maintenance")
async def submit_maintenance(
    request: Request,
    equipment_id: str,
    current_user: Annotated[dict[str, Any], Depends(_maintenance_admin)],
) -> Response:
    parsed_id = _parse_sqlite_id(equipment_id)
    payload: dict[str, Any] = {}
    try:
        if parsed_id is None:
            raise MaintenanceError(404, "设备不存在。")
        payload = await _maintenance_fields(request, "start_time", "end_time", "purpose")
        slot_id = await run_in_threadpool(
            create_maintenance,
            parsed_id,
            user_id=current_user["id"],
            session_version=current_user["session_version"],
            db_path=_admin_db_path(request),
            **payload,
        )
    except MaintenanceError as exc:
        return await run_in_threadpool(
            _maintenance_error, request, current_user, exc, equipment_id=parsed_id, payload=payload,
        )
    if _maintenance_wants_json(request):
        return JSONResponse({"maintenance_id": slot_id, "status": "ACTIVE"})
    return RedirectResponse(f"/equipment/{parsed_id}/maintenance#maintenance-{slot_id}", status_code=303)


@router.post("/maintenance/{maintenance_id}/cancel")
async def submit_maintenance_cancellation(
    request: Request,
    maintenance_id: str,
    current_user: Annotated[dict[str, Any], Depends(_maintenance_admin)],
) -> Response:
    try:
        slot_id = _parse_sqlite_id(maintenance_id)
        if slot_id is None:
            raise MaintenanceError(404, "维护时段不存在。")
        payload = await _maintenance_fields(request, "reason")
        equipment_id = await run_in_threadpool(
            cancel_maintenance,
            slot_id,
            user_id=current_user["id"],
            session_version=current_user["session_version"],
            db_path=_admin_db_path(request),
            **payload,
        )
    except MaintenanceError as exc:
        return await run_in_threadpool(_maintenance_error, request, current_user, exc)
    if _maintenance_wants_json(request):
        return JSONResponse({"maintenance_id": slot_id, "status": "CANCELLED"})
    return RedirectResponse(f"/equipment/{equipment_id}/maintenance#maintenance-{slot_id}", status_code=303)
