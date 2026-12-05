# YaoZhengwei · Epic 2 Sprint 1（US-04 / US-05）BMAD 交互留痕

- **日期**：2026-12-05
- **操作者**：姚政伟（Epic 2 负责人 ｜ 指定交叉复核人：郑焰）
- **AI 宿主与模型**：Antigravity（Gemini 4 模型） + BMAD-Method v6.12.1 流程规范
- **对应分支与 Story**：`feat/us04-05-equipment`（`US-04` `2-1-equipment-list-detail`、`US-05` `2-2-equipment-create-edit`）
- **起始提交**：`af39742`（已含 PR #2/#3/#4/#5）

## 实际执行步骤

1. **前置契约对齐**：同步最新 `main` 后，先读取 `PRD.md`、`architecture.md`、`project-context.md`、两张 Story 卡及罗永煌已合入的 `tests/test_nfr_performance.py`，确认 `GET /equipment` 须输出 `DEMO-E001` 并支持高并发低延迟查询，同时兼容郑焰 `D-009` 会话代次（`session_version`）并在 `app.auth.deps` 合入后自动无缝委托。
2. **敏捷状态先流转**：建立分支后先独立提交 `26fe0ca`，将 `sprint-status.yaml` 中 `epic-2`、`US-04`、`US-05` 从 `ready-for-dev` 推进为 `in-progress`。
3. **模块化实现**：
   - 服务层 `app/equipment/service.py`：实现设备列表筛选（转义 SQLite `LIKE` 通配符）、设备详情与未来有效占用统计（严格调用 `app.clock.now_iso()`）、管理员新增与编辑（`write_transaction()` + 同事务 `CREATE_EQUIPMENT`/`UPDATE_EQUIPMENT` 审计 + 物理剔除 `status` 防绕过）。
   - 路由层 `app/equipment/router.py`：将 `/equipment/new` 置于 `/equipment/{equipment_id}` 之前，先鉴权后解析 ID 与表单（拦截重复表单键、不泄露 `422`），严格返回 `302`/`401`/`403`/`404`/`400`。
   - 模板层 `app/templates/equipment/{list,detail,form}.html`：全部继承 `base.html`，零外部 CDN（`RULE-09`）。
   - 路由挂载：严格按 `RULE-10` 仅在 `app/main.py` 放开 1 行 `app.include_router(equipment_router)`。
4. **首轮测试发现并现场修正 1 项模板细节**：
   - 首轮运行 `tests/test_equipment.py` 时，`test_equipment_list_displays_all_and_filters_by_status_and_keyword` 失败——发现 `list.html` 搜索框占位提示里写了 `placeholder="如 E001、显微镜、光学区"`，导致筛选 `DISABLED` 状态时页面 HTML 仍包含 `"E001"` 子串。
   - 立即将占位文案改为通用提示 `输入设备编号、名称或存放位置`，并补充重复表单键 `400`、不存在设备编辑 `404` 及 `seed_demo` 30 台设备目录联调回归用例。
5. **复测与留痕**：全仓复跑 `pytest` 共 **`79 passed, 1 skipped`**，生成 [yzw-us04-05.xml](../../test-reports/yzw-us04-05.xml)，追加决策 **`D-012`**，推进状态至 `review` 并发起 PR 请郑焰交叉评审。

## 人机协作小结（供 `README.docx` 汇总）

- **BMAD 上游产物的作用**：因 `project-context.md`（`RULE-02`/`RULE-05`/`RULE-07`/`RULE-09`/`RULE-10`）与 `US-05` 可测验收标准已提前冻结，本次实现未出现模块越界、外部依赖污染或状态绕过漏洞，且一次性兼容 `seed_demo.py` 与后续 `app.auth.deps` 接入。
- **人类关键介入**：否决默认 `Form(...)` `422` 与编辑全字段绑定，坚持静态路由优先、字段白名单与 `LIKE` 通配符转义，并在测试抓出占位文本污染问题后及时修正（见 `D-012`）。
