"""Comprehensive parameterized tests for US-08 (create reservation & time window validation)."""

from __future__ import annotations

from datetime import datetime, timedelta
import inspect
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest

import app.booking.router as booking_router_module
from app.booking.router import resolve_session_identity
from app.booking.service import (
    BookingAuthError,
    BookingValidationError,
    EquipmentDisabledError,
    EquipmentNotFoundError,
    SlotConflictError,
    create_reservation,
)
from app.clock import SHANGHAI_TZ, format_iso, frozen_clock, now_iso
from app.config import SESSION_COOKIE_NAME
from app.db import create_user, read_connection, write_transaction
from app.security import sign_session

FIXED_NOW = datetime(2026, 12, 5, 9, 0, 0, tzinfo=SHANGHAI_TZ)


def _make_session_token(db_path: Path, user_id: int) -> str:
    """Build a valid signed session cookie compatible with both 1-arg and 2-arg sign_session."""
    sig = inspect.signature(sign_session)
    if len(sig.parameters) == 1:
        return sign_session(user_id)  # type: ignore[call-arg]
    with read_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    sv = int(row["session_version"]) if row is not None and "session_version" in row.keys() else 0
    return sign_session(user_id, sv)


def _login_cookie(client: TestClient, db_path: Path, user_id: int) -> None:
    client.cookies.set(SESSION_COOKIE_NAME, _make_session_token(db_path, user_id))


@pytest.fixture()
def seeded_lab(db_path: Path) -> dict[str, Any]:
    """Create standard active/disabled users and available/disabled equipment under FIXED_NOW."""
    with frozen_clock(FIXED_NOW):
        with write_transaction(db_path) as conn:
            member_id = create_user(
                conn,
                username="member_lhw",
                display_name="刘昊文",
                password="MemberPass#123",
                role="MEMBER",
            )
            other_member_id = create_user(
                conn,
                username="member_lyh",
                display_name="罗永煌",
                password="MemberPass#123",
                role="MEMBER",
            )
            admin_id = create_user(
                conn,
                username="admin_lab",
                display_name="实验室管理员",
                password="AdminPass#123",
                role="ADMIN",
            )
            inactive_id = create_user(
                conn,
                username="disabled_member",
                display_name="已禁用成员",
                password="MemberPass#123",
                role="MEMBER",
                is_active=0,
            )
            ts = now_iso()
            equip_a = int(
                conn.execute(
                    """
                    INSERT INTO equipment (code, name, location, description, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, 'AVAILABLE', ?, ?)
                    """,
                    ("E001", "激光共聚焦显微镜", "生物楼 302", "405/488/561/640nm 四激光", ts, ts),
                ).lastrowid
            )
            equip_b = int(
                conn.execute(
                    """
                    INSERT INTO equipment (code, name, location, description, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, 'AVAILABLE', ?, ?)
                    """,
                    ("E002", "超速冷冻离心机", "生物楼 305", "最高转速 100,000 rpm", ts, ts),
                ).lastrowid
            )
            equip_disabled = int(
                conn.execute(
                    """
                    INSERT INTO equipment (code, name, location, description, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, 'DISABLED', ?, ?)
                    """,
                    ("E003", "故障光路校准仪", "生物楼 308", "光路检修停用中", ts, ts),
                ).lastrowid
            )
    return {
        "member_id": member_id,
        "other_member_id": other_member_id,
        "admin_id": admin_id,
        "inactive_id": inactive_id,
        "equip_a": equip_a,
        "equip_b": equip_b,
        "equip_disabled": equip_disabled,
    }


def _count_slots_and_audits(db_path: Path) -> tuple[int, int]:
    with read_connection(db_path) as conn:
        slots = int(conn.execute("SELECT COUNT(*) FROM time_slots").fetchone()[0])
        audits = int(conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0])
    return slots, audits


# ---------------------------------------------------------------------------
# AC 1: Valid reservation creation (SSR Form + JSON + Atomic Audit)
# ---------------------------------------------------------------------------


