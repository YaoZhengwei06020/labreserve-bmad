# US-10 查看“我的预约”与开始前自主取消

- **BMAD Key**：`4-1-my-reservations-and-cancel`
- **Epic**：E-04 个人预约、维护窗口与异常治理
- **Sprint**：Sprint 2（3 SP）
- **负责人**：罗永煌 ｜ **交叉复核人**：刘昊文
- **关联需求与决策**：`FR-11`、`BR-08`、`ADR-004`、`ADR-006`、`RULE-02`、`RULE-07`、`RULE-08`
- **负责模块**：`app/governance/`、`app/templates/governance/my_bookings.html`、`tests/test_governance.py`

## 目标
实现普通成员查看本人预约列表与开始前自主取消（含归属隔离、时间临界校验、幂等防重复审计与时段释放），完整落地 `docs/us-10-acceptance-draft.md` 的四条验收场景。

## 可自动验证验收标准
1. **US10-AC1（数据隔离）**：**Given** 成员 A 有 2 条预约、成员 B 有 1 条预约，**When** A 登录后访问 `GET /my-bookings`，**Then** 返回 `200` 并显示 A 的 2 条预约（设备、时段、状态），页面绝不出现 B 的预约标识与内容。
2. **US10-AC2（防越权取消）**：**Given** A 有一条未开始的 `ACTIVE` 预约，**When** B 使用自己的会话提交 `POST /bookings/{id}/cancel`，**Then** 返回 `HTTP 403`，A 的预约保持 `ACTIVE` 且时段仍被占用。
3. **US10-AC3（开始时刻与已开始拦截）**：**Given** A 有一条未取消预约，**When** 通过 `app.clock.set_clock()` 将当前时间分别固定在 `start_time` 瞬间及 `start_time + 1分钟`，A 提交取消，**Then** 两种情况均返回 `HTTP 400`，预约保持 `ACTIVE`。
4. **US10-AC4（取消、幂等与释放）**：**Given** A 有一条未来 `ACTIVE` 预约，**When** A 在开始前连续两次提交 `POST /bookings/{id}/cancel`，**Then** 首次将状态置 `CANCELLED` 并写 1 条 `CANCEL_RESERVATION` 审计日志，第二次幂等返回成功且 `audit_logs` 仍仅有 1 条记录；随后成员 B 预约同一时段可成功入库。
