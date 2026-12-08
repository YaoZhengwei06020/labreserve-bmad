"""个人预约、维护时段和管理员治理的验收及事务回归。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier

from fastapi.testclient import TestClient
import pytest

from app.clock import SHANGHAI_TZ, format_iso, frozen_clock
from app.config import SESSION_COOKIE_NAME
from app.db import create_user, init_db, read_connection, record_audit, write_transaction
from app.main import app
from app.security import sign_session

NOW = datetime(2026, 12, 8, 9, tzinfo=SHANGHAI_TZ)
START = NOW + timedelta(hours=1)
END = START + timedelta(hours=1)
AS_JSON = {"Accept": "application/json"}


@pytest.fixture
def lab(db_path):
    with write_transaction(db_path) as conn:
        owner = create_user(conn, username="owner", display_name="预约人", password="TestPassword")
        other = create_user(conn, username="other", display_name="另一成员", password="TestPassword")
        admin = create_user(
            conn, username="admin", display_name="管理员", password="TestPassword", role="ADMIN"
        )
        cursor = conn.execute(
            "INSERT INTO equipment (code, name, created_at, updated_at) VALUES ('US10-E01', ?, ?, ?)",
            ("测试显微镜", format_iso(NOW), format_iso(NOW)),
        )
        return owner, other, admin, int(cursor.lastrowid)


def _login(client, user_id):
    client.cookies.set(SESSION_COOKIE_NAME, sign_session(user_id, 0))


def _insert_slot(
    db_path, user_id, equipment_id, start, *,
    slot_type="RESERVATION", cancelled=False, cancel_reason="已记录的取消原因",
):
    ts = format_iso(NOW)
    with write_transaction(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO time_slots (
                user_id, equipment_id, slot_type, status, start_time, end_time,
                created_at, cancel_reason, cancelled_by, cancelled_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id, equipment_id, slot_type, "CANCELLED" if cancelled else "ACTIVE",
                format_iso(start), format_iso(start + timedelta(hours=1)), ts,
                cancel_reason if cancelled else None, user_id if cancelled else None,
                ts if cancelled else None,
            ),
        )
        return int(cursor.lastrowid)


def _cancel_state(db_path, slot_id):
    with read_connection(db_path) as conn:
        row = conn.execute(
            "SELECT status, cancelled_at, cancelled_by, cancel_reason FROM time_slots WHERE id = ?",
            (slot_id,),
        ).fetchone()
        audit = conn.execute(
            """
            SELECT actor_id, action, reason FROM audit_logs
            WHERE target_type = 'TIME_SLOT' AND target_id = ?
              AND action IN ('CANCEL_RESERVATION', 'ADMIN_CANCEL_RESERVATION')
            ORDER BY id
            """,
            (slot_id,),
        ).fetchall()
    return tuple(row), [tuple(item) for item in audit]


def test_my_bookings_only_shows_own_reservations_in_descending_order(client, db_path, lab):
    owner, other, _, equipment = lab
    earlier = _insert_slot(db_path, owner, equipment, START, cancelled=True)
    later = _insert_slot(db_path, owner, equipment, START + timedelta(hours=1))
    unrelated = _insert_slot(
        db_path, other, equipment, START + timedelta(hours=2),
        cancelled=True, cancel_reason="其他成员的取消说明",
    )
    maintenance = _insert_slot(
        db_path, owner, equipment, START + timedelta(hours=3), slot_type="MAINTENANCE"
    )
    _login(client, owner)

    with frozen_clock(NOW):
        response = client.get("/my-bookings", params={"user_id": other})
    assert response.status_code == 200
    page = response.text
    assert page.index(f'id="booking-{later}"') < page.index(f'id="booking-{earlier}"')
    assert f'id="booking-{unrelated}"' not in page
    assert "其他成员的取消说明" not in page
    assert response.headers["cache-control"] == "no-store"
    assert f'id="booking-{maintenance}"' not in page
    assert "测试显微镜" in page and "已记录的取消原因" in page
    assert format_iso(START) in page and format_iso(NOW) in page
    assert f'action="/bookings/{later}/cancel"' in page
    assert f'action="/bookings/{earlier}/cancel"' not in page


def test_admin_can_list_own_bookings_but_member_cancel_action_requires_member(client, db_path, lab):
    _, _, admin, equipment = lab
    slot = _insert_slot(db_path, admin, equipment, START)
    _login(client, admin)

    with frozen_clock(NOW):
        page = client.get("/my-bookings")
        response = client.post(f"/bookings/{slot}/cancel", headers=AS_JSON)
    assert page.status_code == 200
    assert f'id="booking-{slot}"' in page.text
    assert f'action="/bookings/{slot}/cancel"' not in page.text
    assert response.status_code == 403
    assert _cancel_state(db_path, slot) == (("ACTIVE", None, None, None), [])


def test_empty_list_and_authenticated_navigation(client, lab):
    owner, _, _, _ = lab
    _login(client, owner)

    response = client.get("/my-bookings")
    assert response.status_code == 200
    assert "你还没有预约" in response.text
    assert 'href="/static/style.css"' in response.text


def test_login_required_and_cancel_redirect_returns_to_get_route(client, db_path, lab):
    owner, _, _, equipment = lab
    slot = _insert_slot(db_path, owner, equipment, START)

    listing = client.get("/my-bookings", follow_redirects=False)
    post = client.post(f"/bookings/{slot}/cancel", follow_redirects=False)
    api = client.post(f"/bookings/{slot}/cancel", headers=AS_JSON, follow_redirects=False)
    assert listing.status_code == post.status_code == 302
    assert listing.headers["location"] == post.headers["location"] == "/login?next=/my-bookings"
    assert api.status_code == 401
    assert _cancel_state(db_path, slot) == (("ACTIVE", None, None, None), [])


@pytest.mark.parametrize("cancelled", [False, True], ids=["active", "cancelled"])
def test_non_owner_is_forbidden_before_idempotency(client, db_path, lab, cancelled):
    owner, other, _, equipment = lab
    slot = _insert_slot(db_path, owner, equipment, START, cancelled=cancelled)
    before = _cancel_state(db_path, slot)
    _login(client, other)

    with frozen_clock(NOW):
        response = client.post(f"/bookings/{slot}/cancel", headers=AS_JSON)
        page = client.post(f"/bookings/{slot}/cancel")
    assert response.status_code == page.status_code == 403
    assert "只能取消自己的预约" in page.text
    assert page.headers["cache-control"] == "no-store"
    assert _cancel_state(db_path, slot) == before


@pytest.mark.parametrize("elapsed", [0, 1], ids=["at-start", "after-start"])
def test_started_booking_returns_bad_request_and_keeps_slot(client, db_path, lab, elapsed):
    owner, _, _, equipment = lab
    slot = _insert_slot(db_path, owner, equipment, START)
    _login(client, owner)

    with frozen_clock(START + timedelta(minutes=elapsed)):
        page = client.get("/my-bookings")
        response = client.post(f"/bookings/{slot}/cancel", headers=AS_JSON)
    assert f'action="/bookings/{slot}/cancel"' not in page.text
    assert response.status_code == 400
    assert _cancel_state(db_path, slot) == (("ACTIVE", None, None, None), [])


def test_cancellation_is_idempotent_and_releases_slot_through_real_booking(client, db_path, lab):
    owner, other, _, equipment = lab
    slot = _insert_slot(db_path, owner, equipment, START)
    booking_url = f"/equipment/{equipment}/book"
    cancellation_url = f"/bookings/{slot}/cancel"
    payload = {"start_time": format_iso(START), "end_time": format_iso(END)}
    _login(client, owner)

    with TestClient(app) as other_client, frozen_clock(NOW):
        _login(other_client, other)
        assert other_client.post(booking_url, json=payload).status_code == 409
        first = client.post(cancellation_url, follow_redirects=False)
        assert first.status_code == 303
        assert first.headers["location"] == f"/my-bookings#booking-{slot}"
        page = client.get(first.headers["location"])
        assert page.status_code == 200
        assert f'id="booking-{slot}"' in page.text and "已取消" in page.text
        assert f'action="/bookings/{slot}/cancel"' not in page.text
        cancelled, audit = _cancel_state(db_path, slot)
        assert cancelled[:3] == ("CANCELLED", format_iso(NOW), owner)
        assert cancelled[3]
        assert audit == [(owner, "CANCEL_RESERVATION", cancelled[3])]

        rebooked = other_client.post(booking_url, json=payload)
        assert rebooked.status_code == 200
        assert rebooked.json()["reservation_id"] != slot

    with frozen_clock(START + timedelta(minutes=1)):
        repeat = client.post(cancellation_url, headers=AS_JSON)
    assert repeat.status_code == 200
    assert _cancel_state(db_path, slot) == (cancelled, audit)
    with read_connection(db_path) as conn:
        active = conn.execute(
            "SELECT user_id FROM time_slots WHERE equipment_id = ? AND status = 'ACTIVE'",
            (equipment,),
        ).fetchall()
    assert [item["user_id"] for item in active] == [other]


def test_unknown_or_maintenance_slot_returns_not_found(client, db_path, lab):
    owner, _, _, equipment = lab
    maintenance = _insert_slot(db_path, owner, equipment, START, slot_type="MAINTENANCE")
    _login(client, owner)

    with frozen_clock(NOW):
        for value in (maintenance, "missing", 0, 9999, 2**63):
            response = client.post(f"/bookings/{value}/cancel", headers=AS_JSON)
            assert response.status_code == 404
    assert _cancel_state(db_path, maintenance) == (("ACTIVE", None, None, None), [])


@pytest.mark.parametrize("admin_cancel", [False, True], ids=["member", "admin"])
def test_audit_failure_rolls_back_cancellation(client, db_path, lab, monkeypatch, admin_cancel):
    from app.governance import service

    owner, _, admin, equipment = lab
    slot = _insert_slot(db_path, owner, equipment, START)
    _login(client, admin if admin_cancel else owner)
    url = f"/admin/bookings/{slot}/cancel" if admin_cancel else f"/bookings/{slot}/cancel"

    real_record_audit = service.record_audit

    def fail_audit(*args, **kwargs):
        real_record_audit(*args, **kwargs)
        raise RuntimeError("simulated audit failure")

    monkeypatch.setattr(service, "record_audit", fail_audit)
    with frozen_clock(NOW), pytest.raises(RuntimeError, match="simulated audit failure"):
        client.post(url, json={"reason": "设备需要校准"}, headers=AS_JSON)
    assert _cancel_state(db_path, slot) == (("ACTIVE", None, None, None), [])


def test_session_change_before_transaction_is_rechecked(client, db_path, lab, monkeypatch):
    from app.governance import router as routes

    owner, _, _, equipment = lab
    slot = _insert_slot(db_path, owner, equipment, START)
    _login(client, owner)
    cancel = routes.cancel_reservation

    def change_session_before_write(*args, **kwargs):
        with write_transaction(db_path) as conn:
            conn.execute("UPDATE users SET session_version = session_version + 1 WHERE id = ?", (owner,))
        return cancel(*args, **kwargs)

    monkeypatch.setattr(routes, "cancel_reservation", change_session_before_write)
    with frozen_clock(NOW):
        response = client.post(f"/bookings/{slot}/cancel", headers=AS_JSON)
    assert response.status_code == 401
    assert _cancel_state(db_path, slot) == (("ACTIVE", None, None, None), [])


def test_two_simultaneous_cancels_create_one_audit(client, db_path, lab):
    owner, _, _, equipment = lab
    slot = _insert_slot(db_path, owner, equipment, START)
    _login(client, owner)
    gate = Barrier(2, timeout=10)

    def cancel_with(session):
        gate.wait()
        return session.post(f"/bookings/{slot}/cancel", headers=AS_JSON).status_code

    with TestClient(app) as second, frozen_clock(NOW), ThreadPoolExecutor(max_workers=2) as pool:
        _login(second, owner)
        results = list(pool.map(cancel_with, [client, second]))
    assert results == [200, 200]
    state, audit = _cancel_state(db_path, slot)
    assert state[0] == "CANCELLED"
    assert audit == [(owner, "CANCEL_RESERVATION", state[3])]


def test_admin_list_combines_equipment_member_and_status_filters(client, db_path, lab):
    owner, other, admin, equipment = lab
    with write_transaction(db_path) as conn:
        second_equipment = conn.execute(
            """
            INSERT INTO equipment (code, name, status, created_at, updated_at)
            VALUES ('US10-E02', '测试离心机', 'DISABLED', ?, ?)
            """,
            (format_iso(NOW), format_iso(NOW)),
        ).lastrowid
    match = _insert_slot(db_path, owner, equipment, START)
    wrong_member = _insert_slot(db_path, other, equipment, START + timedelta(hours=1))
    wrong_equipment = _insert_slot(db_path, owner, second_equipment, START + timedelta(hours=2))
    wrong_status = _insert_slot(db_path, owner, equipment, START, cancelled=True)
    maintenance = _insert_slot(db_path, owner, equipment, START + timedelta(hours=3), slot_type="MAINTENANCE")
    _login(client, admin)

    with frozen_clock(NOW):
        all_bookings = client.get("/admin/bookings")
        filtered = client.get(
            "/admin/bookings",
            params={"equipment_id": equipment, "username": "owner", "slot_type": "RESERVATION", "status": "ACTIVE"},
        )
        maintenance_only = client.get("/admin/bookings", params={"slot_type": "MAINTENANCE"})
        disabled_equipment = client.get("/admin/bookings", params={"equipment_id": second_equipment})
        cancelled = client.get("/admin/bookings", params={"status": "CANCELLED"})
    assert all_bookings.status_code == filtered.status_code == 200
    assert filtered.headers["cache-control"] == "no-store"
    assert f'id="booking-{match}"' in filtered.text
    assert 'value="ACTIVE" selected' in filtered.text
    for excluded in (wrong_member, wrong_equipment, wrong_status):
        assert f'id="booking-{excluded}"' in all_bookings.text
        assert f'id="booking-{excluded}"' not in filtered.text
    assert f'id="booking-{maintenance}"' in all_bookings.text
    assert f'id="booking-{maintenance}"' not in filtered.text
    assert f'id="booking-{maintenance}"' in maintenance_only.text
    assert f'id="booking-{match}"' not in maintenance_only.text
    assert 'value="owner" selected' in filtered.text
    assert 'value="RESERVATION" selected' in filtered.text
    assert f'id="booking-{wrong_equipment}"' in disabled_equipment.text
    assert f'id="booking-{wrong_status}"' in cancelled.text
    assert f'id="booking-{match}"' not in cancelled.text

    empty = client.get("/admin/bookings", params={"equipment_id": 9999})
    assert empty.status_code == 200 and "没有符合筛选条件的预约" in empty.text
    for params in ({"equipment_id": 2**63}, {"slot_type": "UNKNOWN"}, {"status": "UNKNOWN"}):
        invalid = client.get("/admin/bookings", params=params)
        assert invalid.status_code == 400 and f'id="booking-{match}"' not in invalid.text


def test_admin_booking_routes_reject_unauthenticated_users_and_members(client, db_path, lab):
    owner, _, _, equipment = lab
    slot = _insert_slot(db_path, owner, equipment, START)
    url = f"/admin/bookings/{slot}/cancel"
    with frozen_clock(NOW):
        assert client.get("/admin/bookings", follow_redirects=False).status_code == 302
        assert client.post(url, json={"reason": "设备需要校准"}).status_code == 401
        guest_form = client.post(
            url, data={"reason": "设备需要校准"}, headers={"Accept": "text/html, application/json"},
            follow_redirects=False,
        )
        assert guest_form.status_code == 302
        assert guest_form.headers["location"] == "/login?next=/admin/bookings"
        _login(client, owner)
        assert client.get("/admin/bookings").status_code == 403
        assert client.post(url, json={"reason": "设备需要校准", "role": "ADMIN"}).status_code == 403
    assert _cancel_state(db_path, slot) == (("ACTIVE", None, None, None), [])


def test_admin_cancellation_requires_reason_and_audits_once(client, db_path, lab):
    owner, other, admin, equipment = lab
    slot = _insert_slot(db_path, owner, equipment, START)
    params = {"equipment_id": equipment, "username": "owner", "status": "ACTIVE"}
    url = f"/admin/bookings/{slot}/cancel"
    reason = "设备需要校准 <通知成员>"
    _login(client, admin)

    with frozen_clock(NOW):
        page = client.get("/admin/bookings", params=params)
        assert f'action="{url}?equipment_id={equipment}&amp;username=owner&amp;status=ACTIVE"' in page.text
        invalid = client.post(url, params=params, data={"reason": "  "})
        assert invalid.status_code == 400 and "请填写取消原因" in invalid.text
        assert 'class="booking-cancel-action" open' in invalid.text
        assert client.post(url, json={"reason": 123}).status_code == 400
        assert client.post(url, json={"reason": "设备\0校准"}).status_code == 400
        invalid_unicode = client.post(
            url, content=r'{"reason":"\ud800"}', headers={"Content-Type": "application/json"}
        )
        assert invalid_unicode.status_code == 400
        assert _cancel_state(db_path, slot) == (("ACTIVE", None, None, None), [])

        result = client.post(url, params=params, data={"reason": f"  {reason}  "}, follow_redirects=False)
        assert result.status_code == 303
        filtered = client.get(result.headers["location"])
        assert "预约已取消" in filtered.text and f'id="booking-{slot}"' not in filtered.text
        assert 'value="ACTIVE" selected' in filtered.text
        cancelled = client.get("/admin/bookings", params={"status": "CANCELLED"})
        assert f'id="booking-{slot}"' in cancelled.text
        assert "设备需要校准 &lt;通知成员&gt;" in cancelled.text
        assert f'action="{url}' not in cancelled.text
        state, audit = _cancel_state(db_path, slot)
        assert state == ("CANCELLED", format_iso(NOW), admin, reason)
        assert audit == [(admin, "ADMIN_CANCEL_RESERVATION", reason)]
        with read_connection(db_path) as conn:
            logged_at = conn.execute("SELECT created_at FROM audit_logs WHERE target_id = ?", (slot,)).fetchone()
        assert logged_at["created_at"] == format_iso(NOW)

        with TestClient(app) as member_client:
            _login(member_client, owner)
            assert "设备需要校准 &lt;通知成员&gt;" in member_client.get("/my-bookings").text
            _login(member_client, other)
            payload = {"start_time": format_iso(START), "end_time": format_iso(END)}
            assert member_client.post(f"/equipment/{equipment}/book", json=payload).status_code == 200

    with frozen_clock(START):
        assert client.post(url, json={"reason": "重复提交的原因"}).status_code == 200
        assert client.post(url, json={}).status_code == 200
        assert client.post(url, json={"reason": " "}).status_code == 200
    assert _cancel_state(db_path, slot) == (state, audit)


def test_admin_can_cancel_own_future_reservation_but_rejects_started_and_maintenance(client, db_path, lab):
    _, other, admin, equipment = lab
    started = _insert_slot(db_path, admin, equipment, START - timedelta(hours=1))
    at_start = _insert_slot(db_path, other, equipment, START)
    own = _insert_slot(db_path, admin, equipment, START + timedelta(hours=1))
    maintenance = _insert_slot(
        db_path, admin, equipment, START + timedelta(hours=2), slot_type="MAINTENANCE"
    )
    _login(client, admin)

    with frozen_clock(START):
        page = client.get("/admin/bookings")
        for slot, status in ((started, 400), (at_start, 400), (maintenance, 404), (2**63, 404)):
            url = f"/admin/bookings/{slot}/cancel"
            assert f'action="{url}' not in page.text
            assert client.post(url, json={"reason": "设备需要校准"}).status_code == status
        url = f"/admin/bookings/{own}/cancel"
        assert f'action="{url}"' in page.text
        assert client.post(url, json={}).status_code == 400
        assert client.post(url, json={"reason": "结束占用"}).status_code == 200
        assert client.post(url, json={}).status_code == 200

    for slot in (started, at_start, maintenance):
        assert _cancel_state(db_path, slot) == (("ACTIVE", None, None, None), [])
    assert _cancel_state(db_path, own) == (
        ("CANCELLED", format_iso(START), admin, "结束占用"),
        [(admin, "ADMIN_CANCEL_RESERVATION", "结束占用")],
    )


@pytest.mark.parametrize(
    ("new_role", "new_version", "expected"),
    [("MEMBER", 0, 403), ("ADMIN", 1, 401)],
    ids=["demoted", "session-revoked"],
)
def test_admin_authority_change_before_transaction_is_rechecked(
    client, db_path, lab, monkeypatch, new_role, new_version, expected,
):
    from app.governance import router as routes

    owner, _, admin, equipment = lab
    slot = _insert_slot(db_path, owner, equipment, START)
    _login(client, admin)
    cancel = routes.admin_cancel_reservation

    def change_authority_before_write(*args, **kwargs):
        with write_transaction(db_path) as conn:
            conn.execute(
                "UPDATE users SET role = ?, session_version = ? WHERE id = ?",
                (new_role, new_version, admin),
            )
        return cancel(*args, **kwargs)

    monkeypatch.setattr(routes, "admin_cancel_reservation", change_authority_before_write)
    with frozen_clock(NOW):
        response = client.post(f"/admin/bookings/{slot}/cancel", json={"reason": "设备需要校准"}, follow_redirects=False)
    assert response.status_code == expected
    assert f'id="booking-{slot}"' not in response.text
    assert _cancel_state(db_path, slot) == (("ACTIVE", None, None, None), [])


def test_admin_audit_list_displays_recent_operations_in_reverse_order(client, db_path, lab):
    owner, _, admin, equipment = lab
    slot = _insert_slot(db_path, owner, equipment, START)
    with write_transaction(db_path) as conn:
        with frozen_clock(NOW):
            record_audit(conn, actor_id=owner, action="CREATE_RESERVATION", target_type="TIME_SLOT", target_id=slot)
        with frozen_clock(NOW + timedelta(minutes=1)):
            record_audit(
                conn, actor_id=admin, action="DISABLE_EQUIPMENT", target_type="EQUIPMENT",
                target_id=equipment, reason="检测 <校准>",
            )
    _login(client, admin)
    page = client.get("/admin/bookings", params={"slot_type": "MAINTENANCE"})
    assert page.status_code == 200
    audit = page.text.split('id="recent-audit"', 1)[1]
    assert audit.index("DISABLE_EQUIPMENT") < audit.index("CREATE_RESERVATION")
    assert "预约人" in audit and "管理员" in audit
    assert f"设备 #{equipment}" in audit and f"时段 #{slot}" in audit
    assert "检测 &lt;校准&gt;" in audit
    assert format_iso(NOW + timedelta(minutes=1)) in audit
    assert "检测 <校准>" not in audit


def test_admin_access_reads_and_writes_the_configured_database(client, db_path, lab, monkeypatch, tmp_path):
    owner, _, _, equipment = lab
    default_slot = _insert_slot(db_path, owner, equipment, START)
    override = init_db(tmp_path / "admin-override.sqlite3")
    with write_transaction(override) as conn:
        admin = create_user(
            conn, username="override-admin", display_name="隔离管理员", role="ADMIN", password="TestPassword",
        )
        alternate_equipment = conn.execute(
            "INSERT INTO equipment (code, name, created_at, updated_at) VALUES ('OVR01', ?, ?, ?)",
            ("隔离设备", format_iso(NOW), format_iso(NOW)),
        ).lastrowid
    alternate_slot = _insert_slot(override, admin, alternate_equipment, START)
    assert admin == owner and alternate_slot == default_slot
    monkeypatch.setattr(app.state, "db_path", override, raising=False)
    _login(client, admin)

    with frozen_clock(NOW):
        page = client.get("/admin/bookings", params={"username": "override-admin"})
        assert page.status_code == 200 and "隔离设备" in page.text and "测试显微镜" not in page.text
        cancellation = client.post(f"/admin/bookings/{alternate_slot}/cancel", json={"reason": "隔离库审计"})
        assert cancellation.status_code == 200
        result = client.get("/admin/bookings")
        assert "ADMIN_CANCEL_RESERVATION" in result.text and "隔离库审计" in result.text

    assert _cancel_state(db_path, default_slot) == (("ACTIVE", None, None, None), [])
    assert _cancel_state(override, alternate_slot) == (
        ("CANCELLED", format_iso(NOW), admin, "隔离库审计"),
        [(admin, "ADMIN_CANCEL_RESERVATION", "隔离库审计")],
    )


def _slot_payload(start=START, end=END, purpose="校准光路"):
    return {"start_time": format_iso(start), "end_time": format_iso(end), "purpose": purpose}


def _governance_rows(db_path):
    with read_connection(db_path) as conn:
        return [
            [dict(row) for row in conn.execute(query)]
            for query in ("SELECT * FROM time_slots ORDER BY id", "SELECT * FROM audit_logs ORDER BY id")
        ]


def test_admin_creates_maintenance_from_equipment_page_and_blocks_reservation(client, db_path, lab):
    owner, _, admin, equipment = lab
    path = f"/equipment/{equipment}/maintenance"
    _login(client, admin)
    with frozen_clock(NOW):
        assert f'href="{path}"' in client.get(f"/equipment/{equipment}").text
        page = client.get(path)
        assert page.status_code == 200
        assert page.headers["cache-control"] == "no-store"
        assert f'action="{path}"' in page.text
        assert 'href="/static/style.css"' in page.text
        created = client.post(path, data={
            "start_time": "2026-12-08T10:00",
            "end_time": "2026-12-08T11:00",
            "purpose": "  校准光路 <记录>  ",
            "user_id": owner,
        }, follow_redirects=False)
        assert created.status_code == 303
        page = client.get(created.headers["location"])
        assert "校准光路 &lt;记录&gt;" in page.text
        assert "校准光路 <记录>" not in page.text
        _login(client, owner)
        assert f'href="{path}"' not in client.get(f"/equipment/{equipment}").text
        blocked = client.post(f"/equipment/{equipment}/book", json=_slot_payload())
        assert blocked.status_code == 409

    [slot], [audit] = _governance_rows(db_path)
    assert (slot["equipment_id"], slot["user_id"], slot["slot_type"], slot["status"]) == (
        equipment, admin, "MAINTENANCE", "ACTIVE",
    )
    assert (slot["start_time"], slot["end_time"], slot["purpose"]) == (
        format_iso(START), format_iso(END), "校准光路 <记录>",
    )
    assert f'action="/maintenance/{slot["id"]}/cancel"' in page.text
    assert (audit["action"], audit["target_type"], audit["target_id"], audit["actor_id"], audit["reason"]) == (
        "CREATE_MAINTENANCE", "TIME_SLOT", slot["id"], admin, slot["purpose"],
    )


@pytest.mark.parametrize("slot_type", ["RESERVATION", "MAINTENANCE"])
def test_overlapping_maintenance_preserves_existing_rows(client, db_path, lab, slot_type):
    owner, _, admin, equipment = lab
    _insert_slot(db_path, admin if slot_type == "MAINTENANCE" else owner, equipment, START,
                 slot_type=slot_type)
    before = _governance_rows(db_path)
    _login(client, admin)
    path = f"/equipment/{equipment}/maintenance"
    with frozen_clock(NOW):
        response = client.post(path, data=_slot_payload(START + timedelta(minutes=30),
                                                       END + timedelta(minutes=30)))
        assert response.status_code == 409
        kind = "预约" if slot_type == "RESERVATION" else "维护"
        assert f"现有{kind}重叠" in response.text
        assert "2026-12-08 10:00:00+08:00" in response.text
        assert 'value="2026-12-08T10:30:00"' in response.text
        assert 'value="2026-12-08T11:30:00"' in response.text
        assert "校准光路" in response.text
        assert _governance_rows(db_path) == before
        assert client.post(path, json=_slot_payload(END, END + timedelta(hours=1))).status_code == 200


@pytest.mark.parametrize("changes", [
    {"start_time": format_iso(NOW)},
    {"start_time": "2026-12-08"},
    {"start_time": "2026-12-08T10:00:00.001+08:00"},
    {"start_time": "2026-12-08T10:00:00.0000001+08:00"},
    {"start_time": "0001-01-01T01:00+23:00"},
    {"end_time": format_iso(START)},
    {"end_time": format_iso(NOW)},
    {"purpose": "  \t"},
    {"purpose": "\x00"},
])
def test_invalid_maintenance_creation_is_400_and_writes_nothing(client, db_path, lab, changes):
    _, _, admin, equipment = lab
    _login(client, admin)
    with frozen_clock(NOW):
        response = client.post(f"/equipment/{equipment}/maintenance", json=_slot_payload() | changes)
    assert response.status_code == 400
    assert _governance_rows(db_path) == [[], []]


def test_maintenance_uses_its_own_time_window_and_normalizes_offset(client, db_path, lab):
    _, _, admin, equipment = lab
    _login(client, admin)
    with frozen_clock(NOW):
        response = client.post(f"/equipment/{equipment}/maintenance", json={
            "start_time": "2026-12-16T01:17:01Z",
            "end_time": "2026-12-16T07:22:05Z",
            "purpose": "年度检修",
        })
    assert response.status_code == 200
    [slot], _ = _governance_rows(db_path)
    assert slot["start_time"] == "2026-12-16T09:17:01+08:00"
    assert slot["end_time"] == "2026-12-16T15:22:05+08:00"


def test_disabled_equipment_refuses_creation_but_allows_cancel(client, db_path, lab):
    _, _, admin, equipment = lab
    slot = _insert_slot(db_path, admin, equipment, START, slot_type="MAINTENANCE")
    _login(client, admin)
    with write_transaction(db_path) as conn:
        conn.execute("UPDATE equipment SET status = 'DISABLED' WHERE id = ?", (equipment,))
    before = _governance_rows(db_path)
    path = f"/equipment/{equipment}/maintenance"
    with frozen_clock(NOW):
        page = client.get(path)
        assert f'action="{path}"' not in page.text
        assert f'action="/maintenance/{slot}/cancel"' in page.text
        assert client.post(path, json=_slot_payload(END, END + timedelta(hours=1))).status_code == 409
        assert _governance_rows(db_path) == before
        assert client.post(f"/maintenance/{slot}/cancel", json={"reason": "设备停用"}).status_code == 200


def test_admin_cancels_releases_interval_and_preserves_first_cancellation(client, db_path, lab):
    owner, _, admin, equipment = lab
    old = _insert_slot(db_path, owner, equipment, START, cancelled=True)
    slot = _insert_slot(db_path, admin, equipment, START, slot_type="MAINTENANCE")
    with write_transaction(db_path) as conn:
        other_admin = create_user(conn, username="other_admin", display_name="值班管理员",
                                  password="TestPassword", role="ADMIN")
    _login(client, other_admin)
    url = f"/maintenance/{slot}/cancel"
    before, _ = _governance_rows(db_path)
    with frozen_clock(NOW):
        response = client.post(url, data={"reason": "  调整维护计划  "}, follow_redirects=True)
        assert response.status_code == 200
        assert response.history[0].status_code == 303
        assert "调整维护计划" in response.text
        assert f'action="{url}"' not in response.text
        _login(client, owner)
        assert client.post(f"/equipment/{equipment}/book", json=_slot_payload()).status_code == 200
    first = _governance_rows(db_path)
    slots, audit = first
    assert slots[0] == before[0] and slots[0]["id"] == old
    assert (slots[1]["status"], slots[1]["cancel_reason"], slots[1]["cancelled_by"], slots[1]["cancelled_at"]) == (
        "CANCELLED", "调整维护计划", other_admin, format_iso(NOW),
    )
    assert (audit[0]["action"], audit[0]["target_type"], audit[0]["target_id"], audit[0]["actor_id"],
            audit[0]["reason"]) == ("CANCEL_MAINTENANCE", "TIME_SLOT", slot, other_admin, "调整维护计划")
    _login(client, admin)
    with frozen_clock(END):
        for reason in ("重试原因", ""):
            assert client.post(url, json={"reason": reason}).status_code == 200
        response = client.post(
            url,
            content="reason=one&reason=two",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            follow_redirects=False,
        )
        assert response.status_code == 303
    assert _governance_rows(db_path) == first


@pytest.mark.parametrize(("current", "reason"), [
    (NOW, " \t "),
    (NOW, None),
    (NOW, "\x00"),
    (START, "已开始"),
    (END, "已结束"),
])
def test_invalid_first_maintenance_cancel_does_not_write(client, db_path, lab, current, reason):
    _, _, admin, equipment = lab
    slot = _insert_slot(db_path, admin, equipment, START, slot_type="MAINTENANCE")
    _login(client, admin)
    before = _governance_rows(db_path)
    with frozen_clock(current):
        response = client.post(f"/maintenance/{slot}/cancel", json={"reason": reason})
    assert response.status_code == 400
    assert _governance_rows(db_path) == before


def test_maintenance_checks_admin_before_target_or_payload(client, db_path, lab):
    owner, _, admin, equipment = lab
    active = _insert_slot(db_path, admin, equipment, START, slot_type="MAINTENANCE")
    cancelled = _insert_slot(db_path, admin, equipment, START, slot_type="MAINTENANCE", cancelled=True)
    before = _governance_rows(db_path)
    path = f"/equipment/{equipment}/maintenance"
    redirect = client.post(f"/maintenance/{active}/cancel", follow_redirects=False)
    assert redirect.status_code == 302
    assert redirect.headers["location"] == "/login?next=/equipment"
    redirect = client.get("/equipment/未知/maintenance", follow_redirects=False)
    assert redirect.status_code == 302
    assert redirect.headers["location"] == "/login?next=/equipment/%E6%9C%AA%E7%9F%A5/maintenance"
    mixed_accept = client.get(path, headers={"Accept": "text/html, application/json"}, follow_redirects=False)
    assert mixed_accept.status_code == 302
    assert client.post(path, json={}).status_code == 401
    _login(client, owner)
    assert client.get(path, params={"role": "ADMIN"}).status_code == 403
    assert client.post(path, data={"role": "ADMIN", "user_id": admin}).status_code == 403
    for slot in (active, cancelled, "不存在"):
        assert client.post(f"/maintenance/{slot}/cancel", json={"role": "ADMIN"}).status_code == 403
    assert _governance_rows(db_path) == before


def test_maintenance_checks_target_type_and_sqlite_id_range(client, db_path, lab):
    owner, _, admin, equipment = lab
    reservation = _insert_slot(db_path, owner, equipment, START)
    before = _governance_rows(db_path)
    _login(client, admin)
    with frozen_clock(NOW):
        assert client.get(f"/equipment/{2**63}/maintenance").status_code == 404
        assert client.post("/equipment/9999/maintenance", json=_slot_payload()).status_code == 404
        assert client.post(f"/maintenance/{reservation}/cancel", json={"reason": "维护"}).status_code == 404
    assert _governance_rows(db_path) == before


@pytest.mark.parametrize("action", ["create", "cancel"])
def test_maintenance_audit_failure_rolls_back_both_tables(client, db_path, lab, monkeypatch, action):
    from app.governance import service

    _, _, admin, equipment = lab
    if action == "create":
        path, payload = f"/equipment/{equipment}/maintenance", _slot_payload()
    else:
        slot = _insert_slot(db_path, admin, equipment, START, slot_type="MAINTENANCE")
        path, payload = f"/maintenance/{slot}/cancel", {"reason": "审计回滚"}
    _login(client, admin)
    before = _governance_rows(db_path)
    real_record_audit = service.record_audit

    def fail_after_insert(*args, **kwargs):
        real_record_audit(*args, **kwargs)
        raise RuntimeError("审计插入后故障")

    monkeypatch.setattr(service, "record_audit", fail_after_insert)
    with frozen_clock(NOW), pytest.raises(RuntimeError, match="审计插入后故障"):
        client.post(path, json=payload)
    assert _governance_rows(db_path) == before


def test_partially_overlapping_maintenance_and_reservation_race(client, db_path, lab):
    owner, _, admin, equipment = lab
    _login(client, admin)
    gate = Barrier(2, timeout=10)

    def submit(session, path, payload):
        gate.wait()
        return session.post(f"/equipment/{equipment}/{path}", json=payload).status_code

    with TestClient(app) as second, frozen_clock(NOW), ThreadPoolExecutor(max_workers=2) as pool:
        _login(second, owner)
        maintenance = pool.submit(submit, client, "maintenance", _slot_payload())
        reservation = pool.submit(submit, second, "book",
                                  _slot_payload(START + timedelta(minutes=30), END + timedelta(minutes=30)))
        assert sorted([maintenance.result(), reservation.result()]) == [200, 409]
    [slot], [audit] = _governance_rows(db_path)
    assert slot["status"] == "ACTIVE"
    assert audit["action"] == f'CREATE_{slot["slot_type"]}'
    assert audit["target_id"] == slot["id"] and audit["actor_id"] == slot["user_id"]


def test_maintenance_cancel_rechecks_role_before_idempotent_success(client, db_path, lab, monkeypatch):
    from app.governance import router as routes

    _, _, admin, equipment = lab
    slot = _insert_slot(db_path, admin, equipment, START, slot_type="MAINTENANCE", cancelled=True)
    _login(client, admin)
    before = _governance_rows(db_path)
    cancel = routes.cancel_maintenance

    def demote_then_cancel(*args, **kwargs):
        with write_transaction(db_path) as conn:
            conn.execute("UPDATE users SET role = 'MEMBER' WHERE id = ?", (admin,))
        return cancel(*args, **kwargs)

    monkeypatch.setattr(routes, "cancel_maintenance", demote_then_cancel)
    response = client.post(f"/maintenance/{slot}/cancel", json={"reason": ""})
    assert response.status_code == 403
    assert _governance_rows(db_path) == before


def test_two_simultaneous_maintenance_cancels_keep_one_audit(client, db_path, lab):
    _, _, admin, equipment = lab
    slot = _insert_slot(db_path, admin, equipment, START, slot_type="MAINTENANCE")
    _login(client, admin)
    gate = Barrier(2, timeout=10)

    def cancel_with(session, reason):
        gate.wait()
        return session.post(f"/maintenance/{slot}/cancel", json={"reason": reason}).status_code

    with TestClient(app) as second, frozen_clock(NOW), ThreadPoolExecutor(max_workers=2) as pool:
        _login(second, admin)
        first = pool.submit(cancel_with, client, "第一次提交")
        retry = pool.submit(cancel_with, second, "第二次提交")
        assert [first.result(), retry.result()] == [200, 200]
    [row], [audit] = _governance_rows(db_path)
    assert row["status"] == "CANCELLED"
    assert row["cancel_reason"] in ("第一次提交", "第二次提交")
    assert audit["action"] == "CANCEL_MAINTENANCE"
    assert audit["reason"] == row["cancel_reason"]


def test_first_maintenance_cancel_rejects_multiple_reasons(client, db_path, lab):
    _, _, admin, equipment = lab
    slot = _insert_slot(db_path, admin, equipment, START, slot_type="MAINTENANCE")
    _login(client, admin)
    before = _governance_rows(db_path)
    with frozen_clock(NOW):
        response = client.post(
            f"/maintenance/{slot}/cancel",
            content="reason=one&reason=two",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
    assert response.status_code == 400
    assert _governance_rows(db_path) == before


def test_maintenance_conflicts_only_with_active_slots_on_same_equipment(client, db_path, lab):
    owner, _, admin, equipment = lab
    with write_transaction(db_path) as conn:
        other_equipment = conn.execute(
            "INSERT INTO equipment (code, name, created_at, updated_at) VALUES ('OTHER', ?, ?, ?)",
            ("其他设备", format_iso(NOW), format_iso(NOW)),
        ).lastrowid
    old = _insert_slot(db_path, owner, equipment, START, cancelled=True)
    _insert_slot(db_path, owner, other_equipment, START)
    before, _ = _governance_rows(db_path)
    _login(client, admin)
    with frozen_clock(NOW):
        response = client.post(f"/equipment/{equipment}/maintenance", json=_slot_payload())
    assert response.status_code == 200
    slots, _ = _governance_rows(db_path)
    assert slots[:2] == before and slots[0]["id"] == old
    assert slots[2]["equipment_id"] == equipment
    assert slots[2]["status"] == "ACTIVE"


def test_maintenance_and_reservation_share_app_state_database_override(client, db_path, lab, monkeypatch, tmp_path):
    default_member, _, _, equipment = lab
    override = init_db(tmp_path / "override.db")
    with write_transaction(override) as conn:
        admin = create_user(conn, username="override_admin", display_name="隔离库管理员",
                            password="TestPassword", role="ADMIN")
        member = create_user(conn, username="override_member", display_name="隔离库成员",
                             password="TestPassword")
        device = conn.execute(
            "INSERT INTO equipment (code, name, created_at, updated_at) VALUES ('ALT', ?, ?, ?)",
            ("隔离库设备", format_iso(NOW), format_iso(NOW)),
        ).lastrowid
    assert admin == default_member and device == equipment
    monkeypatch.setattr(app.state, "db_path", override, raising=False)
    path = f"/equipment/{device}/maintenance"
    _login(client, admin)
    with frozen_clock(NOW):
        assert "隔离库设备" in client.get(path).text
        response = client.post(path, json=_slot_payload())
        assert response.status_code == 200
        slot_id = response.json()["maintenance_id"]
        _login(client, member)
        booking_url = f"/equipment/{device}/book"
        assert client.post(booking_url, json=_slot_payload()).status_code == 409
        _login(client, admin)
        assert client.post(f"/maintenance/{slot_id}/cancel", json={"reason": "调整计划"}).status_code == 200
        _login(client, member)
        assert client.post(booking_url, json=_slot_payload()).status_code == 200
    assert _governance_rows(db_path) == [[], []]
    slots, audit = _governance_rows(override)
    assert [slot["status"] for slot in slots] == ["CANCELLED", "ACTIVE"]
    assert [row["action"] for row in audit] == ["CREATE_MAINTENANCE", "CANCEL_MAINTENANCE", "CREATE_RESERVATION"]
