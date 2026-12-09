# 郑焰 NFR-03 最终全站安全回归

- **日期**：2026-12-09
- **基线**：`1b484e1`（Sprint 2 功能全部合入）
- **执行人**：郑焰
- **AI 宿主工具**：Codex
- **模型版本**：GPT-5
- **BMAD 版本**：6.12.1

## 覆盖范围

- 未登录访问全部受保护 HTML 页面返回 `302 /login?next=...`。
- `/api/me` 及 JSON 形态的日程、管理员预约、维护接口返回 `401`。
- MEMBER 访问设备新增、编辑、启停、管理员预约管理、维护创建/取消均返回 `403`。
- MEMBER 取消他人预约返回 `403`，预约状态与审计均不改变。
- 密码只存随机盐 `scrypt` 哈希；会话 Cookie 具备 `HttpOnly; SameSite=Lax`。
- 混合 HTML/JSON `Accept` 头优先保持页面 `302` 行为。

## 验证结果

- 全量 `pytest`：**203 tests，203 passed，0 skipped，0 failed**。
- 覆盖 Sprint 1、Sprint 2、NFR-01、NFR-02、NFR-03 与实验 A 所依赖的业务回归套件。
- 最终报告：`docs/evidence/test-reports/zy-nfr03-final.xml`。

## 结论

NFR-03 的全部验收条件已闭环；Sprint 2 与全部 12 条 Story 可以推进为 `done`。
