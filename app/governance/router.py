"""Personal and administrative booking pages and cancellation endpoints."""

from typing import Annotated, Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from app.auth.deps import get_current_user, require_admin, require_user
from app.clock import now_iso
from app.governance.service import (
    CancellationError,
    admin_cancel_reservation,
    cancel_reservation,
    list_admin_booking_filter_options,
    list_admin_reservations,
    list_my_reservations,
)
from app.templating import templates

router = APIRouter()
SQLITE_MAX_ID = 2**63 - 1
BOOKING_STATUS_LABELS = {"ACTIVE": "有效", "CANCELLED": "已取消"}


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
    return RedirectResponse(f"/login?next={next_url}", status_code=302)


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


def _parse_admin_filters(request: Request) -> dict[str, int | str]:
    filters: dict[str, int | str] = {}
    for field, label in (("equipment_id", "设备"), ("user_id", "成员")):
        raw_id = request.query_params.get(field, "").strip()
        if raw_id:
            parsed_id = _parse_sqlite_id(raw_id)
            if parsed_id is None:
                raise ValueError(f"{label}筛选条件无效。")
            filters[field] = parsed_id

    status = request.query_params.get("status", "").strip().upper()
    if status:
        if status not in BOOKING_STATUS_LABELS:
            raise ValueError("预约状态筛选条件无效。")
        filters["status"] = status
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
    equipment, members = list_admin_booking_filter_options()
    cancelled = status_code == 200 and request.query_params.get("cancelled") == "1"
    return templates.TemplateResponse(
        request=request,
        name="governance/admin_bookings.html",
        context={
            "current_user": user,
            "current_time": now_iso(),
            "reservations": list_admin_reservations(**filters) if filters is not None else [],
            "equipment_options": equipment,
            "member_options": members,
            "status_labels": BOOKING_STATUS_LABELS,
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
    current_user: Annotated[dict[str, Any], Depends(require_admin)],
) -> Response:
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
    if len(reasons) > 1:
        raise CancellationError(400, "请仅提交一个取消原因。")
    return reasons[0] if reasons else None


@router.post("/admin/bookings/{booking_id}/cancel")
async def cancel_admin_booking(
    request: Request,
    booking_id: str,
    current_user: Annotated[dict[str, Any] | None, Depends(get_current_user)],
) -> Response:
    is_json = _is_json_body(request)
    wants_json = is_json or "application/json" in request.headers.get("accept", "").lower()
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
