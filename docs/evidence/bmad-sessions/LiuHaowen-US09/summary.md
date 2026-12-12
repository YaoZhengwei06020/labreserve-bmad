# LiuHaowen · US-09（3-3-concurrent-reservation）BMAD 构建与复核留痕

- **日期**：2026-12-05
- **负责人**：刘昊文（Epic 3）｜ **交叉复核人**：罗永煌
- **AI 宿主工具与模型版本**：Antigravity / Gemini 4 Carbon（BMAD-Method v6.12.1）
- **所用 BMAD 工作流**：`bmad-build`（`render_skill.py` → `step-01-clarify-and-route` 复用有效 `epic-3-context.md` 与 `US-08` 连续性上下文 → `step-02-plan` `oneshot` → `step-oneshot` 实现与 `blind-hunter` 独立静态盲审）
- **基线与分支轨迹**：
  - 远端基线提交：`af397425c3a7d26d3b21746ee15395ccbcf582ab`（`origin/main`）
  - 功能分支：`feat/us09-concurrent-reservation`
  - 状态跃迁提交 1：`8930145cd3d111c782233d0a89d28bae50f373ab`（`chore(US-09): mark 3-3-concurrent-reservation as in-progress`，严守红线 2 单独提交）
- **对话轮数**：1 轮主任务闭环（完成分支同步、状态单独提交、`app/booking/` 并发加固、2×5 重叠笛卡尔单测扩充、真实磁盘 SQLite 20 线程压测、`blind-hunter` 14 项盲审分级修补、报告归档与分支推送）

## 1. 交付产物与过程证据

- **BMAD 规格与盲审处置表**：
  - [spec-3-3-concurrent-reservation.md](../../../../_bmad-output/implementation-artifacts/spec-3-3-concurrent-reservation.md)
- **业务并发加固实现**：
  - `app/booking/service.py`（`write_transaction` `BEGIN IMMEDIATE` 原子写锁、`RULE-03` 严格左闭右开判重、异常携带事务内 `equipment` 与 `conflict_slot` 快照、锁内 `expected_session_version` TOCTOU 复核、远期时区 `OverflowError` 拦截、`uq_time_slots_active_exact` 唯一约束回查兜底、`CREATE_RESERVATION` 同连接审计）
  - `app/booking/router.py`（通过 `run_in_threadpool` 卸载同步 SQLite 读写防阻塞单 ASGI 事件循环、SSR `409` 直接复用事务内设备快照消除二次读库、支持 `request.app.state.db_path` 注入、统一不存在设备在 JSON/SSR 下的 `404` 语义）
  - `app/templates/booking/create.html`（区分 `401` 未登录提示页与 `404` 设备不存在页，精确约束 `start_time` 最大可选上界）
- **自动化测试与实测报告**：
  - 功能与区间重叠测试：`tests/test_booking.py`（52 项参数化与回归用例，完整覆盖 `RESERVATION` / `MAINTENANCE` × 5 种区间重叠笛卡尔组合、取消后重约，以及 PR #10/#13 交叉评审指出的最晚合法起始时段预填裁剪、超 `INT64` 设备 ID `404`、UTF-16 代理字符 `400` 与不存在设备下 HTML/JSON 一致 `404`）
  - 20 线程并发专项压测：`tests/test_nfr_concurrency.py`（6 项真实磁盘 SQLite WAL 压测套件：同区间 5 轮、异构两两重叠 5 轮、维护拦截与取消重抢、单循环 ASGI 突发、服务层直调含同用户双击 5 轮、以及响应 PR #10 评审新增的外部持有 `BEGIN IMMEDIATE` 写锁期间单事件循环 `/health` 非阻塞确定性验证）
  - 压测实测报告：[lhw-us09-nfr01-report.md](../../test-reports/lhw-us09-nfr01-report.md)
  - 结构化压测指标：[lhw-us09-nfr01.json](../../test-reports/lhw-us09-nfr01.json)
  - JUnit XML 报告：[lhw-us09-nfr01.xml](../../test-reports/lhw-us09-nfr01.xml)（并发专项 `6 passed`）· [lhw-us09.xml](../../test-reports/lhw-us09.xml)（合入 `main` `3a77e8b` 后全仓回归 `119 passed, 1 skipped`；初版 `af39742` 基线为 `79 passed, 1 skipped`）
