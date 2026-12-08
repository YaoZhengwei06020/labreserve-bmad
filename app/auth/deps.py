"""Reusable authentication and role dependencies for all LabReserve modules (US-02)."""

from __future__ import annotations

from typing import Annotated, Any
from urllib.parse import quote

from fastapi import Depends, HTTPException, Request

from app.auth.service import resolve_session_user
from app.config import SESSION_COOKIE_NAME


def get_current_user(request: Request) -> dict[str, Any] | None:
    """Resolve the current active user from the signed cookie and authoritative database state."""
    return resolve_session_user(request.cookies.get(SESSION_COOKIE_NAME))


def _wants_json(request: Request) -> bool:
    accept = request.headers.get("accept", "").lower()
    return request.url.path.startswith("/api/") or (
        "application/json" in accept and "text/html" not in accept
    )


def _login_required(request: Request) -> HTTPException:
    if _wants_json(request):
        return HTTPException(status_code=401, detail="请先登录后再访问")

    raw_next = request.url.path
    if request.url.query:
        raw_next = f"{raw_next}?{request.url.query}"
    location = f"/login?next={quote(raw_next, safe='/')}"
    return HTTPException(status_code=302, headers={"Location": location})


def require_user(request: Request) -> dict[str, Any]:
    """Require an active session; return an HTML login redirect or API 401."""
    user = get_current_user(request)
    if user is None:
        raise _login_required(request)
    return user


def require_admin(
    user: Annotated[dict[str, Any], Depends(require_user)],
) -> dict[str, Any]:
    """Require the database-authoritative ADMIN role for the current session user."""
    if user.get("role") != "ADMIN":
        raise HTTPException(status_code=403, detail="没有管理员权限")
    return user
