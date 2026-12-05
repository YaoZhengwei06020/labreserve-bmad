"""US-01 login, logout, session revocation, and safe redirect tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app.auth.router import LOGIN_ERROR
from app.auth.service import resolve_session_user
from app.config import SESSION_COOKIE_NAME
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
