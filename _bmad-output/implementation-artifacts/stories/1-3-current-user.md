# US-03 当前用户个人中心与账户信息

- **BMAD Key**：`1-3-current-user`
- **Epic**：E-01 用户认证与角色权限
- **Sprint**：Sprint 2（2 SP）
- **负责人**：郑焰 ｜ **交叉复核人**：姚政伟
- **关联需求与决策**：`FR-03`、`BR-01`、`NFR-03`、`ADR-005`、`RULE-05`
- **负责模块**：`app/auth/`、`app/templates/auth/profile.html`、`tests/test_auth.py`

## 目标
为登录用户提供只读个人中心页面与 `/api/me` 接口，仅基于服务端会话展示本人身份信息与有效预约概览。

## 可自动验证验收标准
1. **Given** 已登录用户，**When** `GET /profile`，**Then** 返回 `200`，页面正确显示本人 `username`、`display_name`、`role` 与当前 `ACTIVE` 预约条数。
2. **Given** 已登录用户，**When** `GET /api/me?username=other&user_id=999`，**Then** 返回 `200` 且 JSON 仅包含当前会话本人的 `username`、`display_name`、`role`，忽略伪造查询参数。
3. **Given** 未登录请求，**When** `GET /api/me`，**Then** 返回 `401`；`GET /profile` 返回 `302` 跳转登录页。
