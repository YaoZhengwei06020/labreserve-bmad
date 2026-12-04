# 实施就绪门禁检查报告（Implementation Readiness Gate）

> **BMAD 阶段**：Phase 3 → Phase 4 门禁检查（`bmad-sprint-planning` 就绪检查，对齐讲义第 26 页）  
> **检查日期**：2026-12-04  
> **检查人**：姚政伟  
> **最终结论**：**`PASS`（Sprint 1 的 6 条 Story 准予进入 `ready-for-dev`；Sprint 2 的 6 条 Story 保持 `backlog`）**

---

## 1. 跨产物一致性检查清单

| 检查项 | 检查内容 | 结果 | 备注 |
| --- | --- | :---: | --- |
| **FR 覆盖完整性** | `PRD.md` 中 `FR-01` ~ `FR-13` 是否 100% 映射到 `epics.md` 与 `docs/traceability.md` | **PASS** | 13 条 FR 全部映射至 `US-01`~`US-12`，零遗漏 |
| **NFR 可测性** | `NFR-01`~`NFR-03` 是否有明确阈值、测试路径与可执行断言 | **PASS** | `NFR-02` 测量框架已提前落地；`NFR-01`/`NFR-03` 的业务测试随 Sprint 1 Story 创建，不能计入已完成证据 |
| **ADR 完备性** | `architecture.md` 是否 ≥5 条 ADR 且每条写明被否决备选方案与理由 | **PASS** | 6 条 `ACCEPTED` ADR，全部包含备选方案与否决理由 |
| **项目规约可审查性** | `project-context.md` 是否 ≥8 条具体、可核验的非平凡规则 | **PASS** | 10 条规则（`RULE-01`~`RULE-10`），可直接用于 Review 与实验 A 计次 |
| **验收标准可测性** | 12 张 Story 卡的验收标准是否均可直接翻译成测试断言 | **PASS** | 全部采用 Given/When/Then 或精确状态码/数据库断言 |
| **团队基座兼容性** | 冻结 4 表 `schema.sql` 与 `clock.py` 是否兼容罗永煌前期提交的 `seed-demo-plan.md` 与 `us-10-acceptance-draft.md` | **PASS** | 已修正并显式支持可控时钟、唯一去重索引与 50/30/1000 种子模型 |
| **实验 A 防污染检查** | `US-11`（实验组 X）与 `US-12`（对照组 Y）是否维持 `backlog` 且未被提前实现 | **PASS** | 两条 Story 均锁定在 Sprint 2，已加注防泄露提醒 |

---

## 2. 本次门禁发现并现场修正的 3 项对齐问题

1. **可控时钟接口补齐**：核对罗永煌 `docs/us-10-acceptance-draft.md` 的 `US10-AC3`（要求精确测试“预约正好开始瞬间与开始之后禁止取消”）时发现，初版架构草案未显式规定时钟注入点；已在 `architecture.md` 第 5 节与 `project-context.md` `RULE-02` 补齐 `app/clock.py`（`now()` / `set_clock()` / `reset_clock()`），避免实施阶段各自调用 `datetime.now()` 导致测试不可控。
2. **种子数据幂等去重键对齐**：核对 `docs/seed-demo-plan.md` 提出的“同库重复运行去重键待公共表评审”后，在 `architecture.md` 与 `app/schema.sql` 中明确以 `users.username`、`equipment.code` 以及 `time_slots` 的部分唯一索引 `(equipment_id, start_time, end_time) WHERE status = 'ACTIVE'` 作为幂等键。
3. **退出登录旧令牌失效缺口修正（郑焰复核）**：原 `ADR-005` 仅携带 `user_id`，清除浏览器 Cookie 后，攻击者重放已复制的旧令牌仍可通过签名校验，与 `US-01` 验收标准冲突。现补充 `users.session_version` 与会话令牌代次比对；`POST /logout` 递增代次，公共基座测试已覆盖旧令牌与当前代次不一致。

---

## 3. 门禁放行结论

- **Sprint 1（21 SP）**：`US-01`、`US-02`、`US-04`、`US-05`、`US-08`、`US-09` 满足全部前置约束，状态置为 **`ready-for-dev`**，待公共数据基座合入 `main` 后全员即可拉分支开工。
- **Sprint 2（17 SP）**：`US-03`、`US-06`、`US-07`、`US-10`、`US-11`、`US-12` 保持 **`backlog`**，待 Sprint 1 验收完成后启动。
