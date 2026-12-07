"""NFR-01 & US-09 concurrency stress tests on real on-disk SQLite WAL files (20 threads x >=5 rounds)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timedelta
import inspect
import json
import os
from pathlib import Path
import re
from statistics import median
import threading
from time import perf_counter_ns
from typing import Any

import anyio
from fastapi.testclient import TestClient
import httpx
import pytest

from app.booking.service import SlotConflictError, create_reservation
from app.clock import SHANGHAI_TZ, frozen_clock, now_iso
from app.config import SESSION_COOKIE_NAME
from app.db import BUSY_TIMEOUT_MS, create_user, init_db, read_connection, write_transaction
from app.main import app
from app.security import sign_session

FIXED_NOW = datetime(2026, 12, 5, 9, 0, 0, tzinfo=SHANGHAI_TZ)
CONCURRENT_THREADS = 20
DEFAULT_ROUNDS = 5
_SSR_SLOT_ID_RE = re.compile(r"预约编号：#(\d+)")

# 10 distinct intervals that ALL contain the common core [11:00, 11:30).
# Every pair (i, j) satisfies start_i <= 11:00 < 11:30 <= end_j, so all 20 requests mutually overlap,
# while having distinct (start_time, end_time) tuples so uq_time_slots_active_exact cannot mask lock bugs.
HETEROGENEOUS_PAIRWISE_OVERLAPS: tuple[tuple[str, str], ...] = (
    ("10:00:00", "12:00:00"),
    ("09:30:00", "11:30:00"),
    ("10:30:00", "12:30:00"),
    ("10:00:00", "11:30:00"),
    ("10:30:00", "12:00:00"),
    ("11:00:00", "11:30:00"),
    ("09:30:00", "12:30:00"),
    ("10:00:00", "12:30:00"),
    ("09:30:00", "12:00:00"),
    ("11:00:00", "12:00:00"),
)

FIVE_OVERLAP_SHAPES: tuple[tuple[str, str], ...] = (
    ("10:00:00", "12:00:00"),  # exact match
    ("09:30:00", "10:30:00"),  # left partial
    ("11:30:00", "12:30:00"),  # right partial
    ("10:30:00", "11:30:00"),  # inner contained
    ("09:30:00", "12:30:00"),  # outer enclosing
)

_COLLECTED_SUITE_METRICS: dict[str, Any] = {}


@dataclass(frozen=True)
class WorkerOutcome:
    """Result captured from one concurrent HTTP reservation request."""

    worker_index: int
    user_id: int
    mode: str
    start_time: str
    end_time: str
    status_code: int | None
    elapsed_ms: float
    reservation_id: int | None
    conflict_slot_type: str | None
    body_snippet: str
    error_text: str | None
    lock_error_detected: bool


def _configured_rounds() -> int:
    rounds = int(os.environ.get("LABRESERVE_NFR01_ROUNDS", str(DEFAULT_ROUNDS)))
    assert rounds >= 5, "NFR-01 requires at least 5 consecutive rounds"
    return rounds


def _make_session_token(db_file: Path, user_id: int) -> str:
    sig = inspect.signature(sign_session)
    if len(sig.parameters) == 1:
        return sign_session(user_id)  # type: ignore[call-arg]
    with read_connection(db_file) as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    sv = int(row["session_version"]) if row is not None and "session_version" in row.keys() else 0
    return sign_session(user_id, sv)


def _p95_ms(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, int((len(ordered) * 95 + 99) // 100) - 1))
    return round(ordered[idx], 3)


def _flush_report_if_requested() -> None:
    report_override = os.environ.get("LABRESERVE_NFR01_REPORT")
    if not report_override or "same_slot_http_5_rounds" not in _COLLECTED_SUITE_METRICS:
        return
    primary = _COLLECTED_SUITE_METRICS["same_slot_http_5_rounds"]
    payload = {
        **primary,
        "additional_suites": {
            key: val
            for key, val in _COLLECTED_SUITE_METRICS.items()
            if key != "same_slot_http_5_rounds"
        },
    }
    override_path = Path(report_override)
    override_path.parent.mkdir(parents=True, exist_ok=True)
    override_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _resolve_round_equipment_and_date(
    db_file: Path,
    *,
    base_equipment_id: int,
    code_prefix: str,
    round_idx: int,
    group_cache: dict[int, int],
) -> tuple[int, str]:
    """Map arbitrary round_idx (1..N) onto valid future dates (+1..+6 days) without hour/date overflow.

    Rounds 1..6 all use base_equipment_id across days +1..+6; rounds 7..12 allocate a fresh equipment
    row for days +1..+6, supporting arbitrarily large LABRESERVE_NFR01_ROUNDS cleanly.
    """
    group_idx = (round_idx - 1) // 6
    day_offset = ((round_idx - 1) % 6) + 1
    target_date = (FIXED_NOW + timedelta(days=day_offset)).strftime("%Y-%m-%d")
    if group_idx == 0:
        return base_equipment_id, target_date
    if group_idx not in group_cache:
        with write_transaction(db_file) as conn:
            ts = now_iso()
            eq_id = int(
                conn.execute(
                    """
                    INSERT INTO equipment (code, name, location, description, status, created_at, updated_at)
                    VALUES (?, ?, '生物楼 4F', '扩展轮次压测设备', 'AVAILABLE', ?, ?)
                    """,
                    (f"{code_prefix}-G{group_idx:03d}", f"扩展压测设备 {code_prefix}-{group_idx}", ts, ts),
                ).lastrowid
            )
        group_cache[group_idx] = eq_id
    return group_cache[group_idx], target_date


@pytest.fixture()
def concurrency_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Initialize a real on-disk SQLite WAL database with 20 distinct active MEMBER accounts."""
    real_db_file = tmp_path / "nfr01_real_wal.db"
    monkeypatch.setenv("LABRESERVE_DB_PATH", str(real_db_file))
    init_db(real_db_file)

    assert real_db_file.exists() and real_db_file.is_file()
    assert str(real_db_file) != ":memory:"

    member_ids: list[int] = []
    with frozen_clock(FIXED_NOW):
        with write_transaction(real_db_file) as conn:
            journal_mode = str(conn.execute("PRAGMA journal_mode;").fetchone()[0]).lower()
            busy_timeout = int(conn.execute("PRAGMA busy_timeout;").fetchone()[0])
            fk_enabled = int(conn.execute("PRAGMA foreign_keys;").fetchone()[0])
            assert journal_mode == "wal"
            assert busy_timeout == BUSY_TIMEOUT_MS
            assert fk_enabled == 1

            admin_id = create_user(
                conn,
                username="conc_admin",
                display_name="并发压测管理员",
                password="AdminConc#2026",
                role="ADMIN",
            )
            for idx in range(1, CONCURRENT_THREADS + 1):
                uid = create_user(
                    conn,
                    username=f"conc_member_{idx:02d}",
                    display_name=f"并发成员{idx:02d}",
                    password="MemberConc#2026",
                    role="MEMBER",
                )
                member_ids.append(uid)

            ts = now_iso()
            equip_same_id = int(
                conn.execute(
                    """
                    INSERT INTO equipment (code, name, location, description, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, 'AVAILABLE', ?, ?)
                    """,
                    ("E-CONC-01", "高并发压测共聚焦显微镜", "生物楼 401", "NFR-01 同区间抢占设备", ts, ts),
                ).lastrowid
            )
            equip_hetero_id = int(
                conn.execute(
                    """
                    INSERT INTO equipment (code, name, location, description, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, 'AVAILABLE', ?, ?)
                    """,
                    ("E-CONC-02", "高并发压测流式细胞仪", "生物楼 402", "NFR-01 异构区间抢占设备", ts, ts),
                ).lastrowid
            )

    tokens = {uid: _make_session_token(real_db_file, uid) for uid in member_ids}
    return {
        "db_file": real_db_file,
        "admin_id": admin_id,
        "member_ids": member_ids,
        "tokens": tokens,
        "equip_same_id": equip_same_id,
        "equip_hetero_id": equip_hetero_id,
    }


