"""FastAPI SSR routes for Epic 2 shared equipment catalog, CRUD, and availability control (US-04, US-05, US-06)."""

from __future__ import annotations

import inspect
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.params import Depends as DependsParam
from fastapi.responses import JSONResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from app.config import SESSION_COOKIE_NAME
from app.db import read_connection
from app.equipment.service import (
    EquipmentAuthError,
    EquipmentError,
    EquipmentNotFoundError,
    EquipmentPermissionError,
    EquipmentValidationError,
    create_equipment,
    get_equipment_detail,
    list_equipment,
    normalize_status_filter,
    set_equipment_status,
    update_equipment,
)
from app.security import is_safe_next_url, unsign_session
from app.templating import templates

router = APIRouter(tags=["equipment"])


def _can_call_with_request_only(fn: Any) -> bool:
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
    """Resolve active user from Epic 1's auth guard if available, else via signed SessionPayload + DB (RULE-05)."""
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
    payload = unsign_session(token)
    if payload is None:
        return None

    with read_connection() as conn:
        row = conn.execute(
            "SELECT id, username, display_name, role, is_active, session_version FROM users WHERE id = ?",
            (payload.user_id,),
        ).fetchone()
    if row is None or int(row["is_active"]) != 1:
        return None
    if int(row["session_version"]) != payload.session_version:
        return None

    return {
        "id": int(row["id"]),
        "username": str(row["username"]),
        "display_name": str(row["display_name"]),
        "role": str(row["role"]),
        "is_active": 1,
    }


def _wants_json(request: Request) -> bool:
    accept = request.headers.get("accept", "").lower()
    return "application/json" in accept and "text/html" not in accept


def _unauthenticated_response(request: Request, *, fallback_next: str | None = None) -> Response:
    if _wants_json(request):
        return JSONResponse({"detail": "请先登录后再访问"}, status_code=401)
    if fallback_next is not None:
        raw_next = fallback_next
    else:
        raw_next = request.url.path
        if request.url.query:
            raw_next = f"{raw_next}?{request.url.query}"
    safe_next = raw_next if is_safe_next_url(raw_next) else "/equipment"
    return RedirectResponse(url=f"/login?next={quote(safe_next, safe='/')}", status_code=302)


def _forbidden_response(request: Request, current_user: dict[str, Any]) -> Response:
    if _wants_json(request):
        return JSONResponse({"detail": "无权限访问：仅设备管理员可执行此操作"}, status_code=403)
    return templates.TemplateResponse(
        request=request,
        name="equipment/detail.html",
        context={
            "current_user": current_user,
            "equipment": None,
            "error": "无权限访问：仅设备管理员（ADMIN）可执行设备管理与启停操作。",
            "not_found_title": "权限不足 (403)",
        },
        status_code=403,
    )


def _not_found_response(request: Request, current_user: dict[str, Any], message: str = "设备不存在") -> Response:
    if _wants_json(request):
        return JSONResponse({"detail": message}, status_code=404)
    return templates.TemplateResponse(
        request=request,
        name="equipment/detail.html",
        context={
            "current_user": current_user,
            "equipment": None,
            "error": message,
            "not_found_title": "设备不存在 (404)",
        },
        status_code=404,
    )


def _parse_equipment_id(raw_equipment_id: str) -> int:
    stripped = raw_equipment_id.strip()
    if not stripped.isdigit():
        raise EquipmentNotFoundError("设备不存在")
    parsed = int(stripped)
    if parsed <= 0:
        raise EquipmentNotFoundError("设备不存在")
    return parsed


async def _extract_equipment_form(request: Request) -> tuple[object, object, object, object]:
    """Explicitly parse HTML form fields without triggering FastAPI 422 responses (FR-05, D-012)."""
    try:
        form = await request.form()
    except Exception as exc:
        raise EquipmentValidationError("表单请求格式无效") from exc

    for key, label in (
        ("code", "设备编号"),
        ("name", "设备名称"),
        ("location", "存放位置"),
        ("description", "设备说明"),
    ):
        if len(form.getlist(key)) > 1:
            raise EquipmentValidationError(f"{label}参数不允许重复提交多个值")

    # Explicitly extract ONLY allowed metadata fields; ignore any injected `status` or `role`.
    return (
        form.get("code", ""),
        form.get("name", ""),
        form.get("location", ""),
        form.get("description", ""),
    )


async def _extract_status_payload(request: Request) -> tuple[object, object]:
    """Explicitly parse target `status` and optional `reason` from HTML form or JSON without 422 leakage."""
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type == "application/json":
        try:
            payload = await request.json()
        except Exception as exc:
            raise EquipmentValidationError("请求体 JSON 格式无效") from exc
        if not isinstance(payload, dict):
            raise EquipmentValidationError("请求体必须为 JSON 对象")
        return payload.get("status", ""), payload.get("reason", "")

    try:
        form = await request.form()
    except Exception as exc:
        raise EquipmentValidationError("表单请求格式无效") from exc

    for key, label in (("status", "目标状态"), ("reason", "状态变更说明")):
        if len(form.getlist(key)) > 1:
            raise EquipmentValidationError(f"{label}参数不允许重复提交多个值")

    # Explicitly extract ONLY `status` and `reason`; ignore any injected `role` or `toggle`.
    return form.get("status", ""), form.get("reason", "")


