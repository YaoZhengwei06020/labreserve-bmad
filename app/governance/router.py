"""个人预约和管理员设备维护的页面与写入端点。"""

from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.auth.deps import get_current_user, require_user
from app.auth.service import resolve_session_user
from app.clock import normalize_iso, now_iso
from app.config import SESSION_COOKIE_NAME
from app.governance.service import (
    CancellationError,
    MaintenanceError,
    cancel_maintenance,
    cancel_reservation,
    create_maintenance,
    list_equipment_maintenance,
    list_my_reservations,
)
from app.templating import templates

router = APIRouter()
SQLITE_MAX_ID = 2**63 - 1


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
    if value.isascii() and value.isdecimal() and len(value) <= 19:
        parsed = int(value)
        if 0 < parsed <= SQLITE_MAX_ID:
            return parsed
    return None


def _has_json_body(request: Request) -> bool:
    return request.headers.get("content-type", "").partition(";")[0].strip().lower() == "application/json"


def _wants_json(request: Request) -> bool:
    return _has_json_body(request) or "application/json" in request.headers.get("accept", "").lower()


def _maintenance_wants_json(request: Request) -> bool:
    accept = request.headers.get("accept", "").lower()
    return _has_json_body(request) or ("application/json" in accept and "text/html" not in accept)


def _login_required(wants_json: bool) -> Response:
    if wants_json:
        return JSONResponse({"detail": "请先登录后再取消预约。"}, status_code=401)
    return RedirectResponse("/login?next=/my-bookings", status_code=302)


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
    wants_json = _wants_json(request)
    if current_user is None:
        return _login_required(wants_json)

    try:
        reservation_id = _parse_sqlite_id(booking_id)
        if reservation_id is None:
            raise CancellationError(404, "预约不存在。")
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


def _maintenance_login_required(request: Request) -> HTTPException:
    if _maintenance_wants_json(request):
        return HTTPException(401, "请先登录后再管理维护时段。")
    next_path = request.url.path if request.method == "GET" else "/equipment"
    return HTTPException(302, headers={"Location": f"/login?next={quote(next_path, safe='/')}"})


def _maintenance_db_path(request: Request) -> Path | str | None:
    return getattr(request.app.state, "db_path", None)


def _maintenance_admin(request: Request) -> dict[str, Any]:
    current_user = resolve_session_user(
        request.cookies.get(SESSION_COOKIE_NAME), db_path=_maintenance_db_path(request)
    )
    if current_user is None:
        raise _maintenance_login_required(request)
    if current_user["role"] != "ADMIN":
        raise HTTPException(403, "只有管理员可以管理维护时段。")
    return current_user


async def _maintenance_fields(request: Request, *fields: str) -> dict[str, Any]:
    try:
        if _has_json_body(request):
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
        equipment, slots = list_equipment_maintenance(equipment_id, db_path=_maintenance_db_path(request))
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
            db_path=_maintenance_db_path(request),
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
            db_path=_maintenance_db_path(request),
            **payload,
        )
    except MaintenanceError as exc:
        return await run_in_threadpool(_maintenance_error, request, current_user, exc)
    if _maintenance_wants_json(request):
        return JSONResponse({"maintenance_id": slot_id, "status": "CANCELLED"})
    return RedirectResponse(f"/equipment/{equipment_id}/maintenance#maintenance-{slot_id}", status_code=303)
