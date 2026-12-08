"""Comprehensive parameterized tests for US-07, US-08 & US-09 (equipment schedule, reservation creation, time windows, 5-shape overlaps & cancel-rebook)."""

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
        ("overflow_year_9999_utc", "9999-12-31T23:00:00Z", "9999-12-31T23:30:00Z"),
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


OVERLAP_SHAPES = [
    ("exact_match", "2026-12-06T10:00:00+08:00", "2026-12-06T12:00:00+08:00"),
    ("left_partial_overlap", "2026-12-06T09:30:00+08:00", "2026-12-06T10:30:00+08:00"),
    ("right_partial_overlap", "2026-12-06T11:30:00+08:00", "2026-12-06T12:30:00+08:00"),
    ("inner_contained_overlap", "2026-12-06T10:30:00+08:00", "2026-12-06T11:30:00+08:00"),
    ("outer_enclosing_overlap", "2026-12-06T09:30:00+08:00", "2026-12-06T12:30:00+08:00"),
]


@pytest.mark.parametrize("slot_type", ["RESERVATION", "MAINTENANCE"])
@pytest.mark.parametrize(("shape_id", "attempt_start", "attempt_end"), OVERLAP_SHAPES)
def test_overlapping_active_reservation_or_maintenance_returns_409_while_cancelled_allows_rebook(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    slot_type: str,
    shape_id: str,
    attempt_start: str,
    attempt_end: str,
) -> None:
    """US-09 AC1 & AC3: Full 2 x 5 Cartesian coverage of RESERVATION/MAINTENANCE x 5 overlap shapes + cancel rebook."""
    owner_id = seeded_lab["member_id"] if slot_type == "RESERVATION" else seeded_lab["admin_id"]
    with write_transaction(db_path) as conn:
        slot_id = int(
            conn.execute(
                """
                INSERT INTO time_slots (
                    equipment_id, user_id, slot_type, status, start_time, end_time, purpose, created_at
                )
                VALUES (?, ?, ?, 'ACTIVE', '2026-12-06T10:00:00+08:00', '2026-12-06T12:00:00+08:00', ?, '2026-12-05T09:00:00+08:00')
                """,
                (seeded_lab["equip_a"], owner_id, slot_type, f"existing-{slot_type}"),
            ).lastrowid
        )

    # Second member attempts overlapping booking via BOTH JSON and SSR Form;
    # also guard get_equipment_for_booking to prove SSR 409 reuses transactional snapshot without extra DB read.
    _login_cookie(client, db_path, seeded_lab["other_member_id"])

    def _forbid_redundant_read(*_args: object, **_kwargs: object) -> dict[str, Any]:
        raise AssertionError("SSR 409 should reuse transactional equipment snapshot without extra read")

    with frozen_clock(FIXED_NOW):
        conflict_json = client.post(
            f"/equipment/{seeded_lab['equip_a']}/book",
            json={"start_time": attempt_start, "end_time": attempt_end, "purpose": f"{shape_id}-json"},
        )
        monkeypatch.setattr(booking_router_module, "get_equipment_for_booking", _forbid_redundant_read)
        conflict_form = client.post(
            f"/equipment/{seeded_lab['equip_a']}/book",
            data={"start_time": attempt_start, "end_time": attempt_end, "purpose": f"{shape_id}-form"},
        )

    assert conflict_json.status_code == 409, f"{slot_type}/{shape_id} JSON expected 409"
    json_body = conflict_json.json()
    assert json_body["conflict_slot_type"] == slot_type
    assert json_body["conflict_start_time"] == "2026-12-06T10:00:00+08:00"
    assert json_body["conflict_end_time"] == "2026-12-06T12:00:00+08:00"

    assert conflict_form.status_code == 409, f"{slot_type}/{shape_id} Form expected 409"
    expected_keyword = "维护窗口" if slot_type == "MAINTENANCE" else "有效预约"
    assert expected_keyword in json_body["detail"]
    assert expected_keyword in conflict_form.text
    assert _count_slots_and_audits(db_path) == (1, 0)

    # Verify original ACTIVE slot was never altered or auto-cancelled (RULE-04).
    with read_connection(db_path) as conn:
        existing = conn.execute("SELECT status, slot_type FROM time_slots WHERE id = ?", (slot_id,)).fetchone()
        assert existing["status"] == "ACTIVE"
        assert existing["slot_type"] == slot_type

    # US-09 AC3: Once cancelled, the released interval can be booked immediately by the new user.
    with write_transaction(db_path) as conn:
        conn.execute(
            """
            UPDATE time_slots
            SET status = 'CANCELLED',
                cancel_reason = '原计划变更释放时段',
                cancelled_by = ?,
                cancelled_at = '2026-12-05T09:10:00+08:00'
            WHERE id = ?
            """,
            (owner_id, slot_id),
        )

    with frozen_clock(FIXED_NOW):
        rebook_resp = client.post(
            f"/equipment/{seeded_lab['equip_a']}/book",
            data={"start_time": attempt_start, "end_time": attempt_end, "purpose": f"{shape_id}-rebook"},
        )
    assert rebook_resp.status_code == 200
    assert "预约创建成功" in rebook_resp.text
    assert _count_slots_and_audits(db_path) == (2, 1)

    with read_connection(db_path) as conn:
        cancelled_row = conn.execute("SELECT status, cancel_reason FROM time_slots WHERE id = ?", (slot_id,)).fetchone()
        new_row = conn.execute(
            "SELECT user_id, slot_type, status, start_time, end_time FROM time_slots WHERE id != ?",
            (slot_id,),
        ).fetchone()
        audit_row = conn.execute("SELECT actor_id, action, target_id FROM audit_logs").fetchone()
        assert cancelled_row["status"] == "CANCELLED"
        assert cancelled_row["cancel_reason"] == "原计划变更释放时段"
        assert new_row["user_id"] == seeded_lab["other_member_id"]
        assert new_row["slot_type"] == "RESERVATION"
        assert new_row["status"] == "ACTIVE"
        assert (new_row["start_time"], new_row["end_time"]) == (attempt_start, attempt_end)
        assert audit_row["actor_id"] == seeded_lab["other_member_id"]
        assert audit_row["action"] == "CREATE_RESERVATION"


