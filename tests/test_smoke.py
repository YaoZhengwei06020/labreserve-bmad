"""Baseline smoke tests for process health and root index redirect."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import SESSION_COOKIE_NAME
from app.db import create_user, write_transaction
from app.main import app
from app.security import sign_session


def test_health_endpoint_returns_ok() -> None:
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "labreserve"}


def test_root_redirects_unauthenticated_to_login(client: TestClient) -> None:
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"] == "/login"


def test_root_redirects_authenticated_to_equipment(client: TestClient, db_path: Path) -> None:
    with write_transaction(db_path) as conn:
        user_id = create_user(
            conn,
            username="root-member",
            display_name="首页测试成员",
            password="RootPass#2026",
            role="MEMBER",
        )
    client.cookies.set(SESSION_COOKIE_NAME, sign_session(user_id, 0))
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"] == "/equipment"
