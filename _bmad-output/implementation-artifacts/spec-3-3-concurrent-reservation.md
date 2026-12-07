---
title: 'US-09 并发冲突检测与原子锁定保护'
type: 'feature'
created: '2026-12-05'
status: 'done'
route: 'oneshot'
review_loop_iteration: 1
context:
  - '{project-root}/_bmad-output/planning-artifacts/project-context.md'
  - '{project-root}/_bmad-output/implementation-artifacts/epic-3-context.md'
  - '{project-root}/_bmad-output/implementation-artifacts/stories/3-3-concurrent-reservation.md'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**问题**：`US-08` 已落地单请求预约创建与基础冲突返回，但尚缺少对异步路由事件循环阻塞与冲突回显冗余读库的并发收口、`RESERVATION` 与 `MAINTENANCE` 两类有效占用全部 5 种区间重叠形态及取消释放重约的完整笛卡尔覆盖，以及基于真实磁盘 SQLite WAL 文件、20 个并发独立请求连续多轮抢占同一重叠时段的 `NFR-01` 专项自动化压测与实测证据报告。

**做法**：完善 `app/booking/service.py` 与 `app/booking/router.py`，在保持 `app.db.write_transaction()`（`BEGIN IMMEDIATE` + `WAL` + `busy_timeout=5000`）、`app.clock.now()` 与 `RULE-03` 严格开区间判重（`status = 'ACTIVE' AND start_time < ? AND end_time > ?`）及同连接审计不变的前提下，通过线程池卸载异步路由中的同步 SQLite 读写以消除单事件循环串行阻塞，并在异常对象中携带事务内设备与冲突快照以消除冲突风暴下的二次读库；扩充 `tests/test_booking.py` 完整覆盖 `RESERVATION` × 5 种区间重叠与 `MAINTENANCE` × 5 种区间重叠（表单与 JSON 双通道）及取消后立即重约成功；新建 `tests/test_nfr_concurrency.py` 使用真实 SQLite 文件与 20 个独立并发客户端线程连续执行 ≥5 轮 HTTP 预约抢占压测（含完全相同时段与含公共核心重叠的异构区间），严格断言每轮 `1` 次成功、`19` 次 `HTTP 409`、`0` 次 `500`/锁异常且库内仅 `1` 条 `ACTIVE` 记录与对应审计，并将结构化实测报告与 JUnit XML 归档至 `docs/evidence/test-reports/`。

</frozen-after-approval>

## Implementation Notes

- 基线提交 `af397425c3a7d26d3b21746ee15395ccbcf582ab`（`origin/main`），切出分支 `feat/us09-concurrent-reservation`，单独提交 `8930145cd3d111c782233d0a89d28bae50f373ab` 将 `sprint-status.yaml` 中 `3-3-concurrent-reservation`（`US-09`）置为 `in-progress`。
- 优化 `app/booking/service.py` 与 `app/booking/router.py`：为 `BookingError` 及 `SlotConflictError` 挂载事务内 `equipment` 快照与冲突区间元数据（含确定性 `ORDER BY start_time ASC, id ASC LIMIT 1`），消除 SSR `409` 重绘时的事务外二次读库；在异步路由中通过 `fastapi.concurrency.run_in_threadpool` 卸载同步 SQLite 读写，避免阻塞单 ASGI 事件循环并确保并发请求在工作线程层真实竞争 `BEGIN IMMEDIATE` 写锁。
- 扩充 `tests/test_booking.py`：将重叠冲突测试升级为 `RESERVATION` / `MAINTENANCE` × 全部 5 种区间重叠（完全相同、左偏部分重叠、右偏部分重叠、内部包含、外部包络）共 10 组完整笛卡尔参数化覆盖，同时断言表单与 JSON 双通道 `409`、事务快照零额外读库、原记录不被静默修改（`RULE-04`）及取消释放后新用户重约成功；补充与有效维护首尾相接及多条已取消同区间历史记录下的重约测试（共 49 项通过）。
- 新增 `tests/test_nfr_concurrency.py`：基于真实磁盘 SQLite WAL 文件、20 个独立启用成员与 20 个独立 `TestClient` + `threading.Barrier(20)`，完成连续 5 轮同区间抢占、连续 5 轮含公共核心 `[11:00, 11:30)` 的 10 种异构重叠区间抢占（排除 `uq_time_slots_active_exact` 假阳性掩蔽）、有效维护拦截与取消后 20 线程重抢、单 ASGI 事件循环 20 协程并发压测及服务层直调 `create_reservation`（含同用户双击重提）20 线程 5 轮压测；归档 `docs/evidence/test-reports/lhw-us09-nfr01.json`、`lhw-us09-nfr01-report.md`、`lhw-us09-nfr01.xml` 与全仓回归报告 `lhw-us09.xml`，并在 `decision-log.md` 记录工程决策 `D-016`（合入 `origin/main` PR #6~#13 后顺延）。
- 响应罗永煌在 PR #10 与 PR #13 的交叉评审意见完成第 1 轮修订（合入 `origin/main` `3a77e8b`）：① 新增 `auto_end_datetime_local_for_start()` 将单传合法 `start_time` 时的默认预填结束时间裁剪在 7 天预约窗口上界内（如最晚合法起点 `08:30` 自动预填 `09:00` 而非越界的 `09:30`）；② 在 `tests/test_nfr_concurrency.py` 新增外部线程持有 `BEGIN IMMEDIATE` 写锁场景下的确定性回归测试，验证预约写事务阻塞等待锁期间同一 ASGI 事件循环仍可即时响应 3 次 `GET /health`；③ 补齐超 SQLite 有符号 64 位整数上限设备 ID 返回 `404`、`purpose` 非法 UTF-16 代理字符返回 `400` 及不存在设备合并非法载荷 HTML/JSON 一致返回 `404` 的防护与回归测试，全仓 `pytest` 更新为 `119 passed, 1 skipped`。

