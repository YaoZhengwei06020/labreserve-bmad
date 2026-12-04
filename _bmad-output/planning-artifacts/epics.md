# 史诗与用户故事拆分（Epics & Stories）：LabReserve

> **BMAD 阶段**：Phase 3 · 方案设计（`bmad-create-epics-and-stories`，在架构与 ADR 定稿后拆分）  
> **日期**：2026-12-04  
> **上游基线**：[PRD.md](PRD.md) · [architecture.md](architecture.md) · [project-context.md](project-context.md)  
> **规模总计**：4 个 Epic · 12 条 Story · 38 SP（Sprint 1：6 Story / 21 SP；Sprint 2：6 Story / 17 SP）

---

## Epic E-01：用户认证与角色权限（负责人：郑焰 ｜ 复核：姚政伟 ｜ 7 SP）

### US-01 用户登录、退出与会话保持（Sprint 1，2 SP）
- **关联**：`FR-01`、`BR-02`、`NFR-03`、`ADR-005`、`RULE-06`
- **故事卡**：[1-1-login-and-logout.md](../implementation-artifacts/stories/1-1-login-and-logout.md)
- **可自动验证验收标准**：
  1. 有效且 `is_active=1` 用户 `POST /login` 返回 `302` 跳转 `/equipment`（或经校验的站内 `next`），响应设置 `HttpOnly; SameSite=Lax` 会话 Cookie。
  2. 密码错误、用户名不存在或 `is_active=0` 时返回 `200/401` 统一失败提示，不泄露用户是否存在，不设置会话 Cookie。
  3. 外部 `next`（如 `https://evil.invalid/`、`//evil.invalid/`）被拒绝并回退至 `/equipment`。
  4. `POST /logout` 在写事务内递增 `session_version` 并清除会话 Cookie、跳 `/login`；退出的旧 Cookie 再次访问 `/equipment` 被拦截，`GET /logout` 返回 `405`。

### US-02 服务端角色权限控制（Sprint 1，3 SP）
- **关联**：`FR-02`、`BR-01`、`NFR-03`、`ADR-005`、`RULE-05`
- **故事卡**：[1-2-role-access.md](../implementation-artifacts/stories/1-2-role-access.md)
- **可自动验证验收标准**：
  1. 未登录访问 `/equipment`、`/profile`、`/my-bookings`、`/admin/bookings` 一律 `302` 跳转 `/login?next=...`；访问 `/api/me` 返回 `401`。
  2. 普通 `MEMBER` 访问任意 `ADMIN` 写/管理接口一律返回 `403`，数据库零变更。
  3. 普通 `MEMBER` 在表单或查询串伪造 `role=ADMIN` 参数时，服务端仍按数据库角色返回 `403`。
  4. `ADMIN` 登录访问受保护管理接口正常返回 `200`/`302`。

### US-03 当前用户个人中心与账户信息（Sprint 2，2 SP）
- **关联**：`FR-03`、`BR-01`、`NFR-03`、`ADR-005`、`RULE-05`
- **故事卡**：[1-3-current-user.md](../implementation-artifacts/stories/1-3-current-user.md)
- **可自动验证验收标准**：
  1. 已登录用户 `GET /profile` 返回 `200`，展示本人 `username`、`display_name`、`role` 与本人当前 `ACTIVE` 预约数量。
  2. `GET /api/me` 返回 JSON `{"username", "display_name", "role"}`；携带 `?username=other` 或 `?user_id=999` 参数时仍只返回当前登录会话本人信息。

---

## Epic E-02：共享设备目录与生命周期管理（负责人：姚政伟 ｜ 复核：郑焰 ｜ 9 SP）

### US-04 查看共享设备列表、筛选与设备详情（Sprint 1，3 SP）
- **关联**：`FR-04`、`NFR-02`、`ADR-001`、`ADR-002`、`RULE-09`
- **故事卡**：[2-1-equipment-list-detail.md](../implementation-artifacts/stories/2-1-equipment-list-detail.md)
- **可自动验证验收标准**：
  1. 已登录用户 `GET /equipment` 返回 `200`，显示全部设备编号、名称、位置与状态；支持 `?status=AVAILABLE|DISABLED` 与 `?q=关键字` 筛选。
  2. 数据库无设备时页面渲染明确空状态提示而不报错。
  3. `GET /equipment/{id}` 返回 `200`，展示设备描述、位置、状态及未来 `ACTIVE` 占用条数；不存在 ID 返回 `404`。