def test_create_valid_reservation_via_form_writes_slot_and_audit(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
) -> None:
    _login_cookie(client, db_path, seeded_lab["member_id"])

    with frozen_clock(FIXED_NOW):
        page = client.get(f"/equipment/{seeded_lab['equip_a']}/book")
        assert page.status_code == 200
        assert "激光共聚焦显微镜" in page.text
        assert "/static/style.css" in page.text
        assert "cdn." not in page.text.lower()
        assert "localstorage" not in page.text.lower()

        resp = client.post(
            f"/equipment/{seeded_lab['equip_a']}/book",
            data={
                "start_time": "2026-12-06T10:00",
                "end_time": "2026-12-06T11:30",
                "purpose": "  小鼠脑片双光子荧光成像  ",
            },
        )

    assert resp.status_code == 200
    assert "预约创建成功" in resp.text
    assert "#1" in resp.text

    with read_connection(db_path) as conn:
        slot = conn.execute("SELECT * FROM time_slots WHERE id = 1").fetchone()
        assert slot is not None
        assert slot["equipment_id"] == seeded_lab["equip_a"]
        assert slot["user_id"] == seeded_lab["member_id"]
        assert slot["slot_type"] == "RESERVATION"
        assert slot["status"] == "ACTIVE"
        assert slot["start_time"] == "2026-12-06T10:00:00+08:00"
        assert slot["end_time"] == "2026-12-06T11:30:00+08:00"
        assert slot["purpose"] == "小鼠脑片双光子荧光成像"
        assert slot["created_at"] == "2026-12-05T09:00:00+08:00"

        audit = conn.execute("SELECT * FROM audit_logs WHERE target_id = 1").fetchone()
        assert audit is not None
        assert audit["actor_id"] == seeded_lab["member_id"]
        assert audit["action"] == "CREATE_RESERVATION"
        assert audit["target_type"] == "TIME_SLOT"
        assert "小鼠脑片双光子荧光成像" in audit["reason"]
        assert audit["created_at"] == "2026-12-05T09:00:00+08:00"


