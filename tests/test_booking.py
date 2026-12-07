"""Comprehensive parameterized tests for US-08 & US-09 (reservation creation, time windows, 5-shape overlaps & cancel-rebook)."""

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
