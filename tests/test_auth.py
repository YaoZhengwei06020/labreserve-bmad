"""US-01 login, logout, session revocation, and safe redirect tests."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from typing import Annotated, Any

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
import pytest
from app.auth.deps import require_admin, require_user
from app.auth.router import LOGIN_ERROR
from app.auth.service import resolve_session_user
from app.config import SESSION_COOKIE_NAME
from app.clock import now_iso
from app.db import create_user, read_connection, write_transaction
from app.security import unsign_session

PASSWORD = "LabPass#2026"


@pytest.fixture()
def member(db_path: Path) -> dict[str, Any]:
    with write_transaction(db_path) as conn:
        user_id = create_user(
            conn,
            username="member1",
            display_name="成员一",
            password=PASSWORD,
            role="MEMBER",
        )
    return {"id": user_id, "username": "member1", "password": PASSWORD}


@pytest.fixture()
def disabled_user(db_path: Path) -> dict[str, Any]:
    with write_transaction(db_path) as conn:
        user_id = create_user(
            conn,
            username="disabled1",
            display_name="停用成员",
            password=PASSWORD,
            role="MEMBER",
            is_active=0,
        )
    return {"id": user_id, "username": "disabled1", "password": PASSWORD}


@pytest.fixture()
def admin_user(db_path: Path) -> dict[str, Any]:
    with write_transaction(db_path) as conn:
        user_id = create_user(
            conn,
            username="admin1",
            display_name="设备管理员",
            password=PASSWORD,
            role="ADMIN",
        )
    return {"id": user_id, "username": "admin1", "password": PASSWORD}


@pytest.fixture()
def protected_test_app() -> FastAPI:
    test_app = FastAPI()

    @test_app.get("/protected-page")
    def protected_page(
        user: Annotated[dict[str, Any], Depends(require_user)],
    ) -> dict[str, Any]:
        return user

    @test_app.get("/api/protected")
    def protected_api(
        user: Annotated[dict[str, Any], Depends(require_user)],
    ) -> dict[str, Any]:
        return user

    @test_app.post("/admin/protected")
    def admin_action(
        user: Annotated[dict[str, Any], Depends(require_admin)],
    ) -> dict[str, Any]:
        with write_transaction() as conn:
            conn.execute(
                """
                INSERT INTO equipment (code, name, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                ("DEPS-001", "权限测试设备", now_iso(), now_iso()),
            )
        return {"actor": user["username"]}

    return test_app


def login(client: TestClient, username: str, password: str, *, next_url: str | None = None):
    data = {"username": username, "password": password}
    if next_url is not None:
        data["next"] = next_url
    return client.post("/login", data=data, follow_redirects=False)


def test_login_page_renders_local_ssr_form(client: TestClient) -> None:
    response = client.get("/login")

    assert response.status_code == 200
    assert 'action="/login"' in response.text
    assert "/static/style.css" in response.text
    assert "cdn." not in response.text.lower()


def test_valid_login_sets_secure_session_cookie_and_redirects(
    client: TestClient, member: dict[str, Any]
) -> None:
    response = login(client, member["username"], member["password"])

    assert response.status_code == 302
    assert response.headers["location"] == "/equipment"
    set_cookie = response.headers["set-cookie"].lower()
    assert SESSION_COOKIE_NAME in set_cookie
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie

    token = client.cookies.get(SESSION_COOKIE_NAME)
    payload = unsign_session(token or "")
    assert payload is not None
    assert payload.user_id == member["id"]
    assert payload.session_version == 0
    assert resolve_session_user(token) is not None


@pytest.mark.parametrize(
    ("username", "password", "next_url"),
    [
        ("https://evil.example/", "wrong", "https://outside.invalid/"),
        ("//evil.example/", "wrong", "//outside.invalid/"),
    ],
)
def test_invalid_credentials_use_uniform_error_without_cookie(
    client: TestClient,
    member: dict[str, Any],
    username: str,
    password: str,
    next_url: str,
) -> None:
    response = login(client, username, password, next_url=next_url)

    assert response.status_code == 200
    assert LOGIN_ERROR in response.text
    assert "set-cookie" not in response.headers
    assert password not in response.text


def test_unknown_wrong_password_and_disabled_share_same_login_error(
    client: TestClient,
    member: dict[str, Any],
    disabled_user: dict[str, Any],
) -> None:
    cases = [
        ("missing-user", PASSWORD),
        (member["username"], "wrong-password"),
        (disabled_user["username"], disabled_user["password"]),
    ]

    for username, password in cases:
        response = login(client, username, password)
        assert response.status_code == 200
        assert LOGIN_ERROR in response.text
        assert "set-cookie" not in response.headers


@pytest.mark.parametrize(
    "next_url",
    [
        "https://outside.invalid/",
        "//outside.invalid/",
        "javascript:alert(1)",
        "/\\outside.invalid/",
    ],
)
def test_external_next_is_rejected(
    client: TestClient, member: dict[str, Any], next_url: str
) -> None:
    response = login(
        client,
        member["username"],
        member["password"],
        next_url=next_url,
    )

    assert response.status_code == 302
    assert response.headers["location"] == "/equipment"