def test_create_valid_reservation_via_json_and_ignore_forged_identity(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
) -> None:
    """BR-01 & RULE-05: Forged user_id / role in body or query must be ignored."""
    _login_cookie(client, db_path, seeded_lab["member_id"])

    with frozen_clock(FIXED_NOW):
        resp = client.post(
            f"/equipment/{seeded_lab['equip_a']}/book?user_id={seeded_lab['other_member_id']}&role=ADMIN",
            json={
                "start_time": "2026-12-06T14:00:00+08:00",
                "end_time": "2026-12-06T15:00:00+08:00",
                "purpose": "seed_demo",
                "user_id": seeded_lab["other_member_id"],
                "role": "ADMIN",
            },
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["reservation_id"] == 1
    assert body["user_id"] == seeded_lab["member_id"]
    assert body["slot_type"] == "RESERVATION"
    assert body["status"] == "ACTIVE"

    with read_connection(db_path) as conn:
        slot = conn.execute("SELECT * FROM time_slots WHERE id = 1").fetchone()
        audit = conn.execute("SELECT * FROM audit_logs WHERE target_id = 1").fetchone()
        assert slot["user_id"] == seeded_lab["member_id"]
        assert audit["actor_id"] == seeded_lab["member_id"]
        # Ensure user purpose 'seed_demo' cannot masquerade as scripts/seed_demo.py's internal marker.
        assert audit["reason"] != "seed_demo"


# ---------------------------------------------------------------------------
# AC 2: Parameterized negative / invalid window tests (all HTTP 400, 0 writes)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("case_id", "start_time", "end_time"),
    [
        ("zero_duration", "2026-12-06T10:00:00+08:00", "2026-12-06T10:00:00+08:00"),
        ("negative_duration", "2026-12-06T11:00:00+08:00", "2026-12-06T10:00:00+08:00"),
        ("duration_29_min", "2026-12-06T10:00:00+08:00", "2026-12-06T10:29:00+08:00"),
        ("duration_241_min", "2026-12-06T10:00:00+08:00", "2026-12-06T14:01:00+08:00"),
        ("duration_270_min_aligned", "2026-12-06T10:00:00+08:00", "2026-12-06T14:30:00+08:00"),
        ("minute_15_start", "2026-12-06T10:15:00+08:00", "2026-12-06T11:15:00+08:00"),
        ("minute_45_end", "2026-12-06T10:00:00+08:00", "2026-12-06T10:45:00+08:00"),
        ("non_zero_second_start", "2026-12-06T10:00:01+08:00", "2026-12-06T11:00:00+08:00"),
        ("non_zero_second_end", "2026-12-06T10:00:00+08:00", "2026-12-06T11:00:30+08:00"),
        ("subsecond_precision", "2026-12-06T10:00:00.500+08:00", "2026-12-06T11:00:00+08:00"),
        ("subsecond_zero_fraction", "2026-12-06T10:00:00.000+08:00", "2026-12-06T11:00:00+08:00"),
        ("date_only_both", "2026-12-06", "2026-12-07"),
        ("date_only_start", "2026-12-06", "2026-12-06T01:00:00+08:00"),
        ("time_only", "10:00", "11:00"),
        ("past_slot_yesterday", "2026-12-04T10:00:00+08:00", "2026-12-04T11:00:00+08:00"),
        ("past_slot_30m_ago", "2026-12-05T08:30:00+08:00", "2026-12-05T09:30:00+08:00"),
        ("exact_now_start_forbidden", "2026-12-05T09:00:00+08:00", "2026-12-05T09:30:00+08:00"),
        ("exceeds_7_days_by_30m", "2026-12-12T08:30:00+08:00", "2026-12-12T09:30:00+08:00"),
        ("exceeds_8_days", "2026-12-13T10:00:00+08:00", "2026-12-13T11:00:00+08:00"),
        ("empty_start", "", "2026-12-06T11:00:00+08:00"),
        ("blank_end", "2026-12-06T10:00:00+08:00", "   "),
        ("garbage_text", "not-a-timestamp", "2026-12-06T11:00:00+08:00"),
    ],
)
def test_invalid_time_windows_return_400_and_write_nothing(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
    case_id: str,
    start_time: str,
    end_time: str,
) -> None:
    _login_cookie(client, db_path, seeded_lab["member_id"])

    with frozen_clock(FIXED_NOW):
        resp = client.post(
            f"/equipment/{seeded_lab['equip_a']}/book",
            data={"start_time": start_time, "end_time": end_time, "purpose": case_id},
        )

    assert resp.status_code == 400, f"Case {case_id} expected 400, got {resp.status_code}"
    assert "alert-error" in resp.text
    assert _count_slots_and_audits(db_path) == (0, 0)


def test_missing_fields_and_invalid_json_return_400_instead_of_422(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
) -> None:
    _login_cookie(client, db_path, seeded_lab["member_id"])

    with frozen_clock(FIXED_NOW):
        r_empty_form = client.post(f"/equipment/{seeded_lab['equip_a']}/book", data={})
        r_bad_json = client.post(
            f"/equipment/{seeded_lab['equip_a']}/book",
            content="{broken-json",
            headers={"Content-Type": "application/json"},
        )
        r_long_purpose = client.post(
            f"/equipment/{seeded_lab['equip_a']}/book",
            json={
                "start_time": "2026-12-06T10:00:00+08:00",
                "end_time": "2026-12-06T11:00:00+08:00",
                "purpose": "x" * 501,
            },
        )

    assert r_empty_form.status_code == 400
    assert r_bad_json.status_code == 400
    assert r_long_purpose.status_code == 400
    assert _count_slots_and_audits(db_path) == (0, 0)


