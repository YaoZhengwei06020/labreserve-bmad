# 郑焰 US-02 BMAD 实现留痕

- **日期**：2026-12-05
- **Story**：`US-02` / `1-2-role-access`
- **AI 宿主工具**：Codex
- **模型版本**：GPT-5
- **BMAD 版本**：6.12.1
- **分支**：`feat/us02-role-access`
- **PR**：`#8`（姚政伟 Approve，merge commit `a1642f5`）

## 实现范围

- `get_current_user(request)`：从签名 Cookie 解析用户，并实时回查 `is_active`、`role` 与 `session_version`。
- `require_user(request)`：未登录 HTML 请求返回 `302 /login?next=...`，API/JSON 请求返回 `401`。
- `require_admin(user=Depends(require_user))`：数据库角色不是 `ADMIN` 时返回 `403`，不执行任何业务写入。
- 忽略请求中的伪造 `role`、`username` 或 `user_id`。
- 预约模块接入真实认证依赖，不再依赖内部 monkeypatch 模拟。

## 关键会话摘录

> **AI 初始判断**：保留预约模块对旧整数 Token 的兼容测试，降低跨模块失败面。
>
> **人工修订**：正式 `SessionPayload + session_version` 守卫已合入后，继续模拟内部返回整数会绕过生产调用链，形成假阳性；改为真实签名 Token、真实数据库版本和禁用状态验证。

## 验证证据

- `tests/test_auth.py`：17 passed。
- 认证与预约联合回归：60 passed。
- 全量测试（含已合入的设备模块）：97 tests，96 passed，1 skipped，0 failed。
- 单 Story 报告：`docs/evidence/test-reports/zy-us02.xml`。
- 全量报告：`docs/evidence/test-reports/zy-us02-full.xml`。
- 唯一跳过项：等待设备日程页面的 NFR-02 性能测试。

## 局限与后续

- 已完成从 US-01 堆叠分支到最新 `main` 的 rebase，并由 PR #8 合入 `main`。
- Epic 2/3/4 合入后仍需将统一依赖挂载到全部业务路由，完成 NFR-03 全站验收。
- 当前线程未将项目级 `.agents/skills/bmad-build` 注册为 Codex Skill；本记录如实标记为按项目 BMAD 约束执行的独立 US-02 会话。
