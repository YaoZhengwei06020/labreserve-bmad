"""Personal booking pages and the member cancellation endpoint."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from app.auth.deps import get_current_user, require_user
from app.clock import now_iso
from app.governance.service import CancellationError, cancel_reservation, list_my_reservations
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


def _parse_booking_id(value: str) -> int:
    if not value.isascii() or not value.isdecimal() or len(value) > 19:
        raise CancellationError(404, "预约不存在。")
    booking_id = int(value)
    if not 0 < booking_id <= SQLITE_MAX_ID:
        raise CancellationError(404, "预约不存在。")
    return booking_id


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
    content_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    accepts_json = "application/json" in request.headers.get("accept", "").lower()
    wants_json = content_type == "application/json" or accepts_json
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
