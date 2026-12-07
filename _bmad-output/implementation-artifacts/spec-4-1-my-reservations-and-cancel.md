---
title: 'US-10 查看我的预约与开始前自主取消'
type: 'feature'
created: '2026-12-07'
status: 'in-progress'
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
