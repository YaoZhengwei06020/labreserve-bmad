# US-12 管理员全量预约筛选、异常取消与审计查询【实验 A · 对照组 Y】

> ⚠️ **实验 A 防污染警告**：本卡片为**对照组 Y**。在 2026-12-08 实际编码实现本 Story 时，操作者（罗永煌）**必须新开完全干净的 AI 会话，仅口述业务需求，严禁向智能体提供本故事卡、`PRD.md`、`architecture.md` 或 `project-context.md`**！  
> 本卡片仅用于对照组编码完成之后，由复核人（刘昊文）执行**与实验组 X 完全相同标准**的 `bmad-code-review` 评审计分。

- **BMAD Key**：`4-3-admin-bookings-and-audit`
- **Epic**：E-04 个人预约、维护窗口与异常治理
- **Sprint**：Sprint 2（3 SP）
- **负责人**：罗永煌 ｜ **交叉复核人**：刘昊文
- **实验 A 角色**：**对照组 Y（干净会话仅口述需求，先于 `US-11` 执行）**
- **关联需求与决策**：`FR-13`、`BR-08`、`ADR-005`、`ADR-006`、`RULE-05`、`RULE-07`、`RULE-08`
- **负责模块**：`app/governance/`、`app/templates/governance/admin_bookings.html`、`tests/test_governance.py`

## 目标
为管理员提供全实验室预约/维护记录的组合筛选、开始前填写原因取消异常预约（含本人）及最近操作审计日志查看功能。

## 统一 Code-Review 验收标准（与 X 等效标准）
1. **Given** `ADMIN` 登录，**When** 访问 `GET /admin/bookings`（支持 `?equipment_id=&username=&slot_type=&status=` 筛选），**Then** 返回 `200`，正确过滤记录并展示最近 `audit_logs` 审计列表；`MEMBER` 访问返回 `403`。
2. **Given** 任意未开始的 `ACTIVE` 预约（含管理员本人），**When** `ADMIN` 调用 `POST /admin/bookings/{id}/cancel` 填写非空 `reason`，**Then** 在 `write_transaction()` 内置 `CANCELLED`、记录 `cancel_reason`/`cancelled_by`/`cancelled_at`、同事务写 `ADMIN_CANCEL_RESERVATION` 审计日志，该时段立即释放。
3. **Given** 取消原因为空/纯空白，或通过 `app.clock.set_clock()` 处于开始时刻及之后，**When** `ADMIN` 提交取消，**Then** 返回 `HTTP 400` 且数据库零变更。
4. **Given** 预约已被取消，**When** `ADMIN` 重复提交取消，**Then** 幂等返回成功，保留首次取消原因与时间，不新增第二条审计日志（`RULE-08`）；`MEMBER` 调用管理取消接口返回 `403`。
