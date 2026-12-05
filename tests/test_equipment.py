"""Automated acceptance and security tests for Epic 2 Sprint 1 (US-04, US-05)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.clock import SHANGHAI_TZ, frozen_clock, now_iso
from app.config import SESSION_COOKIE_NAME
from app.db import create_user, read_connection, write_transaction
from app.equipment import (
    EquipmentPermissionError,
    EquipmentValidationError,
    create_equipment,
    update_equipment,
)
from app.security import sign_session


def _seed_users(db_path: Path) -> tuple[int, int]:
    with write_transaction(db_path) as conn:
        member_id = create_user(
            conn,
            username="member1",
            display_name="张同学",
            password="MemberPass#2026",
            role="MEMBER",
        )
        admin_id = create_user(
            conn,
            username="admin1",
            display_name="王老师",
            password="AdminPass#2026",
            role="ADMIN",
        )
    return member_id, admin_id


def _login_cookie(client: TestClient, db_path: Path, user_id: int) -> None:
    with read_connection(db_path) as conn:
        row = conn.execute("SELECT session_version FROM users WHERE id = ?", (user_id,)).fetchone()
    assert row is not None
    client.cookies.set(SESSION_COOKIE_NAME, sign_session(user_id, int(row["session_version"])))


def _insert_equipment(
    db_path: Path,
    *,
    code: str,
    name: str,
    location: str = "",
    description: str = "",
    status: str = "AVAILABLE",
) -> int:
    ts = now_iso()
    with write_transaction(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO equipment (code, name, location, description, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (code, name, location, description, status, ts, ts),
        )
        return int(cursor.lastrowid)


# ---------------------------------------------------------------------------
# US-04: Equipment list, filtering, empty state, and detail page (FR-04)
# ---------------------------------------------------------------------------


def test_unauthenticated_equipment_routes_redirect_to_login_or_return_401(client: TestClient) -> None:
    for path in ("/equipment", "/equipment/1", "/equipment/not-a-number", "/equipment/new", "/equipment/1/edit"):
        resp = client.get(path, follow_redirects=False)
        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login?next=")

    api_resp = client.get("/equipment", headers={"Accept": "application/json"}, follow_redirects=False)
    assert api_resp.status_code == 401


def test_revoked_session_version_cannot_access_equipment_pages(client: TestClient, db_path: Path) -> None:
    member_id, _ = _seed_users(db_path)
    _login_cookie(client, db_path, member_id)
    assert client.get("/equipment").status_code == 200

    with write_transaction(db_path) as conn:
        conn.execute("UPDATE users SET session_version = session_version + 1 WHERE id = ?", (member_id,))

    resp = client.get("/equipment", follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["location"].startswith("/login?next=")


def test_equipment_list_empty_state_for_member_and_admin(client: TestClient, db_path: Path) -> None:
    member_id, admin_id = _seed_users(db_path)

    _login_cookie(client, db_path, member_id)
    resp = client.get("/equipment")
    assert resp.status_code == 200
    assert "尚未登记任何共享设备" in resp.text
    assert "/equipment/new" not in resp.text

    _login_cookie(client, db_path, admin_id)
    admin_resp = client.get("/equipment")
    assert admin_resp.status_code == 200
    assert "/equipment/new" in admin_resp.text


def test_equipment_list_displays_all_and_filters_by_status_and_keyword(client: TestClient, db_path: Path) -> None:
    member_id, _ = _seed_users(db_path)
    _insert_equipment(db_path, code="E001", name="荧光显微镜", location="光学区 301", status="AVAILABLE")
    _insert_equipment(db_path, code="E002", name="高速冷冻离心机", location="生化区 205", status="DISABLED")
    _insert_equipment(db_path, code="E003", name="紫外分光光度计", location="光学区 302", status="AVAILABLE")

    _login_cookie(client, db_path, member_id)

    all_resp = client.get("/equipment")
    assert all_resp.status_code == 200
    for token in ("E001", "荧光显微镜", "光学区 301", "E002", "高速冷冻离心机", "已停用", "E003"):
        assert token in all_resp.text

    avail_resp = client.get("/equipment", params={"status": "AVAILABLE"})
    assert avail_resp.status_code == 200
    assert "E001" in avail_resp.text and "E003" in avail_resp.text
    assert "E002" not in avail_resp.text

    disabled_resp = client.get("/equipment", params={"status": "DISABLED"})
    assert disabled_resp.status_code == 200
    assert "E002" in disabled_resp.text
    assert "E001" not in disabled_resp.text

    q_resp = client.get("/equipment", params={"q": "E001"})
    assert q_resp.status_code == 200
    assert "E001" in q_resp.text
    assert "E002" not in q_resp.text and "E003" not in q_resp.text

    combo_resp = client.get("/equipment", params={"status": "AVAILABLE", "q": "光学区"})
    assert combo_resp.status_code == 200
    assert "E001" in combo_resp.text and "E003" in combo_resp.text
    assert "E002" not in combo_resp.text

    # Wildcard characters in search query must be escaped and not match everything.
    wildcard_resp = client.get("/equipment", params={"q": "%"})
    assert wildcard_resp.status_code == 200
    assert "未找到符合当前筛选条件" in wildcard_resp.text


def test_equipment_detail_shows_future_active_occupancy_counts_and_links(
    client: TestClient, db_path: Path
) -> None:
    member_id, admin_id = _seed_users(db_path)
    fixed_now = datetime(2026, 12, 6, 10, 0, 0, tzinfo=SHANGHAI_TZ)

    with frozen_clock(fixed_now):
        eq_id = _insert_equipment(
            db_path,
            code="E010",
            name="共聚焦显微镜",
            location="科研楼 401",
            description="高分辨三维荧光成像，使用前须完成安全培训。",
            status="AVAILABLE",
        )
        with write_transaction(db_path) as conn:
            # 1 past ACTIVE reservation (should NOT count)
            conn.execute(
                """
                INSERT INTO time_slots (equipment_id, user_id, slot_type, status, start_time, end_time, created_at)
                VALUES (?, ?, 'RESERVATION', 'ACTIVE', ?, ?, ?)
                """,
                (eq_id, member_id, "2026-12-06T08:00:00+08:00", "2026-12-06T09:00:00+08:00", now_iso()),
            )
            # 1 future CANCELLED reservation (should NOT count)
            conn.execute(
                """
                INSERT INTO time_slots (equipment_id, user_id, slot_type, status, start_time, end_time, created_at)
                VALUES (?, ?, 'RESERVATION', 'CANCELLED', ?, ?, ?)
                """,
                (eq_id, member_id, "2026-12-06T12:00:00+08:00", "2026-12-06T13:00:00+08:00", now_iso()),
            )
            # 1 future ACTIVE reservation (counts)
            conn.execute(
                """
                INSERT INTO time_slots (equipment_id, user_id, slot_type, status, start_time, end_time, created_at)
                VALUES (?, ?, 'RESERVATION', 'ACTIVE', ?, ?, ?)
                """,
                (eq_id, member_id, "2026-12-06T14:00:00+08:00", "2026-12-06T15:00:00+08:00", now_iso()),
            )
            # 1 future ACTIVE maintenance (counts)
            conn.execute(
                """
                INSERT INTO time_slots (equipment_id, user_id, slot_type, status, start_time, end_time, created_at)
                VALUES (?, ?, 'MAINTENANCE', 'ACTIVE', ?, ?, ?)
                """,
                (eq_id, admin_id, "2026-12-07T09:00:00+08:00", "2026-12-07T11:00:00+08:00", now_iso()),
            )

        _login_cookie(client, db_path, member_id)
        resp = client.get(f"/equipment/{eq_id}")
        assert resp.status_code == 200
        assert "E010" in resp.text
        assert "共聚焦显微镜" in resp.text
        assert "科研楼 401" in resp.text
        assert "高分辨三维荧光成像" in resp.text
        assert "<strong>2</strong> 条" in resp.text
        assert "成员预约 1 条 / 维护窗口 1 条" in resp.text
        assert f"/equipment/{eq_id}/schedule" in resp.text
        assert f"/equipment/{eq_id}/book" in resp.text
        assert f"/equipment/{eq_id}/edit" not in resp.text

        # Missing or invalid IDs return 404 cleanly.
        assert client.get("/equipment/9999").status_code == 404
        assert client.get("/equipment/not-an-int").status_code == 404
        assert client.get("/equipment/0").status_code == 404


# ---------------------------------------------------------------------------
# US-05: Admin create and edit equipment with audit & anti-bypass guards (FR-05)
# ---------------------------------------------------------------------------


def test_admin_can_create_equipment_with_same_tx_audit(client: TestClient, db_path: Path) -> None:
    _, admin_id = _seed_users(db_path)
    _login_cookie(client, db_path, admin_id)

    form_page = client.get("/equipment/new")
    assert form_page.status_code == 200
    assert "新增共享设备" in form_page.text

    resp = client.post(
        "/equipment/new",
        data={
            "code": "  E101  ",
            "name": "  激光共聚焦扫描仪  ",
            "location": "  光学楼 502  ",
            "description": "  支持多通道荧光扫描  ",
            "status": "DISABLED",  # Must be ignored; new equipment always starts AVAILABLE.
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.headers["location"].startswith("/equipment/")

    with read_connection(db_path) as conn:
        eq = conn.execute("SELECT * FROM equipment WHERE code = 'E101'").fetchone()
        assert eq is not None
        assert eq["name"] == "激光共聚焦扫描仪"
        assert eq["location"] == "光学楼 502"
        assert eq["description"] == "支持多通道荧光扫描"
        assert eq["status"] == "AVAILABLE"
        assert resp.headers["location"] == f"/equipment/{eq['id']}"

        audit = conn.execute(
            "SELECT * FROM audit_logs WHERE action = 'CREATE_EQUIPMENT' AND target_id = ?",
            (eq["id"],),
        ).fetchone()
        assert audit is not None
        assert audit["actor_id"] == admin_id
        assert audit["target_type"] == "EQUIPMENT"
        assert "E101" in audit["reason"]


@pytest.mark.parametrize(
    "payload,expected_hint",
    [
        ({"code": "   ", "name": "光谱仪"}, "设备编号不能为空"),
        ({"code": "E201", "name": "   "}, "设备名称不能为空"),
        ({"code": "E-DUP", "name": "重复编号设备"}, "已存在"),
    ],
)
def test_create_equipment_validation_and_duplicate_code_return_400_without_db_writes(
    client: TestClient,
    db_path: Path,
    payload: dict[str, str],
    expected_hint: str,
) -> None:
    _, admin_id = _seed_users(db_path)
    _insert_equipment(db_path, code="E-DUP", name="既有设备")
    _login_cookie(client, db_path, admin_id)

    resp = client.post("/equipment/new", data=payload, follow_redirects=False)
    assert resp.status_code == 400
    assert expected_hint in resp.text

    with read_connection(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM equipment").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0] == 0


def test_admin_edit_updates_metadata_with_audit_and_cannot_bypass_status(
    client: TestClient, db_path: Path
) -> None:
    _, admin_id = _seed_users(db_path)
    eq_id = _insert_equipment(
        db_path,
        code="E301",
        name="旧名称",
        location="旧位置",
        description="旧说明",
        status="AVAILABLE",
    )
    _insert_equipment(db_path, code="E302", name="另一台设备", status="DISABLED")
    _login_cookie(client, db_path, admin_id)

    edit_page = client.get(f"/equipment/{eq_id}/edit")
    assert edit_page.status_code == 200
    assert "旧名称" in edit_page.text
    assert 'name="status"' not in edit_page.text

    # Attempt to inject status=DISABLED through edit POST must NOT alter status (US-05 AC3).
    resp = client.post(
        f"/equipment/{eq_id}/edit",
        data={
            "code": "E301-REV",
            "name": "更新后显微镜",
            "location": "新实验楼 108",
            "description": "已校准镜头",
            "status": "DISABLED",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.headers["location"] == f"/equipment/{eq_id}"

    with read_connection(db_path) as conn:
        eq = conn.execute("SELECT * FROM equipment WHERE id = ?", (eq_id,)).fetchone()
        assert eq["code"] == "E301-REV"
        assert eq["name"] == "更新后显微镜"
        assert eq["location"] == "新实验楼 108"
        assert eq["description"] == "已校准镜头"
        assert eq["status"] == "AVAILABLE"

        audits = conn.execute(
            "SELECT * FROM audit_logs WHERE action = 'UPDATE_EQUIPMENT' AND target_id = ?",
            (eq_id,),
        ).fetchall()
        assert len(audits) == 1
        assert audits[0]["actor_id"] == admin_id

    # Duplicate code against another equipment item returns 400 and leaves record unchanged.
    dup_resp = client.post(
        f"/equipment/{eq_id}/edit",
        data={"code": "E302", "name": "企图冲突"},
        follow_redirects=False,
    )
    assert dup_resp.status_code == 400
    assert "已被其他设备使用" in dup_resp.text
    with read_connection(db_path) as conn:
        eq_after = conn.execute("SELECT code, name FROM equipment WHERE id = ?", (eq_id,)).fetchone()
        assert eq_after["code"] == "E301-REV" and eq_after["name"] == "更新后显微镜"
        assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'UPDATE_EQUIPMENT'").fetchone()[0] == 1


def test_member_cannot_access_or_forge_admin_equipment_writes(client: TestClient, db_path: Path) -> None:
    member_id, _ = _seed_users(db_path)
    eq_id = _insert_equipment(db_path, code="E401", name="超净工作台")
    _login_cookie(client, db_path, member_id)

    assert client.get("/equipment/new").status_code == 403
    assert (
        client.post(
            "/equipment/new",
            data={"code": "E402", "name": "越权新增", "role": "ADMIN"},
            follow_redirects=False,
        ).status_code
        == 403
    )
    assert client.get(f"/equipment/{eq_id}/edit").status_code == 403
    assert (
        client.post(
            f"/equipment/{eq_id}/edit",
            params={"role": "ADMIN"},
            data={"code": "E401", "name": "越权篡改", "role": "ADMIN"},
            follow_redirects=False,
        ).status_code
        == 403
    )

    with read_connection(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM equipment").fetchone()[0] == 1
        assert conn.execute("SELECT name FROM equipment WHERE id = ?", (eq_id,)).fetchone()["name"] == "超净工作台"
        assert conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0] == 0

    # Service-layer double guard also enforces ADMIN role directly.
    with pytest.raises(EquipmentPermissionError):
        create_equipment(actor_id=member_id, code="E403", name="直调服务越权", db_path=db_path)
    with pytest.raises(EquipmentPermissionError):
        update_equipment(equipment_id=eq_id, actor_id=member_id, code="E401", name="直调修改", db_path=db_path)
    with pytest.raises(EquipmentValidationError):
        create_equipment(actor_id=member_id, code="", name="", db_path=db_path)


def test_edit_missing_equipment_returns_404_and_duplicate_form_keys_return_400(
    client: TestClient, db_path: Path
) -> None:
    _, admin_id = _seed_users(db_path)
    _login_cookie(client, db_path, admin_id)

    assert client.get("/equipment/9999/edit").status_code == 404
    assert (
        client.post(
            "/equipment/9999/edit",
            data={"code": "E999", "name": "不存在设备"},
            follow_redirects=False,
        ).status_code
        == 404
    )

    dup_key_resp = client.post(
        "/equipment/new",
        content="code=E501&code=E502&name=Test",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )
    assert dup_key_resp.status_code == 400
    assert "不允许重复提交多个值" in dup_key_resp.text


def test_equipment_catalog_compatible_with_seed_demo_dataset(client: TestClient, db_path: Path) -> None:
    from datetime import date
    from scripts.seed_demo import seed_demo

    seed_demo(db_path, start_date=date(2026, 12, 8), password="demo-catalog-password")
    with read_connection(db_path) as conn:
        user_id = int(conn.execute("SELECT id FROM users WHERE username = 'user'").fetchone()["id"])

    _login_cookie(client, db_path, user_id)
    resp = client.get("/equipment")
    assert resp.status_code == 200
    assert "DEMO-E001" in resp.text
    assert "DEMO-E030" in resp.text
