# 需求双向可追溯矩阵（FR / NFR → ADR → Story → Test）

> **当前状态**：`BASELINE_READY`（Phase 1–3 的 `PRD.md`、`architecture.md` 6 条 ADR、`epics.md` 及 12 张 Story 卡已定稿并对齐，公共核心基座已通过 `tests/test_db_foundation.py` 验证；各业务测试随 Sprint 1–2 PR 持续转绿）。

## 功能需求追踪（FR-01 ~ FR-13）

| FR 编号 | 需求摘要 | 关联 ADR | 对应 Story | 自动化测试文件与用例 | 验收状态 |
| --- | --- | --- | --- | --- | --- |
| FR-01 | 用户登录与退出 | ADR-005 | US-01 | `tests/test_auth.py`（待实现） | pending |
| FR-02 | 角色权限控制（MEMBER / ADMIN） | ADR-005 | US-02 | `tests/test_auth.py`（待实现） | pending |
| FR-03 | 当前用户个人中心与账户状态 | ADR-005 | US-03 | `tests/test_auth.py`（待实现） | pending |
| FR-04 | 查看设备列表、筛选与详情 | ADR-001, ADR-002 | US-04 | `tests/test_equipment.py`（待实现） | pending |
| FR-05 | 管理员新增与编辑设备 | ADR-002, ADR-005 | US-05 | `tests/test_equipment.py`（待实现） | pending |
| FR-06 | 管理员启用与停用设备 | ADR-002, ADR-003, ADR-006 | US-06 | `tests/test_equipment.py`（待实现） | pending |
| FR-07 | 查看单设备预约与维护日程 | ADR-001, ADR-003 | US-07 | `tests/test_booking.py`（待实现） | pending |
| FR-08 | 提交合法时段预约 | ADR-003, ADR-004 | US-08 | `tests/test_booking.py`（待实现） | pending |
| FR-09 | 预约时长与提前量规则校验 | ADR-003 | US-08 | `tests/test_booking.py`（待实现） | pending |
| FR-10 | 并发冲突检测与原子锁定保护 | ADR-002, ADR-003, ADR-004 | US-09 | `tests/test_nfr_concurrency.py`（待实现） | pending |
| FR-11 | 查看个人预约与开始前自主取消 | ADR-003, ADR-004, ADR-006 | US-10 | [验收矩阵草案](us-10-acceptance-draft.md)，`tests/test_governance.py` 待接入 | pending |
| FR-12 | 管理员设置/取消设备维护时段（实验 A：X） | ADR-003, ADR-004, ADR-006 | US-11 | `tests/test_governance.py`（待实现） | pending |
| FR-13 | 管理员全量筛选、异常取消与审计（实验 A：Y） | ADR-005, ADR-006 | US-12 | `tests/test_governance.py`（待实现） | pending |

## 非功能需求追踪（NFR-01 ~ NFR-03）

| NFR 编号 | 量化指标 | 关联 ADR | 自动化验证脚本 | 实测证据路径 | 验收状态 |
| --- | --- | --- | --- | --- | --- |
| NFR-01 | 20 线程并发抢同一时段：仅 1 成功、19 返回 409、0 锁死 500 | ADR-002, ADR-003, ADR-004 | `tests/test_nfr_concurrency.py` | `docs/evidence/test-reports/` | pending |
| NFR-02 | 50 用户 / 30 设备 / 1000 预约下，目录与日程 P95 ≤ 300ms | ADR-001, ADR-002 | [测量框架测试](../tests/test_nfr_performance.py)，[SQLite 数据与真实页面测量入口](seed-demo-plan.md)已接入，待正式路由 | `docs/evidence/test-reports/` | pending |
| NFR-03 | 未登录拦截 401/跳转、越权 403、密码加盐哈希、HttpOnly Cookie | ADR-005 | `tests/test_auth.py` | `docs/evidence/test-reports/` | pending |