def test_adjacent_to_active_maintenance_and_multiple_cancelled_slots_succeed(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
) -> None:
    """RULE-03 & uq_time_slots_active_exact: Adjacent to MAINTENANCE [10:00, 12:00) and multiple CANCELLED duplicates succeed."""
    equip_id = seeded_lab["equip_a"]
    with write_transaction(db_path) as conn:
        # Insert two historical CANCELLED slots on exact [10:00, 12:00) plus an ACTIVE MAINTENANCE on [10:00, 12:00)
        for idx in range(2):
            conn.execute(
                """
                INSERT INTO time_slots (
                    equipment_id, user_id, slot_type, status, start_time, end_time,
                    purpose, cancel_reason, cancelled_by, cancelled_at, created_at
                )
                VALUES (?, ?, 'RESERVATION', 'CANCELLED', '2026-12-06T10:00:00+08:00', '2026-12-06T12:00:00+08:00', ?, '改期', ?, '2026-12-05T09:05:00+08:00', '2026-12-05T09:00:00+08:00')
                """,
                (equip_id, seeded_lab["member_id"], f"hist-{idx}", seeded_lab["member_id"]),
            )
        maint_id = int(
            conn.execute(
                """
                INSERT INTO time_slots (
                    equipment_id, user_id, slot_type, status, start_time, end_time, purpose, created_at
                )
                VALUES (?, ?, 'MAINTENANCE', 'ACTIVE', '2026-12-06T10:00:00+08:00', '2026-12-06T12:00:00+08:00', '激光器校准', '2026-12-05T09:00:00+08:00')
                """,
                (equip_id, seeded_lab["admin_id"]),
            ).lastrowid
        )

    _login_cookie(client, db_path, seeded_lab["other_member_id"])
    with frozen_clock(FIXED_NOW):
        # Immediately before maintenance: [09:00, 10:00) -> 200
        r_before = client.post(
            f"/equipment/{equip_id}/book",
            json={"start_time": "2026-12-06T09:00:00+08:00", "end_time": "2026-12-06T10:00:00+08:00"},
        )
        # Immediately after maintenance: [12:00, 13:00) -> 200
        r_after = client.post(
            f"/equipment/{equip_id}/book",
            json={"start_time": "2026-12-06T12:00:00+08:00", "end_time": "2026-12-06T13:00:00+08:00"},
        )
        assert (r_before.status_code, r_after.status_code) == (200, 200)

        # Cancel maintenance and re-book exact [10:00, 12:00) even with 3 CANCELLED rows already at [10:00, 12:00)
        with write_transaction(db_path) as conn:
            conn.execute(
                "UPDATE time_slots SET status = 'CANCELLED', cancel_reason = '提前完成校准' WHERE id = ?",
                (maint_id,),
            )

        r_exact_rebook = client.post(
            f"/equipment/{equip_id}/book",
            json={"start_time": "2026-12-06T10:00:00+08:00", "end_time": "2026-12-06T12:00:00+08:00"},
        )
        assert r_exact_rebook.status_code == 200

    with read_connection(db_path) as conn:
        active_count = int(conn.execute("SELECT COUNT(*) FROM time_slots WHERE status = 'ACTIVE'").fetchone()[0])
        cancelled_count = int(conn.execute("SELECT COUNT(*) FROM time_slots WHERE status = 'CANCELLED'").fetchone()[0])
        audit_count = int(conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0])
    assert (active_count, cancelled_count, audit_count) == (3, 3, 3)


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


def test_unauthenticated_and_session_payload_guard_contract(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
) -> None:
    """Verify unauthenticated guards and the production SessionPayload guard contract."""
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

    # 4. A valid signed session with the current database session_version succeeds.
    _login_cookie(client, db_path, member_id)
    with frozen_clock(FIXED_NOW):
        r_valid_session = client.post(
            f"/equipment/{equip_id}/book",
            json={"start_time": "2026-12-06T10:00:00+08:00", "end_time": "2026-12-06T11:00:00+08:00"},
        )
    assert r_valid_session.status_code == 200

    # 5. Incrementing the database generation invalidates the previously signed cookie.
    with write_transaction(db_path) as conn:
        conn.execute(
            "UPDATE users SET session_version = session_version + 1 WHERE id = ?",
            (member_id,),
        )
    with frozen_clock(FIXED_NOW):
        r_revoked = client.post(
            f"/equipment/{equip_id}/book",
            json={"start_time": "2026-12-06T11:00:00+08:00", "end_time": "2026-12-06T12:00:00+08:00"},
        )
    assert r_revoked.status_code == 401

    # 6. Disabled user (is_active=0) -> rejected both at router and service level.
    _login_cookie(client, db_path, seeded_lab["inactive_id"])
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


@pytest.mark.parametrize(
    "invalid_equipment_id", ["E001", "\N{SUPERSCRIPT TWO}"], ids=["text", "digit-not-int"]
)
def test_non_integer_equipment_path_and_unauthenticated_html_post(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
    invalid_equipment_id: str,
) -> None:
    """Invalid path IDs must authenticate first and return 404 when logged in."""
    booking_path = f"/equipment/{invalid_equipment_id}/book"
    unauth_get = client.get(booking_path, follow_redirects=False)
    assert unauth_get.status_code == 302
    assert unauth_get.headers["location"].startswith("/login?next=")

    unauth_post_html = client.post(
        booking_path,
        data={"start_time": "2026-12-06T10:00", "end_time": "2026-12-06T11:00"},
        headers={"Accept": "text/html,application/xhtml+xml"},
        follow_redirects=False,
    )
    assert unauth_post_html.status_code == 401
    assert "请先登录后再提交预约" in unauth_post_html.text
    assert "未找到指定设备" not in unauth_post_html.text

    _login_cookie(client, db_path, seeded_lab["member_id"])
    auth_get_bad = client.get(booking_path)
    auth_post_bad = client.post(
        booking_path,
        data={"start_time": "2026-12-06T10:00", "end_time": "2026-12-06T11:00"},
    )
    auth_post_bad_json = client.post(
        booking_path,
        json={"start_time": "2026-12-06T10:00", "end_time": "2026-12-06T11:00"},
    )
    missing_invalid_json = client.post(
        "/equipment/99999/book",
        json={"start_time": "", "end_time": ""},
    )
    missing_invalid_form = client.post(
        "/equipment/99999/book",
        data={"start_time": "", "end_time": ""},
    )
    assert auth_get_bad.status_code == 404
    assert "未找到指定设备" in auth_get_bad.text
    assert auth_post_bad.status_code == 404
    assert auth_post_bad_json.status_code == 404
    assert auth_post_bad_json.json() == {"detail": "设备不存在"}
    assert missing_invalid_json.status_code == 404
    assert missing_invalid_form.status_code == 404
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


def test_payload_edge_cases_and_revoked_session_version(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
) -> None:
    """Verify payload boundaries and that a session bump invalidates the prior signed token."""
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

    # Struct payload missing session_version must be rejected; a prior signed token must be revoked by a version bump.
    assert resolve_session_identity({"user_id": member_id, "session_version": None}) is None
    _login_cookie(client, db_path, member_id)
    with write_transaction(db_path) as conn:
        conn.execute("UPDATE users SET session_version = 1 WHERE id = ?", (member_id,))

    with frozen_clock(FIXED_NOW):
        r_after_logout = client.post(
            f"/equipment/{equip_id}/book",
            json={"start_time": "2026-12-06T10:00:00+08:00", "end_time": "2026-12-06T11:00:00+08:00"},
        )
    assert r_after_logout.status_code == 401
    assert _count_slots_and_audits(db_path) == (0, 0)