# ---------------------------------------------------------------------------
# AC 3: Positive boundary cases (30m, 240m, exact +7d, adjacent, cross-equip)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("case_id", "now_dt", "start_time", "end_time", "expected_start", "expected_end"),
    [
        (
            "exact_30_minutes",
            FIXED_NOW,
            "2026-12-06T10:00:00+08:00",
            "2026-12-06T10:30:00+08:00",
            "2026-12-06T10:00:00+08:00",
            "2026-12-06T10:30:00+08:00",
        ),
        (
            "exact_240_minutes",
            FIXED_NOW,
            "2026-12-06T10:00:00+08:00",
            "2026-12-06T14:00:00+08:00",
            "2026-12-06T10:00:00+08:00",
            "2026-12-06T14:00:00+08:00",
        ),
        (
            "exact_7_days_upper_bound",
            FIXED_NOW,
            "2026-12-12T08:30:00+08:00",
            "2026-12-12T09:00:00+08:00",
            "2026-12-12T08:30:00+08:00",
            "2026-12-12T09:00:00+08:00",
        ),
        (
            "one_second_before_start",
            datetime(2026, 12, 5, 9, 59, 59, tzinfo=SHANGHAI_TZ),
            "2026-12-05T10:00",
            "2026-12-05T10:30",
            "2026-12-05T10:00:00+08:00",
            "2026-12-05T10:30:00+08:00",
        ),
        (
            "utc_z_suffix_normalized_to_shanghai",
            FIXED_NOW,
            "2026-12-06T02:00:00Z",
            "2026-12-06T03:00:00z",
            "2026-12-06T10:00:00+08:00",
            "2026-12-06T11:00:00+08:00",
        ),
    ],
)
def test_valid_boundary_windows_succeed(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
    case_id: str,
    now_dt: datetime,
    start_time: str,
    end_time: str,
    expected_start: str,
    expected_end: str,
) -> None:
    _login_cookie(client, db_path, seeded_lab["member_id"])

    with frozen_clock(now_dt):
        resp = client.post(
            f"/equipment/{seeded_lab['equip_a']}/book",
            json={"start_time": start_time, "end_time": end_time, "purpose": case_id},
        )

    assert resp.status_code == 200, f"Case {case_id} failed: {resp.text}"
    payload = resp.json()
    assert payload["start_time"] == expected_start
    assert payload["end_time"] == expected_end
    assert _count_slots_and_audits(db_path) == (1, 1)


def test_adjacent_slots_and_same_member_across_different_equipment_allowed(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
) -> None:
    """BR-03 & BR-04: [10:00, 11:00) + [11:00, 12:00) + [09:00, 10:00) and cross-equipment overlap succeed."""
    _login_cookie(client, db_path, seeded_lab["member_id"])

    with frozen_clock(FIXED_NOW):
        # First booking on E001: [10:00, 11:00)
        r1 = client.post(
            f"/equipment/{seeded_lab['equip_a']}/book",
            data={"start_time": "2026-12-06T10:00:00+08:00", "end_time": "2026-12-06T11:00:00+08:00"},
        )
        # Adjacent right on E001: [11:00, 12:00)
        r2 = client.post(
            f"/equipment/{seeded_lab['equip_a']}/book",
            data={"start_time": "2026-12-06T11:00:00+08:00", "end_time": "2026-12-06T12:00:00+08:00"},
        )
        # Adjacent left on E001: [09:00, 10:00)
        r3 = client.post(
            f"/equipment/{seeded_lab['equip_a']}/book",
            data={"start_time": "2026-12-06T09:00:00+08:00", "end_time": "2026-12-06T10:00:00+08:00"},
        )
        # Same member overlapping time [10:00, 11:30) on E002
        r4 = client.post(
            f"/equipment/{seeded_lab['equip_b']}/book",
            data={"start_time": "2026-12-06T10:00:00+08:00", "end_time": "2026-12-06T11:30:00+08:00"},
        )

    assert (r1.status_code, r2.status_code, r3.status_code, r4.status_code) == (200, 200, 200, 200)
    assert _count_slots_and_audits(db_path) == (4, 4)


# ---------------------------------------------------------------------------
# AC 4 & Conflict / Auth / Rollback protection
# ---------------------------------------------------------------------------


