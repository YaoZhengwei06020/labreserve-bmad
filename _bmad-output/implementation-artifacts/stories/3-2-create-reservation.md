# US-08 提交合法时段预约与时间窗口校验

- **BMAD Key**：`3-2-create-reservation`
- **Epic**：E-03 设备日程、核心预约与并发保护
- **Sprint**：Sprint 1（5 SP）
- **负责人**：刘昊文 ｜ **交叉复核人**：罗永煌
- **关联需求与决策**：`FR-08`、`FR-09`、`BR-03`、`BR-04`、`BR-05`、`ADR-003`、`ADR-006`、`RULE-01`、`RULE-02`、`RULE-07`
- **负责模块**：`app/booking/`、`app/templates/booking/create.html`、`tests/test_booking.py`

## 目标
实现实验室成员预约表单与后端服务，在 `write_transaction()` 内严格校验设备状态与全部时间边界规则，免审批创建有效预约并同事务写审计日志。

## 可自动验证验收标准
1. **Given** `AVAILABLE` 设备与合法未来时段（30min–240min、起止分钟为 `00`/`30`、`end_time <= now + 7天`），**When** 已登录用户 `POST /equipment/{id}/book`，**Then** 成功创建 `slot_type='RESERVATION'`、`status='ACTIVE'` 记录与同事务 `CREATE_RESERVATION` 审计日志。
2. **Given** 参数化非法时段：零时长、负时长、29 分钟、241 分钟、分钟位为 `15`、秒位非 `00`、不含时间部分的纯日期串、过去时段、结束时间超出 7 天，**When** `POST /equipment/{id}/book`，**Then** 一律返回 `400`，数据库新增预约数与审计日志数均为 `0`。
3. **Given** 合法边界：正好 30 分钟、正好 240 分钟、相邻时段 `[10:00,11:00)` + `[11:00,12:00)`、同一成员在不同设备重叠时段，**When** 提交预约，**Then** 全部允许创建成功。
4. **Given** 设备处于 `DISABLED` 状态，**When** 提交合法时段预约，**Then** 返回 `409` 并提示设备已停用，数据库零写入；若设备 ID 不存在则返回 `404`。

## 实施约束
- 严禁直接调用 `datetime.now()`，必须通过 `app.clock.now()` 判定当前北京时间（`RULE-02`）。
- 预约写入逻辑封装在 `app/booking/service.py`，供 `US-09` 并发测试复用。
