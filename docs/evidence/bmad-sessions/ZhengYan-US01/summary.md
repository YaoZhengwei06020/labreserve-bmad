# 郑焰 US-01 BMAD 实现留痕

- **日期**：2026-12-05
- **Story**：`US-01` / `1-1-login-and-logout`
- **AI 宿主工具**：Codex
- **模型版本**：GPT-5
- **BMAD 版本**：6.12.1
- **分支**：`feat/us01-login-logout`

## 实现范围

- 登录页与凭证校验。
- `HttpOnly; SameSite=Lax` 签名会话 Cookie。
- 站内安全 `next` 与外部开放重定向拒绝。
- `POST /logout` 递增 `session_version`、清除 Cookie，并使旧 Token 失效。
- 统一登录失败提示，不区分用户不存在、密码错误和账号停用。
- 使用随机盐 `scrypt` 密码校验，并统一未知用户的哈希计算耗时。

`US-02` 的角色守卫、`require_user`、`require_admin` 与 `app/auth/deps.py` 未混入本 Story。

## 关键会话摘录

> **用户要求**：按计划开始实现郑焰负责的 Sprint 1 任务。
>
> **AI 执行判断**：先读取 US-01、PRD、Architecture、Project Context 与当前主分支代码，再单独实现登录和退出；保留 `US-02` 角色守卫为下一 Story。
>
> **人工修订点**：否决在 US-01 中提前加入角色依赖模块；旧 Cookie 必须因数据库会话代次递增而失效，不能只依赖浏览器删除 Cookie。

## 验证证据

- `tests/test_auth.py`：12 passed。
- 测试报告：`docs/evidence/test-reports/zy-us01.xml`。
- 全量 `pytest`：通过；仅 NFR-02 性能测试因设备页面路由尚未全部合入而按设计跳过。
- 覆盖外部跳转、错误账号统一提示、Cookie 安全属性、站内跳转、退出代次递增和旧 Cookie 重放。

## 局限与后续

- 当前线程未将项目级 `.agents/skills/bmad-build` 注册为可直接调用的 Codex Skill；本记录如实标记为按项目 BMAD 工作流人工执行的独立 US-01 会话，不虚报自动 Skill 调用。
- 旧 Cookie 访问 `/equipment` 的最终端到端断言需在 Epic 2 设备路由合入后，由 US-02 的 `require_user` 完成。
- 截图为可选补充材料；本记录已提供脱敏会话摘录作为过程证据。