### US-05 管理员新增与编辑共享设备（Sprint 1，3 SP）
- **关联**：`FR-05`、`ADR-002`、`ADR-005`、`ADR-006`、`RULE-05`、`RULE-07`
- **故事卡**：[2-2-equipment-create-edit.md](../implementation-artifacts/stories/2-2-equipment-create-edit.md)
- **可自动验证验收标准**：
  1. `ADMIN` `POST /equipment/new` 提交合法唯一编号与名称后，设备入库（默认 `AVAILABLE`）、同事务写入 `CREATE_EQUIPMENT` 审计日志并跳转详情页。
  2. 提交重复 `code` 或空白名称返回错误提示且不新增记录。
  3. `ADMIN` `POST /equipment/{id}/edit` 可更新名称/位置/描述并写 `UPDATE_EQUIPMENT` 日志；即使请求体附带 `status=DISABLED` 也不得绕过 `US-06` 更改状态。
  4. `MEMBER` 访问新增/编辑接口一律返回 `403`。

### US-06 管理员启用与停用共享设备（Sprint 2，3 SP）
- **关联**：`FR-06`、`BR-06`、`BR-08`、`ADR-004`、`ADR-006`、`RULE-01`、`RULE-04`、`RULE-07`
- **故事卡**：[2-3-equipment-availability.md](../implementation-artifacts/stories/2-3-equipment-availability.md)
- **可自动验证验收标准**：
  1. `ADMIN` `POST /equipment/{id}/status` 停用设备后，状态置 `DISABLED` 并同事务写 `DISABLE_EQUIPMENT` 审计日志。
  2. 停用前已存在的历史与未来 `ACTIVE` 预约全部保持 `ACTIVE`（不自动取消），设备详情页显示未来有效占用数量提示。
  3. 设备停用后，任何新增预约或维护请求均被拒绝（`409`）；重新启用为 `AVAILABLE` 后可新增预约，且不恢复此前已取消的旧记录。
  4. `MEMBER` 请求启停接口返回 `403`。

---

## Epic E-03：设备日程、核心预约与并发保护（负责人：刘昊文 ｜ 复核：罗永煌 ｜ 13 SP）

### US-07 查看单设备预约与维护日程表（Sprint 2，3 SP）
- **关联**：`FR-07`、`BR-03`、`BR-05`、`NFR-02`、`ADR-003`
- **故事卡**：[3-1-equipment-schedule.md](../implementation-artifacts/stories/3-1-equipment-schedule.md)
- **可自动验证验收标准**：
  1. 已登录用户 `GET /equipment/{id}/schedule?date=YYYY-MM-DD` 返回 `200`，按 `start_time` 升序展示该日所有 `ACTIVE` 预约与维护记录，不显示 `CANCELLED` 记录。
  2. 明确区分 `RESERVATION` 与 `MAINTENANCE` 标签，相邻时段（`10:00–11:00` 与 `11:00–12:00`）均完整展示。
  3. 不存在设备返回 `404`；在 50 用户 / 30 设备 / 1000 预约负载下满足 `NFR-02`（P95 ≤ 300ms）。

### US-08 提交合法时段预约与时间窗口校验（Sprint 1，5 SP）
- **关联**：`FR-08`、`FR-09`、`BR-03`、`BR-04`、`BR-05`、`ADR-003`、`ADR-006`、`RULE-02`、`RULE-07`
- **故事卡**：[3-2-create-reservation.md](../implementation-artifacts/stories/3-2-create-reservation.md)
- **可自动验证验收标准**：
  1. 成员对 `AVAILABLE` 设备提交合法未来时段（30min–240min、30min 粒度、≤7 天内），返回成功，数据库新增 `slot_type='RESERVATION'`、`status='ACTIVE'` 记录及 `CREATE_RESERVATION` 审计日志。
  2. 边界参数化测试全部返回 `400` 且零入库：零时长、负时长、29 分钟、241 分钟、非 00/30 分钟粒度、过去时段、结束时间超过 7 天。
  3. 30 分钟、240 分钟、相邻区间 `[10:00,11:00)` + `[11:00,12:00)` 及同一成员预约不同设备重叠时段均允许创建。
  4. 对 `DISABLED` 设备提交预约返回 `409` 且零入库。

