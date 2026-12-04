"""使用确定性时钟验证测量框架。真实 NFR-02 验收依赖业务页面。"""

import json
import os
from datetime import timedelta
from pathlib import Path
from itertools import accumulate

import pytest
from fastapi.testclient import TestClient
from httpx import ReadTimeout

from starlette.routing import Match

from app.clock import now
from app.config import SESSION_COOKIE_NAME
from app.db import read_connection
from app.main import app
from scripts import benchmark_nfr02
from scripts.seed_demo import seed_demo


def set_durations(monkeypatch, durations_ms):
    ticks = iter(accumulate(step for duration in durations_ms for step in (0, duration * 1_000_000)))
    monkeypatch.setattr(benchmark_nfr02, "perf_counter_ns", lambda: next(ticks))


def test_report_keeps_warmup_and_pages_separate(monkeypatch, tmp_path):
    catalog_samples = [10] * 18 + [300, 350]
    schedule_samples = [20] * 18 + [301, 400]
    set_durations(monkeypatch, [900, *catalog_samples, 700, *schedule_samples])
    calls = []

    def request_status(path):
        calls.append(path)
        return 200

    path = tmp_path / "reports" / "nfr-02.json"
    report = benchmark_nfr02.run_benchmark(
        request_status,
        catalog_path="/catalog-fixture",
        schedule_path="/schedule-fixture",
        report_path=path,
        warmup=1,
        samples=20,
    )

    assert calls == ["/catalog-fixture"] * 21 + ["/schedule-fixture"] * 21
    catalog, schedule = report["pages"]["catalog"], report["pages"]["schedule"]
    assert catalog["sample_ms"] == catalog_samples
    assert schedule["sample_ms"] == schedule_samples
    assert catalog["p95_ms"] == 300 and catalog["passed"]
    assert schedule["p95_ms"] == 301 and not schedule["passed"]
    assert not report["passed"]
    assert report["p95_limit_ms"] == 300
    assert report["warmup_requests_per_page"] == 1
    assert report["sample_requests_per_page"] == 20
    assert json.loads(path.read_text(encoding="utf-8")) == report


def test_http_errors_fail_even_when_responses_are_fast(monkeypatch, tmp_path):
    set_durations(monkeypatch, [5, 5, 5, 5])
    statuses = iter([302, 200, 200, 500])
    report = benchmark_nfr02.run_benchmark(
        lambda _: next(statuses),
        catalog_path="/catalog-fixture",
        schedule_path="/schedule-fixture",
        report_path=tmp_path / "nfr-02.json",
        warmup=1,
        samples=1,
    )

    catalog, schedule = report["pages"]["catalog"], report["pages"]["schedule"]
    assert catalog["http_errors"] == [{"phase": "warmup", "request": 1, "status": 302}]
    assert schedule["http_errors"] == [{"phase": "sample", "request": 2, "status": 500}]
    assert not catalog["passed"] and not schedule["passed"]
    assert not report["passed"]


def test_two_successful_pages_produce_a_passing_report(monkeypatch, tmp_path):
    set_durations(monkeypatch, [3, 7])
    report = benchmark_nfr02.run_benchmark(
        lambda _: 200,
        catalog_path="/catalog-fixture",
        schedule_path="/schedule-fixture",
        report_path=tmp_path / "nfr-02.json",
        warmup=0,
        samples=1,
    )

    assert report["passed"]
    assert report["pages"]["catalog"]["p95_ms"] == 3
    assert report["pages"]["schedule"]["p95_ms"] == 7


@pytest.mark.parametrize(
    "warmup,samples,catalog,schedule",
    [
        (0, 0, "/catalog", "/schedule"),
        (-1, 1, "/catalog", "/schedule"),
        (0, 1, "/health", "/health"),
        (0, 1, "/catalog", "/catalog#schedule"),
        (0, 1, "/catalog", "/%63atalog?page=1"),
    ],
)
def test_invalid_configuration_stops_before_any_requests(tmp_path, warmup, samples, catalog, schedule):
    def request_status(_):
        pytest.fail("配置无效时不能发起请求")

    with pytest.raises(ValueError):
        benchmark_nfr02.run_benchmark(
            request_status,
            catalog_path=catalog,
            schedule_path=schedule,
            report_path=tmp_path / "nfr-02.json",
            warmup=warmup,
            samples=samples,
        )

def test_default_sample_size_sorts_values_and_uses_rank_48(monkeypatch, tmp_path):
    schedule = [150, *range(45), 400, 299, 300, 280]
    catalog = [150, *range(45), 400, 301, 302, 280]
    set_durations(monkeypatch, [900] * 5 + catalog + [900] * 5 + schedule)
    report = benchmark_nfr02.run_benchmark(
        lambda _: 200,
        catalog_path="/catalog-fixture",
        schedule_path="/schedule-fixture",
        report_path=tmp_path / "nfr-02.json",
    )

    assert report["warmup_requests_per_page"] == 5
    assert report["sample_requests_per_page"] == 50
    assert report["pages"]["catalog"]["sample_ms"] == catalog
    assert report["pages"]["schedule"]["sample_ms"] == schedule
    assert report["pages"]["catalog"]["p95_ms"] == 301
    assert report["pages"]["schedule"]["p95_ms"] == 299


