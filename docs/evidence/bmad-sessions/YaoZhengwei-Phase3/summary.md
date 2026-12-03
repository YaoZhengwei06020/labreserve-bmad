# YaoZhengwei · Phase 3 架构、故事拆分与基座阶段 BMAD 交互留痕

- **日期**：2026-12-04
- **操作者**：姚政伟（组长）
- **AI 宿主与模型**：Antigravity（Gemini 4 模型） + BMAD-Method v6.12.1 流程规范
- **执行工作流**：
  1. `bmad-architecture` → `_bmad-output/planning-artifacts/architecture.md`（6 条 ADR，含被否决方案）与 `project-context.md`（10 条硬规约）
  2. `bmad-create-epics-and-stories` → `_bmad-output/planning-artifacts/epics.md` + 12 张独立 Story 卡
  3. `bmad-sprint-planning` & 实施就绪门禁 → `_bmad-output/implementation-artifacts/sprint-status.yaml` + `readiness-report.md`
  4. 公共核心基座建设 → `app/schema.sql`、`app/db.py`、`app/clock.py`、`app/security.py`、`app/templates/base.html`、`tests/test_db_foundation.py`

## 本阶段人机决策与门禁拦截摘要

| 序号 | 阶段 | AI 初始建议 / 发现问题 | 人类判断与实际处置 | 对应决策 |
| --- | --- | --- | --- | :---: |
| 1 | 架构形态 | 建议 React + REST 前后端分离 | **否决**：改为 FastAPI + Jinja2 SSR 模块化单体，消除前端构建与联调成本 | `D-005` |
| 2 | 数据库选型 | 建议继续用 PostgreSQL 17 | **否决**：吸取前期 Windows 本机配置踩坑教训，切换为 SQLite WAL 单文件方案，零外部运维依赖 | `D-006` |
| 3 | 并发锁机制 | 切换 SQLite 后建议仅用 `threading.Lock` | **否决**：进程内锁在多 Worker 下失效，统一封装数据库级 `BEGIN IMMEDIATE` + `busy_timeout=5000` | `D-007` |
| 4 | 认证与审计 | 建议 JWT + `passlib[bcrypt]` + 异步日志队列 | **否决**：改用标准库 `hashlib.scrypt` + `itsdangerous` 签名 HttpOnly Cookie + 同事务审计 | `D-008` |
| 5 | 就绪门禁检查 | 对齐队友罗永煌已提交的 `seed-demo-plan.md` 与 `us-10-acceptance-draft.md` | 现场补齐 `app/clock.py` 可控时钟注入点与 `time_slots` 部分唯一索引去重键，使基座与队友测试契合 | 门禁 PASS |

## 实测验证
- 新增 `tests/test_db_foundation.py` 5 项基座核心测试（含 20 线程 `BEGIN IMMEDIATE` 并发抢占压测与事务原子回滚验证），全量 `pytest` 通过，作为进入 Sprint 1 并行开发的技术基线。
