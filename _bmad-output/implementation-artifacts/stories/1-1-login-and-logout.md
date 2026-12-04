# US-01 用户登录、退出与会话保持

- **BMAD Key**：`1-1-login-and-logout`
- **Epic**：E-01 用户认证与角色权限
- **Sprint**：Sprint 1（2 SP）
- **负责人**：郑焰 ｜ **交叉复核人**：姚政伟
- **关联需求与决策**：`FR-01`、`BR-02`、`NFR-03`、`ADR-005`、`RULE-05`、`RULE-06`、`RULE-09`
- **负责模块**：`app/auth/`、`app/templates/auth/login.html`、`tests/test_auth.py`

## 目标
实现实验室成员与管理员的登录、安全会话 Cookie 签发与退出登录，拒绝外部开放重定向与禁用账号登录。

## 可自动验证验收标准
1. **Given** 已预置 `is_active=1` 用户，**When** `POST /login` 提交正确用户名与密码，**Then** 返回 `302` 跳转 `/equipment`（或经校验的站内 `next`），且响应设置 `HttpOnly; SameSite=Lax` 会话 Cookie。
2. **Given** 错误密码、不存在用户名或 `is_active=0` 用户，**When** `POST /login`，**Then** 返回统一错误提示（不区分“用户不存在”与“密码错误”），不回显密码，不写入会话 Cookie。
3. **Given** 合法凭证与外部跳转参数 `next=https://outside.invalid/` 或 `//outside.invalid/`，**When** `POST /login`，**Then** 拒绝外部跳转，重定向到 `/equipment`。
4. **Given** 已登录用户，**When** `POST /logout`，**Then** 在 `write_transaction()` 内递增该用户的 `session_version`、清除会话 Cookie 并跳转 `/login`；重放退出前保存的旧 Cookie 访问 `/equipment` 必须被拦截，`GET /logout` 返回 `405`。

## 实施约束
- 密码校验必须调用 `app.security.verify_password()`；会话签发/解析调用 `app.security.sign_session(user_id, session_version)` / `unsign_session()`，并在鉴权守卫中比较令牌与数据库的 `session_version`。
- 页面模板继承 `app/templates/base.html`，不引入外部 CDN。