def _render_equipment_form(
    request: Request,
    *,
    current_user: dict[str, Any],
    mode: str,
    action_url: str,
    form_values: dict[str, str],
    equipment: dict[str, Any] | None = None,
    error: str | None = None,
    status_code: int = 200,
) -> Response:
    return templates.TemplateResponse(
        request=request,
        name="equipment/form.html",
        context={
            "current_user": current_user,
            "mode": mode,
            "action_url": action_url,
            "form_values": form_values,
            "equipment": equipment,
            "error": error,
        },
        status_code=status_code,
    )


@router.get("/equipment")
async def equipment_list_page(request: Request) -> Response:
    """List shared equipment with optional status filter and keyword search (FR-04, US-04, NFR-02)."""
    current_user = await get_authenticated_user(request)
    if current_user is None:
        return _unauthenticated_response(request)

    raw_status = request.query_params.get("status", "")
    selected_status = normalize_status_filter(raw_status)
    search_query = request.query_params.get("q", "").strip()

    items = list_equipment(status=selected_status, query=search_query)
    return templates.TemplateResponse(
        request=request,
        name="equipment/list.html",
        context={
            "current_user": current_user,
            "equipment_list": items,
            "selected_status": selected_status,
            "search_query": search_query,
            "has_filter": bool(selected_status or search_query),
        },
        status_code=200,
    )


# NOTE: Static `/equipment/new` routes MUST be registered BEFORE `/equipment/{equipment_id}` (D-012).
@router.get("/equipment/new")
async def equipment_create_page(request: Request) -> Response:
    """Render admin form for creating a new shared equipment item (FR-05, US-05)."""
    current_user = await get_authenticated_user(request)
    if current_user is None:
        return _unauthenticated_response(request)
    if current_user["role"] != "ADMIN":
        return _forbidden_response(request, current_user)

    return _render_equipment_form(
        request,
        current_user=current_user,
        mode="create",
        action_url="/equipment/new",
        form_values={"code": "", "name": "", "location": "", "description": ""},
        status_code=200,
    )


@router.post("/equipment/new")
async def equipment_create_submit(request: Request) -> Response:
    """Validate and create a new AVAILABLE equipment item with audit log (FR-05, US-05)."""
    current_user = await get_authenticated_user(request)
    if current_user is None:
        return _unauthenticated_response(request)
    if current_user["role"] != "ADMIN":
        return _forbidden_response(request, current_user)

    code_raw: object = ""
    name_raw: object = ""
    location_raw: object = ""
    description_raw: object = ""
    try:
        code_raw, name_raw, location_raw, description_raw = await _extract_equipment_form(request)
        created = create_equipment(
            actor_id=int(current_user["id"]),
            code=code_raw,
            name=name_raw,
            location=location_raw,
            description=description_raw,
        )
    except EquipmentAuthError:
        return _unauthenticated_response(request)
    except EquipmentPermissionError:
        return _forbidden_response(request, current_user)
    except EquipmentError as exc:
        return _render_equipment_form(
            request,
            current_user=current_user,
            mode="create",
            action_url="/equipment/new",
            form_values={
                "code": code_raw if isinstance(code_raw, str) else "",
                "name": name_raw if isinstance(name_raw, str) else "",
                "location": location_raw if isinstance(location_raw, str) else "",
                "description": description_raw if isinstance(description_raw, str) else "",
            },
            error=exc.message,
            status_code=exc.status_code,
        )

    return RedirectResponse(url=f"/equipment/{created['id']}", status_code=302)


@router.get("/equipment/{equipment_id}")
async def equipment_detail_page(request: Request, equipment_id: str) -> Response:
    """Render shared equipment detail page with future ACTIVE occupancy count (FR-04, US-04)."""
    current_user = await get_authenticated_user(request)
    if current_user is None:
        return _unauthenticated_response(request)

    try:
        parsed_id = _parse_equipment_id(equipment_id)
        detail = get_equipment_detail(parsed_id)
    except EquipmentNotFoundError as exc:
        return _not_found_response(request, current_user, exc.message)

    return templates.TemplateResponse(
        request=request,
        name="equipment/detail.html",
        context={
            "current_user": current_user,
            "equipment": detail,
        },
        status_code=200,
    )


