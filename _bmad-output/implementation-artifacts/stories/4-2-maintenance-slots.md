# US-11 管理员设置与取消设备维护时段【实验 A · 实验组 X】

- **BMAD Key**：`4-2-maintenance-slots`
- **Epic**：E-04 个人预约、维护窗口与异常治理
- **Sprint**：Sprint 2（3 SP）
- **负责人**：罗永煌 ｜ **交叉复核人**：刘昊文
- **实验 A 角色**：**实验组 X（完整 BMAD 路径）**——请于 2026-12-08 在**完成对照组 Y（`US-12`）之后同日执行**，执行时将 `PRD.md`、`architecture.md`、`project-context.md` 与本故事卡完整交给 `bmad-build`！
- **关联需求与决策**：`FR-12`、`BR-07`、`BR-08`、`ADR-003`、`ADR-004`、`ADR-006`、`RULE-01`、`RULE-04`、`RULE-07`、`RULE-08`
- **负责模块**：`app/governance/`、`app/templates/governance/maintenance.html`、`tests/test_governance.py`

## 目标
允许设备管理员对可用设备设置与取消未来维护窗口：统一存入 `time_slots` 与预约互斥，遇冲突整体拒绝且不静默删单，所有写入同事务审计。

## 可自动验证验收标准
1. **Given** `ADMIN` 登录且设备 `AVAILABLE` 无冲突，**When** `POST /equipment/{id}/maintenance` 提交合法未来时段与维护说明，**Then** 在 `write_transaction()` 内新增 `slot_type='MAINTENANCE'`、`status='ACTIVE'` 记录及 `CREATE_MAINTENANCE` 审计日志；随后成员预约重叠时段返回 `409`。
2. **Given** 设备某时段已有 `ACTIVE` 预约或维护，**When** `ADMIN` 提交重叠维护窗口，**Then** 返回 `HTTP 409` 整体拒绝，已有预约保持 `ACTIVE`（严禁自动取消，`RULE-04`）。
3. **Given** 存在未开始的 `ACTIVE` 维护时段，**When** `ADMIN` 调用 `POST /maintenance/{id}/cancel` 填写非空原因，**Then** 状态置 `CANCELLED`、保存原因、写 1 条 `CANCEL_MAINTENANCE` 审计并释放该时段（不恢复历史已取消预约）；空白原因或已开始维护返回 `400`；重复取消幂等且不新增审计日志。
4. **Given** `MEMBER` 登录，**When** 请求创建或取消维护接口，**Then** 返回 `HTTP 403` 且零变更。
