---
title: 'US-11 管理员设置与取消设备维护时段'
type: 'feature'
created: '2026-12-08'
status: 'done'
route: 'oneshot'
review_loop_iteration: 0
context:
  - '{project-root}/_bmad-output/implementation-artifacts/epic-4-context.md'
  - '{project-root}/_bmad-output/implementation-artifacts/stories/4-2-maintenance-slots.md'
  - '{project-root}/_bmad-output/planning-artifacts/product-brief.md'
  - '{project-root}/_bmad-output/planning-artifacts/PRD.md'
  - '{project-root}/_bmad-output/planning-artifacts/architecture.md'
  - '{project-root}/_bmad-output/planning-artifacts/epics.md'
  - '{project-root}/_bmad-output/planning-artifacts/project-context.md'
---

<frozen-after-approval reason="由用户指定的故事验收条件与规划基线">

## Intent

管理员需要从设备详情进入维护页，登记未来维护并在开始前取消。按故事四项验收和 FR-12 验证创建、占用冲突、取消与权限。新建使用统一占用表，设备停用或同设备有效区间重叠返回 `409` 并保留既有占用。首次取消须提交非空原因，在开始时刻及之后拒绝，已取消记录在鉴权后幂等成功。两种写操作都与对应审计原子提交，成员访问管理接口返回 `403`。

</frozen-after-approval>

## Implementation Notes

- 规划与故事卡来自同一 Git 基线 `5fb434a9beb32eb96d72700ee9f97f6572d27a2f`。同 Epic 延续 US-10 的权限先于幂等、写锁内复核会话和原子审计。
- 工作集中于已挂载的治理路由、治理服务、维护模板和治理测试，设备详情提供入口。这是一项可逆的维护管理交付，表结构和外部状态无需变更，采用工作流的 `oneshot` 路径。
- `app/governance/service.py` 沿用 `app.db.write_transaction()`、`record_audit()` 和 `app.clock.normalize_iso()`，与 `app/booking/service.py:create_reservation` 使用同一半开区间谓词。维护遵循 BR-07 的时间条件。
- `app/governance/router.py` 复用 `app/auth/deps.py:get_current_user`、既有 ID 解析边界及 SSR 渲染惯例，复核浏览器和 JSON 状态码。维护页按设备展示维护记录，停用设备仍可取消未来维护。
- `tests/test_governance.py` 沿用真实签名会话、可控时钟和独立 SQLite 测试库。先验证故事场景，再覆盖部分重叠的跨类型并发、事务内权限变化和审计异常回滚。
- 基线运行 `python -m pytest` 得到 138 通过、1 跳过。生产改动前运行新增的浏览器创建用例，按预期因设备详情缺少维护入口而失败。
- 创建时间通过共享时钟归一到北京时间秒精度，维护说明与首次取消原因均去除首尾空白。图形界面用正常表单和 `303` 返回设备维护记录，也支持与预约接口一致的 JSON 请求。停用设备隐藏创建表单，保留取消入口。
- 取消的锁内顺序为复核管理员与会话、限定目标类型、处理幂等、校验开始时间与原因、更新及审计。两个写端点都将 SQLite 事务交给线程池，允许预约和维护实际竞争同一个数据库写锁。
- 盲审后统一维护会话解析、读取与写入在 `app.state.db_path` 覆盖下的数据库选择，使它们与预约使用同一文件。共享的 `resolve_session_user()` 增加可选数据库参数，旧调用仍走环境配置。
- 盲审后治理专项 `python -m pytest tests/test_governance.py -x` 为 43 通过。隔离库回归在默认库和覆盖库使用同 ID 的不同角色，确认创建、冲突、取消及重新预约都发生在覆盖库，默认库业务和审计零变更。
- 最终 `python -m pytest -rs` 为 168 通过、1 跳过。基线已有的跳过项等待 US-07 设备日程路由。按交付要求保留未提交改动，US-11 的冲刺状态为 `review`，待刘昊文交叉复核。

## Review Triage Log

独立盲审按 43.218 kB 的评审输入计算发现数下限为 7，返回 8 条。下表记录逐项复核及实际变更。

| 发现 | 判定及处置 |
| --- | --- |
| 预约支持配置覆盖库，维护使用默认库 | 中，已修复。维护鉴权、查询与写入共享请求的数据库配置，双库测试复现角色区分与跨类型互斥。 |
| 混合 Accept 让浏览器登录请求收到 JSON 401，越权 403 返回 JSON | 低，已修复混合 Accept 的登录与内容协商，并增加 302 回归。浏览器 403 沿用公共角色门禁的简短错误响应。 |
| 创建失败后回填带时区字符串，浏览器本地时间控件无法显示 | 低，已修复。按北京时间转换为控件可显示的值，回归断言冲突后的两个输入值。 |
| 已取消记录在重复表单字段时先于幂等失败 | 中，已修复。可读取表单交给事务内校验，已取消直接成功，首次取消的多个理由返回 400。 |
| 小数秒可在解析时被截断 | 中，已修复。归一化前校验输入为秒或分钟精度，并验证超出微秒的非零小数也返回 400。 |
| NUL 等控制字符可以作为说明或取消原因 | 低，已修复。沿用预约用途的控制字符口径，创建和取消回归均验证零写入。 |
| 冲突反馈缺少时段和类型 | 低，已修复。显示一个冲突的类别和起止时间，回归覆盖预约与维护两种冲突。 |
| 缺少不同设备及已取消记录不占用的正向用例 | 低，已补回归。同一请求同时面对另一设备的有效占用和本设备的已取消记录，验证可正常创建且历史记录保持原样。 |