def test_review_hardening_toctou_auth_deps_db_path_prefill_and_integrity_fallback(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cover blind-hunter edge cases: lock-time session_version TOCTOU, auth_deps, app.state.db_path, prefill & IntegrityError."""
    import sqlite3
    import sys
    import types
    from fastapi import HTTPException
    from app.booking import service as booking_service
    from app.db import init_db
    from app.main import app as fastapi_app

    equip_id = seeded_lab["equip_a"]
    member_id = seeded_lab["member_id"]

    # 1. Lock-time session_version TOCTOU check inside create_reservation
    with write_transaction(db_path) as conn:
        conn.execute("UPDATE users SET session_version = 2 WHERE id = ?", (member_id,))
    with frozen_clock(FIXED_NOW), pytest.raises(BookingAuthError, match="登录会话已失效"):
        create_reservation(
            equipment_id=equip_id,
            user_id=member_id,
            start_time="2026-12-06T10:00:00+08:00",
            end_time="2026-12-06T11:00:00+08:00",
            expected_session_version=1,
            db_path=db_path,
        )
    assert _count_slots_and_audits(db_path) == (0, 0)

    # 2. Single query param ?start_time=... auto-aligns end_time (+60m), overflow query degrades cleanly, and max_start = max_end - 30m
    _login_cookie(client, db_path, member_id)
    with frozen_clock(FIXED_NOW):
        single_q = client.get(f"/equipment/{equip_id}/book?start_time=2026-12-08T14:00")
        assert single_q.status_code == 200
        assert 'value="2026-12-08T14:00"' in single_q.text
        assert 'value="2026-12-08T15:00"' in single_q.text
        assert 'max="2026-12-12T08:30"' in single_q.text
        assert 'max="2026-12-12T09:00"' in single_q.text

        overflow_q = client.get(f"/equipment/{equip_id}/book?start_time=9999-12-31T23:00:00Z")
        assert overflow_q.status_code == 200

    # 3. Epic 1 app.auth.deps.get_current_user delegation (missing is_active allowed, None/0 rejected, 5xx propagated)
    from app.auth import deps as real_auth_deps
    original_get_current_user = real_auth_deps.get_current_user

    class MinimalAuthUser:
        def __init__(self, uid: int, *, include_active: bool = False, active_val: object = 1) -> None:
            self.id = uid
            self.username = "member_lhw"
            self.display_name = "刘昊文"
            self.role = "MEMBER"
            if include_active:
                self.is_active = active_val

    monkeypatch.setattr(
        real_auth_deps,
        "get_current_user",
        lambda _req: MinimalAuthUser(member_id, include_active=False),
    )

    with frozen_clock(FIXED_NOW):
        delegated_ok = client.get(f"/equipment/{equip_id}/book")
        assert delegated_ok.status_code == 200

        monkeypatch.setattr(
            real_auth_deps,
            "get_current_user",
            lambda _req: MinimalAuthUser(member_id, include_active=True, active_val=None),
        )
        delegated_none = client.post(
            f"/equipment/{equip_id}/book",
            json={"start_time": "2026-12-06T10:00:00+08:00", "end_time": "2026-12-06T11:00:00+08:00"},
        )
        assert delegated_none.status_code == 401

        def _raise_401(_req: object) -> None:
            raise HTTPException(status_code=401, detail="unauth")

        monkeypatch.setattr(real_auth_deps, "get_current_user", _raise_401)
        assert client.get(f"/equipment/{equip_id}/book", follow_redirects=False).status_code == 302

        def _raise_503(_req: object) -> None:
            raise HTTPException(status_code=503, detail="maintenance")

        monkeypatch.setattr(real_auth_deps, "get_current_user", _raise_503)
        assert client.get(f"/equipment/{equip_id}/book").status_code == 503

    monkeypatch.setattr(real_auth_deps, "get_current_user", original_get_current_user)

    # 4. request.app.state.db_path override (architecture.md §5)
    alt_db = tmp_path / "alt_state.db"
    init_db(alt_db)
    with frozen_clock(FIXED_NOW), write_transaction(alt_db) as conn:
        alt_uid = create_user(conn, username="alt_u", display_name="Alt", password="AltPass#123")
        ts = now_iso()
        alt_eq = int(
            conn.execute(
                "INSERT INTO equipment (code, name, status, created_at, updated_at) VALUES ('ALT-1', '状态注入设备', 'AVAILABLE', ?, ?)",
                (ts, ts),
            ).lastrowid
        )
    fastapi_app.state.db_path = alt_db
    try:
        client.cookies.set(SESSION_COOKIE_NAME, _make_session_token(alt_db, alt_uid))
        with frozen_clock(FIXED_NOW):
            alt_resp = client.post(
                f"/equipment/{alt_eq}/book",
                json={"start_time": "2026-12-06T10:00:00+08:00", "end_time": "2026-12-06T11:00:00+08:00"},
            )
        assert alt_resp.status_code == 200
        assert _count_slots_and_audits(alt_db) == (1, 1)
        assert _count_slots_and_audits(db_path) == (0, 0)
    finally:
        delattr(fastapi_app.state, "db_path")

    # 5. Defensive uq_time_slots_active_exact IntegrityError fallback preserves conflict_slot & MAINTENANCE label
    with write_transaction(db_path) as conn:
        conn.execute(
            """
            INSERT INTO time_slots (equipment_id, user_id, slot_type, status, start_time, end_time, created_at)
            VALUES (?, ?, 'MAINTENANCE', 'ACTIVE', '2026-12-06T10:00:00+08:00', '2026-12-06T12:00:00+08:00', '2026-12-05T09:00:00+08:00')
            """,
            (equip_id, seeded_lab["admin_id"]),
        )

    real_write_tx = booking_service.write_transaction
    from contextlib import contextmanager

    class _RaceSimConn:
        """Simulate pre-check returning None once, then INSERT hitting uq_time_slots_active_exact."""

        def __init__(self, inner: sqlite3.Connection) -> None:
            self._inner = inner
            self._skipped_first_conflict_select = False

        def execute(self, sql: str, params: tuple[Any, ...] = ()) -> Any:
            if "FROM time_slots" in sql and not self._skipped_first_conflict_select:
                self._skipped_first_conflict_select = True

                class _EmptyCursor:
                    @staticmethod
                    def fetchone() -> None:
                        return None

                return _EmptyCursor()
            return self._inner.execute(sql, params)

    @contextmanager
    def _simulated_race_tx(target_db: Path | str | None = None):
        with real_write_tx(target_db) as real_conn:
            yield _RaceSimConn(real_conn)

    monkeypatch.setattr(booking_service, "write_transaction", _simulated_race_tx)
    with frozen_clock(FIXED_NOW), pytest.raises(SlotConflictError) as exc_info:
        create_reservation(
            equipment_id=equip_id,
            user_id=member_id,
            start_time="2026-12-06T10:00:00+08:00",
            end_time="2026-12-06T12:00:00+08:00",
            db_path=db_path,
        )
    assert "维护窗口" in exc_info.value.message
    assert exc_info.value.conflict_slot is not None
    assert exc_info.value.conflict_slot["slot_type"] == "MAINTENANCE"


def test_pr_review_regressions_latest_slot_prefill_clamp_int64_overflow_and_surrogates(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
) -> None:
    """Cover PR #10 & PR #13 review items:
    1. Latest legal start_time (08:30 before 09:00 +7d ceiling) clamps prefilled end_time to 09:00 and books 200.
    2. Equipment IDs exceeding SQLite signed INT64 max return 404 (never OverflowError 500) on GET/POST & service.
    3. Lone UTF-16 surrogates in purpose return 400 BookingValidationError (never UnicodeEncodeError 500).
    4. Non-existent equipment IDs combined with invalid payloads consistently return 404 across HTML & JSON.
    """
    from app.booking.service import get_equipment_for_booking, validate_purpose

    equip_id = seeded_lab["equip_a"]
    member_id = seeded_lab["member_id"]
    _login_cookie(client, db_path, member_id)

    # 1. Latest legal start_time prefill clamping (FIXED_NOW = 2026-12-05T09:00 -> ceiling 2026-12-12T09:00)
    with frozen_clock(FIXED_NOW):
        latest_page = client.get(f"/equipment/{equip_id}/book?start_time=2026-12-12T08:30")
        assert latest_page.status_code == 200
        assert 'name="start_time"' in latest_page.text
        assert 'value="2026-12-12T08:30"' in latest_page.text
        assert 'value="2026-12-12T09:00"' in latest_page.text
        assert 'value="2026-12-12T09:30"' not in latest_page.text

        submit_latest = client.post(
            f"/equipment/{equip_id}/book",
            data={
                "start_time": "2026-12-12T08:30",
                "end_time": "2026-12-12T09:00",
                "purpose": "最晚合法30分钟窗口表单回归",
            },
        )
        assert submit_latest.status_code == 200
        assert "预约创建成功" in submit_latest.text
    assert _count_slots_and_audits(db_path) == (1, 1)

    # 2. SQLite signed INT64 overflow equipment_id (> 2**63 - 1) -> 404 everywhere
    huge_id = str((1 << 63) + 42)
    with frozen_clock(FIXED_NOW):
        assert client.get(f"/equipment/{huge_id}/book").status_code == 404
        assert client.get(f"/equipment/{huge_id}/book", headers={"Accept": "application/json"}).status_code == 404
        assert (
            client.post(
                f"/equipment/{huge_id}/book",
                data={"start_time": "2026-12-06T10:00", "end_time": "2026-12-06T11:00"},
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/equipment/{huge_id}/book",
                json={"start_time": "2026-12-06T10:00:00+08:00", "end_time": "2026-12-06T11:00:00+08:00"},
            ).status_code
            == 404
        )
        with pytest.raises(EquipmentNotFoundError):
            get_equipment_for_booking(int(huge_id), db_path=db_path)
        with pytest.raises(EquipmentNotFoundError):
            create_reservation(
                equipment_id=int(huge_id),
                user_id=member_id,
                start_time="2026-12-06T10:00:00+08:00",
                end_time="2026-12-06T11:00:00+08:00",
                db_path=db_path,
            )

    # 3. Unencodable UTF-16 lone surrogate in purpose -> 400 BookingValidationError, zero DB writes
    with pytest.raises(BookingValidationError, match="代理字符"):
        validate_purpose("bad\ud800surrogate")
    with frozen_clock(FIXED_NOW), pytest.raises(BookingValidationError, match="代理字符"):
        create_reservation(
            equipment_id=equip_id,
            user_id=member_id,
            start_time="2026-12-06T10:00:00+08:00",
            end_time="2026-12-06T11:00:00+08:00",
            purpose="bad\udfffvalue",
            db_path=db_path,
        )

    # 4. Non-existent equipment ID + invalid payload -> consistent 404 across HTML & JSON
    with frozen_clock(FIXED_NOW):
        html_missing_bad_json = client.post(
            "/equipment/999999/book",
            content="{malformed",
            headers={"Content-Type": "application/json", "Accept": "text/html"},
        )
        json_missing_bad_json = client.post(
            "/equipment/999999/book",
            content="{malformed",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
        )
        html_missing_dup = client.post(
            "/equipment/999999/book",
            content="start_time=bad&start_time=dup",
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "text/html"},
        )
        json_missing_dup = client.post(
            "/equipment/999999/book",
            content="start_time=bad&start_time=dup",
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        )
    assert (
        html_missing_bad_json.status_code,
        json_missing_bad_json.status_code,
        html_missing_dup.status_code,
        json_missing_dup.status_code,
    ) == (404, 404, 404, 404)
    assert _count_slots_and_audits(db_path) == (1, 1)


# ---------------------------------------------------------------------------
# US-07 (3-1-equipment-schedule): Single-equipment daily schedule tests
# ---------------------------------------------------------------------------


def _insert_raw_slot(
    db_path: Path,
    *,
    equipment_id: int,
    user_id: int,
    slot_type: str,
    status: str,
    start_time: str,
    end_time: str,
    purpose: str = "",
    cancel_reason: str | None = None,
) -> int:
    """Insert a reservation or maintenance row directly for US-07 schedule verification."""
    with write_transaction(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO time_slots (
                equipment_id, user_id, slot_type, status, start_time, end_time,
                purpose, cancel_reason, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                equipment_id,
                user_id,
                slot_type,
                status,
                start_time,
                end_time,
                purpose,
                cancel_reason,
                "2026-12-05T09:00:00+08:00",
            ),
        )
        return int(cursor.lastrowid)


def test_us07_schedule_auth_guard_redirects_html_and_401_json(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
) -> None:
    """RULE-05 & FR-02: Unauthenticated / inactive / revoked sessions cannot view schedules."""
    equip_id = seeded_lab["equip_a"]

    # 1. Anonymous browser GET -> 302 redirect to /login?next=... (including non-numeric ID, no 422 leak)
    r_html = client.get(f"/equipment/{equip_id}/schedule?date=2026-12-06", follow_redirects=False)
    assert r_html.status_code == 302
    assert r_html.headers["location"].startswith("/login?next=")
    assert "schedule" in r_html.headers["location"]

    r_non_int = client.get("/equipment/E001/schedule", follow_redirects=False)
    assert r_non_int.status_code == 302

    # 2. Anonymous JSON GET -> 401
    r_json = client.get(
        f"/equipment/{equip_id}/schedule?date=2026-12-06",
        headers={"Accept": "application/json"},
        follow_redirects=False,
    )
    assert r_json.status_code == 401

    # 3. Disabled account cookie -> 302 / 401
    _login_cookie(client, db_path, seeded_lab["inactive_id"])
    assert client.get(f"/equipment/{equip_id}/schedule", follow_redirects=False).status_code == 302
    assert (
        client.get(
            f"/equipment/{equip_id}/schedule",
            headers={"Accept": "application/json"},
            follow_redirects=False,
        ).status_code
        == 401
    )

    # 4. Revoked session_version token -> 302 / 401
    stale_token = _make_session_token(db_path, seeded_lab["member_id"])
    with write_transaction(db_path) as conn:
        conn.execute("UPDATE users SET session_version = session_version + 1 WHERE id = ?", (seeded_lab["member_id"],))
    client.cookies.set(SESSION_COOKIE_NAME, stale_token)
    assert client.get(f"/equipment/{equip_id}/schedule", follow_redirects=False).status_code == 302
    assert (
        client.get(
            f"/equipment/{equip_id}/schedule",
            headers={"Accept": "application/json"},
            follow_redirects=False,
        ).status_code
        == 401
    )


def test_us07_ac1_active_reservation_and_maintenance_ordered_while_cancelled_hidden(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
) -> None:
    """US-07 AC 1: Distinguish ACTIVE '预约' vs '维护' in ascending start_time order and hide CANCELLED rows."""
    equip_a = seeded_lab["equip_a"]
    equip_b = seeded_lab["equip_b"]

    # Insert out of chronological order + cancelled slots + another equipment's slot
    _insert_raw_slot(
        db_path,
        equipment_id=equip_a,
        user_id=seeded_lab["other_member_id"],
        slot_type="RESERVATION",
        status="ACTIVE",
        start_time="2026-12-06T14:00:00+08:00",
        end_time="2026-12-06T15:30:00+08:00",
        purpose="下午预约",
    )
    _insert_raw_slot(
        db_path,
        equipment_id=equip_a,
        user_id=seeded_lab["admin_id"],
        slot_type="MAINTENANCE",
        status="ACTIVE",
        start_time="2026-12-06T09:00:00+08:00",
        end_time="2026-12-06T10:30:00+08:00",
        purpose="激光功率计定期校准",
    )
    _insert_raw_slot(
        db_path,
        equipment_id=equip_a,
        user_id=seeded_lab["member_id"],
        slot_type="RESERVATION",
        status="CANCELLED",
        start_time="2026-12-06T11:00:00+08:00",
        end_time="2026-12-06T12:00:00+08:00",
        purpose="已取消预约绝不可见",
        cancel_reason="临时取消",
    )
    _insert_raw_slot(
        db_path,
        equipment_id=equip_a,
        user_id=seeded_lab["admin_id"],
        slot_type="MAINTENANCE",
        status="CANCELLED",
        start_time="2026-12-06T16:00:00+08:00",
        end_time="2026-12-06T17:00:00+08:00",
        purpose="已取消维护绝不可见",
        cancel_reason="改期",
    )
    _insert_raw_slot(
        db_path,
        equipment_id=equip_b,
        user_id=seeded_lab["other_member_id"],
        slot_type="RESERVATION",
        status="ACTIVE",
        start_time="2026-12-06T12:30:00+08:00",
        end_time="2026-12-06T13:30:00+08:00",
        purpose="其他设备占用",
    )

    _login_cookie(client, db_path, seeded_lab["member_id"])
    with frozen_clock(FIXED_NOW):
        resp = client.get(f"/equipment/{equip_a}/schedule?date=2026-12-06")
        resp_json = client.get(
            f"/equipment/{equip_a}/schedule?date=2026-12-06",
            headers={"Accept": "application/json"},
        )

    assert resp.status_code == 200
    html = resp.text
    # Pure SSR rule verification (RULE-09)
    assert "/static/style.css" in html
    assert "cdn." not in html.lower()
    assert "localstorage" not in html.lower()

    # Active maintenance & active reservation both rendered with distinct badges and HH:MM times in ascending order
    assert 'data-slot-type="MAINTENANCE"' in html
    assert 'data-slot-type="RESERVATION"' in html
    assert '<span class="badge badge-maintenance">维护</span>' in html
    assert '<span class="badge badge-reservation">预约</span>' in html
    assert "09:00" in html and "10:30" in html
    assert "14:00" in html and "15:30" in html
    assert "激光功率计定期校准" in html
    assert "罗永煌" in html
    assert html.index("09:00") < html.index("14:00")

    # Cancelled rows & other equipment rows must never appear
    assert "11:00" not in html and "12:00" not in html
    assert "16:00" not in html and "17:00" not in html
    assert "12:30" not in html and "13:30" not in html
    assert "已取消预约绝不可见" not in html
    assert "已取消维护绝不可见" not in html

    assert resp_json.status_code == 200
    payload = resp_json.json()
    assert payload["date"] == "2026-12-06"
    assert payload["total_active_count"] == 2
    assert payload["reservation_count"] == 1
    assert payload["maintenance_count"] == 1
    assert [(s["slot_type"], s["type_label"], s["start_hm"], s["end_hm"]) for s in payload["slots"]] == [
        ("MAINTENANCE", "维护", "09:00", "10:30"),
        ("RESERVATION", "预约", "14:00", "15:30"),
    ]


def test_us07_ac2_adjacent_slots_and_midnight_boundaries_preserved_in_order(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
) -> None:
    """US-07 AC 2 & BR-03: Adjacent [10:00, 11:00) and [11:00, 12:00) coexist in exact order; exact-midnight neighbors do not bleed."""
    equip_a = seeded_lab["equip_a"]

    # Previous day ending at exact 00:00 of 2026-12-06 -> must NOT appear on 2026-12-06
    _insert_raw_slot(
        db_path,
        equipment_id=equip_a,
        user_id=seeded_lab["member_id"],
        slot_type="RESERVATION",
        status="ACTIVE",
        start_time="2026-12-05T22:00:00+08:00",
        end_time="2026-12-06T00:00:00+08:00",
    )
    # Insert second adjacent slot BEFORE first to verify deterministic ORDER BY start_time ASC, id ASC
    _insert_raw_slot(
        db_path,
        equipment_id=equip_a,
        user_id=seeded_lab["other_member_id"],
        slot_type="RESERVATION",
        status="ACTIVE",
        start_time="2026-12-06T11:00:00+08:00",
        end_time="2026-12-06T12:00:00+08:00",
    )
    _insert_raw_slot(
        db_path,
        equipment_id=equip_a,
        user_id=seeded_lab["member_id"],
        slot_type="RESERVATION",
        status="ACTIVE",
        start_time="2026-12-06T10:00:00+08:00",
        end_time="2026-12-06T11:00:00+08:00",
    )
    _insert_raw_slot(
        db_path,
        equipment_id=equip_a,
        user_id=seeded_lab["admin_id"],
        slot_type="MAINTENANCE",
        status="ACTIVE",
        start_time="2026-12-06T12:00:00+08:00",
        end_time="2026-12-06T13:00:00+08:00",
        purpose="午间相邻维护",
    )
    # Next day starting at exact 00:00 of 2026-12-07 -> must NOT appear on 2026-12-06
    _insert_raw_slot(
        db_path,
        equipment_id=equip_a,
        user_id=seeded_lab["member_id"],
        slot_type="RESERVATION",
        status="ACTIVE",
        start_time="2026-12-07T00:00:00+08:00",
        end_time="2026-12-07T01:00:00+08:00",
    )

    _login_cookie(client, db_path, seeded_lab["member_id"])
    with frozen_clock(FIXED_NOW):
        resp = client.get(f"/equipment/{equip_a}/schedule?date=2026-12-06")
        resp_json = client.get(
            f"/equipment/{equip_a}/schedule?date=2026-12-06",
            headers={"Accept": "application/json"},
        )

    assert resp.status_code == 200
    assert resp_json.status_code == 200
    slots = resp_json.json()["slots"]
    assert [(s["start_hm"], s["end_hm"], s["slot_type"]) for s in slots] == [
        ("10:00", "11:00", "RESERVATION"),
        ("11:00", "12:00", "RESERVATION"),
        ("12:00", "13:00", "MAINTENANCE"),
    ]

    pos_first = resp.text.index("<code>10:00</code> – <code>11:00</code>")
    pos_second = resp.text.index("<code>11:00</code> – <code>12:00</code>")
    pos_third = resp.text.index("<code>12:00</code> – <code>13:00</code>")
    assert pos_first < pos_second < pos_third
    assert "22:00" not in resp.text
    assert "01:00" not in resp.text


def test_us07_cross_midnight_and_multiday_maintenance_visible_and_hits_composite_index(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
) -> None:
    """RULE-03: Half-open day query captures cross-midnight/multi-day maintenance and uses idx_time_slots_equip_active_range."""
    equip_a = seeded_lab["equip_a"]

    # Cross-midnight maintenance: starts 2026-12-05 22:00, ends 2026-12-06 02:30
    _insert_raw_slot(
        db_path,
        equipment_id=equip_a,
        user_id=seeded_lab["admin_id"],
        slot_type="MAINTENANCE",
        status="ACTIVE",
        start_time="2026-12-05T22:00:00+08:00",
        end_time="2026-12-06T02:30:00+08:00",
        purpose="夜间跨零点低温泵抽真空维护",
    )
    # Multi-day maintenance: spans 2026-12-07 18:00 -> 2026-12-09 08:00 (covers entire 2026-12-08)
    _insert_raw_slot(
        db_path,
        equipment_id=equip_a,
        user_id=seeded_lab["admin_id"],
        slot_type="MAINTENANCE",
        status="ACTIVE",
        start_time="2026-12-07T18:00:00+08:00",
        end_time="2026-12-09T08:00:00+08:00",
        purpose="跨多日年度主镜深度检修",
    )

    _login_cookie(client, db_path, seeded_lab["member_id"])
    with frozen_clock(FIXED_NOW):
        day5 = client.get(f"/equipment/{equip_a}/schedule?date=2026-12-05")
        day6 = client.get(f"/equipment/{equip_a}/schedule?date=2026-12-06")
        day8 = client.get(f"/equipment/{equip_a}/schedule?date=2026-12-08")

    for page in (day5, day6):
        assert page.status_code == 200
        assert "夜间跨零点低温泵抽真空维护" in page.text
        assert "2026-12-05 22:00" in page.text
        assert "2026-12-06 02:30" in page.text
        assert "（跨日）" in page.text

    assert day8.status_code == 200
    assert "跨多日年度主镜深度检修" in day8.text
    assert "2026-12-07 18:00" in day8.text
    assert "2026-12-09 08:00" in day8.text
    assert "夜间跨零点低温泵抽真空维护" not in day8.text

    # Verify SQLite query planner uses idx_time_slots_equip_active_range (no substr full scan)
    with read_connection(db_path) as conn:
        plan_rows = conn.execute(
            """
            EXPLAIN QUERY PLAN
            SELECT ts.id, ts.slot_type, ts.status, ts.start_time, ts.end_time, ts.purpose, u.display_name
            FROM time_slots AS ts
            JOIN users AS u ON u.id = ts.user_id
            WHERE ts.equipment_id = ?
              AND ts.status = 'ACTIVE'
              AND ts.start_time < ?
              AND ts.end_time > ?
            ORDER BY ts.start_time ASC, ts.id ASC
            """,
            (equip_a, "2026-12-07T00:00:00+08:00", "2026-12-06T00:00:00+08:00"),
        ).fetchall()
    plan_text = " | ".join(" ".join(str(col) for col in row) for row in plan_rows)
    assert "idx_time_slots_equip_active_range" in plan_text


def test_us07_ac3_default_controllable_beijing_clock_quick_7days_and_disabled_equipment(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
) -> None:
    """US-07 AC 3 & BR-06: Omitting date uses app.clock.now() Beijing date (even when UTC is previous day); 7-day quick links & DISABLED schedule work."""
    equip_a = seeded_lab["equip_a"]
    equip_disabled = seeded_lab["equip_disabled"]

    # 2026-12-09T00:20:00+08:00 corresponds to 2026-12-08T16:20:00Z -> verifies Beijing date 2026-12-09!
    early_beijing_morning = datetime(2026, 12, 9, 0, 20, 0, tzinfo=SHANGHAI_TZ)
    _insert_raw_slot(
        db_path,
        equipment_id=equip_a,
        user_id=seeded_lab["other_member_id"],
        slot_type="RESERVATION",
        status="ACTIVE",
        start_time="2026-12-09T09:30:00+08:00",
        end_time="2026-12-09T11:00:00+08:00",
    )
    _insert_raw_slot(
        db_path,
        equipment_id=equip_disabled,
        user_id=seeded_lab["member_id"],
        slot_type="RESERVATION",
        status="ACTIVE",
        start_time="2026-12-09T14:00:00+08:00",
        end_time="2026-12-09T15:00:00+08:00",
    )

    _login_cookie(client, db_path, seeded_lab["member_id"])
    with frozen_clock(early_beijing_morning):
        default_page = client.get(f"/equipment/{equip_a}/schedule")
        empty_next_day = client.get(f"/equipment/{equip_a}/schedule?date=2026-12-10")
        disabled_page = client.get(f"/equipment/{equip_disabled}/schedule")

    assert default_page.status_code == 200
    assert "2026-12-09 有效占用日程" in default_page.text
    assert "09:30" in default_page.text and "11:00" in default_page.text
    # Jump-to-booking main link carries selected bookable date & detail link for AVAILABLE equipment
    assert f'href="/equipment/{equip_a}/book?date=2026-12-09"' in default_page.text
    assert f'href="/equipment/{equip_a}"' in default_page.text
    # 7-day quick date switcher starting from controllable Beijing today (2026-12-09 .. 2026-12-15)
    for offset in range(7):
        expected_day = (early_beijing_morning.date() + timedelta(days=offset)).isoformat()
        assert f"/equipment/{equip_a}/schedule?date={expected_day}" in default_page.text

    # Empty day friendly message
    assert empty_next_day.status_code == 200
    assert "暂无有效预约或维护占用" in empty_next_day.text

    # DISABLED equipment preserves existing ACTIVE slots on schedule but hides active booking jump button (BR-06)
    assert disabled_page.status_code == 200
    assert "已停用 (DISABLED)" in disabled_page.text
    assert "14:00" in disabled_page.text and "15:00" in disabled_page.text
    assert f'/equipment/{equip_disabled}/book' not in disabled_page.text


@pytest.mark.parametrize(
    "bad_date_query",
    [
        "date=",
        "date=%20%20%20",
        "date=not-a-date",
        "date=2026-02-30",
        "date=2026-13-01",
        "date=2026/12/06",
        "date=2026-12-6",
        "date=20261206",
        "date=2026-W49-6",
        "date=2026-12-06T10:00",
        "date=9999-12-31",
        "date=2026-12-06&date=2026-12-07",
    ],
)
def test_us07_invalid_date_returns_400_in_html_and_json(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
    bad_date_query: str,
) -> None:
    """Invalid, non-canonical, overflow (9999-12-31), or duplicate date query parameters must return HTTP 400."""
    equip_a = seeded_lab["equip_a"]
    _login_cookie(client, db_path, seeded_lab["member_id"])

    with frozen_clock(FIXED_NOW):
        r_html = client.get(f"/equipment/{equip_a}/schedule?{bad_date_query}")
        r_json = client.get(
            f"/equipment/{equip_a}/schedule?{bad_date_query}",
            headers={"Accept": "application/json"},
        )

    assert r_html.status_code == 400, f"Query {bad_date_query} HTML expected 400, got {r_html.status_code}"
    assert "alert-error" in r_html.text
    assert "激光共聚焦显微镜" in r_html.text
    assert r_json.status_code == 400, f"Query {bad_date_query} JSON expected 400, got {r_json.status_code}"
    assert "detail" in r_json.json()


@pytest.mark.parametrize(
    "bad_equip_id",
    [
        "999999",
        "0",
        "-7",
        "E001",
        str((1 << 63) + 99),
    ],
)
def test_us07_nonexistent_or_overflow_equipment_returns_404_consistently(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
    bad_equip_id: str,
) -> None:
    """US-07 AC 3: Non-existent, non-integer, or >INT64 equipment IDs return 404 across HTML & JSON (even with invalid date)."""
    from app.booking.service import get_equipment_schedule

    _login_cookie(client, db_path, seeded_lab["member_id"])
    with frozen_clock(FIXED_NOW):
        r_html = client.get(f"/equipment/{bad_equip_id}/schedule")
        r_json = client.get(
            f"/equipment/{bad_equip_id}/schedule",
            headers={"Accept": "application/json"},
        )
        r_html_bad_date = client.get(f"/equipment/{bad_equip_id}/schedule?date=invalid")
        r_json_bad_date = client.get(
            f"/equipment/{bad_equip_id}/schedule?date=invalid",
            headers={"Accept": "application/json"},
        )

    assert (
        r_html.status_code,
        r_json.status_code,
        r_html_bad_date.status_code,
        r_json_bad_date.status_code,
    ) == (404, 404, 404, 404)
    assert "未找到指定设备" in r_html.text

    if bad_equip_id.lstrip("-").isdigit():
        with pytest.raises(EquipmentNotFoundError):
            get_equipment_schedule(int(bad_equip_id), db_path=db_path)


def test_us07_privacy_projection_hides_username_hash_and_private_purpose_from_members(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
    tmp_path: Path,
) -> None:
    """FR-07 & RULE-05: Ordinary members see only display_name and public maintenance notes; username/password_hash/private purpose never leak."""
    equip_a = seeded_lab["equip_a"]

    _insert_raw_slot(
        db_path,
        equipment_id=equip_a,
        user_id=seeded_lab["other_member_id"],
        slot_type="RESERVATION",
        status="ACTIVE",
        start_time="2026-12-06T10:00:00+08:00",
        end_time="2026-12-06T11:30:00+08:00",
        purpose="保密课题_单细胞测序样本编号X99",
    )
    _insert_raw_slot(
        db_path,
        equipment_id=equip_a,
        user_id=seeded_lab["admin_id"],
        slot_type="MAINTENANCE",
        status="ACTIVE",
        start_time="2026-12-06T13:00:00+08:00",
        end_time="2026-12-06T14:00:00+08:00",
        purpose="公开通知_物镜浸油清洁保养",
    )

    # 1. Ordinary MEMBER query (even with forged ?role=ADMIN&user_id=... parameters!)
    _login_cookie(client, db_path, seeded_lab["member_id"])
    with frozen_clock(FIXED_NOW):
        member_html_resp = client.get(
            f"/equipment/{equip_a}/schedule?date=2026-12-06&role=ADMIN&user_id={seeded_lab['admin_id']}"
        )
        member_json_resp = client.get(
            f"/equipment/{equip_a}/schedule?date=2026-12-06&role=ADMIN",
            headers={"Accept": "application/json"},
        )

    assert member_html_resp.status_code == 200
    assert member_json_resp.status_code == 200
    member_html = member_html_resp.text
    member_json_raw = member_json_resp.text

    # Display names and public maintenance notes ARE visible
    assert "罗永煌" in member_html
    assert "公开通知_物镜浸油清洁保养" in member_html
    assert "罗永煌" in member_json_raw
    assert "公开通知_物镜浸油清洁保养" in member_json_raw

    # Sensitive identity fields and other members' reservation purpose MUST NOT leak in HTML or JSON
    for forbidden in (
        "member_lyh",
        "admin_lab",
        "member_lhw",
        "disabled_member",
        "scrypt$",
        "password_hash",
        "session_version",
        "user_id",
        "保密课题_单细胞测序样本编号X99",
    ):
        assert forbidden not in member_html, f"Leaked {forbidden!r} in member schedule HTML"
        assert forbidden not in member_json_raw, f"Leaked {forbidden!r} in member schedule JSON"

    # 1b. Reservation owner (other_member) CAN see their own reservation purpose, still without username/hash leaks
    _login_cookie(client, db_path, seeded_lab["other_member_id"])
    with frozen_clock(FIXED_NOW):
        owner_html_resp = client.get(f"/equipment/{equip_a}/schedule?date=2026-12-06")
        owner_json_resp = client.get(
            f"/equipment/{equip_a}/schedule?date=2026-12-06",
            headers={"Accept": "application/json"},
        )
    assert owner_html_resp.status_code == 200
    assert owner_html_resp.headers.get("cache-control") == "no-store"
    assert owner_json_resp.headers.get("cache-control") == "no-store"
    assert member_html_resp.headers.get("cache-control") == "no-store"
    assert member_json_resp.headers.get("cache-control") == "no-store"
    assert "保密课题_单细胞测序样本编号X99" in owner_html_resp.text
    assert owner_json_resp.json()["slots"][0]["note"] == "保密课题_单细胞测序样本编号X99"
    for owner_forbidden in ("member_lyh", "admin_lab", "scrypt$", "password_hash", "session_version", "user_id"):
        assert owner_forbidden not in owner_html_resp.text
        assert owner_forbidden not in owner_json_resp.text

    # 2. Authoritative ADMIN session can inspect reservation purpose, while still never leaking username / password_hash
    _login_cookie(client, db_path, seeded_lab["admin_id"])
    with frozen_clock(FIXED_NOW):
        admin_html_resp = client.get(f"/equipment/{equip_a}/schedule?date=2026-12-06")
        admin_json_resp = client.get(
            f"/equipment/{equip_a}/schedule?date=2026-12-06",
            headers={"Accept": "application/json"},
        )
    assert admin_html_resp.status_code == 200
    assert "保密课题_单细胞测序样本编号X99" in admin_html_resp.text
    assert admin_json_resp.json()["slots"][0]["note"] == "保密课题_单细胞测序样本编号X99"
    for still_forbidden in ("member_lyh", "admin_lab", "scrypt$", "password_hash", "session_version", "user_id"):
        assert still_forbidden not in admin_html_resp.text
        assert still_forbidden not in admin_json_resp.text

    # 3. Verify app.state.db_path override support on schedule endpoint (architecture.md §5)
    from app.db import init_db

    alt_db = tmp_path / "alt_state_schedule.db"
    init_db(alt_db)
    with frozen_clock(FIXED_NOW), write_transaction(alt_db) as conn:
        alt_uid = create_user(
            conn,
            username="alt_member",
            display_name="独立状态库成员",
            password="AltPass#123",
            role="MEMBER",
        )
        alt_eq = int(
            conn.execute(
                """
                INSERT INTO equipment (code, name, location, description, status, created_at, updated_at)
                VALUES ('ALT-01', '状态库隔离光谱仪', '实验楼 101', '', 'AVAILABLE', ?, ?)
                """,
                (now_iso(), now_iso()),
            ).lastrowid
        )
    _insert_raw_slot(
        alt_db,
        equipment_id=alt_eq,
        user_id=alt_uid,
        slot_type="RESERVATION",
        status="ACTIVE",
        start_time="2026-12-06T15:00:00+08:00",
        end_time="2026-12-06T16:30:00+08:00",
    )
    prev_state_db = getattr(client.app.state, "db_path", None)
    client.app.state.db_path = alt_db
    try:
        _login_cookie(client, alt_db, alt_uid)
        with frozen_clock(FIXED_NOW):
            alt_resp = client.get(f"/equipment/{alt_eq}/schedule?date=2026-12-06")
        assert alt_resp.status_code == 200
        assert "状态库隔离光谱仪" in alt_resp.text
        assert "独立状态库成员" in alt_resp.text
        assert "15:00" in alt_resp.text and "16:30" in alt_resp.text
    finally:
        if prev_state_db is None:
            if hasattr(client.app.state, "db_path"):
                delattr(client.app.state, "db_path")
        else:
            client.app.state.db_path = prev_state_db


def test_us07_end_to_end_detail_to_schedule_to_book_evening_midnight_and_date_extremes(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
) -> None:
    """Blind-review regressions:
    1. End-to-end flow: detail.html schedule link -> schedule future date -> book?date=... prefill -> POST book -> schedule reflection.
    2. Single-day evening slot [22:00, next 00:00) on its own day is NOT mislabeled as cross-day (BR-03).
    3. Calendar extremes 0001-01-01 / 9999-12-30 hide out-of-range prev/next buttons; invalid viewer_role raises 400.
    """
    from app.booking.service import get_equipment_schedule

    equip_a = seeded_lab["equip_a"]
    _login_cookie(client, db_path, seeded_lab["member_id"])

    with frozen_clock(FIXED_NOW):
        # 1. Verify detail.html links cleanly to /equipment/{id}/schedule
        detail_resp = client.get(f"/equipment/{equip_a}")
        assert detail_resp.status_code == 200
        schedule_href = f"/equipment/{equip_a}/schedule"
        assert f'href="{schedule_href}"' in detail_resp.text

        # Switch to future date 2026-12-08 and follow contextual book?date=2026-12-08 link
        sched_future = client.get(f"{schedule_href}?date=2026-12-08")
        assert sched_future.status_code == 200
        assert f'href="/equipment/{equip_a}/book?date=2026-12-08"' in sched_future.text

        book_prefill = client.get(f"/equipment/{equip_a}/book?date=2026-12-08")
        assert book_prefill.status_code == 200
        assert 'value="2026-12-08T09:00"' in book_prefill.text
        assert 'value="2026-12-08T10:00"' in book_prefill.text

        create_resp = client.post(
            f"/equipment/{equip_a}/book",
            data={
                "start_time": "2026-12-08T22:00",
                "end_time": "2026-12-09T00:00",
                "purpose": "本人晚间至零点共聚焦实验",
            },
        )
        assert create_resp.status_code == 200

        # 2. Revisit 2026-12-08 schedule: evening slot [22:00, next 00:00) is single-day (NOT cross-day!)
        sched_after = client.get(f"{schedule_href}?date=2026-12-08")
        sched_after_json = client.get(
            f"{schedule_href}?date=2026-12-08",
            headers={"Accept": "application/json"},
        )
        assert sched_after.status_code == 200
        assert "本人晚间至零点共聚焦实验" in sched_after.text
        assert "22:00" in sched_after.text
        assert "2026-12-09 00:00" in sched_after.text
        assert "（跨日）" not in sched_after.text

        slot_item = sched_after_json.json()["slots"][0]
        assert slot_item["is_cross_day"] is False
        assert slot_item["display_start"] == "22:00"
        assert slot_item["display_end"] == "2026-12-09 00:00"

        # And on 2026-12-09, the [22:00, 2026-12-09T00:00) half-open slot does NOT appear at all
        sched_next = client.get(f"{schedule_href}?date=2026-12-09", headers={"Accept": "application/json"})
        assert sched_next.status_code == 200
        assert sched_next.json()["slots"] == []

        # 3. Calendar extremes: 0001-01-01 hides '前一天', 9999-12-30 hides '后一天'
        min_day = client.get(f"{schedule_href}?date=0001-01-01")
        max_day = client.get(f"{schedule_href}?date=9999-12-30")
        assert min_day.status_code == 200
        assert ">前一天<" not in min_day.text
        assert ">后一天<" in min_day.text
        assert max_day.status_code == 200
        assert ">前一天<" in max_day.text
        assert ">后一天<" not in max_day.text

        # Invaliddate page <title> must not mislabel the 400 error page with today's date
        bad_day = client.get(f"{schedule_href}?date=bad")
        assert bad_day.status_code == 400
        assert "(2026-12-05)" not in bad_day.text

        # Invalid viewer_role in service fails closed
        with pytest.raises(BookingValidationError):
            get_equipment_schedule(equip_a, "2026-12-08", viewer_role="GUEST", db_path=db_path)


def test_us07_pr17_review_main_booking_button_carries_date_empty_hint_and_no_store_headers(
    client: TestClient,
    db_path: Path,
    seeded_lab: dict[str, Any],
) -> None:
    """PR #17 review regressions:
    1. On a bookable selected date (e.g. 2026-12-10 when today is 2026-12-07), the main '申请预约' button
       itself carries ?date=2026-12-10, and following that exact href prefills 2026-12-10 on the booking form.
    2. When the selected date is outside the bookable window (past date or > +7 days), the empty-schedule
       hint accurately states the date is outside the bookable window instead of prompting to book that day,
       and the main button falls back to /equipment/{id}/book without the unbookable date.
    3. Both HTML and JSON schedule responses (including personalized owner notes and 400/404 responses)
       set Cache-Control: no-store.
    """
    import re

    equip_a = seeded_lab["equip_a"]
    _login_cookie(client, db_path, seeded_lab["member_id"])
    dec07_now = datetime(2026, 12, 7, 9, 0, 0, tzinfo=SHANGHAI_TZ)

    with frozen_clock(dec07_now):
        # 1. Bookable future date 2026-12-10 -> extract primary '申请预约' button href and follow it
        sched_dec10 = client.get(f"/equipment/{equip_a}/schedule?date=2026-12-10")
        assert sched_dec10.status_code == 200
        assert sched_dec10.headers.get("cache-control") == "no-store"
        assert "您可以点击上方“申请预约”锁定该日实验机时" in sched_dec10.text

        btn_match = re.search(r'<a[^>]+href="([^"]+)"[^>]*>申请预约</a>', sched_dec10.text)
        assert btn_match is not None
        main_btn_href = btn_match.group(1)
        assert main_btn_href == f"/equipment/{equip_a}/book?date=2026-12-10"

        form_page = client.get(main_btn_href)
        assert form_page.status_code == 200
        assert 'value="2026-12-10T09:00"' in form_page.text
        assert 'value="2026-12-10T10:00"' in form_page.text

        # 2. Out-of-window empty dates (past 2026-12-06 and beyond +7 days 2026-12-15)
        for unbookable_date in ("2026-12-06", "2026-12-15"):
            out_page = client.get(f"/equipment/{equip_a}/schedule?date={unbookable_date}")
            assert out_page.status_code == 200
            assert out_page.headers.get("cache-control") == "no-store"
            assert "不在可预约时间窗口内" in out_page.text
            assert "锁定该日实验机时" not in out_page.text
            out_btn = re.search(r'<a[^>]+href="([^"]+)"[^>]*>申请预约</a>', out_page.text)
            assert out_btn is not None
            assert out_btn.group(1) == f"/equipment/{equip_a}/book"

        # 3. JSON response and error responses also set Cache-Control: no-store
        sched_json = client.get(
            f"/equipment/{equip_a}/schedule?date=2026-12-10",
            headers={"Accept": "application/json"},
        )
        bad_json = client.get(
            f"/equipment/{equip_a}/schedule?date=invalid",
            headers={"Accept": "application/json"},
        )
        missing_json = client.get(
            "/equipment/999999/schedule",
            headers={"Accept": "application/json"},
        )
        assert sched_json.status_code == 200
        assert sched_json.headers.get("cache-control") == "no-store"
        assert bad_json.status_code == 400
        assert bad_json.headers.get("cache-control") == "no-store"
        assert missing_json.status_code == 404
        assert missing_json.headers.get("cache-control") == "no-store"
