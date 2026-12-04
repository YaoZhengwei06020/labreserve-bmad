---
title: 'US-08 提交合法时段预约与时间窗口校验'
type: 'feature'
created: '2026-12-04'
status: 'done'
route: 'oneshot'
review_loop_iteration: 0
context:
  - '{project-root}/_bmad-output/planning-artifacts/project-context.md'
  - '{project-root}/_bmad-output/implementation-artifacts/epic-3-context.md'
  - '{project-root}/_bmad-output/implementation-artifacts/stories/3-2-create-reservation.md'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**问题**：公共 SQLite WAL 事务基座与演示数据已入库，但系统尚缺少实验室成员针对可用设备发起免审批时段预约的服务端界面、严格时间窗口校验（`FR-08`、`FR-09`）及原子写锁冲突拦截与同事务审计闭环，后续 `US-09` 并发压测亦依赖可复用的预约核心服务。

**做法**：在 `app/booking/` 下实现独立的预约服务（`service.py`）与路由（`router.py`），提供 `GET /equipment/{id}/book` 服务端渲染表单（`app/templates/booking/create.html`）与 `POST /equipment/{id}/book` 提交端点并挂载至 `app/main.py`；鉴权兼容 `unsign_session` 返回 `int` 与 `SessionPayload` 两种会话载荷并实时回查用户启用状态与会话代次；统一通过 `app.clock.now()` 严格校验北京时间未来 7 天窗口、30–240 分钟时长及 00/30 分钟整点半点粒度（秒与微秒为 00），在 `app.db.write_transaction()`（`BEGIN IMMEDIATE`）内原子完成设备状态门禁（不存在 `404`、停用 `409`）、左闭右开严格重叠判重（冲突 `409`）、`RESERVATION` 入库与同连接 `CREATE_RESERVATION` 审计记录，并通过 `tests/test_booking.py` 参数化覆盖全部正向与反向边界。

</frozen-after-approval>

## Implementation Notes

- 基线提交 `f56f97704400200fce19fe494404e1990b854940`（`origin/main`，已合入 `fix/us01-session-revocation`），单独提交 `549c1df` 将 `sprint-status.yaml` 中 `3-2-create-reservation`（`US-08`）及 `epic-3` 置为 `in-progress`。
- 新增 `app/booking/service.py`、`app/booking/router.py`、`app/booking/__init__.py`、`app/templates/booking/create.html`，并在 `app/main.py` 挂载 `booking_router`。
- 否决 FastAPI 默认 `Form(...)` 参数绑定触发 `HTTP 422` 及未挂载跨模块路由时的盲目 `302` 跳转，改为显式解析表单/JSON 载荷并直接返回带精确状态码（`200`/`400`/`404`/`409`）的 SSR 页面或 JSON 响应；同时在服务层显式拦截纯日期串、亚秒精度与非 `00` 秒位，确保在 `fix/epic3-iso-slot-guard` 合入前后行为一致。
- 会话解析 `resolve_session_identity` 同时兼容 `unsign_session` 返回 `int` 与 `SessionPayload`（含 `session_version` 代次校验），并在 `write_transaction` 内二次核验用户 `is_active = 1`；审计日志对非空用途添加 `预约用途：` 前缀，避免与 `scripts/seed_demo.py` 内部来源标记 `seed_demo` 碰撞。
- 修正 `app/booking/__init__.py` 中导出 `router` 同名变量遮蔽 `app.booking.router` 子模块的问题，统一导出 `booking_router`；全量 `pytest` 59 项通过、1 项按预期跳过。
- 根据 `blind-hunter` 独立盲审结论完成修订：将路由路径参数改为先鉴权后解析正整数避免泄露 `HTTP 422`；收紧 `resolve_session_identity` 与 `get_authenticated_user`（拦截 `session_version > 0` 已登出账号上的旧 `int` 令牌及外部依赖异常）；将静态时间格式/时长/粒度校验全部前移至 `write_transaction` 之前避免无效请求争抢 `BEGIN IMMEDIATE` 写锁；为 `<input type="datetime-local">` 归一化去时区字符串并补充 `min`/`max` 与 5 分钟默认缓冲；复用事务内设备快照消除提交后二次读库。最终全量 `pytest` 62 项通过、1 项跳过，生成报告 `docs/evidence/test-reports/lhw-us08.xml`。

## Review Triage Log

