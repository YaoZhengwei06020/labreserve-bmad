# 实验 A 度量与合并记录

X 为 US-11（完整 BMAD 规划输入），Y 为 US-12（仅口述业务需求与同基线源码）。两组于 2026-12-08 按先 Y、后 X 的顺序实施，使用同一模型与起点。刘昊文按同一清单独立评审。 [协议与清单](protocol-frozen.md)

| 指标 | 实验组 X | 对照组 Y | 计数与证据 |
| --- | --- | --- | --- |
| 单故事新开 AI 会话 | 5（实施主会话 1、BMAD 子会话 4） | 1（实施主会话 1） | 只比较人工打开的实施主会话时为 1 比 1，两组首版均为 1 个用户输入轮次。既有协调会话由两组共用，未重复计入新开会话。复核人的操作以 PR 评审为证，独立会话数未单独记录。 |
| 首轮代码评审通过率 | 1/1（100%） | 0/1（0%） | [X 首轮 Approve](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/23#pullrequestreview-6244096094) · [Y 首轮 Request changes](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/22#pullrequestreview-6243766518) |
| 项目规约违反 | 0 项 | 1 项（RULE-08） | Y 首版将已取消短路放在原因与身份归属检查之后，触发幂等偏离。 [首轮证据](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/22#pullrequestreview-6243766518) |
| ADR 偏离 | 0 项 | 2 项（ADR-003、ADR-006） | Y 首版排除维护记录且缺类型筛选，管理员取消动作码及最近审计查询不满足约定。 [首轮证据](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/22#pullrequestreview-6243766518) |
| 置为 done 后的返工故事数 | 0 | 0 | 截至本次收口，尚无 done 后返工记录。首次人工评审打回和完成前修订另计，X 0、Y 1。 [Y 修订复验](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/22#pullrequestreview-6244589497) |

实施主会话标识见两份组别原始记录。X 使用了 1 个上下文分析、1 个事务分析、1 个测试分析和 1 个盲审子会话。两组的首版发生在独立工作区，后续文档与整合用了同一个协调会话。 [实验组 X](treatment-X-US11-log.md) · [对照组 Y](control-Y-US12-log.md)

## 合并和验证

| 故事 | 正式评审与合并 | 北京时间 |
| --- | --- | --- |
| US-11 | [Approve](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/23#pullrequestreview-6244096094)，Merge Commit [d2fe56a](https://github.com/YaoZhengwei06020/labreserve-bmad/commit/d2fe56a28f5ce738368b499037edc18f01c8df2e) | 2026-12-09 00:23:47 |
| US-12 | [修订后 Approve](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/22#pullrequestreview-6244589497)，Merge Commit [49fd078](https://github.com/YaoZhengwei06020/labreserve-bmad/commit/49fd078fbc57bdd6e6a32b4cff39751139cdc8fd) | 2026-12-09 00:27:41 |

在合并后的 `main`（[49fd078](https://github.com/YaoZhengwei06020/labreserve-bmad/commit/49fd078fbc57bdd6e6a32b4cff39751139cdc8fd)）使用 WSL2、Python 3.12 运行全量 pytest，**203 项通过，零跳过、零失败**。另外通过维护创建、管理员审计展示、重叠预约拒绝、维护取消释放、再预约及管理员取消的跨功能联调。 [主分支 CI](https://github.com/YaoZhengwei06020/labreserve-bmad/actions/runs/48106214492)

## 差异与 12 条故事的成本口径

首轮评审差异来自需求细节、统一占用及审计契约，以及鉴权先于幂等的规约。Y 的口述输入没有列出审计展示、维护筛选和管理员本人取消等验收细节，首轮打回后逐项修订。X 在首轮投入了更多分析与盲审，对照仓库规则后通过了独立评审。

首版有效实施会话的墙钟耗时是 X 15 分 52 秒、Y 8 分 09 秒，差 7 分 43 秒。若假设 12 条故事都具有这一首版增量成本，则合计 1 小时 32 分 36 秒，加上一次性规划成本。只有避免的返修、沟通和集成成本超过这两部分，净收益才为正。本次只记录到一次首轮返修，缺少独立且可比的返修人时，因此无法据此判定 12 条故事的实际净收益。

样本量为 2，故事不同且未随机分组，先 Y 后 X 可能受学习与顺序影响。两组文件系统位置有差异，X 的额外辅助会话和两条分支的集成冲突也可能影响耗时。结论仅反映这两条故事在本项目中的观测。
