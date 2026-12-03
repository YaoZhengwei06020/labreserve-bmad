# 实验 A（规划深度对照实验）原始证据归档说明

> **操作者**：罗永煌 ｜ **独立复核人**：刘昊文 ｜ **计划执行日**：2026-12-08（同一天完成）

## 执行顺序与防污染纪律
1. **先做对照组 Y（`US-12`）**：新开完全干净的 AI 会话，**严禁提供** `PRD.md`、`architecture.md`、`project-context.md` 或 Story 卡片，只口述“请帮我实现管理员查询预约列表、按设备/成员/状态筛选、并在开始前填写原因取消他人预约并记日志”的需求。
2. **同日后做实验组 X（`US-11`）**：新开干净会话，走完整 `bmad-build` 流程，将上游全部 BMAD 规划产物和 `US-11` 故事卡交给智能体实现。
3. **统一标准评审**：完成后由刘昊文对照同一份 `PRD.md`、`architecture.md`、`project-context.md` 清单，对 X 与 Y 执行完全相同严格度的 `bmad-code-review`。

## 本目录应归档的原始文件
- `protocol-frozen.md`：实验前冻结的日期、宿主工具、模型版本、审查清单
- `control-Y-US12-log.md`：对照组 Y 的原始 Prompt、对话轮数、耗时、输出摘要、Review 命中清单
- `treatment-X-US11-log.md`：实验组 X 的原始 Prompt、对话轮数、耗时、输出摘要、Review 命中清单
- `metrics-summary.md`：讲义第 29 页五项指标对比表与误差/局限性分析（同步汇总至根目录 `retrospective.md`）

## 实施前准备

[记录与评审模板](preparation-templates.md)提供冻结协议、逐组原始记录、五项统计和共用评审清单。实验当天按实际内容填入归档文件。