def _contains_lock_error(text: str) -> bool:
    lowered = text.lower()
    return (
        "database is locked" in lowered
        or "sqlite_busy" in lowered
        or "operationalerror" in lowered
        or "database table is locked" in lowered
    )


def _execute_20_thread_http_round(
    *,
    clients: list[TestClient],
    member_ids: list[int],
    equipment_id: int,
    slot_specs: list[tuple[str, str, str]],
    round_label: str,
) -> list[WorkerOutcome]:
    """Synchronize 20 independent HTTP clients via Barrier(20) and fire POST /equipment/{id}/book."""
    assert len(clients) == CONCURRENT_THREADS
    assert len(member_ids) == CONCURRENT_THREADS
    assert len(slot_specs) == CONCURRENT_THREADS

    barrier = threading.Barrier(CONCURRENT_THREADS, timeout=15.0)

    def _worker(idx: int) -> WorkerOutcome:
        client = clients[idx]
        uid = member_ids[idx]
        start_iso, end_iso, mode = slot_specs[idx]
        purpose = f"{round_label}-w{idx:02d}-u{uid}"
        url = f"/equipment/{equipment_id}/book"

        barrier.wait()
        t0 = perf_counter_ns()
        try:
            if mode == "form":
                resp = client.post(
                    url,
                    data={"start_time": start_iso, "end_time": end_iso, "purpose": purpose},
                    headers={"Accept": "text/html"},
                )
            else:
                resp = client.post(
                    url,
                    json={"start_time": start_iso, "end_time": end_iso, "purpose": purpose},
                    headers={"Accept": "application/json"},
                )
            elapsed_ms = round((perf_counter_ns() - t0) / 1_000_000.0, 3)
            body_text = resp.text
            parsed_res_id: int | None = None
            parsed_conflict_type: str | None = None
            snippet = body_text
            if mode == "json":
                body_json = resp.json()
                if resp.status_code == 200:
                    parsed_res_id = int(body_json["reservation_id"])
                elif resp.status_code == 409:
                    parsed_conflict_type = body_json.get("conflict_slot_type")
                snippet = str(body_json.get("detail", body_json.get("message", "")))
            else:
                if resp.status_code == 200:
                    match = _SSR_SLOT_ID_RE.search(body_text)
                    parsed_res_id = int(match.group(1)) if match else None
            return WorkerOutcome(
                worker_index=idx,
                user_id=uid,
                mode=mode,
                start_time=start_iso,
                end_time=end_iso,
                status_code=resp.status_code,
                elapsed_ms=elapsed_ms,
                reservation_id=parsed_res_id,
                conflict_slot_type=parsed_conflict_type,
                body_snippet=snippet,
                error_text=None if resp.status_code in (200, 409) else body_text[:300],
                lock_error_detected=_contains_lock_error(body_text),
            )
        except Exception as exc:  # pragma: no cover - defensive capture for lock/transport failures
            elapsed_ms = round((perf_counter_ns() - t0) / 1_000_000.0, 3)
            err_repr = f"{type(exc).__name__}: {exc}"
            return WorkerOutcome(
                worker_index=idx,
                user_id=uid,
                mode=mode,
                start_time=start_iso,
                end_time=end_iso,
                status_code=None,
                elapsed_ms=elapsed_ms,
                reservation_id=None,
                conflict_slot_type=None,
                body_snippet=err_repr,
                error_text=err_repr,
                lock_error_detected=_contains_lock_error(err_repr),
            )

    with ThreadPoolExecutor(max_workers=CONCURRENT_THREADS) as pool:
        outcomes = list(pool.map(_worker, range(CONCURRENT_THREADS)))
    return outcomes