def test_safe_internal_next_is_preserved(
    client: TestClient, member: dict[str, Any]
) -> None:
    response = login(
        client,
        member["username"],
        member["password"],
        next_url="/equipment/42?tab=schedule",
    )

    assert response.status_code == 302
    assert response.headers["location"] == "/equipment/42?tab=schedule"


def test_logout_revokes_session_version_and_rejects_replayed_cookie(
    client: TestClient,
    member: dict[str, Any],
) -> None:
    valid_login = login(client, member["username"], member["password"])
    assert valid_login.status_code == 302
    old_token = client.cookies.get(SESSION_COOKIE_NAME)
    assert old_token is not None

    response = client.post("/logout", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/login"
    assert "set-cookie" in response.headers
    assert SESSION_COOKIE_NAME not in client.cookies

    old_payload = unsign_session(old_token)
    assert old_payload is not None
    assert old_payload.session_version == 0
    assert resolve_session_user(old_token) is None

    with read_connection() as conn:
        row = conn.execute(
            "SELECT session_version FROM users WHERE id = ?", (member["id"],)
        ).fetchone()
    assert row is not None
    assert row["session_version"] == 1

    client.cookies.set(SESSION_COOKIE_NAME, old_token)
    replay_response = client.get("/login", follow_redirects=False)
    assert replay_response.status_code == 200


def test_get_logout_is_not_allowed(client: TestClient) -> None:
    response = client.get("/logout", follow_redirects=False)

    assert response.status_code == 405


def test_unauthenticated_page_redirects_and_api_returns_401(
    protected_test_app: FastAPI,
) -> None:
    with TestClient(protected_test_app) as protected_client:
        page_response = protected_client.get(
            "/protected-page?tab=active",
            follow_redirects=False,
        )
        api_response = protected_client.get("/api/protected")
        json_page_response = protected_client.get(
            "/protected-page",
            headers={"Accept": "application/json"},
        )

    assert page_response.status_code == 302
    location = page_response.headers["location"]
    assert location.startswith("/login?next=")
    redirected_next = parse_qs(urlsplit(location).query)["next"][0]
    assert redirected_next == "/protected-page?tab=active"
    assert api_response.status_code == 401
    assert json_page_response.status_code == 401


def test_member_can_access_user_page_but_not_admin_endpoint(
    client: TestClient,
    member: dict[str, Any],
    protected_test_app: FastAPI,
) -> None:
    assert login(client, member["username"], member["password"]).status_code == 302
    token = client.cookies.get(SESSION_COOKIE_NAME)
    assert token is not None

    with TestClient(protected_test_app) as protected_client:
        protected_client.cookies.set(SESSION_COOKIE_NAME, token)
        user_response = protected_client.get("/protected-page")
        admin_response = protected_client.post(
            "/admin/protected?role=ADMIN",
            data={"role": "ADMIN"},
        )

    assert user_response.status_code == 200
    assert user_response.json()["role"] == "MEMBER"
    assert admin_response.status_code == 403
    with read_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM equipment").fetchone()[0] == 0


def test_admin_role_comes_from_database(
    client: TestClient,
    admin_user: dict[str, Any],
    protected_test_app: FastAPI,
) -> None:
    assert login(client, admin_user["username"], admin_user["password"]).status_code == 302
    token = client.cookies.get(SESSION_COOKIE_NAME)
    assert token is not None

    with TestClient(protected_test_app) as protected_client:
        protected_client.cookies.set(SESSION_COOKIE_NAME, token)
        response = protected_client.post("/admin/protected")

    assert response.status_code == 200
    assert response.json() == {"actor": "admin1"}
    with read_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM equipment").fetchone()[0] == 1


def test_disabled_user_cookie_is_rejected_immediately(
    client: TestClient,
    member: dict[str, Any],
    protected_test_app: FastAPI,
) -> None:
    assert login(client, member["username"], member["password"]).status_code == 302
    token = client.cookies.get(SESSION_COOKIE_NAME)
    assert token is not None

    with write_transaction() as conn:
        conn.execute("UPDATE users SET is_active = 0 WHERE id = ?", (member["id"],))

    with TestClient(protected_test_app) as protected_client:
        protected_client.cookies.set(SESSION_COOKIE_NAME, token)
        page_response = protected_client.get(
            "/protected-page",
            follow_redirects=False,
        )
        api_response = protected_client.get("/api/protected")

    assert page_response.status_code == 302
    assert api_response.status_code == 401


def test_stale_session_version_is_rejected(
    client: TestClient,
    member: dict[str, Any],
    protected_test_app: FastAPI,
) -> None:
    assert login(client, member["username"], member["password"]).status_code == 302
    token = client.cookies.get(SESSION_COOKIE_NAME)
    assert token is not None

    with write_transaction() as conn:
        conn.execute(
            "UPDATE users SET session_version = session_version + 1 WHERE id = ?",
            (member["id"],),
        )

    with TestClient(protected_test_app) as protected_client:
        protected_client.cookies.set(SESSION_COOKIE_NAME, token)
        response = protected_client.get("/protected-page", follow_redirects=False)

    assert response.status_code == 302
