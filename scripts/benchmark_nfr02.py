"""分别测量设备目录与单设备日程的 HTTP 响应时间。"""

import json
from collections.abc import Callable
from math import ceil
from pathlib import Path
from time import perf_counter_ns
from urllib.parse import unquote, urlsplit

from httpx import RequestError


P95_LIMIT_MS = 300
NANOSECONDS_PER_MS = 1_000_000


def run_benchmark(
    request_status: Callable[[str], int],
    *,
    catalog_path: str,
    schedule_path: str,
    report_path: Path,
    warmup: int = 5,
    samples: int = 50,
) -> dict:
    """调用方负责准备数据和已认证会话，禁止跟随重定向。"""
    if warmup < 0 or samples < 1:
        raise ValueError("预热次数须非负，采样次数须为正")
    if "#" in catalog_path or "#" in schedule_path:
        raise ValueError("请求路径不得包含 URL 片段")
    if unquote(urlsplit(catalog_path).path) == unquote(urlsplit(schedule_path).path):
        raise ValueError("设备目录与单设备日程须使用不同路径")

    pages = {}
    for page, path in (("catalog", catalog_path), ("schedule", schedule_path)):
        elapsed_ns = []
        http_errors = []
        transport_errors = []
        for index in range(warmup + samples):
            is_warmup = index < warmup
            attempt = {"phase": "warmup" if is_warmup else "sample", "request": index + 1}
            started = perf_counter_ns()
            try:
                status = request_status(path)
            except (RequestError, TimeoutError) as error:
                transport_errors.append({**attempt, "error_type": type(error).__name__})
                continue

            duration = perf_counter_ns() - started
            if not is_warmup:
                elapsed_ns.append(duration)
            if status != 200:
                http_errors.append({**attempt, "status": status})

        p95_ns = _p95(elapsed_ns)
        pages[page] = {
            "path": path,
            "sample_ms": [duration / NANOSECONDS_PER_MS for duration in elapsed_ns],
            "p95_ms": None if p95_ns is None else p95_ns / NANOSECONDS_PER_MS,
            "http_errors": http_errors,
            "transport_errors": transport_errors,
            "passed": (
                not http_errors
                and not transport_errors
                and p95_ns is not None
                and p95_ns <= P95_LIMIT_MS * NANOSECONDS_PER_MS
            ),
        }

    report = {
        "p95_limit_ms": P95_LIMIT_MS,
        "warmup_requests_per_page": warmup,
        "sample_requests_per_page": samples,
        "pages": pages,
        "passed": all(page["passed"] for page in pages.values()),
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def _p95(durations_ns: list[int]) -> int | None:
    if not durations_ns:
        return None
    rank = ceil(95 * len(durations_ns) / 100)
    return sorted(durations_ns)[rank - 1]