def _build_isolated_clients(
    stack: ExitStack,
    member_ids: list[int],
    tokens: dict[int, str],
) -> list[TestClient]:
    """Create 20 independent TestClient instances (one per thread) with isolated cookie jars."""
    clients: list[TestClient] = []
    for uid in member_ids:
        tc = stack.enter_context(TestClient(app, raise_server_exceptions=False))
        tc.cookies.set(SESSION_COOKIE_NAME, tokens[uid])
        clients.append(tc)
    return clients


def _assert_round_conflict_payloads(
    conflicts: list[WorkerOutcome],
    *,
    expected_slot_type: str,
) -> None:
    expected_keyword = "维护窗口" if expected_slot_type == "MAINTENANCE" else "有效预约"
    for item in conflicts:
        assert expected_keyword in item.body_snippet
        if item.mode == "json":
            assert item.conflict_slot_type == expected_slot_type


def test_nfr01_20_threads_same_slot_http_stress_at_least_5_rounds(
    concurrency_env: dict[str, Any],
    tmp_path: Path,
) -> None:
    """NFR-01 & US-09 AC2: 20 concurrent HTTP threads x >=5 rounds on real SQLite WAL file -> 1x200, 19x409, 0x500."""
    rounds = _configured_rounds()

    db_file: Path = concurrency_env["db_file"]
    member_ids: list[int] = concurrency_env["member_ids"]
    tokens: dict[int, str] = concurrency_env["tokens"]
    base_equip_id: int = concurrency_env["equip_same_id"]
    extra_equip_cache: dict[int, int] = {}

    round_summaries: list[dict[str, Any]] = []

    with frozen_clock(FIXED_NOW), ExitStack() as stack:
        clients = _build_isolated_clients(stack, member_ids, tokens)

        for round_idx in range(1, rounds + 1):
            equip_id, target_date = _resolve_round_equipment_and_date(
                db_file,
                base_equipment_id=base_equip_id,
                code_prefix="E-SAME",
                round_idx=round_idx,
                group_cache=extra_equip_cache,
            )
            start_iso = f"{target_date}T10:00:00+08:00"
            end_iso = f"{target_date}T12:00:00+08:00"

            # Mix 10 SSR HTML form clients and 10 JSON clients in every round
            slot_specs = [
                (start_iso, end_iso, "form" if idx < 10 else "json")
                for idx in range(CONCURRENT_THREADS)
            ]

            round_t0 = perf_counter_ns()
            outcomes = _execute_20_thread_http_round(
                clients=clients,
                member_ids=member_ids,
                equipment_id=equip_id,
                slot_specs=slot_specs,
                round_label=f"same-r{round_idx}",
            )
            wall_ms = round((perf_counter_ns() - round_t0) / 1_000_000.0, 3)

            statuses = [o.status_code for o in outcomes]
            exceptions = [o.error_text for o in outcomes if o.status_code is None]
            lock_errors = [o for o in outcomes if o.lock_error_detected]
            status_200 = [o for o in outcomes if o.status_code == 200]
            status_409 = [o for o in outcomes if o.status_code == 409]
            status_500 = [o for o in outcomes if o.status_code is not None and o.status_code >= 500]

            assert exceptions == [], f"Round {round_idx} raised transport/lock exceptions: {exceptions}"
            assert lock_errors == [], f"Round {round_idx} detected SQLite lock error: {lock_errors}"
            assert len(status_500) == 0, f"Round {round_idx} returned 5xx responses: {status_500}"
            assert len(status_200) == 1, f"Round {round_idx} expected 1x200, got statuses={statuses}"
            assert len(status_409) == 19, f"Round {round_idx} expected 19x409, got statuses={statuses}"
            _assert_round_conflict_payloads(status_409, expected_slot_type="RESERVATION")

            winner = status_200[0]
            with read_connection(db_file) as conn:
                active_rows = conn.execute(
                    """
                    SELECT id, user_id, slot_type, status, start_time, end_time
                    FROM time_slots
                    WHERE equipment_id = ?
                      AND status = 'ACTIVE'
                      AND start_time < ?
                      AND end_time > ?
                    """,
                    (equip_id, end_iso, start_iso),
                ).fetchall()
                assert len(active_rows) == 1
                slot_row = active_rows[0]
                assert winner.reservation_id == int(slot_row["id"])
                assert int(slot_row["user_id"]) == winner.user_id
                assert slot_row["slot_type"] == "RESERVATION"
                assert (slot_row["start_time"], slot_row["end_time"]) == (start_iso, end_iso)

                audit_rows = conn.execute(
                    """
                    SELECT id, actor_id, action, target_type, target_id
                    FROM audit_logs
                    WHERE target_type = 'TIME_SLOT' AND target_id = ?
                    """,
                    (int(slot_row["id"]),),
                ).fetchall()
                assert len(audit_rows) == 1
                assert int(audit_rows[0]["actor_id"]) == winner.user_id
                assert audit_rows[0]["action"] == "CREATE_RESERVATION"

            latencies = [o.elapsed_ms for o in outcomes]
            round_summaries.append(
                {
                    "round": round_idx,
                    "equipment_id": equip_id,
                    "slot": f"[{start_iso}, {end_iso})",
                    "threads": CONCURRENT_THREADS,
                    "http_200": len(status_200),
                    "http_409": len(status_409),
                    "http_500": len(status_500),
                    "lock_errors": len(lock_errors),
                    "winner_user_id": winner.user_id,
                    "winner_mode": winner.mode,
                    "winner_reservation_id": winner.reservation_id,
                    "db_active_slots_for_window": len(active_rows),
                    "wall_ms": wall_ms,
                    "min_ms": round(min(latencies), 3),
                    "median_ms": round(median(latencies), 3),
                    "p95_ms": _p95_ms(latencies),
                    "max_ms": round(max(latencies), 3),
                }
            )

    with read_connection(db_file) as conn:
        total_active = int(
            conn.execute("SELECT COUNT(*) FROM time_slots WHERE status = 'ACTIVE'").fetchone()[0]
        )
        total_audits = int(
            conn.execute(
                "SELECT COUNT(*) FROM audit_logs WHERE action = 'CREATE_RESERVATION'"
            ).fetchone()[0]
        )
    assert total_active == rounds
    assert total_audits == rounds

    report_payload = {
        "nfr": "NFR-01",
        "story": "US-09 (3-3-concurrent-reservation)",
        "passed": True,
        "sqlite_mode": "file-backed WAL + BEGIN IMMEDIATE",
        "busy_timeout_ms": BUSY_TIMEOUT_MS,
        "threads_per_round": CONCURRENT_THREADS,
        "rounds": rounds,
        "total_requests": CONCURRENT_THREADS * rounds,
        "total_http_200": sum(r["http_200"] for r in round_summaries),
        "total_http_409": sum(r["http_409"] for r in round_summaries),
        "total_http_500": sum(r["http_500"] for r in round_summaries),
        "total_lock_errors": sum(r["lock_errors"] for r in round_summaries),
        "db_final_active_slots": total_active,
        "db_final_audit_logs": total_audits,
        "round_details": round_summaries,
    }

    default_report = tmp_path / "nfr01_report.json"
    default_report.write_text(json.dumps(report_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    _COLLECTED_SUITE_METRICS["same_slot_http_5_rounds"] = report_payload
    _flush_report_if_requested()


def test_nfr01_20_threads_heterogeneous_pairwise_overlapping_intervals_5_rounds(
    concurrency_env: dict[str, Any],
) -> None:
    """Verify BEGIN IMMEDIATE + RULE-03 prevents double-booking across 10 distinct mutually overlapping intervals.

    Unlike identical [10:00, 12:00) requests, heterogeneous intervals with distinct (start_time, end_time)
    cannot be caught by uq_time_slots_active_exact UNIQUE(equipment_id, start_time, end_time), directly proving
    that database-level BEGIN IMMEDIATE serialization + strict interval SQL check prevent partial-overlap races.
    """
    rounds = _configured_rounds()
    db_file: Path = concurrency_env["db_file"]
    member_ids: list[int] = concurrency_env["member_ids"]
    tokens: dict[int, str] = concurrency_env["tokens"]
    base_equip_id: int = concurrency_env["equip_hetero_id"]
    extra_equip_cache: dict[int, int] = {}

    hetero_rounds: list[dict[str, Any]] = []

    with frozen_clock(FIXED_NOW), ExitStack() as stack:
        clients = _build_isolated_clients(stack, member_ids, tokens)

        for round_idx in range(1, rounds + 1):
            equip_id, target_date = _resolve_round_equipment_and_date(
                db_file,
                base_equipment_id=base_equip_id,
                code_prefix="E-HET",
                round_idx=round_idx,
                group_cache=extra_equip_cache,
            )
            slot_specs: list[tuple[str, str, str]] = []
            for idx in range(CONCURRENT_THREADS):
                s_time, e_time = HETEROGENEOUS_PAIRWISE_OVERLAPS[idx % len(HETEROGENEOUS_PAIRWISE_OVERLAPS)]
                mode = "json" if idx % 2 == 0 else "form"
                slot_specs.append((f"{target_date}T{s_time}+08:00", f"{target_date}T{e_time}+08:00", mode))

            t0 = perf_counter_ns()
            outcomes = _execute_20_thread_http_round(
                clients=clients,
                member_ids=member_ids,
                equipment_id=equip_id,
                slot_specs=slot_specs,
                round_label=f"hetero-r{round_idx}",
            )
            wall_ms = round((perf_counter_ns() - t0) / 1_000_000.0, 3)

            assert [o for o in outcomes if o.status_code is None] == []
            assert [o for o in outcomes if o.lock_error_detected] == []
            assert sum(1 for o in outcomes if o.status_code is not None and o.status_code >= 500) == 0
            winners = [o for o in outcomes if o.status_code == 200]
            conflicts = [o for o in outcomes if o.status_code == 409]
            assert len(winners) == 1
            assert len(conflicts) == 19
            _assert_round_conflict_payloads(conflicts, expected_slot_type="RESERVATION")

            winner = winners[0]
            with read_connection(db_file) as conn:
                day_active_rows = conn.execute(
                    """
                    SELECT id, user_id, start_time, end_time
                    FROM time_slots
                    WHERE equipment_id = ?
                      AND status = 'ACTIVE'
                      AND substr(start_time, 1, 10) = ?
                    """,
                    (equip_id, target_date),
                ).fetchall()
                assert len(day_active_rows) == 1
                slot_row = day_active_rows[0]
                assert winner.reservation_id == int(slot_row["id"])
                assert int(slot_row["user_id"]) == winner.user_id
                assert (slot_row["start_time"], slot_row["end_time"]) == (
                    winner.start_time,
                    winner.end_time,
                )

                audit_rows = conn.execute(
                    """
                    SELECT actor_id, action, target_id
                    FROM audit_logs
                    WHERE target_type = 'TIME_SLOT' AND target_id = ?
                    """,
                    (int(slot_row["id"]),),
                ).fetchall()
                assert len(audit_rows) == 1
                assert int(audit_rows[0]["actor_id"]) == winner.user_id
                assert audit_rows[0]["action"] == "CREATE_RESERVATION"

            hetero_rounds.append(
                {
                    "round": round_idx,
                    "winner_interval": f"[{winner.start_time}, {winner.end_time})",
                    "winner_user_id": winner.user_id,
                    "http_200": 1,
                    "http_409": 19,
                    "http_500": 0,
                    "wall_ms": wall_ms,
                }
            )

    with read_connection(db_file) as conn:
        assert int(conn.execute("SELECT COUNT(*) FROM time_slots WHERE status = 'ACTIVE'").fetchone()[0]) == rounds
        assert (
            int(conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'CREATE_RESERVATION'").fetchone()[0])
            == rounds
        )

    _COLLECTED_SUITE_METRICS["heterogeneous_pairwise_overlap_rounds"] = {
        "rounds": rounds,
        "threads_per_round": CONCURRENT_THREADS,
        "total_http_200": rounds,
        "total_http_409": 19 * rounds,
        "total_http_500": 0,
        "round_details": hetero_rounds,
    }
    _flush_report_if_requested()


def test_nfr01_20_threads_against_active_maintenance_and_rebook_race_after_cancel(
    concurrency_env: dict[str, Any],
) -> None:
    """Verify 20 threads across all 5 overlap shapes get 20x409 during ACTIVE MAINTENANCE, then 1x200 + 19x409 once cancelled."""
    db_file: Path = concurrency_env["db_file"]
    admin_id: int = concurrency_env["admin_id"]
    member_ids: list[int] = concurrency_env["member_ids"]
    tokens: dict[int, str] = concurrency_env["tokens"]
    equip_id: int = concurrency_env["equip_same_id"]

    target_date = "2026-12-11"
    maint_start = f"{target_date}T10:00:00+08:00"
    maint_end = f"{target_date}T12:00:00+08:00"

    with write_transaction(db_file) as conn:
        maint_id = int(
            conn.execute(
                """
                INSERT INTO time_slots (
                    equipment_id, user_id, slot_type, status, start_time, end_time, purpose, created_at
                )
                VALUES (?, ?, 'MAINTENANCE', 'ACTIVE', ?, ?, '年度激光器定标维护', '2026-12-05T09:00:00+08:00')
                """,
                (equip_id, admin_id, maint_start, maint_end),
            ).lastrowid
        )

    with frozen_clock(FIXED_NOW), ExitStack() as stack:
        clients = _build_isolated_clients(stack, member_ids, tokens)

        # Phase 1: All 5 overlap shapes (4 threads each = 20 threads) must all be rejected with 409
        maint_specs = [
            (
                f"{target_date}T{FIVE_OVERLAP_SHAPES[idx % 5][0]}+08:00",
                f"{target_date}T{FIVE_OVERLAP_SHAPES[idx % 5][1]}+08:00",
                "json" if idx % 2 == 0 else "form",
            )
            for idx in range(CONCURRENT_THREADS)
        ]
        blocked_outcomes = _execute_20_thread_http_round(
            clients=clients,
            member_ids=member_ids,
            equipment_id=equip_id,
            slot_specs=maint_specs,
            round_label="maint-block",
        )
        assert [o.status_code for o in blocked_outcomes] == [409] * CONCURRENT_THREADS
        assert not any(o.lock_error_detected for o in blocked_outcomes)
        _assert_round_conflict_payloads(blocked_outcomes, expected_slot_type="MAINTENANCE")

        with read_connection(db_file) as conn:
            assert int(conn.execute("SELECT COUNT(*) FROM time_slots").fetchone()[0]) == 1
            assert int(conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0]) == 0

        # Phase 2: Cancel maintenance, then 20 threads race on released [10:00, 12:00) -> 1x200, 19x409
        with write_transaction(db_file) as conn:
            conn.execute(
                """
                UPDATE time_slots
                SET status = 'CANCELLED',
                    cancel_reason = '提前完成维护释放机时',
                    cancelled_by = ?,
                    cancelled_at = '2026-12-05T09:15:00+08:00'
                WHERE id = ?
                """,
                (admin_id, maint_id),
            )

        rebook_specs = [
            (maint_start, maint_end, "form" if idx < 10 else "json")
            for idx in range(CONCURRENT_THREADS)
        ]
        rebook_outcomes = _execute_20_thread_http_round(
            clients=clients,
            member_ids=member_ids,
            equipment_id=equip_id,
            slot_specs=rebook_specs,
            round_label="maint-released-race",
        )
        winners = [o for o in rebook_outcomes if o.status_code == 200]
        conflicts = [o for o in rebook_outcomes if o.status_code == 409]
        assert len(winners) == 1
        assert len(conflicts) == 19
        assert not any(o.lock_error_detected for o in rebook_outcomes)
        _assert_round_conflict_payloads(conflicts, expected_slot_type="RESERVATION")

    winner = winners[0]
    with read_connection(db_file) as conn:
        active_slots = conn.execute(
            "SELECT id, user_id, slot_type FROM time_slots WHERE status = 'ACTIVE'"
        ).fetchall()
        cancelled_slots = conn.execute(
            "SELECT id, slot_type FROM time_slots WHERE status = 'CANCELLED'"
        ).fetchall()
        audits = conn.execute("SELECT actor_id, action, target_id FROM audit_logs").fetchall()
    assert len(active_slots) == 1 and active_slots[0]["slot_type"] == "RESERVATION"
    assert winner.reservation_id == int(active_slots[0]["id"])
    assert int(active_slots[0]["user_id"]) == winner.user_id
    assert len(cancelled_slots) == 1 and int(cancelled_slots[0]["id"]) == maint_id
    assert len(audits) == 1
    assert int(audits[0]["actor_id"]) == winner.user_id
    assert int(audits[0]["target_id"]) == int(active_slots[0]["id"])
    assert audits[0]["action"] == "CREATE_RESERVATION"

    _COLLECTED_SUITE_METRICS["maintenance_block_and_cancel_rebook"] = {
        "phase1_active_maintenance_409": len(blocked_outcomes),
        "phase2_released_http_200": len(winners),
        "phase2_released_http_409": len(conflicts),
        "http_500": 0,
    }
    _flush_report_if_requested()


def test_nfr01_single_event_loop_asgi_20_concurrent_requests(
    concurrency_env: dict[str, Any],
) -> None:
    """Verify 20 concurrent HTTP requests on a SINGLE ASGI event loop offload DB locks via threadpool."""
    db_file: Path = concurrency_env["db_file"]
    member_ids: list[int] = concurrency_env["member_ids"]
    tokens: dict[int, str] = concurrency_env["tokens"]
    equip_id: int = concurrency_env["equip_same_id"]

    start_iso = "2026-12-11T14:00:00+08:00"
    end_iso = "2026-12-11T16:00:00+08:00"

    async def _run_single_loop_burst() -> list[tuple[int, int, dict[str, Any], str]]:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        results: list[tuple[int, int, dict[str, Any], str]] = []

        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as async_client:
            async def _one_call(idx: int) -> None:
                uid = member_ids[idx]
                resp = await async_client.post(
                    f"/equipment/{equip_id}/book",
                    json={"start_time": start_iso, "end_time": end_iso, "purpose": f"asgi-{idx}"},
                    headers={"Cookie": f"{SESSION_COOKIE_NAME}={tokens[uid]}"},
                )
                results.append((uid, resp.status_code, resp.json(), resp.text))

            async with anyio.create_task_group() as tg:
                for idx in range(CONCURRENT_THREADS):
                    tg.start_soon(_one_call, idx)
        return results

    t0 = perf_counter_ns()
    with frozen_clock(FIXED_NOW):
        burst_results = anyio.run(_run_single_loop_burst)
    wall_ms = round((perf_counter_ns() - t0) / 1_000_000.0, 3)

    assert len(burst_results) == CONCURRENT_THREADS
    assert sum(1 for _, code, _, _ in burst_results if code == 200) == 1
    assert sum(1 for _, code, _, _ in burst_results if code == 409) == 19
    assert sum(1 for _, code, _, _ in burst_results if code >= 500) == 0
    assert not any(_contains_lock_error(body) for _, _, _, body in burst_results)

    winner_uid, _, winner_json, _ = next(item for item in burst_results if item[1] == 200)
    for _, code, payload, _ in burst_results:
        if code == 409:
            assert payload["conflict_slot_type"] == "RESERVATION"
            assert "有效预约" in payload["detail"]

    with read_connection(db_file) as conn:
        slot_row = conn.execute(
            "SELECT id, user_id, status FROM time_slots WHERE equipment_id = ? AND status = 'ACTIVE'",
            (equip_id,),
        ).fetchone()
        assert slot_row is not None
        assert int(slot_row["id"]) == int(winner_json["reservation_id"])
        assert int(slot_row["user_id"]) == winner_uid
        audit_row = conn.execute(
            "SELECT actor_id, action, target_id FROM audit_logs WHERE target_type = 'TIME_SLOT' AND target_id = ?",
            (int(slot_row["id"]),),
        ).fetchone()
        assert audit_row is not None
        assert int(audit_row["actor_id"]) == winner_uid
        assert audit_row["action"] == "CREATE_RESERVATION"

    _COLLECTED_SUITE_METRICS["single_event_loop_asgi_burst"] = {
        "threads": CONCURRENT_THREADS,
        "http_200": 1,
        "http_409": 19,
        "http_500": 0,
        "wall_ms": wall_ms,
    }
    _flush_report_if_requested()


def test_nfr01_service_direct_20_threads_5_rounds_and_same_user_burst(
    concurrency_env: dict[str, Any],
) -> None:
    """Directly invoke create_reservation() across 20 threads x >=5 rounds without HTTP pre-read dispersion.

    Covers both 20 distinct users AND same-user rapid multi-tab/double-click bursts hitting
    write_transaction(BEGIN IMMEDIATE) simultaneously at sub-millisecond granularity.
    """
    rounds = _configured_rounds()
    db_file: Path = concurrency_env["db_file"]
    member_ids: list[int] = concurrency_env["member_ids"]
    base_equip_id: int = concurrency_env["equip_same_id"]
    extra_equip_cache: dict[int, int] = {}
    round_wall_ms: list[float] = []

    with frozen_clock(FIXED_NOW):
        for round_idx in range(1, rounds + 1):
            equip_id, target_date = _resolve_round_equipment_and_date(
                db_file,
                base_equipment_id=base_equip_id,
                code_prefix="E-SVC",
                round_idx=round_idx,
                group_cache=extra_equip_cache,
            )
            barrier = threading.Barrier(CONCURRENT_THREADS, timeout=15.0)
            same_user_burst = round_idx % 2 == 0
            burst_uid = member_ids[0]

            def _direct_worker(idx: int) -> tuple[str, dict[str, Any] | None, str | None]:
                uid = burst_uid if same_user_burst else member_ids[idx]
                s_time, e_time = HETEROGENEOUS_PAIRWISE_OVERLAPS[idx % len(HETEROGENEOUS_PAIRWISE_OVERLAPS)]
                barrier.wait()
                try:
                    created = create_reservation(
                        equipment_id=equip_id,
                        user_id=uid,
                        start_time=f"{target_date}T{s_time}+08:00",
                        end_time=f"{target_date}T{e_time}+08:00",
                        purpose=f"svc-r{round_idx}-w{idx}",
                        db_path=db_file,
                    )
                    return ("CREATED", created, None)
                except SlotConflictError as exc:
                    return ("CONFLICT", None, exc.message)
                except Exception as exc:  # pragma: no cover
                    return ("ERROR", None, f"{type(exc).__name__}: {exc}")

            t0 = perf_counter_ns()
            with ThreadPoolExecutor(max_workers=CONCURRENT_THREADS) as pool:
                results = list(pool.map(_direct_worker, range(CONCURRENT_THREADS)))
            round_wall_ms.append(round((perf_counter_ns() - t0) / 1_000_000.0, 3))

            created_items = [r for r in results if r[0] == "CREATED"]
            conflict_items = [r for r in results if r[0] == "CONFLICT"]
            error_items = [r for r in results if r[0] == "ERROR"]
            assert error_items == []
            assert len(created_items) == 1
            assert len(conflict_items) == 19
            assert all("有效预约" in (msg or "") for _, _, msg in conflict_items)

            winner_dict = created_items[0][1]
            assert winner_dict is not None
            with read_connection(db_file) as conn:
                slot_row = conn.execute(
                    """
                    SELECT id, user_id FROM time_slots
                    WHERE equipment_id = ? AND status = 'ACTIVE' AND substr(start_time, 1, 10) = ?
                    """,
                    (equip_id, target_date),
                ).fetchone()
                assert slot_row is not None
                assert int(slot_row["id"]) == int(winner_dict["id"])
                audit_row = conn.execute(
                    "SELECT id, actor_id, action FROM audit_logs WHERE target_type = 'TIME_SLOT' AND target_id = ?",
                    (int(slot_row["id"]),),
                ).fetchone()
                assert audit_row is not None
                assert int(audit_row["id"]) == int(winner_dict["audit_id"])
                assert int(audit_row["actor_id"]) == int(winner_dict["user_id"])

    _COLLECTED_SUITE_METRICS["service_direct_20_threads_rounds"] = {
        "rounds": rounds,
        "threads_per_round": CONCURRENT_THREADS,
        "created_per_round": 1,
        "conflict_per_round": 19,
        "errors": 0,
        "round_wall_ms": round_wall_ms,
    }
    _flush_report_if_requested()


def test_nfr01_write_transaction_offloaded_so_event_loop_progresses_under_sqlite_lock(
    concurrency_env: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deterministically prove POST /equipment/{id}/book offloads SQLite BEGIN IMMEDIATE from the ASGI event loop.

    While an external connection holds BEGIN IMMEDIATE on the real SQLite WAL file, an in-flight
    booking request waiting inside SQLite busy_timeout must NOT stall other coroutines (/health)
    on the same ASGI event loop.
    """
    from contextlib import contextmanager
    import anyio
    import httpx
    from app.booking import service as booking_service
    from app.db import connect

    db_file: Path = concurrency_env["db_file"]
    tokens: dict[int, str] = concurrency_env["tokens"]
    uid: int = concurrency_env["member_ids"][0]

    with frozen_clock(FIXED_NOW), write_transaction(db_file) as conn:
        ts = now_iso()
        equip_id = int(
            conn.execute(
                """
                INSERT INTO equipment (code, name, location, description, status, created_at, updated_at)
                VALUES ('E-LOOP-OFFLOAD', '事件循环卸载验证仪', '306室', '确定性写锁阻塞验证', 'AVAILABLE', ?, ?)
                """,
                (ts, ts),
            ).lastrowid
        )

    external_lock_held = threading.Event()
    release_external_lock = threading.Event()
    entered_write_tx = threading.Event()
    holder_errors: list[str] = []

    real_write_transaction = booking_service.write_transaction

    @contextmanager
    def _signaling_write_transaction(target_db: Path | str | None = None):
        entered_write_tx.set()
        with real_write_transaction(target_db) as tx_conn:
            yield tx_conn

    monkeypatch.setattr(booking_service, "write_transaction", _signaling_write_transaction)

    def _hold_external_begin_immediate() -> None:
        conn = connect(db_file)
        try:
            conn.execute("BEGIN IMMEDIATE;")
            external_lock_held.set()
            release_external_lock.wait(timeout=4.0)
        except Exception as exc:  # pragma: no cover
            holder_errors.append(repr(exc))
        finally:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            conn.close()

    holder_thread = threading.Thread(target=_hold_external_begin_immediate, daemon=True)
    holder_thread.start()
    assert external_lock_held.wait(timeout=2.0), "External writer failed to acquire BEGIN IMMEDIATE"

    booking_finished = False
    health_statuses_while_locked: list[int] = []
    booking_response_holder: list[httpx.Response] = []

    async def _verify_on_single_event_loop() -> None:
        nonlocal booking_finished
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as async_client:

            async def _blocked_booking_request() -> None:
                nonlocal booking_finished
                resp = await async_client.post(
                    f"/equipment/{equip_id}/book",
                    json={
                        "start_time": "2026-12-06T14:00:00+08:00",
                        "end_time": "2026-12-06T15:00:00+08:00",
                        "purpose": "prove-offload",
                    },
                    headers={"Cookie": f"{SESSION_COOKIE_NAME}={tokens[uid]}"},
                )
                booking_response_holder.append(resp)
                booking_finished = True

            async def _concurrent_event_loop_probe() -> None:
                for _ in range(100):
                    if entered_write_tx.is_set():
                        break
                    await anyio.sleep(0.01)
                assert entered_write_tx.is_set(), "Booking worker never reached write_transaction"
                await anyio.sleep(0.03)

                assert not release_external_lock.is_set()
                assert not booking_finished
                for _ in range(3):
                    health_resp = await async_client.get("/health")
                    health_statuses_while_locked.append(health_resp.status_code)
                assert not booking_finished

                release_external_lock.set()

            async with anyio.create_task_group() as tg:
                tg.start_soon(_blocked_booking_request)
                tg.start_soon(_concurrent_event_loop_probe)

    t0 = perf_counter_ns()
    try:
        with frozen_clock(FIXED_NOW):
            anyio.run(_verify_on_single_event_loop)
    finally:
        release_external_lock.set()
        holder_thread.join(timeout=2.0)
    wall_ms = round((perf_counter_ns() - t0) / 1_000_000.0, 3)

    assert holder_errors == []
    assert health_statuses_while_locked == [200, 200, 200]
    assert len(booking_response_holder) == 1
    assert booking_response_holder[0].status_code == 200

    _COLLECTED_SUITE_METRICS["event_loop_offload_under_write_lock"] = {
        "health_probes_while_locked": len(health_statuses_while_locked),
        "all_probes_200_before_unlock": True,
        "booking_status_after_unlock": booking_response_holder[0].status_code,
        "wall_ms": wall_ms,
    }
    _flush_report_if_requested()
