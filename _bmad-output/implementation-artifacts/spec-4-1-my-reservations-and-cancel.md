---
title: 'US-10 查看我的预约与开始前自主取消'
type: 'feature'
created: '2026-12-07'
status: 'done'
route: 'oneshot'
review_loop_iteration: 0
context:
  - '{project-root}/_bmad-output/implementation-artifacts/epic-4-context.md'
  - '{project-root}/_bmad-output/implementation-artifacts/stories/4-1-my-reservations-and-cancel.md'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**问题** 登录和创建预约已接入主分支，成员还无法查看自己的预约或在开始前释放时段。

**做法** 通过 `app/governance/` 实现 `GET /my-bookings` 与 `POST /bookings/{id}/cancel`。页面按开始时间倒序展示当前用户的有效及已取消预约，包含设备、时段和取消信息。自主取消仅允许普通成员操作本人预约。事务内先复核登录状态、归属和角色，再处理幂等与开始时间，首次取消时提交 `CANCELLED` 与同连接的 `CANCEL_RESERVATION`，保留历史记录。用真实签名会话、临时 SQLite 和可控时钟验证四条故事验收条件，补测重复并发提交和审计失败回滚。

</frozen-after-approval>

## Implementation Notes

- 基线 `3a77e8bceb44d95af93c4222cd5c68997d6e0c3c`。复用 `app/auth/deps.py` 的公共登录守卫、`app/clock.py` 的北京时间、`app/db.py` 的读写事务和 `app/templating.py` 的 SSR 配置。仅在入口挂载治理路由，复用冻结表结构及已有导航。
- 给定故事卡和需求追踪已经明确功能及状态码，实施无需新增表或迁移。改动集中于治理服务、页面和对应验收。

- 提前编写 HTTP 验收，首个登录拦截用例在生产路由尚未注册时失败。复用共享路由依赖与 `time_slots`，实现有序个人列表和普通成员取消。浏览器取消成功后用 `303` 返回原预约所在的列表位置。
- 权限与幂等判断在事务内按固定顺序执行，记录为 `D-017`。未登录取消跳转到可 GET 的个人预约页。专项 `pytest tests/test_governance.py` 共 13 项通过。

## Review Triage Log

| 独立盲审发现 | 判定及处置 |
| --- | --- |
| 个人预约列表及错误页缺少明确的缓存控制 | 中，已修复。共享 HTML 渲染器返回 `Cache-Control: no-store`，验收检查正常列表与越权错误页。 |
| 若部署在有其他同站来源的环境，需进一步核对写操作的请求保护 | 在当前范围未证实。持续沿用架构规定的会话属性，已提供的部署配置未显示该拓扑。 |
| 数据隔离测试仅检查其他成员的预约行 ID | 低，已补回归。另检查其他成员特有的取消说明不会出现在页面。 |
| HTML 测试仅断言重定向，未复核实际列表与错误页 | 低，已补回归。跟随重定向确认取消后的状态与表单，校验越权时 HTML 状态码和提示。 |
| 回滚用例在实际审计写入之前抛错 | 中，已补回归。先插入真实审计，再抛出异常，并断言业务更新和审计一同回滚。 |
