"""SSR authentication routes for login and logout (US-01)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse, Response

from app.auth.deps import require_user
from app.auth.service import (
    authenticate_user,
    get_active_reservation_count,
    invalidate_session,
    issue_session_token,
    resolve_session_payload,
    resolve_session_user,
)
from app.config import SESSION_COOKIE_NAME, SESSION_MAX_AGE_SECONDS
from app.security import is_safe_next_url
from app.templating import templates

router = APIRouter(tags=["auth"])

LOGIN_ERROR = "用户名或密码错误，或账号已停用"


def _safe_login_destination(next_url: object) -> str:
    if isinstance(next_url, str) and is_safe_next_url(next_url):
        return next_url.strip()
    return "/equipment"


def _render_login(
    request: Request,
    *,
    next_url: str = "",
    error: str | None = None,
    status_code: int = 200,
) -> Response:
    return templates.TemplateResponse(
        request=request,
        name="auth/login.html",
        context={
            "current_user": None,
            "next_url": next_url if is_safe_next_url(next_url) else "",
            "error": error,
        },
        status_code=status_code,
    )


@router.get("/login")
async def login_page(request: Request) -> Response:
    """Render the login page."""
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if resolve_session_user(token) is not None:
        return RedirectResponse(url="/equipment", status_code=302)
    requested_next = request.query_params.get("next", "")
    return _render_login(request, next_url=requested_next)


@router.post("/login")
async def login(request: Request) -> Response:
    """Authenticate credentials and establish a signed HttpOnly session cookie."""
    try:
        form = await request.form()
    except Exception:
        return _render_login(request, error=LOGIN_ERROR)

    username = form.get("username")
    password = form.get("password")
    requested_next = form.get("next", request.query_params.get("next", ""))
    destination = _safe_login_destination(requested_next)

    user = authenticate_user(username, password)
    if user is None:
        return _render_login(
            request,
            next_url=destination if destination != "/equipment" else "",
            error=LOGIN_ERROR,
        )

    response = RedirectResponse(url=destination, status_code=302)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=issue_session_token(user),
        max_age=SESSION_MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
        secure=False,
        path="/",
    )
    return response


@router.post("/logout")
async def logout(request: Request) -> Response:
    """Invalidate the current session generation, clear the cookie, and return to login."""
    token = request.cookies.get(SESSION_COOKIE_NAME)
    payload = resolve_session_payload(token)
    if payload is not None and resolve_session_user(token) is not None:
        invalidate_session(payload.user_id, payload.session_version)

    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=False,
    )
    return response


@router.get("/profile")
def profile_page(
    request: Request,
    current_user: Annotated[dict[str, Any], Depends(require_user)],
) -> Response:
    """Render the current user's read-only profile and reservation summary."""
    return templates.TemplateResponse(
        request=request,
        name="auth/profile.html",
        context={
            "current_user": current_user,
            "active_reservation_count": get_active_reservation_count(current_user["id"]),
        },
        headers={"Cache-Control": "no-store"},
    )


@router.get("/api/me")
def current_user_api(
    response: Response,
    current_user: Annotated[dict[str, Any], Depends(require_user)],
) -> dict[str, Any]:
    """Return only the current session user's non-sensitive identity and booking count."""
    response.headers["Cache-Control"] = "no-store"
    return {
        "username": current_user["username"],
        "display_name": current_user["display_name"],
        "role": current_user["role"],
        "active_reservation_count": get_active_reservation_count(current_user["id"]),
    }
