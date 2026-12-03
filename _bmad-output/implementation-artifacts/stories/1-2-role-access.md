# US-02 服务端角色权限控制

- **BMAD Key**：`1-2-role-access`
- **Epic**：E-01 用户认证与角色权限
- **Sprint**：Sprint 1（3 SP）
- **负责人**：郑焰 ｜ **交叉复核人**：姚政伟
- **关联需求与决策**：`FR-02`、`BR-01`、`NFR-03`、`ADR-005`、`RULE-05`
- **负责模块**：`app/auth/deps.py`（提供 `require_user`、`require_admin` FastAPI 依赖供全组复用）、`tests/test_auth.py`

## 目标
提供全站统一的登录态与角色权限服务端依赖守卫，供 Epic 2/3/4 全部路由直接复用，确保普通成员无法越权访问任何管理员接口。

## 可自动验证验收标准
1. **Given** 未登录请求，**When** 访问任意受保护 HTML 页面（如 `/equipment`、`/profile`、`/my-bookings`），**Then** 返回 `302` 重定向至 `/login?next=<原路径>`；访问 JSON 接口 `/api/me` 返回 `401`。
2. **Given** 普通成员（`role='MEMBER'`）登录，**When** 请求任意 `ADMIN` 端点（或挂载 `require_admin` 的测试端点），**Then** 返回 `403 Forbidden`，无任何数据库写入。
3. **Given** 普通成员在请求体或查询参数伪造 `role=ADMIN`，**When** 提交请求，**Then** 服务端忽略伪造参数并按数据库 `users.role` 返回 `403`。
4. **Given** 已登录用户的 `is_active` 在数据库中被置为 `0`，**When** 携带原 Cookie 再次访问受保护接口，**Then** 立即失效并被拦截（重定向登录或返回 `401`）。

## 供其他模块复用的公开接口约定
- `get_current_user(request)` -> 返回当前激活用户 `dict` 或 `None`
- `require_user(request)` -> 未登录页面请求重定向 `/login?next=...`，JSON 请求抛 `HTTPException(401)`
- `require_admin(user=Depends(require_user))` -> 非 `ADMIN` 抛 `HTTPException(403)`
