"""Automated acceptance and security tests for Epic 2 (US-04, US-05, US-06)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.clock import SHANGHAI_TZ, frozen_clock, now_iso
from app.config import SESSION_COOKIE_NAME
from app.db import create_user, read_connection, write_transaction
from app.equipment import (
    EquipmentAuthError,
    EquipmentPermissionError,
    EquipmentValidationError,
    create_equipment,
    set_equipment_status,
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

    fixed_now = datetime(2026, 12, 8, 8, 0, 0, tzinfo=SHANGHAI_TZ)
    with frozen_clock(fixed_now):
        seed_demo(db_path, start_date=date(2026, 12, 8), password="demo-catalog-password")
    with read_connection(db_path) as conn:
        user_id = int(conn.execute("SELECT id FROM users WHERE username = 'user'").fetchone()["id"])

    _login_cookie(client, db_path, user_id)
    resp = client.get("/equipment")
    assert resp.status_code == 200
    assert "DEMO-E001" in resp.text
    assert "DEMO-E030" in resp.text


# ---------------------------------------------------------------------------
# US-06: Admin enable/disable equipment availability (FR-06, RULE-01/04/07/08)
# ---------------------------------------------------------------------------


def test_unauthenticated_and_revoked_equipment_status_posts_are_blocked(
    client: TestClient, db_path: Path
) -> None:
    _, admin_id = _seed_users(db_path)
    eq_id = _insert_equipment(db_path, code="E600", name="未登录保护测试设备")

    html_resp = client.post(
        f"/equipment/{eq_id}/status",
        data={"status": "DISABLED"},
        follow_redirects=False,
    )
    assert html_resp.status_code == 302
    assert html_resp.headers["location"] == f"/login?next=/equipment/{eq_id}"

    bad_id_resp = client.post(
        "/equipment/not-a-number/status",
        data={"status": "DISABLED"},
        follow_redirects=False,
    )
    assert bad_id_resp.status_code == 302
    assert bad_id_resp.headers["location"] == "/login?next=/equipment"

    api_resp = client.post(
        f"/equipment/{eq_id}/status",
        json={"status": "DISABLED"},
        headers={"Accept": "application/json"},
        follow_redirects=False,
    )
    assert api_resp.status_code == 401

    # Revoked admin session_version must also be rejected without modifying status.
    _login_cookie(client, db_path, admin_id)
    with write_transaction(db_path) as conn:
        conn.execute("UPDATE users SET session_version = session_version + 1 WHERE id = ?", (admin_id,))
    revoked_resp = client.post(
        f"/equipment/{eq_id}/status",
        data={"status": "DISABLED"},
        follow_redirects=False,
    )
    assert revoked_resp.status_code == 302
    assert revoked_resp.headers["location"] == f"/login?next=/equipment/{eq_id}"

    with read_connection(db_path) as conn:
        assert conn.execute("SELECT status FROM equipment WHERE id = ?", (eq_id,)).fetchone()["status"] == "AVAILABLE"
        assert conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0] == 0


def test_us06_ac1_ac2_admin_disable_preserves_active_slots_writes_audit_and_shows_warning(
    client: TestClient, db_path: Path
) -> None:
    member_id, admin_id = _seed_users(db_path)
    fixed_now = datetime(2026, 12, 6, 10, 0, 0, tzinfo=SHANGHAI_TZ)

    with frozen_clock(fixed_now):
        eq_id = _insert_equipment(db_path, code="E601", name="透射电子显微镜", location="材料楼 102")
        empty_eq_id = _insert_equipment(db_path, code="E602", name="红外光谱仪", location="化学楼 201")
        with write_transaction(db_path) as conn:
            # Past ACTIVE reservation (not counted in future active, must stay ACTIVE)
            past_res_id = int(
                conn.execute(
                    """
                    INSERT INTO time_slots (equipment_id, user_id, slot_type, status, start_time, end_time, created_at)
                    VALUES (?, ?, 'RESERVATION', 'ACTIVE', ?, ?, ?)
                    """,
                    (eq_id, member_id, "2026-12-06T08:00:00+08:00", "2026-12-06T09:00:00+08:00", now_iso()),
                ).lastrowid
            )
            # Future ACTIVE reservation (counts, MUST stay ACTIVE after disable per RULE-04)
            future_res_id = int(
                conn.execute(
                    """
                    INSERT INTO time_slots (equipment_id, user_id, slot_type, status, start_time, end_time, created_at)
                    VALUES (?, ?, 'RESERVATION', 'ACTIVE', ?, ?, ?)
                    """,
                    (eq_id, member_id, "2026-12-06T14:00:00+08:00", "2026-12-06T15:00:00+08:00", now_iso()),
                ).lastrowid
            )
            # Future ACTIVE maintenance (counts, MUST stay ACTIVE)
            future_maint_id = int(
                conn.execute(
                    """
                    INSERT INTO time_slots (equipment_id, user_id, slot_type, status, start_time, end_time, created_at)
                    VALUES (?, ?, 'MAINTENANCE', 'ACTIVE', ?, ?, ?)
                    """,
                    (eq_id, admin_id, "2026-12-07T09:00:00+08:00", "2026-12-07T11:00:00+08:00", now_iso()),
                ).lastrowid
            )
            # Future CANCELLED reservation (not counted, stays CANCELLED)
            cancelled_res_id = int(
                conn.execute(
                    """
                    INSERT INTO time_slots (equipment_id, user_id, slot_type, status, start_time, end_time, created_at)
                    VALUES (?, ?, 'RESERVATION', 'CANCELLED', ?, ?, ?)
                    """,
                    (eq_id, member_id, "2026-12-06T12:00:00+08:00", "2026-12-06T13:00:00+08:00", now_iso()),
                ).lastrowid
            )

        _login_cookie(client, db_path, admin_id)
        before_detail = client.get(f"/equipment/{eq_id}")
        assert before_detail.status_code == 200
        assert f'action="/equipment/{eq_id}/status"' in before_detail.text
        assert 'value="DISABLED"' in before_detail.text
        assert "停用设备" in before_detail.text

        disable_resp = client.post(
            f"/equipment/{eq_id}/status",
            data={"status": "DISABLED", "reason": "光路漂移待校准"},
            follow_redirects=False,
        )
        assert disable_resp.status_code == 302
        assert disable_resp.headers["location"] == f"/equipment/{eq_id}"

        with read_connection(db_path) as conn:
            eq = conn.execute("SELECT status, updated_at FROM equipment WHERE id = ?", (eq_id,)).fetchone()
            assert eq["status"] == "DISABLED"
            assert eq["updated_at"] == "2026-12-06T10:00:00+08:00"

            # Verify ZERO existing slots were auto-cancelled or modified (RULE-04).
            slots = {
                int(r["id"]): str(r["status"])
                for r in conn.execute("SELECT id, status FROM time_slots WHERE equipment_id = ?", (eq_id,)).fetchall()
            }
            assert slots == {
                past_res_id: "ACTIVE",
                future_res_id: "ACTIVE",
                future_maint_id: "ACTIVE",
                cancelled_res_id: "CANCELLED",
            }

            audits = conn.execute(
                "SELECT * FROM audit_logs WHERE action = 'DISABLE_EQUIPMENT' AND target_id = ?",
                (eq_id,),
            ).fetchall()
            assert len(audits) == 1
            assert audits[0]["actor_id"] == admin_id
            assert audits[0]["target_type"] == "EQUIPMENT"
            assert "光路漂移待校准" in audits[0]["reason"]
            assert "2 条" in audits[0]["reason"]

        # AC2: Detail page displays DISABLED badge, preserved future count alert, hides booking link, offers re-enable.
        after_detail = client.get(f"/equipment/{eq_id}")
        assert after_detail.status_code == 200
        assert "已停用 (DISABLED)" in after_detail.text
        assert "仍保留 <strong>2</strong> 条未来有效占用未被自动取消" in after_detail.text
        assert f"/equipment/{eq_id}/book" not in after_detail.text
        assert 'value="AVAILABLE"' in after_detail.text
        assert "重新启用设备" in after_detail.text

        # AC2 zero-occupancy edge case: DISABLED with 0 future active slots also shows clear status & count notice.
        zero_disable = client.post(
            f"/equipment/{empty_eq_id}/status",
            data={"status": "DISABLED"},
            follow_redirects=False,
        )
        assert zero_disable.status_code == 302
        empty_detail = client.get(f"/equipment/{empty_eq_id}")
        assert empty_detail.status_code == 200
        assert "已停用 (DISABLED)" in empty_detail.text
        assert "当前保留的未来有效占用为 <strong>0</strong> 条" in empty_detail.text


def test_us06_ac3_disabled_blocks_new_booking_and_reenable_keeps_cancelled_history(
    client: TestClient, db_path: Path
) -> None:
    member_id, admin_id = _seed_users(db_path)
    fixed_now = datetime(2026, 12, 6, 10, 0, 0, tzinfo=SHANGHAI_TZ)

    with frozen_clock(fixed_now):
        eq_id = _insert_equipment(db_path, code="E603", name="核磁共振波谱仪", location="分析中心 301")
        with write_transaction(db_path) as conn:
            cancelled_slot_id = int(
                conn.execute(
                    """
                    INSERT INTO time_slots (
                        equipment_id, user_id, slot_type, status, start_time, end_time,
                        purpose, cancel_reason, cancelled_by, cancelled_at, created_at
                    )
                    VALUES (?, ?, 'RESERVATION', 'CANCELLED', ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        eq_id,
                        member_id,
                        "2026-12-06T14:00:00+08:00",
                        "2026-12-06T15:00:00+08:00",
                        "既有已取消预约",
                        "成员主动取消",
                        member_id,
                        "2026-12-06T09:30:00+08:00",
                        "2026-12-06T09:00:00+08:00",
                    ),
                ).lastrowid
            )

        # 1. Admin disables equipment.
        _login_cookie(client, db_path, admin_id)
        assert (
            client.post(
                f"/equipment/{eq_id}/status",
                data={"status": "DISABLED", "reason": "氦气补充"},
                follow_redirects=False,
            ).status_code
            == 302
        )

        # 2. Member attempts to book disabled equipment via real /equipment/{id}/book endpoint -> 409 Conflict.
        _login_cookie(client, db_path, member_id)
        blocked_book = client.post(
            f"/equipment/{eq_id}/book",
            data={
                "start_time": "2026-12-06T16:00",
                "end_time": "2026-12-06T17:00",
                "purpose": "停用期间尝试预约",
            },
            follow_redirects=False,
        )
        assert blocked_book.status_code == 409
        assert "停用" in blocked_book.text

        with read_connection(db_path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM time_slots WHERE equipment_id = ?", (eq_id,)).fetchone()[0] == 1
            assert (
                conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'CREATE_RESERVATION'").fetchone()[0] == 0
            )

        # 3. Admin re-enables equipment -> writes ENABLE_EQUIPMENT audit, does NOT revive CANCELLED slot.
        _login_cookie(client, db_path, admin_id)
        enable_resp = client.post(
            f"/equipment/{eq_id}/status",
            data={"status": "AVAILABLE", "reason": "检修完成恢复开放"},
            follow_redirects=False,
        )
        assert enable_resp.status_code == 302
        assert enable_resp.headers["location"] == f"/equipment/{eq_id}"

        with read_connection(db_path) as conn:
            assert conn.execute("SELECT status FROM equipment WHERE id = ?", (eq_id,)).fetchone()["status"] == "AVAILABLE"
            cancelled_row = conn.execute(
                "SELECT status, cancel_reason FROM time_slots WHERE id = ?",
                (cancelled_slot_id,),
            ).fetchone()
            assert cancelled_row["status"] == "CANCELLED"
            assert cancelled_row["cancel_reason"] == "成员主动取消"

            enable_audits = conn.execute(
                "SELECT * FROM audit_logs WHERE action = 'ENABLE_EQUIPMENT' AND target_id = ?",
                (eq_id,),
            ).fetchall()
            assert len(enable_audits) == 1
            assert enable_audits[0]["actor_id"] == admin_id
            assert "检修完成恢复开放" in enable_audits[0]["reason"]

        # 4. Member can now create a new reservation (even reusing the previously CANCELLED window).
        _login_cookie(client, db_path, member_id)
        ok_book = client.post(
            f"/equipment/{eq_id}/book",
            data={
                "start_time": "2026-12-06T14:00",
                "end_time": "2026-12-06T15:00",
                "purpose": "设备恢复后正常预约",
            },
            follow_redirects=False,
        )
        assert ok_book.status_code == 200
        with read_connection(db_path) as conn:
            active_count = conn.execute(
                "SELECT COUNT(*) FROM time_slots WHERE equipment_id = ? AND status = 'ACTIVE'",
                (eq_id,),
            ).fetchone()[0]
            assert active_count == 1
            assert (
                conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'CREATE_RESERVATION'").fetchone()[0] == 1
            )


def test_us06_ac4_member_cannot_toggle_status_or_forge_admin_role(client: TestClient, db_path: Path) -> None:
    member_id, admin_id = _seed_users(db_path)
    eq_id = _insert_equipment(db_path, code="E604", name="原子力显微镜")

    _login_cookie(client, db_path, member_id)
    detail_resp = client.get(f"/equipment/{eq_id}")
    assert detail_resp.status_code == 200
    assert f"/equipment/{eq_id}/status" not in detail_resp.text
    assert "管理员设备启停控制" not in detail_resp.text

    form_resp = client.post(
        f"/equipment/{eq_id}/status",
        params={"role": "ADMIN"},
        data={"status": "DISABLED", "role": "ADMIN"},
        follow_redirects=False,
    )
    assert form_resp.status_code == 403

    json_resp = client.post(
        f"/equipment/{eq_id}/status",
        json={"status": "DISABLED", "role": "ADMIN"},
        headers={"Accept": "application/json"},
        follow_redirects=False,
    )
    assert json_resp.status_code == 403

    with read_connection(db_path) as conn:
        assert conn.execute("SELECT status FROM equipment WHERE id = ?", (eq_id,)).fetchone()["status"] == "AVAILABLE"
        assert conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0] == 0

    # Service-layer double guard enforces ADMIN role and active user check directly.
    with pytest.raises(EquipmentPermissionError):
        set_equipment_status(equipment_id=eq_id, actor_id=member_id, status="DISABLED", db_path=db_path)

    with write_transaction(db_path) as conn:
        conn.execute("UPDATE users SET is_active = 0 WHERE id = ?", (admin_id,))
    with pytest.raises(EquipmentAuthError):
        set_equipment_status(equipment_id=eq_id, actor_id=admin_id, status="DISABLED", db_path=db_path)