### US-09 并发冲突检测与原子锁定保护（Sprint 1，5 SP）
- **关联**：`FR-10`、`BR-05`、`NFR-01`、`ADR-002`、`ADR-004`、`RULE-01`、`RULE-03`
- **故事卡**：[3-3-concurrent-reservation.md](../implementation-artifacts/stories/3-3-concurrent-reservation.md)
- **可自动验证验收标准**：
  1. 预约区间与已有 `ACTIVE` 预约或维护部分重叠/完全包含/被包含时，一律返回 `HTTP 409`，不产生新记录。
  2. `tests/test_nfr_concurrency.py` 并发压测：20 个并发线程同时向同一设备同一重叠时段提交预约（连续运行 ≥5 轮），每轮严格 **1 次成功、19 次 `HTTP 409`**，数据库仅 1 条 `ACTIVE` 记录，0 次 `HTTP 500` 或 `database is locked`。
  3. 同一时段原预约取消后，后续再次预约同一时段可正常成功。

---

## Epic E-04：个人预约、维护窗口与异常治理（负责人：罗永煌 ｜ 复核：刘昊文 ｜ 9 SP）

### US-10 查看“我的预约”与开始前自主取消（Sprint 2，3 SP）
- **关联**：`FR-11`、`BR-08`、`ADR-004`、`ADR-006`、`RULE-02`、`RULE-07`、`RULE-08`
- **故事卡**：[4-1-my-reservations-and-cancel.md](../implementation-artifacts/stories/4-1-my-reservations-and-cancel.md)
- **可自动验证验收标准（已对齐 `docs/us-10-acceptance-draft.md`）**：
  1. `US10-AC1`：成员 A 登录后访问 `/my-bookings` 仅看到 A 的预约，绝不出现成员 B 的任何预约标识与内容。
  2. `US10-AC2`：成员 B 直接 `POST /bookings/{id}/cancel` 取消 A 的预约，返回 `403`，A 的预约仍保持 `ACTIVE`。
  3. `US10-AC3`：通过 `app.clock.set_clock` 将当前时间冻结在预约开始瞬间及开始之后，A 取消均被拒绝（`400`），记录保持 `ACTIVE`。
  4. `US10-AC4`：A 在开始前取消成功（置 `CANCELLED` 并写 `CANCEL_RESERVATION` 审计），重复取消幂等返回且仅保留 1 条审计日志；取消后 B 提交同一时段成功。

### US-11 管理员设置与取消设备维护时段【实验 A · 实验组 X】（Sprint 2，3 SP）
- **关联**：`FR-12`、`BR-07`、`BR-08`、`ADR-003`、`ADR-004`、`ADR-006`、`RULE-01`、`RULE-04`、`RULE-07`、`RULE-08`
- **故事卡**：[4-2-maintenance-slots.md](../implementation-artifacts/stories/4-2-maintenance-slots.md)
- **实验 A 说明**：走**完整 BMAD 路径**（喂入 `PRD.md`、`architecture.md`、`project-context.md` 与本 Story 卡执行 `bmad-build`）。
- **可自动验证验收标准**：
  1. `ADMIN` 对 `AVAILABLE` 设备创建无冲突未来维护时段成功，写入 `slot_type='MAINTENANCE'` 与 `CREATE_MAINTENANCE` 审计；随后成员预约重叠时段返回 `409`。
  2. 新建维护与已有 `ACTIVE` 预约或维护重叠时返回 `409` 整体拒绝，**绝不自动取消**已有预约。
  3. `ADMIN` 在开始前填非空原因可取消维护（空白原因返回 `400`），写 `CANCEL_MAINTENANCE` 审计、释放该时段且不恢复历史已取消预约；重复取消幂等。
  4. `MEMBER` 调用创建/取消维护返回 `403`。

### US-12 管理员全量预约筛选、异常取消与审计查询【实验 A · 对照组 Y】（Sprint 2，3 SP）
- **关联**：`FR-13`、`BR-08`、`ADR-005`、`ADR-006`、`RULE-05`、`RULE-07`、`RULE-08`
- **故事卡**：[4-3-admin-bookings-and-audit.md](../implementation-artifacts/stories/4-3-admin-bookings-and-audit.md)
- **实验 A 说明**：**先于 `US-11` 执行**；新开完全干净会话仅口述需求，**不得喂入本文件或任何上游 BMAD 产物**；完成后由刘昊文按与 `US-11` 完全相同的验收与规约标准执行 `bmad-code-review`。
- **可自动验证验收标准**：
  1. `ADMIN` 访问 `/admin/bookings` 返回 `200`，支持按设备、成员用户名、类型、状态筛选，并可查看最近 `audit_logs` 记录；`MEMBER` 访问返回 `403`。
  2. `ADMIN` 在开始前填非空原因取消任意 `ACTIVE` 预约（含本人），置 `CANCELLED`、保存原因并同事务写 `ADMIN_CANCEL_RESERVATION` 审计日志，时段立即释放。
  3. 空白原因或已开始预约返回 `400` 且零变更；重复取消幂等返回且仅保留首次审计记录。
