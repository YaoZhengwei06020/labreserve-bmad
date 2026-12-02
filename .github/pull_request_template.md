## 基本信息

- **对应 Story**：`US-XX`（Epic X）
- **关联需求与决策**：`FR-XX` / `NFR-XX` / `ADR-00X`
- **实现人**：`<姓名>`
- **指定交叉 Review 人**：`<复核人姓名>`
- **AI 宿主与模型**：`<如 Codex / gpt-x 或 Cursor / Claude ...>`（BMAD 6.12.1）

## 本次改动摘要

- 

## 过程与质量自检（提交前勾选）

- [ ] 本次 Story 是在**独立新会话**中通过 BMAD 工作流完成的（实验 A 对照组 `US-12` 除外）
- [ ] 已同步更新 `_bmad-output/implementation-artifacts/sprint-status.yaml` 状态
- [ ] 已将关键 BMAD 交互截图/摘录存入 `docs/evidence/bmad-sessions/<姓名>-<Story>/`
- [ ] 如本阶段有否决/修改或关键工程判断，已追加到根目录 `decision-log.md`
- [ ] 本地运行 `pytest` 全部通过（请贴简要结果或日志路径）

## 测试结果

```text
（粘贴本地 pytest 运行输出）
```

## 交叉 Review 结论（由指定 Reviewer 填写）

- [ ] 已按 `PRD.md`、`architecture.md`、`project-context.md` 与 Story 验收标准完成 `bmad-code-review`
- **发现的问题 / 修改建议**：`无 / 见评论`
- **合并方式确认**：使用 **Create a merge commit**（不 Squash）
