# 需求双向可追溯矩阵（FR / NFR → ADR → Story → Test）

> **当前状态**：`SPRINT_1_DONE_SPRINT_2_IN_PROGRESS`（Sprint 1 六条 Story 全部完成；Epic 1 的 `US-01`/`US-02`/`US-03` 与 Epic 2 的 `US-04`/`US-05`/`US-06` 已完成；Epic 3 的 `US-07`、`US-08`、`US-09` 已完成，`NFR-02` 已在主分支验收，`US-10` 处于 `review`，其余 Sprint 2 Story 推进中）。

## 功能需求追踪（FR-01 ~ FR-13）

| FR 编号 | 需求摘要 | 关联 ADR | 对应 Story | 自动化测试文件与用例 | 验收状态 |
| --- | --- | --- | --- | --- | --- |
| FR-01 | 用户登录与退出 | ADR-005 | US-01 | [tests/test_auth.py](../tests/test_auth.py)（12 项通过，[测试报告](evidence/test-reports/zy-us01.xml)） | done |
| FR-02 | 角色权限控制（MEMBER / ADMIN） | ADR-005 | US-02 | [tests/test_auth.py](../tests/test_auth.py)（17 项通过，[测试报告](evidence/test-reports/zy-us02.xml)） | done |
| FR-03 | 当前用户个人中心与账户状态 | ADR-005 | US-03 | [tests/test_auth.py](../tests/test_auth.py)（本人隔离、有效预约计数、未登录拦截，[测试报告](evidence/test-reports/zy-us03.xml)） | done |
| FR-04 | 查看设备列表、筛选与详情 | ADR-001, ADR-002 | US-04 | [tests/test_equipment.py](../tests/test_equipment.py)（列表/筛选/空态/详情/404 覆盖，[测试报告](evidence/test-reports/yzw-us04-05.xml)） | done |
| FR-05 | 管理员新增与编辑设备 | ADR-002, ADR-005 | US-05 | [tests/test_equipment.py](../tests/test_equipment.py)（唯一编码/同事务审计/防状态绕过/403 覆盖，[测试报告](evidence/test-reports/yzw-us04-05.xml)） | done |
| FR-06 | 管理员启用与停用设备 | ADR-002, ADR-003, ADR-006 | US-06 | [tests/test_equipment.py](../tests/test_equipment.py)（启停事务/保留未来占用/停用拒约 409/复启用不复活已取消/幂等与回滚/403 覆盖，[测试报告](evidence/test-reports/yzw-us06.xml)） | done |
| FR-07 | 查看单设备预约与维护日程 | ADR-001, ADR-003 | US-07 | [tests/test_booking.py](../tests/test_booking.py)（覆盖有效预约/维护区分、已取消隐藏、相邻时段、跨零点维护、可控时钟、400/404 与隐私投影，[测试报告](evidence/test-reports/lhw-us07.xml)） | done |
| FR-08 | 提交合法时段预约 | ADR-003, ADR-004 | US-08 | [tests/test_booking.py](../tests/test_booking.py)（表单/JSON、边界与非法 ID 全覆盖，[Sprint 1 回归](evidence/test-reports/sprint1-closeout.xml)） | done |
| FR-09 | 预约时长与提前量规则校验 | ADR-003 | US-08 | [tests/test_booking.py](../tests/test_booking.py)（参数化边界全覆盖，[Sprint 1 回归](evidence/test-reports/sprint1-closeout.xml)） | done |
| FR-10 | 并发冲突检测与原子锁定保护 | ADR-002, ADR-003, ADR-004 | US-09 | [tests/test_booking.py](../tests/test_booking.py)（预约/维护 2×5 重叠与取消重约）· [tests/test_nfr_concurrency.py](../tests/test_nfr_concurrency.py)（[实测报告](evidence/test-reports/lhw-us09-nfr01-report.md)，[Sprint 1 回归](evidence/test-reports/sprint1-closeout.xml)） | done |
| FR-11 | 查看个人预约与开始前自主取消 | ADR-003, ADR-004, ADR-006 | US-10 | [tests/test_governance.py](../tests/test_governance.py)（[PR #14](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/14)，列表隔离、归属与时间边界、幂等审计/回滚、取消后重约，[测试报告](evidence/test-reports/ly-us10.xml)） | done |
| FR-12 | 管理员设置/取消设备维护时段（实验 A：X） | ADR-003, ADR-004, ADR-006 | US-11 | [tests/test_governance.py](../tests/test_governance.py)（权限、跨类型互斥、取消幂等、事务回滚与数据库覆盖，[实验组记录](evidence/experiment-a/treatment-X-US11-log.md)） | review |
| FR-13 | 管理员全量筛选、异常取消与审计（实验 A：Y） | ADR-005, ADR-006 | US-12 | [tests/test_governance.py](../tests/test_governance.py)（预约与维护组合筛选、最近审计、管理取消、角色与会话复核、幂等与回滚，[对照组记录](evidence/experiment-a/control-Y-US12-log.md)） | review |

## 非功能需求追踪（NFR-01 ~ NFR-03）

| NFR 编号 | 量化指标 | 关联 ADR | 自动化验证脚本 | 实测证据路径 | 验收状态 |
| --- | --- | --- | --- | --- | --- |
| NFR-01 | 20 线程并发抢同一时段：仅 1 成功、19 返回 409、0 锁死 500 | ADR-002, ADR-003, ADR-004 | [tests/test_nfr_concurrency.py](../tests/test_nfr_concurrency.py) | [实测报告](evidence/test-reports/lhw-us09-nfr01-report.md) · [JSON 指标](evidence/test-reports/lhw-us09-nfr01.json) · [XML](evidence/test-reports/lhw-us09.xml) | done |
| NFR-02 | 50 用户 / 30 设备 / 1000 预约下，目录与日程 P95 ≤ 300ms | ADR-001, ADR-002 | [tests/test_nfr_performance.py](../tests/test_nfr_performance.py)（主分支 `ca543ba` 实测，目录 P95 25.8161 ms、日程 P95 26.0272 ms） | [主分支验收报告](evidence/test-reports/ly-nfr02-main-report.md) · [原始采样](evidence/test-reports/ly-nfr02-main.json) | done |
| NFR-03 | 未登录拦截 401/跳转、越权 403、密码加盐哈希、HttpOnly Cookie | ADR-005 | [tests/test_auth.py](../tests/test_auth.py)（当前已注册页面/API、设备管理、预约与治理取消矩阵） | 22 项认证测试通过；[单 Story 报告](evidence/test-reports/zy-us03.xml) · [全量回归](evidence/test-reports/zy-us03-full.xml)；US-07 日程路由合入后完成最终全站核对 | review |
