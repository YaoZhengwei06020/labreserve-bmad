# 实验 A 协议与评审清单确认

| 项目 | 实际记录 |
| --- | --- |
| 操作者与复核人 | 罗永煌操作，刘昊文独立复核 |
| 协议确认 | 2026-12-08 22:29:54（北京时间，UTC+08:00）。罗永煌在开工前确认执行方案并授权先实施，刘昊文在两组首版实施后、正式首轮评审前确认同一方案和评分清单 |
| 执行日期 | 两组均于 2026-12-08 实施。Y 21:36:51–21:45:00，X 21:47:10–22:03:02 |
| 宿主与模型 | WSL2 Ubuntu 24.04，Codex CLI 0.170.0，GPT-6.2 Sol（gpt-6.2-sol，xhigh） |
| 共同起点与顺序 | [5fb434a](https://github.com/YaoZhengwei06020/labreserve-bmad/commit/5fb434a9beb32eb96d72700ee9f97f6572d27a2f)。先 Y（US-12，experiment/a-y-us12），后 X（US-11，experiment/a-x-us11） |
| Y 可见输入 | 一条口述需求与同一基线的 app、tests、依赖、测试配置和两份现有脚本。沙箱预检覆盖 44 个基线文件与规划资料隔离。首版代码为 [891faf6](https://github.com/YaoZhengwei06020/labreserve-bmad/commit/891faf697d6596bf3f1d504765d0c3e45e8e673f) |
| X 可见输入 | 同一基线的产品简报、PRD、架构、Epic、项目规约及 US-11 故事卡，按 BMAD 6.12.1 bmad-build 的 oneshot 路径实施 |
| 比较范围 | 两组各 3 SP，均涉及管理员操作、状态变更和同事务审计。两组文件系统位置有差异，耗时仅作过程记录 |

## 共用评审清单

1. 逐项核对各自故事验收标准，记录通过、问题和证据缺失。
2. 检查授权、业务前置条件、业务写入和审计的成功及失败路径。
3. 使用共同基线版本的 PRD、ADR-001 至 ADR-006、RULE-01 至 RULE-10，提供命中条目与代码位置。
4. 记录首轮是否要求修改，关联测试、评审及后续修订；两组采用同一统计口径。

依次记录独立会话数、首轮评审通过率、规约违反次数、ADR 偏离次数及达到 done 后的返工故事数。评审及最终指标按实际事件继续填写。

[开工原始记录](protocol-start-record.md) · [刘昊文的确认](https://github.com/YaoZhengwei06020/labreserve-bmad/issues/21#issuecomment-7520136268) · [计数规则](preparation-templates.md)