@router.get("/equipment/{equipment_id}/edit")
async def equipment_edit_page(request: Request, equipment_id: str) -> Response:
    """Render admin form for editing equipment metadata (FR-05, US-05)."""
    current_user = await get_authenticated_user(request)
    if current_user is None:
        return _unauthenticated_response(request)
    if current_user["role"] != "ADMIN":
        return _forbidden_response(request, current_user)

    try:
        parsed_id = _parse_equipment_id(equipment_id)
        detail = get_equipment_detail(parsed_id)
    except EquipmentNotFoundError as exc:
        return _not_found_response(request, current_user, exc.message)

    return _render_equipment_form(
        request,
        current_user=current_user,
        mode="edit",
        action_url=f"/equipment/{detail['id']}/edit",
        form_values={
            "code": detail["code"],
            "name": detail["name"],
            "location": detail["location"],
            "description": detail["description"],
        },
        equipment=detail,
        status_code=200,
    )


@router.post("/equipment/{equipment_id}/edit")
async def equipment_edit_submit(request: Request, equipment_id: str) -> Response:
    """Update equipment metadata atomically without allowing status tampering (FR-05, US-05)."""
    current_user = await get_authenticated_user(request)
    if current_user is None:
        return _unauthenticated_response(request)
    if current_user["role"] != "ADMIN":
        return _forbidden_response(request, current_user)

    try:
        parsed_id = _parse_equipment_id(equipment_id)
    except EquipmentNotFoundError as exc:
        return _not_found_response(request, current_user, exc.message)

    code_raw: object = ""
    name_raw: object = ""
    location_raw: object = ""
    description_raw: object = ""
    try:
        code_raw, name_raw, location_raw, description_raw = await _extract_equipment_form(request)
        updated = update_equipment(
            equipment_id=parsed_id,
            actor_id=int(current_user["id"]),
            code=code_raw,
            name=name_raw,
            location=location_raw,
            description=description_raw,
        )
    except EquipmentAuthError:
        return _unauthenticated_response(request)
    except EquipmentPermissionError:
        return _forbidden_response(request, current_user)
    except EquipmentNotFoundError as exc:
        return _not_found_response(request, current_user, exc.message)
    except EquipmentError as exc:
        try:
            existing = get_equipment_detail(parsed_id)
        except EquipmentNotFoundError as not_found_exc:
            return _not_found_response(request, current_user, not_found_exc.message)
        return _render_equipment_form(
            request,
            current_user=current_user,
            mode="edit",
            action_url=f"/equipment/{parsed_id}/edit",
            form_values={
                "code": code_raw if isinstance(code_raw, str) else "",
                "name": name_raw if isinstance(name_raw, str) else "",
                "location": location_raw if isinstance(location_raw, str) else "",
                "description": description_raw if isinstance(description_raw, str) else "",
            },
            equipment=existing,
            error=exc.message,
            status_code=exc.status_code,
        )

    return RedirectResponse(url=f"/equipment/{updated['id']}", status_code=302)


@router.post("/equipment/{equipment_id}/status")
async def equipment_status_submit(request: Request, equipment_id: str) -> Response:
    """Atomically enable or disable an equipment item via explicit target status (FR-06, US-06)."""
    stripped_id = equipment_id.strip()
    safe_detail_next = f"/equipment/{int(stripped_id)}" if stripped_id.isdigit() and int(stripped_id) > 0 else "/equipment"

    current_user = await get_authenticated_user(request)
    if current_user is None:
        return _unauthenticated_response(request, fallback_next=safe_detail_next)
    if current_user["role"] != "ADMIN":
        return _forbidden_response(request, current_user)

    try:
        parsed_id = _parse_equipment_id(equipment_id)
    except EquipmentNotFoundError as exc:
        return _not_found_response(request, current_user, exc.message)

    try:
        status_raw, reason_raw = await _extract_status_payload(request)
        updated = await run_in_threadpool(
            set_equipment_status,
            equipment_id=parsed_id,
            actor_id=int(current_user["id"]),
            status=status_raw,
            reason=reason_raw,
        )
    except EquipmentAuthError:
        return _unauthenticated_response(request, fallback_next=safe_detail_next)
    except EquipmentPermissionError:
        return _forbidden_response(request, current_user)
    except EquipmentNotFoundError as exc:
        return _not_found_response(request, current_user, exc.message)
    except EquipmentError as exc:
        if _wants_json(request):
            return JSONResponse({"detail": exc.message}, status_code=exc.status_code)
        try:
            existing = await run_in_threadpool(get_equipment_detail, parsed_id)
        except EquipmentNotFoundError as not_found_exc:
            return _not_found_response(request, current_user, not_found_exc.message)
        return templates.TemplateResponse(
            request=request,
            name="equipment/detail.html",
            context={
                "current_user": current_user,
                "equipment": existing,
                "status_error": exc.message,
            },
            status_code=exc.status_code,
        )

    if _wants_json(request):
        return JSONResponse(updated, status_code=200)
    return RedirectResponse(url=f"/equipment/{updated['id']}", status_code=302)