## Review Triage Log

| 独立盲审发现 | 判定及处置 |
| --- | --- |
| 缺失全仓回归 `docs/evidence/test-reports/lhw-us09.xml` 导致跨文档引用死链与全套证据未闭环。 | `high`（已修补）。在完成全部盲审修补后执行全量 `pytest` 生成 `docs/evidence/test-reports/lhw-us09.xml`，并与专项报告 `lhw-us09-nfr01.xml`、`lhw-us09-nfr01.json`、`lhw-us09-nfr01-report.md` 同步归档。 |
| `sprint-status.yaml`、`spec-3-3-concurrent-reservation.md` 与 `docs/evidence/bmad-sessions/LiuHaowen-US09/summary.md` 在审查前仍处于 `in-progress` 待收口状态。 | `high`（已修补）。按 `step-oneshot` 收口顺序将 `spec-3-3-concurrent-reservation.md` 置为 `done`、`sprint-status.yaml` 置为 `review` 并补齐 `acceptance_evidence`，同时归档 `docs/evidence/bmad-sessions/LiuHaowen-US09/summary.md`。 |
| `parse_booking_datetime` 未捕获 `to_shanghai()` 时区换算 `OverflowError`（如 `9999-12-31T23:00:00Z`），导致极端输入触发 `HTTP 500`。 | `medium`（已修补）。捕获 `(ValueError, OverflowError)` 统一转换为 `BookingValidationError`（`400`），并在 `GET` 预填与 `POST` 参数化反向用例中补充 `9999-12-31T23:00:00Z` 回归断言。 |
| `create_reservation` 在等待 `BEGIN IMMEDIATE` 写锁期间未二次核验 `users.session_version`，存在并发 `POST /logout` 吊销的 TOCTOU 窗口。 | `medium`（已修补）。为 `create_reservation` 增加可选 `expected_session_version` 参数，由路由层透传会话代次并在 `write_transaction` 内与 `is_active == 1` 同条查询原子校验，不匹配立即抛出 `BookingAuthError`（`401`）且零数据入库。 |
| `app/booking/router.py` 预留 `app.auth.deps.get_current_user` 分支对缺失 `is_active` 默认判 `0`、`is_active=None` 抛 `TypeError`，且无差别吞掉 `5xx` `HTTPException`。 | `medium`（已修补）。收紧 `_normalize_user_candidate`（允许已过滤对象省略 `is_active`，安全拦截 `None`/`bool`/`0`），仅对 `401`/`403` `HTTPException` 视为未登录而继续向上抛出 `5xx`，并新增模拟委托单测。 |
| 未登录浏览器 HTML `POST` 返回 `401` 时 `create.html` 因 `equipment=None` 误渲染“未找到指定设备”。 | `low`（已修补）。在 `_unauthenticated_response` 注入 `unauthenticated=True` 与安全 `login_url`，模板独立渲染“请先登录后再提交预约”及登录入口，与 `404` 设备不存在态严格区分。 |
| 不存在的正整数设备 ID（如 `/equipment/99999/book`）携带非法参数时 JSON 返回 `400` 而 SSR 返回 `404`。 | `medium`（已修补）。在 `BookingError` 兜底分支统一先对缺失快照的正整数设备执行只读存在性核验，使 JSON 与 SSR 在设备不存在时一致返回 `404` 且仍不争抢写锁。 |
| `app/booking/router.py` 未读取 `architecture.md` 第 5 节约定的 `request.app.state.db_path`。 | `medium`（已修补）。新增 `_resolve_request_db_path(request)` 并将 `db_path` 透传至会话读库、设备查询与预约写事务，新增独立状态库注入单测验证。 |
| `uq_time_slots_active_exact` 唯一索引异常兜底分支丢失 `conflict_slot` 元数据及维护/预约区分，且缺少单测。 | `low`（已修补）。在捕获唯一约束 `IntegrityError` 时同连接回查有效冲突行并调用 `_raise_slot_conflict` 完整保留 `conflict_slot` 与类型提示，补充连接模拟竞态单测。 |
| `GET /equipment/{id}/book?start_time=...` 单传起始时间易使默认结束时间早于起始时间，且 `start_time` 输入框 `max` 未扣除最短 30 分钟时长。 | `low`（已修补）。单传合法 `start_time` 时自动顺延 60 分钟生成 `form_end_time`，并通过 `booking_input_bounds_datetime_local` 将起始框 `max` 设为窗口上界减 30 分钟。 |
| `tests/test_nfr_concurrency.py` 在 `LABRESERVE_NFR01_ROUNDS >= 37` 时小时溢出为 `T24:00:00`，异构测试超过 6 轮越过 7 天上限。 | `medium`（已修补）。封装 `_resolve_round_equipment_and_date` 按每 6 轮一组动态分配有效未来日期（`+1..+6 天`）与压测设备，使两项多轮测试均支持任意正整数轮次（`>=5`）无溢出运行。 |
| `tests/test_nfr_concurrency.py` 未校验 `200` 响应 `reservation_id` 与 `409` 冲突正文，且异构与单循环 ASGI 测试漏验 `audit_logs`。 | `medium`（已修补）。解析并断言每轮胜出 `200` 响应的预约编号与库表主键一致、全部 `409` 响应携带准确类型与中文冲突原因，并在全部 5 项并发套件补齐 `audit_logs` 1:1 原子性断言。 |
| 缺少并发工作线程直调 `app.booking.service.create_reservation` 及同一用户并发双击重提的压测覆盖。 | `medium`（已修补）。新增 `test_nfr01_service_direct_20_threads_5_rounds_and_same_user_burst`，在零 HTTP 鉴权缓冲下以 20 线程直接冲击 `write_transaction(BEGIN IMMEDIATE)`（交替覆盖 20 异构用户与单用户双击重提）。 |
| 压测 JSON 报告仅导出第 1 项套件、建议优化 `app/db.py` 重复 `PRAGMA journal_mode = WAL` 与消除 `TestClient` 弃用警告、并更新 `decision-log.md` 早期条目。 | 前半与末项 `medium`（已修补）：`lhw-us09-nfr01.json` 汇总全部 5 项并发套件指标，`D-016` 补齐分支与状态提交号并回指验证 `D-006`/`D-007`（保持既有条目原文只追加不改旧段，避免 4 人并行分支合并冲突）；中间两项 `false`（不采纳）：`app/db.py`、`pytest.ini` 与锁定依赖版本属冻结公共基座（受 `RULE-10` 边界约束），且单次服务层直调 20 线程轮次耗时仅几十毫秒，`TestClient` 弃用警告亦按全组基线约定保留。 |
