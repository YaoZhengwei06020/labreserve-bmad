# 实验 A 开工协议记录

罗永煌于 2026-12-08 授权先启动开发。开工时刘昊文的协议确认尚待回复，后续确认见 [协议归档](protocol-frozen.md)。时间均为北京时间（UTC+08:00）。 [确认请求](https://github.com/YaoZhengwei06020/labreserve-bmad/issues/21)

| 事项 | 开工时记录 |
| --- | --- |
| 执行日期与人员 | 2026-12-08，罗永煌操作，刘昊文独立复核 |
| 平台与模型 | WSL2 Ubuntu 24.04，Codex CLI 0.170.0，GPT-6.2 Sol（gpt-6.2-sol），xhigh |
| 两组业务代码起点 | [5fb434a9beb32eb96d72700ee9f97f6572d27a2f](https://github.com/YaoZhengwei06020/labreserve-bmad/commit/5fb434a9beb32eb96d72700ee9f97f6572d27a2f)。开工时 main 已推进至 bc95059，差异为项目文档，评审分支单独记录合入 |
| Y 可见输入 | app/、tests/、依赖和测试配置、seed_demo.py、benchmark_nfr02.py，加一条口述需求。逐一核对 44 个文件的 Git blob 哈希，验证不能通过沙箱读取规划文件或另一组工作区 |
| X 可见输入 | 同一基线，使用 BMAD 6.12.1 bmad-build，提供产品简报、PRD、架构、项目规约、Epic 与 US-11 故事卡 |
| 顺序与分支 | 先 Y experiment/a-y-us12，后 X experiment/a-x-us11。两条 Story 各 3 SP，均涉及管理员操作、状态变更与审计 |
| 环境验证 | 共同基线全量 138 项通过、1 项日程页性能测试跳过。对照组沙箱 3 项烟雾测试通过 |

## 两组共用评审清单

- 按各自 Story 的验收标准逐条核对，记录通过、问题和证据缺失。
- 检查服务端授权、关键业务前置条件、业务写入与审计，覆盖成功和失败路径。
- 使用同一基线版本的 PRD、架构和项目规约，记录命中条目编号和位置。
- 以同一标准记录首次评审、变更请求和最终结论，关联具体测试或 PR 证据。

两组独立评审与五项指标随实际结果归档。 [记录模板](preparation-templates.md)