def test_us06_idempotent_status_avoids_duplicate_audit_and_validates_bad_inputs(
    client: TestClient, db_path: Path
) -> None:
    _, admin_id = _seed_users(db_path)
    t1 = datetime(2026, 12, 6, 10, 0, 0, tzinfo=SHANGHAI_TZ)
    t2 = datetime(2026, 12, 6, 10, 15, 0, tzinfo=SHANGHAI_TZ)

    with frozen_clock(t1):
        eq_id = _insert_equipment(db_path, code="E605", name="拉曼光谱仪")
        _login_cookie(client, db_path, admin_id)

        first = client.post(
            f"/equipment/{eq_id}/status",
            json={"status": "disabled", "reason": "激光器维护"},
            headers={"Accept": "application/json"},
            follow_redirects=False,
        )
        assert first.status_code == 200
        first_body = first.json()
        assert first_body["status"] == "DISABLED"
        assert first_body["changed"] is True
        assert isinstance(first_body["audit_id"], int)
        original_updated_at = first_body["updated_at"]

    with frozen_clock(t2):
        # Repeating DISABLED must be idempotent: no flip-back, no updated_at churn, no second audit row.
        second = client.post(
            f"/equipment/{eq_id}/status",
            json={"status": "DISABLED", "reason": "重复点击"},
            headers={"Accept": "application/json"},
            follow_redirects=False,
        )
        assert second.status_code == 200
        second_body = second.json()
        assert second_body["status"] == "DISABLED"
        assert second_body["changed"] is False
        assert second_body["audit_id"] is None
        assert second_body["updated_at"] == original_updated_at

        # Repeated HTML form POST also redirects cleanly without creating duplicate audits.
        third_html = client.post(
            f"/equipment/{eq_id}/status",
            data={"status": "DISABLED"},
            follow_redirects=False,
        )
        assert third_html.status_code == 302
        assert third_html.headers["location"] == f"/equipment/{eq_id}"

        # Invalid status values (including blind toggle), duplicate keys, and missing IDs are rejected cleanly.
        for bad_status in ("", "TOGGLE", "MAINTENANCE"):
            bad_resp = client.post(
                f"/equipment/{eq_id}/status",
                data={"status": bad_status},
                follow_redirects=False,
            )
            assert bad_resp.status_code == 400
            assert "目标状态无效" in bad_resp.text

        dup_key_resp = client.post(
            f"/equipment/{eq_id}/status",
            content="status=DISABLED&status=AVAILABLE",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            follow_redirects=False,
        )
        assert dup_key_resp.status_code == 400
        assert "不允许重复提交多个值" in dup_key_resp.text

        bad_json_resp = client.post(
            f"/equipment/{eq_id}/status",
            content="{not-json",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            follow_redirects=False,
        )
        assert bad_json_resp.status_code == 400

        assert client.post("/equipment/9999/status", data={"status": "DISABLED"}).status_code == 404
        assert client.post("/equipment/abc/status", data={"status": "DISABLED"}).status_code == 404

    with read_connection(db_path) as conn:
        assert conn.execute("SELECT status FROM equipment WHERE id = ?", (eq_id,)).fetchone()["status"] == "DISABLED"
        assert conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0] == 1


def test_us06_status_and_audit_rollback_atomically_when_audit_write_fails(
    db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.equipment.service as eq_service

    _, admin_id = _seed_users(db_path)
    eq_id = _insert_equipment(db_path, code="E606", name="原子回滚验证设备")

    def _boom(*args: object, **kwargs: object) -> int:
        raise RuntimeError("simulated audit write failure")

    monkeypatch.setattr(eq_service, "record_audit", _boom)

    with pytest.raises(RuntimeError, match="simulated audit write failure"):
        set_equipment_status(equipment_id=eq_id, actor_id=admin_id, status="DISABLED", db_path=db_path)

    with read_connection(db_path) as conn:
        assert conn.execute("SELECT status FROM equipment WHERE id = ?", (eq_id,)).fetchone()["status"] == "AVAILABLE"
        assert conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0] == 0