| 独立盲审发现 | 判定及处置 |
| --- | --- |
| 路径参数 `equipment_id: int` 在鉴权前触发 FastAPI 转换，未登录或非法路径（如 `/equipment/E001/book`）泄露 `HTTP 422`。 | `medium`（已修补）。路由参数改为 `str`，先执行 `get_authenticated_user`（未登录 `GET` 跳 `302`、`POST` 返 `401`），再由 `_parse_equipment_id` 将非正整数统一映射为 `404`。 |
| 未登录浏览器 `POST`（带 `Accept: text/html`）返回 `302` 而非 `401`，与写接口鉴权契约不一致。 | `medium`（已修补）。`_unauthenticated_response` 仅对 `GET` 页面请求返回 `302`，所有未登录 `POST` 统一返回 `401`（HTML 客户端返回 `401` 模板页，API 返回 JSON）。 |
| 会话回退在 `session_version > 0` 登出后仍放行旧 `int` 令牌，且委托 `app.auth.deps.get_current_user` 未防护 `Depends` 参数、`HTTPException` 与 `is_active`。 | `high`（已修补）。结构化载荷强制要求非负整数 `session_version`；旧 `int` 令牌仅在数据库 `session_version == 0`（或无该列）时放行；外部委托前检查函数签名、捕获 `HTTPException` 并强制校验 `is_active == 1`。 |
| `create_reservation` 锁前仅做语法解析，非法时长与非半点请求仍进入 `BEGIN IMMEDIATE` 写事务争抢锁。 | `medium`（已修补）。抽出 `validate_booking_slot_static` 在进入 `write_transaction` 前完成全部与时钟无关的格式、顺序、秒位、时长和 30 分钟粒度校验。 |
| `<input type="datetime-local">` 无法识别带 `+08:00` 的时间值导致预填与冲突重绘被浏览器清空，缺少 `min`/`max`，且默认时段可能仅剩 1 秒即过期。 | `medium`（已修补）。新增 `format_datetime_local_value` 归一化为 `YYYY-MM-DDTHH:MM`，补充 `min`/`max` 窗口属性，并为默认预填时段增加至少 5 分钟缓冲。 |
| 表单提取未拦截不支持的 `Content-Type`、损坏 `multipart`、重复同名表单字段。 | `medium`（已修补）。显式白名单校验 `Content-Type`，捕获表单解析异常转为中文 `400` 提示，并拒绝重复提交同名参数。 |
| 提交成功后二次调用 `get_equipment_for_booking` 额外读库；另建议 SSR `POST` 成功改用 `303` PRG 重定向。 | 前半 `medium`（已修补）：`create_reservation` 直接返回事务内 `equipment` 快照，消除提交后二次读库；后半 `false`（不成立）：`FR-08` 要求直接返回预约编号与成功反馈，`base.html` 无 Flash 会话机制且并行分支尚未挂载 `/equipment/{id}` 与 `/my-bookings`，直接返回 `200` 凭证页符合 `ADR-001` 且刷新重提会被 `409` 安全拦截（见 `D-011`）。 |
| 同事务中 `time_slots.created_at` 与 `record_audit` 内部 `now_iso()` 可能跨秒相差 1 秒；`validate_purpose` 仅拦截 `\x00` 未拦截其余 ASCII 控制字符。 | 前半 `false`（受冻结公共层 `app/db.py:record_audit` 签名与 `RULE-07`/`RULE-10` 边界约束，不修改公共基座）；后半 `low`（已修补）：拦截除 `\t`/`\n`/`\r` 外的全部 ASCII 控制字符与 `DEL`。 |
| 带小数点的非时间文本误报“亚秒精度”，且时长检查早于秒位检查使 `10:00:30`–`10:30:00` 报时长错误。 | `low`（已修补）。仅对匹配 ISO 秒后小数格式的输入报亚秒错误，并将秒/微秒为 `00` 的检查置于时长范围检查之前。 |
| 表单 `POST /equipment/{id}/book` 未引入额外隐藏 CSRF Token 或 `Origin` 头强校验。 | `false`（不成立）。`ADR-005` 与 `NFR-03` 架构基线明确采用 `HttpOnly; SameSite=Lax` 会话 Cookie，额外隐藏表单令牌会破坏 `FR-08`/`US-08`/`US-09` 直接提交 `start_time`/`end_time` 的统一接口契约。 |
| 预约凭证徽章仅显示英文枚举、`app/booking/__init__.py` 预加载路由模块、`GET /equipment/{id}/book` 未单列在架构总表。 | 第一项 `low`（已修补）：模板改为 `成员预约 (RESERVATION) · 有效 (ACTIVE)` 中英双标；后两项 `low`（拒绝）：核心依赖已在运行环境常驻，且遵循 `step-oneshot` 不在功能实现中反向涂改冻结架构表（`3-2-create-reservation.md` 已明确要求 `create.html` 表单页）。 |
| `tests/test_booking.py` 缺少停用页禁用态、`+08:00` 预填归一化、`409` 重绘保值、非整数路径、登出后旧 `int` 令牌失效等用例。 | `medium`（已修补）。新增 3 组综合回归测试（全套共 43 项 `test_booking.py` 用例，全仓 62 passed）。 |
