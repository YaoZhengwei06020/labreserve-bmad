# US-09 / NFR-01 20 线程并发抢占压测实测报告

- **关联需求与故事**：`US-09`（`3-3-concurrent-reservation`）· `FR-10` · `BR-05` · `NFR-01` · `ADR-002` · `ADR-003` · `ADR-004` · `RULE-01` · `RULE-03` · `RULE-07`
- **执行人**：刘昊文 ｜ **交叉复核人**：罗永煌
- **执行日期**：2026-12-05（Windows 11 / Python 3.11.0 / pytest 9.2.0 / SQLite WAL 磁盘文件）
- **结构化指标附件**：[lhw-us09-nfr01.json](lhw-us09-nfr01.json) ｜ **并发专项 XML**：[lhw-us09-nfr01.xml](lhw-us09-nfr01.xml) ｜ **全仓回归 XML**：[lhw-us09.xml](lhw-us09.xml)

## 1. 压测场景设计与防假阳性机制

1. **真实磁盘 SQLite WAL 库**：使用独立临时磁盘文件 `nfr01_real_wal.db`（严禁 `:memory:`），预校验 `PRAGMA journal_mode = wal`、`PRAGMA busy_timeout = 5000`、`PRAGMA foreign_keys = 1`。
2. **20 个独立身份与独立 HTTP 客户端**：预置 20 个启用态 `MEMBER` 账号（`conc_member_01` ~ `conc_member_20`），每个工作线程独占一个 `TestClient` 与独立会话 Cookie，通过 `threading.Barrier(20)` 在同一瞬时并发发起 `POST /equipment/{id}/book`（每轮混合 10 个 SSR 表单请求与 10 个 JSON 请求），并逐条核对胜出 `200` 响应的预约编号与全部 `409` 响应正文及 `audit_logs` 1:1 原子审计。
3. **五维并发验证套件（`tests/test_nfr_concurrency.py`）**：
   - `test_nfr01_20_threads_same_slot_http_stress_at_least_5_rounds`：20 并发线程连续 5 轮抢占同一设备同一 `[10:00, 12:00)` 时段（支持 `LABRESERVE_NFR01_ROUNDS` 任意正整数轮次扩展）。
   - `test_nfr01_20_threads_heterogeneous_pairwise_overlapping_intervals_5_rounds`：20 并发线程连续 5 轮提交 10 种不同起止点但均覆盖公共核心 `[11:00, 11:30)` 的异构重叠区间，排除 `uq_time_slots_active_exact UNIQUE(equipment_id, start_time, end_time)` 部分唯一索引对部分重叠竞态的假阳性掩蔽，直接验证 `BEGIN IMMEDIATE` + `RULE-03` 严格不等式区间锁。
   - `test_nfr01_20_threads_against_active_maintenance_and_rebook_race_after_cancel`：设备存在 `ACTIVE` `MAINTENANCE` `[10:00, 12:00)` 时，覆盖全部 5 种重叠形态的 20 并发线程返回 `20 × 409` 且零数据写入；维护置为 `CANCELLED` 释放后，20 并发线程重抢该时段严格返回 `1 × 200` + `19 × 409`。
   - `test_nfr01_single_event_loop_asgi_20_concurrent_requests`：单 ASGI 事件循环下 `ASGITransport` 并发发起 20 个协程请求（轮次耗时 `340.948 ms`），验证路由层 `run_in_threadpool` 正确卸载阻塞式 SQLite 写锁而不卡死事件循环。
   - `test_nfr01_service_direct_20_threads_5_rounds_and_same_user_burst`：零 HTTP 鉴权缓冲下 20 线程直接冲击 `app.booking.service.create_reservation()`（交替覆盖 20 异构用户与同一用户快速双击重提），连续 5 轮均严格 `1` 次创建成功、`19` 次抛出 `SlotConflictError`、`0` 次锁异常。
   - `test_nfr01_write_transaction_offloaded_so_event_loop_progresses_under_sqlite_lock`（响应 PR #10 交叉评审新增）：外部独立线程持有 `BEGIN IMMEDIATE` 写锁期间，单 ASGI 事件循环内发起 `POST /equipment/{id}/book` 进入 `busy_timeout` 等待时，同一事件循环连续 3 次 `GET /health` 均在解锁前即时返回 `200`，确定性证明 SQLite 写事务已移出事件循环。

## 2. 连续 5 轮 × 20 线程同区间 HTTP 抢占实测数据（源自 `lhw-us09-nfr01.json`）

