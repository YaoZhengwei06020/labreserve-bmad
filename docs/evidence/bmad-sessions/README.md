# BMAD 智能体交互留痕归档说明

本目录用于收集 4 位成员各阶段与 BMAD 智能体交互的一手过程证据，既是课程红线要求的 AI 使用证明（讲义第 39 页），也是最终汇总 **`README.docx`（第一部分：与 BMAD 智能体交互的过程）** 的直接素材。

## 命名规范

请按 `<姓名拼音>-<阶段或Story>/` 建子目录，例如：
- `YaoZhengwei-Phase1-3/`（存放 `product-brief`、`PRD`、`architecture`、`epics`、`sprint-planning` 关键交互截图与摘要）
- `ZhengYan-US01-02/`
- `LiuHaowen-US08-09/`
- `LuoYonghuang-US10-12/`

## 每个子目录建议放入 2 类内容
1. **2–3 张关键截图（PNG/JPG）**：调用 `bmad-*` 工作流指令、智能体读上游产物、人类否决/纠偏 AI 建议、`bmad-code-review` 抓出问题的关键画面（截图前注意隐藏个人密钥或无关隐私）。
2. **`summary.md`（简短记录）**：注明日期、AI 宿主工具与模型版本、所用 BMAD 工作流、对话轮数、AI 帮到了什么、你在哪里纠正/否决了 AI。
