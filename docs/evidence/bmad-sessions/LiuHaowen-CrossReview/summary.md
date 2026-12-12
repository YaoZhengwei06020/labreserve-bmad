# LiuHaowen · 交叉评审留痕（Epic 4 / 实验 A / 性能基准）

- **日期范围**：2026-12-04 – 2026-12-09
- **评审人**：刘昊文（Epic 3 负责人，同时担任罗永煌 Epic 4 与 `NFR-02` 的交叉复核人）
- **AI 宿主工具与模型版本**：Antigravity / Gemini 4 Carbon（BMAD-Method v6.12.1）
- **所用 BMAD 工作流**：`bmad-code-review`（按统一四层清单核验：验收标准 → 项目规约 `RULE-*` → 架构决策 `ADR-*` → 测试与证据链）
- **评审口径**：实验 A 的对照组 Y（`US-12`）与实验组 X（`US-11`）使用**完全相同的评审清单**，由同一评审人在同一天内分别执行，避免口径漂移。

## 1. 截图与评审对应关系

| 截图 | 对象 | 结论与关键发现 |
| --- | --- | --- |
| `01-review-pr4-seed-and-nfr02-harness.png` | PR #4（`seed_demo` 50 用户 / 30 设备 / 1000 预约 + `NFR-02` 测量框架） | `Approve`，以 `Create a merge commit` 合入 |
| `02-review-pr13-us08-post-merge-audit.png` | PR #13（`US-08` 补审与模型声明归档） | `Approve`，合入 `main` |
| `03-review-pr14-us10-approve.png` | PR #14（`US-10` 个人预约与成员自主取消） | `Approve`：核验 `BEGIN IMMEDIATE` 锁内先鉴权、后幂等、再同事务写审计 |
| `04-review-pr14-us10-merge-commit.png` | PR #14 合入动作 | 待同步最新 `main` 且 CI 全绿后以 `Create a merge commit` 合入 |
| `05-experiment-a-issue21-protocol-confirm.png` | Issue #21（实验 A 冻结协议） | 正式确认共同基线、模型、执行顺序、输入隔离与共用评审清单 |
| `06-review-pr20-us10-closeout-approve.png` | PR #20（`US-10` 收口与 `D-016` 复核确认） | `Approve` |
| `07-experiment-a-control-y-pr22-request-changes.png` | PR #22（对照组 Y · `US-12`）首轮 | `Request changes`：命中 `AC 1/2/3/4` 差异、`RULE-08` 与 `ADR-003`/`ADR-006` 偏离 |
| `08-experiment-a-treatment-x-pr23-approve.png` | PR #23（实验组 X · `US-11`）首轮 | `Approve`：4 项验收全过、`RULE` 0 违规、`ADR` 0 冲突、`D-022` 成立 |
| `09-review-pr24-epic3-nfr02-closeout-merged.png` | PR #24（`NFR-02` 主分支验收与 Epic 3 收口） | `Approve`，合入 `4cd6639` |
| `10-experiment-a-control-y-pr22-second-round-approve.png` | PR #22 二轮复验（`f570d51` / `f7dface`） | 本地跑通 173 项全仓回归后 `Approve`，确认 `D-023` |
| `11-review-pr25-epic4-experiment-a-closeout-merged.png` | PR #25（Epic 4 与实验 A 五项指标度量） | 主干 203 项全仓回归（`0 skipped, 0 failed`）后 `Approve`，合入 `1b484e1` |

## 2. 与实验 A 度量的一致性

对照组 Y 首轮打回、实验组 X 首轮通过，是本项目实验 A 五项指标中「代码评审首轮通过率」「项目规约违反次数」「ADR 偏离次数」三项的直接证据来源，计数与结论见 [实验 A 度量汇总](../../experiment-a/metrics-summary.md) 与 [retrospective.md 第 1 节](../../../../retrospective.md)。

## 3. 说明

- 截图均为评审当时的 GitHub 界面原始留痕，仅对界面上的无关项目栏与空白边距做矩形裁剪，未拼接或修改任何评审内容。
- 评审记录同时可在对应 PR 的 Review 事件中复核；本目录只作图文索引，不替代 PR 上的正式 Review。
