# US-09 并发冲突检测与原子锁定保护

- **BMAD Key**：`3-3-concurrent-reservation`
- **Epic**：E-03 设备日程、核心预约与并发保护
- **Sprint**：Sprint 1（5 SP）
- **负责人**：刘昊文 ｜ **交叉复核人**：罗永煌
- **关联需求与决策**：`FR-10`、`BR-05`、`NFR-01`、`ADR-002`、`ADR-003`、`ADR-004`、`RULE-01`、`RULE-03`
- **负责模块**：`app/booking/service.py`、`tests/test_booking.py`、`tests/test_nfr_concurrency.py`

## 目标
基于 `app.db.write_transaction()`（SQLite `BEGIN IMMEDIATE` + WAL + `busy_timeout=5000`）实现严格的时段冲突检测与并发保护，并通过 20 线程并发专项压测产出 `NFR-01` 实测证据。

## 可自动验证验收标准
1. **Given** 设备存在 `ACTIVE` 预约或维护 `[10:00, 12:00)`，**When** 新预约为 `[10:00, 12:00)`、`[09:30, 10:30)`、`[11:30, 12:30)`、`[10:30, 11:30)`、`[09:30, 12:30)`，**Then** 一律返回 `HTTP 409 Conflict`，数据库不新增记录。
2. **Given** 同一设备同一重叠时段，**When** `tests/test_nfr_concurrency.py` 启动 20 个并发线程同时提交预约（连续 ≥5 轮），**Then** 每轮严格 **1 次成功、19 次 `HTTP 409`**，数据库该时段最终仅 1 条 `ACTIVE` 记录，且 `0` 次 `HTTP 500` 或 `database is locked` 异常。
3. **Given** 同一时段既有预约被取消（`status='CANCELLED'`），**When** 新用户再次预约该时段，**Then** 正常创建成功。

## 实施约束
- SQL 重叠条件严格遵循 `RULE-03`：`status = 'ACTIVE' AND start_time < ? AND end_time > ?`。
- 将 `pytest tests/test_nfr_concurrency.py` 的真实运行输出归档到 `docs/evidence/test-reports/`。