- **人机决策与追踪更新**：
  - `decision-log.md` 新增 `D-016`（合入 PR #6~#13 的 `D-012`~`D-015` 后顺延编号；修改并发压测拓扑与异步路由事务调度，消除单循环串行与唯一索引假阳性掩蔽，同步验证 `D-006`/`D-007`）
  - 同步更新 `docs/traceability.md`（`FR-10`、`NFR-01` 置为 `review`）与 `_bmad-output/implementation-artifacts/sprint-status.yaml`（`US-09` / `3-3-concurrent-reservation` 置为 `review`）

## 2. 对照罗永煌 Sprint 1 待复核清单（US-09）自检结果

| 清单检查项（源自 `LuoYonghuang-Sprint1-seed-demo/summary.md`） | 自检验证结果 | 对应自动化用例与证据 |
| --- | --- | --- |
| US-09 使用项目真实预约请求覆盖预约和维护的各种重叠，返回 `409` 且没有新增记录；已取消时段可重新预约 | **通过**（`RESERVATION` 与 `MAINTENANCE` 各自完整覆盖完全相同、左偏、右偏、内含、外包全部 5 种重叠形态共 10 组 × 表单/JSON 双通道，均返回 `409` 且零新增、原记录零篡改；置为 `CANCELLED` 后新成员立即重约返回 `200`；相邻有效维护时段亦正常创建） | `tests/test_booking.py::test_overlapping_active_reservation_or_maintenance_returns_409_while_cancelled_allows_rebook`、`test_adjacent_to_active_maintenance_and_multiple_cancelled_slots_succeed` |
| US-09 真实 SQLite 文件上用独立请求 20 线程复跑至少 5 轮；每轮 1 次成功、19 次 `409`、0 次 `500` 或锁错误，数据库最终仅 1 条相应有效预约 | **通过**（真实磁盘 WAL 文件 + 20 独立账号 + 20 独立 `TestClient` + `Barrier(20)`，同区间连续 5 轮与异构重叠连续 5 轮每轮均严格 `1 × 200`、`19 × 409`、`0 × 500`/锁异常，库内每轮仅 1 条 `ACTIVE` 记录与 1 条 `CREATE_RESERVATION` 审计） | `tests/test_nfr_concurrency.py`、[lhw-us09-nfr01-report.md](../../test-reports/lhw-us09-nfr01-report.md)、[lhw-us09-nfr01.json](../../test-reports/lhw-us09-nfr01.json) |
| 核对服务用 `write_transaction`，读取当前时间用 `app.clock.now()`，严格使用 `start_time < end AND end_time > start` 并把审计随预约同事务提交 | **通过**（`app/booking/` 零 `datetime.now()`/隐式事务/进程锁；SQL 严格使用 `status = 'ACTIVE' AND start_time < ? AND end_time > ?`；同连接调用 `record_audit` 并在全部 5 项并发套件验证主表与审计 1:1 原子提交） | `app/booking/service.py`、`tests/test_booking.py::test_audit_failure_rolls_back_reservation_in_same_transaction`、`tests/test_nfr_concurrency.py` |

## 3. 人机协作小结（供 `README.docx` 汇总）

- **BMAD 与智能体帮助点**：`bmad-build` 的 `blind-hunter` 静态盲审在高并发与边界场景下发挥显著价值，精准识别出 `9999-12-31T23:00:00Z` 时区换算触发 `OverflowError`、排队等待 `BEGIN IMMEDIATE` 写锁期间并发退出登录的 `session_version` TOCTOU 窗口、`LABRESERVE_NFR01_ROUNDS >= 37` 时小时溢出，以及无效正整数设备 ID 在 JSON 与 SSR 下的 `400`/`404` 差异。
- **人类与工程纠偏点**：① 识别出在 `async def` 路由中直接同步调用 SQLite 写事务会阻塞单 ASGI 事件循环并造成协程级串行，同时发现 `uq_time_slots_active_exact` 部分唯一索引可能掩盖仅测完全相同时段时的区间锁缺陷，遂采用 `run_in_threadpool` 调度 + 20 独立客户端 + 10 种含公共核心 `[11:00, 11:30)` 的异构重叠区间压测（记录为 `D-016`）；② 严格遵守 `RULE-10` 模块边界拒绝修改冻结公共层 `app/db.py` 与 `pytest.ini`，保持多人并行分支零冲突。

## 关键交互截图

- `01-us09-bmad-build-and-nfr01.png`：交付 `US-09` 与真实磁盘 SQLite WAL 20 线程多轮抢占压测（每轮 1×200 / 19×409 / 0×500）
- `02-us09-pr10-submitted.png`：提交 PR #10 并指定罗永煌交叉评审
- `03-us09-pr10-review-fix-closeout.png`：闭环 PR #10 评审意见（顺延 `D-016`、补预填裁剪与事件循环非阻塞验证，119 passed）