def test_disabled_equipment_returns_409_and_missing_equipment_returns_404(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
) -> None:
    _login_cookie(client, db_path, seeded_lab["member_id"])

    with frozen_clock(FIXED_NOW):
        disabled_resp = client.post(
            f"/equipment/{seeded_lab['equip_disabled']}/book",
            data={"start_time": "2026-12-06T10:00:00+08:00", "end_time": "2026-12-06T11:00:00+08:00"},
        )
        missing_post = client.post(
            "/equipment/99999/book",
            data={"start_time": "2026-12-06T10:00:00+08:00", "end_time": "2026-12-06T11:00:00+08:00"},
        )
        missing_get = client.get("/equipment/99999/book")
        negative_id_post = client.post(
            "/equipment/0/book",
            json={"start_time": "2026-12-06T10:00:00+08:00", "end_time": "2026-12-06T11:00:00+08:00"},
        )

    assert disabled_resp.status_code == 409
    assert "设备已停用，暂不可预约" in disabled_resp.text
    assert missing_post.status_code == 404
    assert missing_get.status_code == 404
    assert negative_id_post.status_code == 404
    assert _count_slots_and_audits(db_path) == (0, 0)


@pytest.mark.parametrize(
    ("slot_type", "attempt_start", "attempt_end"),
    [
        ("RESERVATION", "2026-12-06T10:00:00+08:00", "2026-12-06T12:00:00+08:00"),
        ("RESERVATION", "2026-12-06T09:30:00+08:00", "2026-12-06T10:30:00+08:00"),
        ("RESERVATION", "2026-12-06T11:30:00+08:00", "2026-12-06T12:30:00+08:00"),
        ("MAINTENANCE", "2026-12-06T10:30:00+08:00", "2026-12-06T11:30:00+08:00"),
        ("MAINTENANCE", "2026-12-06T09:30:00+08:00", "2026-12-06T12:30:00+08:00"),
    ],
)
def test_overlapping_active_reservation_or_maintenance_returns_409_while_cancelled_allows_rebook(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
    slot_type: str,
    attempt_start: str,
    attempt_end: str,
) -> None:
    with write_transaction(db_path) as conn:
        slot_id = int(
            conn.execute(
                """
                INSERT INTO time_slots (equipment_id, user_id, slot_type, status, start_time, end_time, created_at)
                VALUES (?, ?, ?, 'ACTIVE', '2026-12-06T10:00:00+08:00', '2026-12-06T12:00:00+08:00', '2026-12-05T09:00:00+08:00')
                """,
                (seeded_lab["equip_a"], seeded_lab["admin_id"], slot_type),
            ).lastrowid
        )

    _login_cookie(client, db_path, seeded_lab["member_id"])
    with frozen_clock(FIXED_NOW):
        conflict_resp = client.post(
            f"/equipment/{seeded_lab['equip_a']}/book",
            json={"start_time": attempt_start, "end_time": attempt_end},
        )
    assert conflict_resp.status_code == 409
    assert _count_slots_and_audits(db_path) == (1, 0)

    # Once cancelled, the released interval can be booked immediately.
    with write_transaction(db_path) as conn:
        conn.execute("UPDATE time_slots SET status = 'CANCELLED' WHERE id = ?", (slot_id,))

    with frozen_clock(FIXED_NOW):
        rebook_resp = client.post(
            f"/equipment/{seeded_lab['equip_a']}/book",
            json={"start_time": attempt_start, "end_time": attempt_end},
        )
    assert rebook_resp.status_code == 200
    assert _count_slots_and_audits(db_path) == (2, 1)