| 轮次 | 抢占目标区间（北京时间） | 并发线程数 | HTTP 200 | HTTP 409 | HTTP 500 | 锁异常数 | 胜出用户 / 通道 / 单号 | 库内 ACTIVE 记录数 | 轮次总耗时 (ms) | 中位延迟 (ms) | P95 延迟 (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Round 1 | `[2026-12-06T10:00:00+08:00, 12:00:00+08:00)` | 20 | **1** | **19** | **0** | **0** | `uid=19` (`json`, `#1`) | **1** | 805.389 | 168.715 | 687.834 |
| Round 2 | `[2026-12-07T10:00:00+08:00, 12:00:00+08:00)` | 20 | **1** | **19** | **0** | **0** | `uid=16` (`json`, `#2`) | **1** | 1029.829 | 187.976 | 910.754 |
| Round 3 | `[2026-12-08T10:00:00+08:00, 12:00:00+08:00)` | 20 | **1** | **19** | **0** | **0** | `uid=15` (`json`, `#3`) | **1** | 713.393 | 162.421 | 587.344 |
| Round 4 | `[2026-12-09T10:00:00+08:00, 12:00:00+08:00)` | 20 | **1** | **19** | **0** | **0** | `uid=6` (`form`, `#4`) | **1** | 826.379 | 152.661 | 706.830 |
| Round 5 | `[2026-12-10T10:00:00+08:00, 12:00:00+08:00)` | 20 | **1** | **19** | **0** | **0** | `uid=14` (`json`, `#5`) | **1** | 921.620 | 158.820 | 795.378 |
| **合计** | **连续 5 轮累计** | **100** | **5** | **95** | **0** | **0** | `json` 4 次 / `form` 1 次 | **5（审计 5 条）** | — | — | — |

## 3. 扩展并发套件实测汇总（源自 `lhw-us09-nfr01.json` `additional_suites`）

| 并发验证套件 | 规模 | 实测结果 | 锁异常 / 5xx |
| --- | --- | --- | --- |
| 异构区间两两重叠抢占（10 种形态含公共核心 `[11:00,11:30)`） | 5 轮 × 20 线程（100 请求） | 每轮严格 `1 × 200` + `19 × 409`（胜出区间涵盖 `11:00–11:30`、`09:30–12:30`、`10:00–11:30`、`11:00–12:00`） | `0` |
| 有效维护窗口拦截与取消释放重抢 | 2 阶段 × 20 线程（40 请求） | 阶段 1（维护生效）：`20 × 409`；阶段 2（维护取消后重抢）：`1 × 200` + `19 × 409` | `0` |
| 单 ASGI 事件循环 `ASGITransport` 并发突发 | 1 轮 × 20 协程（`340.948 ms`） | `1 × 200` + `19 × 409`，线程池调度无事件循环死锁 | `0` |
| 服务层直调 `create_reservation`（含单用户双击重提） | 5 轮 × 20 线程（100 调用） | 每轮严格 `1` 次创建成功 + `19` 次 `SlotConflictError`，库表与审计 1:1 原子一致 | `0` |
| 外部持有 `BEGIN IMMEDIATE` 写锁下事件循环非阻塞探活 | 1 阻塞写请求 + 3 次同循环 `/health` | 解锁前 `3 × 200` 即时完成且写请求仍处于等待态，解锁后预约返回 `200` | `0` |

## 4. 真实运行命令与终端输出摘录

> **版本对照说明**：下方首段为 Epic 3 独立分支初版提交（`668e8c3`，基线 `af39742`）在 `US-01/02/04/05/06` 合入前的原始运行摘录（`79 passed, 1 skipped`），对应 `lhw-us09-nfr01.json` 采样批次；合入最新 `origin/main`（`3a77e8b`，含 PR #6~#13）并完成 PR #10 评审修订后，全仓联合回归更新为 **`119 passed, 1 skipped`**（并发专项 **`6 passed`**），对应最新 [lhw-us09.xml](lhw-us09.xml) 与 [lhw-us09-nfr01.xml](lhw-us09-nfr01.xml)。

```text
> $env:LABRESERVE_NFR01_REPORT = "e:\project\Bmad\labreserve-bmad\docs\evidence\test-reports\lhw-us09-nfr01.json"
> .\.venv\Scripts\pytest.exe tests -v --junitxml="docs/evidence/test-reports/lhw-us09.xml"

============================= test session starts =============================
platform win32 -- Python 3.11.0, pytest-9.2.0, pluggy-1.7.0
rootdir: e:\project\Bmad\labreserve-bmad
configfile: pytest.ini
plugins: anyio-4.16.0
collected 80 items

tests/test_booking.py ................................................... [ 63%]
tests/test_db_foundation.py .......                                      [ 72%]
tests/test_nfr_concurrency.py .....                                      [ 78%]
tests/test_nfr_performance.py ..........s                                [ 92%]
tests/test_seed_demo.py .....                                            [ 98%]
tests/test_smoke.py .                                                    [100%]

- generated xml file: e:\project\Bmad\labreserve-bmad\docs\evidence\test-reports\lhw-us09.xml -
================== 79 passed, 1 skipped, 1 warning in 30.93s ==================
```
