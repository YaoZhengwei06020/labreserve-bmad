# 实验 A 对照组 Y · US-12 首次实现

| 事项 | 实际记录 |
| --- | --- |
| 时间与基线 | 2026-12-08 21:36:51–21:45:00（北京时间），共同基线 [5fb434a](https://github.com/YaoZhengwei06020/labreserve-bmad/commit/5fb434a9beb32eb96d72700ee9f97f6572d27a2f) |
| 工作分支与首版 | experiment/a-y-us12，首版代码 [891faf6](https://github.com/YaoZhengwei06020/labreserve-bmad/commit/891faf697d6596bf3f1d504765d0c3e45e8e673f) |
| 宿主与模型 | Codex CLI 0.170.0，GPT-6.2 Sol，xhigh |
| 有效开发会话与轮数 | 1 个独立实现会话，1 个输入轮次。此前有一次认证失败，模型未返回内容，输入快照未变动 |
| 会话标识 | 01a255df-13db-7e20-9f12-db5034331ac8，原始事件归档编号 Y-213651-806835 |
| 实现后自测 | tests/test_governance.py 19 项通过。全量 144 项通过、1 项日程页性能验收跳过 |
| 首次独立 Review | 刘昊文，2026-12-08 23:30:28（北京时间）提交 Request changes。以首版 891faf6（评审分支头 c5cebe8）计分 |
| 评审违规、返工和 done 时间 | 首轮记录 1 项规约违反、2 项 ADR 偏离。达到 done 后的返工与合并时间待实际结果 |

## 首条实际提示词

> 请帮我实现管理员查询预约列表、按设备/成员/状态筛选、并在开始前填写原因取消他人预约并记日志

## 首版产出

- 接通预约管理页面，支持按设备、成员和预约状态组合筛选。
- 管理员可在开始前填写原因取消他人预约。服务层在写事务中复核账号和预约状态，同事务写入取消和审计。重复取消保留第一笔记录。
- 首版按口述范围实现。请用完整故事卡检查审计查询、筛选字段、管理员本人预约、审计动作与其他边界。首轮结论由独立复核人记录。

[开工协议](protocol-start-record.md) · [原始交互摘录](../bmad-sessions/LuoYonghuang-US12/summary.md)


## 首轮独立评审

- **首次评审通过率** 0/1，Request changes。
- **规约违反** 1 项。RULE-08，已取消记录在鉴权后仍受原因与归属条件阻断。
- **ADR 偏离** 2 项。ADR-003，统一占用列表排除了维护或缺类型筛选。ADR-006，管理取消动作码不符且缺少最近审计列表。
- **本地复验** 刘昊文在首版运行治理专项 19 项通过，全量 144 项通过、1 项跳过。

[正式首轮评审](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/22#pullrequestreview-6243766518) · [首版代码](https://github.com/YaoZhengwei06020/labreserve-bmad/commit/891faf697d6596bf3f1d504765d0c3e45e8e673f) · [协议确认](protocol-frozen.md)

## 首轮后的修订与回归

[修订提交](https://github.com/YaoZhengwei06020/labreserve-bmad/commit/f570d51736db4a8227bb7c8b8a51a01d91238bfa) 在独立首轮结果归档后补齐四项验收。管理页面按设备、用户名、预约或维护类型和状态组合筛选，展示最近审计。管理员可取消本人及他人的未来预约；首次写入 ADMIN_CANCEL_RESERVATION，权限通过后对已取消记录重试返回成功。修订同时覆盖浏览器混合 Accept 跳转和隔离数据库选择。

- Windows，Python 3.13，治理与认证定向运行 44 项通过。
- WSL2，Python 3.12，合入 US-07 日程代码后的全量回归 173 项通过、零跳过。报告一条既有 Starlette TestClient 弃用提示。
- 首轮评分仍以 891faf6 为准。刘昊文于 2026-12-09 00:16:45（北京时间）完成复验，四项验收通过，全量 173 项通过、零跳过，确认 D-021 与 D-023。复验后合并记录见下节。 [正式复验](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/22#pullrequestreview-6244589497)

## 合并与集成验收

- 2026-12-09 00:27:41（北京时间），[PR #22](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/22) 在 US-11 合入后按 Merge Commit 合入 [49fd078](https://github.com/YaoZhengwei06020/labreserve-bmad/commit/49fd078fbc57bdd6e6a32b4cff39751139cdc8fd)。合并时保留两组路由、事务逻辑和回归用例。
- 集成主分支全量测试 203 项通过、零跳过；另验证维护占用发布、跨类型预约冲突、维护取消释放、再次预约、管理取消及两类审计同页展示。首轮分数仍依据原始独立评审。 [正式复验](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/22#pullrequestreview-6244589497) · [主分支 CI](https://github.com/YaoZhengwei06020/labreserve-bmad/actions/runs/48106214492) · [实验度量](metrics-summary.md)