def test_transport_failure_writes_failed_report_and_measures_other_page(monkeypatch, tmp_path):
    ticks = iter([0, 0, 7_000_000])
    monkeypatch.setattr(benchmark_nfr02, "perf_counter_ns", lambda: next(ticks))
    path = tmp_path / "nfr-02.json"
    path.write_text('{"passed": true}', encoding="utf-8")

    def request_status(path):
        if path == "/catalog-fixture":
            raise ReadTimeout("connection failed")
        return 200

    report = benchmark_nfr02.run_benchmark(
        request_status,
        catalog_path="/catalog-fixture",
        schedule_path="/schedule-fixture",
        report_path=path,
        warmup=0,
        samples=1,
    )

    catalog, schedule = report["pages"]["catalog"], report["pages"]["schedule"]
    assert catalog["p95_ms"] is None
    assert catalog["sample_ms"] == []
    assert catalog["transport_errors"] == [{"phase": "sample", "request": 1, "error_type": "ReadTimeout"}]
    assert schedule["passed"] and schedule["p95_ms"] == 7
    assert not json.loads(path.read_text(encoding="utf-8"))["passed"]


def _write_unmeasured_report(path, reason):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"status": "not-measured", "passed": False, "reason": reason}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def test_nfr02_real_pages(db_path, tmp_path):
    """待三个真实路由挂载后自动接入登录与页面验收。"""
    report_override = os.environ.get("LABRESERVE_NFR02_REPORT")
    report_path = Path(report_override) if report_override else tmp_path / "nfr-02.json"
    requirements = (("POST", "/login"), ("GET", "/equipment"), ("GET", "/equipment/1/schedule"))
    missing = [
        f"{method} {path}"
        for method, path in requirements
        if not any(
            route.matches({"type": "http", "method": method, "path": path, "root_path": ""})[0] is Match.FULL
            for route in app.routes
        )
    ]
    if missing:
        reason = "等待真实业务路由 " + "、".join(missing)
        _write_unmeasured_report(report_path, reason)
        pytest.skip(reason)

    _write_unmeasured_report(report_path, "数据准备或页面预检查尚未完成")
    password = "nfr02-demo-fixture-password"
    start_date = now().date() + timedelta(days=1)
    seed_demo(db_path, start_date=start_date, password=password)
    with read_connection(db_path) as conn:
        counts = conn.execute(
            """
            SELECT (SELECT COUNT(*) FROM users), (SELECT COUNT(*) FROM equipment),
                   (SELECT COUNT(*) FROM time_slots WHERE status = 'ACTIVE' AND slot_type = 'RESERVATION')
            """
        ).fetchone()
        assert tuple(counts) == (50, 30, 1000)
        equipment_id = conn.execute("SELECT id FROM equipment WHERE code = 'DEMO-E001'").fetchone()[0]
        schedule_times = conn.execute(
            """
            SELECT start_time, end_time FROM time_slots
            WHERE equipment_id = ? AND status = 'ACTIVE' AND slot_type = 'RESERVATION'
              AND substr(start_time, 1, 10) = ?
            """,
            (equipment_id, start_date.isoformat()),
        ).fetchall()
        assert len(schedule_times) == 17

    catalog_path = "/equipment"
    schedule_path = f"/equipment/{equipment_id}/schedule?date={start_date.isoformat()}"
    with TestClient(app, raise_server_exceptions=False) as client:
        login = client.post("/login", data={"username": "user", "password": password}, follow_redirects=False)
        catalog = client.get(catalog_path, follow_redirects=False)
        schedule = client.get(schedule_path, follow_redirects=False)
        _write_unmeasured_report(
            report_path, f"页面预检查: 登录 {login.status_code}，目录 {catalog.status_code}，日程 {schedule.status_code}",
        )
        assert login.status_code == 302
        assert SESSION_COOKIE_NAME in client.cookies
        assert catalog.status_code == 200 and "DEMO-E001" in catalog.text
        assert schedule.status_code == 200 and schedule.text.count("预约") >= len(schedule_times)
        assert all(time[11:16] in schedule.text for slot in schedule_times for time in slot)
        report = benchmark_nfr02.run_benchmark(
            lambda path: client.get(path, follow_redirects=False).status_code,
            catalog_path=catalog_path,
            schedule_path=schedule_path,
            report_path=report_path,
        )

    assert report["passed"], f"NFR-02 未通过，报告：{report_path}"
