"""Acceptance and transaction regressions for personal bookings (US-10)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier

from fastapi.testclient import TestClient
import pytest

from app.clock import SHANGHAI_TZ, format_iso, frozen_clock
from app.config import SESSION_COOKIE_NAME
from app.db import create_user, read_connection, write_transaction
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
              AND action = 'CANCEL_RESERVATION'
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


def test_audit_failure_rolls_back_cancellation(client, db_path, lab, monkeypatch):
    from app.governance import service

    owner, _, _, equipment = lab
    slot = _insert_slot(db_path, owner, equipment, START)
    _login(client, owner)

    real_record_audit = service.record_audit

    def fail_audit(*args, **kwargs):
        real_record_audit(*args, **kwargs)
        raise RuntimeError("simulated audit failure")

    monkeypatch.setattr(service, "record_audit", fail_audit)
    with frozen_clock(NOW), pytest.raises(RuntimeError, match="simulated audit failure"):
        client.post(f"/bookings/{slot}/cancel", headers=AS_JSON)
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