def test_audit_failure_rolls_back_reservation_in_same_transaction(
    db_path: Path,
    seeded_lab: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """RULE-07: Business insert and audit log must commit or roll back together."""
    from app.booking import service as booking_service

    def broken_audit(*_args: object, **_kwargs: object) -> int:
        raise RuntimeError("simulated audit write failure")

    monkeypatch.setattr(booking_service, "record_audit", broken_audit)

    with frozen_clock(FIXED_NOW), pytest.raises(RuntimeError, match="simulated audit write failure"):
        create_reservation(
            equipment_id=seeded_lab["equip_a"],
            user_id=seeded_lab["member_id"],
            start_time="2026-12-06T10:00:00+08:00",
            end_time="2026-12-06T11:00:00+08:00",
            purpose="事务回滚测试",
            db_path=db_path,
        )

    assert _count_slots_and_audits(db_path) == (0, 0)


def test_unauthenticated_and_session_payload_compatibility(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify unauthenticated guards + compatibility with both int and SessionPayload unsign_session."""
    equip_id = seeded_lab["equip_a"]
    member_id = seeded_lab["member_id"]

    # 1. Unauthenticated GET redirects to /login?next=...
    r_get = client.get(f"/equipment/{equip_id}/book", follow_redirects=False)
    assert r_get.status_code == 302
    assert r_get.headers["location"].startswith("/login?next=")

    # 2. Unauthenticated POST returns 401 and writes 0 rows
    r_post = client.post(
        f"/equipment/{equip_id}/book",
        data={"start_time": "2026-12-06T10:00:00+08:00", "end_time": "2026-12-06T11:00:00+08:00"},
        follow_redirects=False,
    )
    assert r_post.status_code == 401
    assert _count_slots_and_audits(db_path) == (0, 0)

    # 3. Direct unit check of resolve_session_identity for int, SessionPayload-like, bool, and invalid values
    class DummyPayload:
        def __init__(self, user_id: int, session_version: int) -> None:
            self.user_id = user_id
            self.session_version = session_version

    assert resolve_session_identity(7) == (7, None)
    assert resolve_session_identity(DummyPayload(7, 2)) == (7, 2)
    assert resolve_session_identity(True) is None
    assert resolve_session_identity(0) is None
    assert resolve_session_identity(DummyPayload(7, -1)) is None

    # 4. Simulate legacy int return from unsign_session -> succeeds for active user
    monkeypatch.setattr(booking_router_module, "unsign_session", lambda _tok: member_id)
    client.cookies.set(SESSION_COOKIE_NAME, "legacy-int-token")
    with frozen_clock(FIXED_NOW):
        r_legacy = client.post(
            f"/equipment/{equip_id}/book",
            json={"start_time": "2026-12-06T10:00:00+08:00", "end_time": "2026-12-06T11:00:00+08:00"},
        )
    assert r_legacy.status_code == 200

    # 5. Simulate mismatched session_version -> rejected (401)
    monkeypatch.setattr(booking_router_module, "unsign_session", lambda _tok: DummyPayload(member_id, 999))
    with frozen_clock(FIXED_NOW):
        r_revoked = client.post(
            f"/equipment/{equip_id}/book",
            json={"start_time": "2026-12-06T11:00:00+08:00", "end_time": "2026-12-06T12:00:00+08:00"},
        )
    assert r_revoked.status_code == 401

    # 6. Disabled user (is_active=0) -> rejected both at router and service level
    monkeypatch.setattr(booking_router_module, "unsign_session", lambda _tok: seeded_lab["inactive_id"])
    with frozen_clock(FIXED_NOW):
        r_inactive = client.post(
            f"/equipment/{equip_id}/book",
            json={"start_time": "2026-12-06T11:00:00+08:00", "end_time": "2026-12-06T12:00:00+08:00"},
        )
    assert r_inactive.status_code == 401
    with frozen_clock(FIXED_NOW), pytest.raises(BookingAuthError):
        create_reservation(
            equipment_id=equip_id,
            user_id=seeded_lab["inactive_id"],
            start_time="2026-12-06T11:00:00+08:00",
            end_time="2026-12-06T12:00:00+08:00",
            db_path=db_path,
        )
    assert _count_slots_and_audits(db_path) == (1, 1)


def test_direct_service_exceptions_for_us09_reuse(
    db_path: Path,
    seeded_lab: dict[str, Any],
) -> None:
    """Ensure app.booking.service.create_reservation exposes clean typed exceptions for US-09."""
    with frozen_clock(FIXED_NOW):
        created = create_reservation(
            equipment_id=seeded_lab["equip_a"],
            user_id=seeded_lab["admin_id"],
            start_time=format_iso(FIXED_NOW + timedelta(hours=1)),
            end_time=format_iso(FIXED_NOW + timedelta(hours=2)),
            purpose="管理员自用标定",
            db_path=db_path,
        )
        assert created["id"] == 1

        with pytest.raises(SlotConflictError):
            create_reservation(
                equipment_id=seeded_lab["equip_a"],
                user_id=seeded_lab["member_id"],
                start_time=format_iso(FIXED_NOW + timedelta(hours=1, minutes=30)),
                end_time=format_iso(FIXED_NOW + timedelta(hours=2, minutes=30)),
                db_path=db_path,
            )
        with pytest.raises(EquipmentDisabledError):
            create_reservation(
                equipment_id=seeded_lab["equip_disabled"],
                user_id=seeded_lab["member_id"],
                start_time=format_iso(FIXED_NOW + timedelta(hours=3)),
                end_time=format_iso(FIXED_NOW + timedelta(hours=4)),
                db_path=db_path,
            )
        with pytest.raises(EquipmentNotFoundError):
            create_reservation(
                equipment_id=88888,
                user_id=seeded_lab["member_id"],
                start_time=format_iso(FIXED_NOW + timedelta(hours=3)),
                end_time=format_iso(FIXED_NOW + timedelta(hours=4)),
                db_path=db_path,
            )
        with pytest.raises(BookingValidationError):
            create_reservation(
                equipment_id=seeded_lab["equip_a"],
                user_id=seeded_lab["member_id"],
                start_time=format_iso(FIXED_NOW + timedelta(hours=4)),
                end_time=format_iso(FIXED_NOW + timedelta(hours=3)),
                db_path=db_path,
            )


def test_non_integer_equipment_path_and_unauthenticated_html_post(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
) -> None:
    """Non-integer path IDs must authenticate first (302/401) and return 404 (not 422) when logged in."""
    unauth_get = client.get("/equipment/E001/book", follow_redirects=False)
    assert unauth_get.status_code == 302
    assert unauth_get.headers["location"].startswith("/login?next=")

    unauth_post_html = client.post(
        "/equipment/E001/book",
        data={"start_time": "2026-12-06T10:00", "end_time": "2026-12-06T11:00"},
        headers={"Accept": "text/html,application/xhtml+xml"},
        follow_redirects=False,
    )
    assert unauth_post_html.status_code == 401
    assert "请先登录" in unauth_post_html.text

    _login_cookie(client, db_path, seeded_lab["member_id"])
    auth_get_bad = client.get("/equipment/E001/book")
    auth_post_bad = client.post(
        "/equipment/E001/book",
        data={"start_time": "2026-12-06T10:00", "end_time": "2026-12-06T11:00"},
    )
    assert auth_get_bad.status_code == 404
    assert "未找到指定设备" in auth_get_bad.text
    assert auth_post_bad.status_code == 404
    assert _count_slots_and_audits(db_path) == (0, 0)


def test_ssr_disabled_page_prefill_normalization_and_conflict_rerender(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
) -> None:
    """Verify SSR disabled banner/button, +08:00 datetime-local normalization, and 409 form preservation."""
    _login_cookie(client, db_path, seeded_lab["member_id"])

    with frozen_clock(datetime(2026, 12, 5, 9, 29, 59, tzinfo=SHANGHAI_TZ)):
        # Default slot must have >= 5 min buffer (not 09:30 which is 1s away)
        default_page = client.get(f"/equipment/{seeded_lab['equip_a']}/book")
        assert default_page.status_code == 200
        assert 'value="2026-12-05T10:00"' in default_page.text
        assert 'min="2026-12-05T09:30"' in default_page.text

        # Canonical +08:00 query params normalize to YYYY-MM-DDTHH:MM for datetime-local
        prefilled = client.get(
            f"/equipment/{seeded_lab['equip_a']}/book"
            "?start_time=2026-12-06T10:00:00%2B08:00&end_time=2026-12-06T11:30:00%2B08:00"
        )
        assert prefilled.status_code == 200
        assert 'value="2026-12-06T10:00"' in prefilled.text
        assert 'value="2026-12-06T11:30"' in prefilled.text

        disabled_page = client.get(f"/equipment/{seeded_lab['equip_disabled']}/book")
        assert disabled_page.status_code == 200
        assert "设备已停用，暂不可预约" in disabled_page.text
        assert "disabled" in disabled_page.text

    with write_transaction(db_path) as conn:
        conn.execute(
            """
            INSERT INTO time_slots (equipment_id, user_id, slot_type, status, start_time, end_time, created_at)
            VALUES (?, ?, 'MAINTENANCE', 'ACTIVE', '2026-12-06T10:00:00+08:00', '2026-12-06T12:00:00+08:00', '2026-12-05T09:00:00+08:00')
            """,
            (seeded_lab["equip_a"], seeded_lab["admin_id"]),
        )

    with frozen_clock(FIXED_NOW):
        conflict_html = client.post(
            f"/equipment/{seeded_lab['equip_a']}/book",
            data={
                "start_time": "2026-12-06T10:30:00+08:00",
                "end_time": "2026-12-06T11:30:00+08:00",
                "purpose": "保留用户输入",
            },
        )
    assert conflict_html.status_code == 409
    assert "维护窗口" in conflict_html.text
    assert 'value="2026-12-06T10:30"' in conflict_html.text
    assert 'value="2026-12-06T11:30"' in conflict_html.text
    assert "保留用户输入" in conflict_html.text


def test_payload_edge_cases_and_revoked_legacy_int_session(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify non-dict JSON, unsupported Content-Type, duplicate form fields, control chars, and revoked legacy token."""
    equip_id = seeded_lab["equip_a"]
    member_id = seeded_lab["member_id"]
    _login_cookie(client, db_path, member_id)

    with frozen_clock(FIXED_NOW):
        r_json_list = client.post(f"/equipment/{equip_id}/book", json=["not", "a", "dict"])
        r_text_plain = client.post(
            f"/equipment/{equip_id}/book",
            content="start_time=2026-12-06T10:00&end_time=2026-12-06T11:00",
            headers={"Content-Type": "text/plain"},
        )
        r_dup_form = client.post(
            f"/equipment/{equip_id}/book",
            content="start_time=2026-12-06T10:00&start_time=2026-12-06T10:30&end_time=2026-12-06T11:00",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        r_ctrl_purpose = client.post(
            f"/equipment/{equip_id}/book",
            json={
                "start_time": "2026-12-06T10:00:00+08:00",
                "end_time": "2026-12-06T11:00:00+08:00",
                "purpose": "bad\x07bell",
            },
        )
    assert (
        r_json_list.status_code,
        r_text_plain.status_code,
        r_dup_form.status_code,
        r_ctrl_purpose.status_code,
    ) == (400, 400, 400, 400)
    assert _count_slots_and_audits(db_path) == (0, 0)

    # Struct payload missing session_version must be rejected; legacy int after session_version bump must also fail
    assert resolve_session_identity({"user_id": member_id, "session_version": None}) is None
    with write_transaction(db_path) as conn:
        conn.execute("UPDATE users SET session_version = 1 WHERE id = ?", (member_id,))

    monkeypatch.setattr(booking_router_module, "unsign_session", lambda _tok: member_id)
    client.cookies.set(SESSION_COOKIE_NAME, "legacy-int-after-logout")
    with frozen_clock(FIXED_NOW):
        r_after_logout = client.post(
            f"/equipment/{equip_id}/book",
            json={"start_time": "2026-12-06T10:00:00+08:00", "end_time": "2026-12-06T11:00:00+08:00"},
        )
    assert r_after_logout.status_code == 401
    assert _count_slots_and_audits(db_path) == (0, 0)
