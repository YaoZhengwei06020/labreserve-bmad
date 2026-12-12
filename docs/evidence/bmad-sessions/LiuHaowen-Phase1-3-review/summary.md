# LiuHaowen · Phase 1–3 规划与并发基座交叉评审留痕

- **日期**：2026-12-04
- **评审人**：刘昊文（Epic 3 负责人 ｜ Epic 4 及实验 A 独立复核人）
- **AI 宿主与模型**：Antigravity / Gemini 4 Carbon（BMAD-Method v6.12.1）
- **使用技能与检查脚本**：`bmad-help`（`resolve_config.py` 状态解析）、`bmad-review` 规划与基座一致性核查

## 评审范围

1. Phase 1–3 全部规划产物：`product-brief.md`、`PRD.md`、`architecture.md`（`ADR-001`–`ADR-006`）、`epics.md`、`project-context.md`（`RULE-01`–`RULE-10`）。
2. 实施就绪与冲刺状态：`readiness-report.md`、`sprint-status.yaml`、`docs/traceability.md`。
3. 公共并发与时间基座：`app/schema.sql`、`app/db.py`、`app/clock.py`、`scripts/seed_demo.py`、`tests/test_db_foundation.py`、`tests/test_nfr_performance.py`。
4. 重点核查本人负责的 Epic 3（`US-07`、`US-08`、`US-09`、`NFR-01`）以及本人负责交叉评审的 Epic 4（`US-10`、`US-11` 实验组 X、`US-12` 对照组 Y）。

## 评审结论与实测结果

1. **并发写锁预验证通过**：在本地 Python 3.11 + SQLite 3.51.2（WAL + `busy_timeout=5000`）环境下，针对 `app.db.write_transaction()`（`isolation_level=None` + 显式 `BEGIN IMMEDIATE`）执行 **10 轮 × 20 线程** `Barrier` 同步抢占实测，每轮均严格 1 次写入成功、19 次命中重叠拦截，`0` 次 `OperationalError: database is locked`，确认 `D-006`、`D-007` 技术路线可靠，已完成复核签字。
2. **发现并修复 `time_slots` 字典序比较的存储格式缺口（记录为新决策）**：
   - `RULE-03` 采用 SQLite `TEXT` 字典序比较 `start_time < ? AND end_time > ?`，其正确性完全依赖所有时间字符串统一为 25 位 `YYYY-MM-DDTHH:MM:SS+08:00`。
   - 基座初稿 `time_slots` 仅含 `CHECK (end_time > start_time)`，未限制字符串格式，且 `app.clock.parse_iso()` 未拦截不含时间部分的纯日期串（如 `"2026-12-06"`）。若 HTML `<input type="datetime-local">` 无秒串、空格分隔串或 `Z` 后缀串直接落库，将静默破坏预约与维护的区间互斥。
   - 已在 `app/schema.sql` 补齐 `start_time`/`end_time` 的 25 位 `+08:00` `GLOB` 格式 `CHECK` 约束，在 `app/clock.py` 收紧 `parse_iso()` 并新增 `normalize_iso()`，同时补齐 `PRD.md` `FR-09` 秒位约束说明与 `tests/test_db_foundation.py` 回归测试。
3. **跨模块联调契约对齐确认**：
   - 核对罗永煌合入的 `tests/test_nfr_performance.py`：`US-07`（`GET /equipment/{id}/schedule?date=YYYY-MM-DD`）渲染 HTML 须明确输出“预约”标签及 `HH:MM` 起止时间以无缝通过 `NFR-02` 真实页面基准测试。
   - 核对 Epic 4 与实验 A 边界：`US-11`（实验组 X）与 `US-12`（对照组 Y）当前均保持 `backlog` 未提前编码；后续 Sprint 2 实验 A 完成后，将严格按同一份 `PRD.md`、`architecture.md`、`project-context.md`（`RULE-01`~`RULE-10`）与 Story 验收标准执行同尺度 `bmad-code-review`。

## 人机协作小结（供 `README.docx` 汇总）

- **BMAD 与智能体帮助点**：快速梳理 Phase 1–3 跨文档追踪链（`FR-07~10` → `ADR-002~004/006` → `US-07~09` → `NFR-01/02`），并自动构造 10 轮 × 20 线程并发脚本验证了 `BEGIN IMMEDIATE` 在 Windows SQLite WAL 下的稳定性。
- **人类关键判断与纠偏**：没有停留在“基座单测已绿即直接签字”，而是针对 SQLite `TEXT` 字段字典序区间比较的隐式前提做对抗性检查，识别出非标 ISO 字符串与纯日期解析漏洞，补上数据库层 `GLOB` 硬约束与 `normalize_iso()`，从根源防止后续并行开发及实验 A 对照组产生静默双订脏数据。

## 关键交互截图

- `01-pr3-phase1-3-review.jpg`：提交 PR #3，补充 `time_slots` 25 位 `+08:00` ISO-8601 `GLOB` 表级约束并记录 `D-010`
- `02-pr3-ci-passed.jpg`：PR #3 通过 GitHub Actions Python 3.12 / 3.13 双版本 `pytest` 门禁
