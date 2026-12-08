# 郑焰 US-03 与 NFR-03 实现留痕

- **日期**：2026-12-08
- **Stories**：`US-03` / `1-3-current-user`；专项 `NFR-03`
- **AI 宿主工具**：Codex
- **模型版本**：GPT-5
- **BMAD 版本**：6.12.1
- **分支**：`feat/us03-current-user`
- **PR**：`#18`（姚政伟 Approve，merge commit `5fb434a`）

## 实现范围

- `GET /profile`：显示当前登录用户、数据库权威角色与本人 ACTIVE 预约数。
- `GET /api/me`：只返回当前会话本人身份和预约计数，忽略伪造的 `username`、`user_id` 查询参数。
- 页面和 JSON 响应均设置 `Cache-Control: no-store`。
- 复用 `require_user`：未登录页面 `302 /login?next=...`，API `401`。
- 修正混合 `Accept: text/html, application/json` 被误判为 JSON 的边界。

## NFR-03 证据

- 当前已注册业务页面：`/profile`、设备目录/详情/新增/编辑、预约页和 `/my-bookings` 均验证未登录拦截。
- `/api/me` 未登录返回 `401`。
- MEMBER 对设备新增、编辑、启停接口均返回 `403`，数据库零写入。
- MEMBER 取消他人预约返回 `403`，预约和审计均不变。
- 登录 Cookie 保持 `HttpOnly; SameSite=Lax`；密码使用加盐 `scrypt` 哈希。

## 验证结果

- `tests/test_auth.py`：22 passed。
- 全量测试：139 tests，138 passed，1 skipped，0 failed。
- 唯一跳过项为等待 US-07 日程路由的 NFR-02 性能测试。
- 单 Story 报告：`docs/evidence/test-reports/zy-us03.xml`。
- 全量报告：`docs/evidence/test-reports/zy-us03-full.xml`。
- `D-019` 已由姚政伟正式确认。

## 局限

- PR #17 的 `/equipment/{id}/schedule` 尚未合入，因此 NFR-03 对“全部已注册业务路由”的最终核对留在 US-07 合并后完成。
- 当前线程未将项目级 `.agents/skills/bmad-build` 注册为 Codex Skill；本记录如实标记为按项目 BMAD 约束执行的独立 US-03 会话。
