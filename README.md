# LabReserve · 实验室共享设备预约管理系统

《软件工程管理》（2026 秋）课程项目，采用 **BMAD-Method v6.12.1** 完整工程方法，面向高校单个实验室的共享仪器预约场景（实验室成员与设备管理员）。

> **当前仓库阶段**：Sprint 1 与 Sprint 2 全部完成，12 条 Story 均为 `done`；NFR-01/02/03 全部通过，实验 A、`retrospective.md` 与 `README.docx` 均已定稿，处于 12/12 终稿交付复核阶段。当前正式决策 23 条（`D-001`–`D-023`）。

---

## 1. 快速启动与测试

环境要求：**Python 3.11+**（推荐 3.12 / 3.13，零外部数据库依赖，使用内置 SQLite WAL 模式）。

```powershell
# 1. 创建并激活虚拟环境
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. 安装精简依赖
pip install -r requirements.txt

# 3. 运行自动化测试
pytest

# 4. 启动本地开发服务
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

浏览器访问 `http://127.0.0.1:8000/health` 验证进程正常响应。

### 初始化演示 SQLite 库

```powershell
$env:LABRESERVE_DB_PATH = Join-Path $PWD 'data/demo.db'
$env:LABRESERVE_DEMO_PASSWORD = '<替换为仅用于演示的密码>'
$seedDate = python -c "from datetime import timedelta; from app.clock import now; print((now().date() + timedelta(days=1)).isoformat())"
python -m scripts.seed_demo --db-path $env:LABRESERVE_DB_PATH --start-date $seedDate
Remove-Item Env:\LABRESERVE_DEMO_PASSWORD
```

演示账号为普通成员 `user` 和管理员 `admin`。用同一库和同一日期复跑时，已有数据和密码保留。启动服务时保留 `LABRESERVE_DB_PATH`，让应用读取同一个演示库。见 [演示数据与性能验收](docs/seed-demo-plan.md)。

### 安装课程 BMAD-Method（v6.12.1）

环境要求：Node.js 20.12+（`npx` 可用）。各组员可自选 AI 宿主工具（如 `codex`、`cursor`、`claude-code` 等）：

```powershell
.\scripts\setup_bmad.ps1 -Tool codex -UserName <你的姓名拼音>
```

---

## 2. 核心产物索引

| 产物 | 路径 | 当前状态 |
| --- | --- | --- |
| 团队协作与 9 天计划 | [PROJECT_PLAN.md](PROJECT_PLAN.md) | 已定稿 |
| Phase 1–3 规划产物（Brief / PRD / Architecture / Epics / Project Context） | `_bmad-output/planning-artifacts/` | 5 份规划产物全部定稿 |
| 冲刺跟踪与 12 张 Story 卡 | `_bmad-output/implementation-artifacts/` | 12 / 12 项 `done`；两个 Sprint 均已完成 |
| 人机决策日志（总计 ≥15 条、每人 ≥4 条，含 ≥5 条否决/修改） | [decision-log.md](decision-log.md) | 总计 23 / 15（否决/修改 23 / 5；个人分布：姚政伟 10、郑焰 5、刘昊文 4、罗永煌 4，均已达标） |
| 复盘与实验 A 度量报告 | [retrospective.md](retrospective.md) | 已定稿（含实验 A 实测对照、三大核心复盘问题、规则拦截清单与全项目度量） |
| BMAD 交互留痕与实验证据 | `docs/evidence/` | 已归档 23 个会话留痕目录（含 6 份脱敏原始会话导出 `session-export.md`、23 张关键交互截图）、实验 A 完整记录与全部脱敏测试报告 |
| Word 版作业说明（BMAD 交互过程 + 最终文件结构） | [README.docx](README.docx) | 已定稿（完整记录 BMAD 交互全过程、23 条决策精要、实验 A 对照与全部 173 个受控文件结构树） |

---

## 3. 团队分工与交叉评审

| 成员 | 负责 Epic | 负责 Stories | 交叉 Code-Review 人 | 专项任务 |
| --- | --- | --- | --- | --- |
| 姚政伟（组长） | Epic 2：设备管理 | US-04 / US-05 / US-06 | 郑焰 | 建仓、Phase 1–3 牵头、集成、`README.docx` |
| 郑焰 | Epic 1：认证与权限 | US-01 / US-02 / US-03 | 姚政伟 | `NFR-03` 认证与越权安全测试 |
| 刘昊文 | Epic 3：日程与核心并发预约 | US-07 / US-08 / US-09 | 罗永煌 | `NFR-01` 20 线程并发压测 |
| 罗永煌 | Epic 4：取消、维护与治理 | US-10 / US-11 / US-12 | 刘昊文 | `seed_demo`、`NFR-02` 性能基准、**实验 A 主持** |

---

## 4. AI 使用声明

本项目遵循课程规范，公开、如实声明各阶段使用的 AI 辅助工具与模型版本，并在 `docs/evidence/bmad-sessions/` 保存脱敏后的关键会话与截图证据：

| 成员 | 负责阶段 | AI 宿主工具 | 模型版本 | BMAD 版本 | 过程证据目录 |
| --- | --- | --- | --- | --- | --- |
| 姚政伟 | 仓库初始化、协作计划、Phase 1–3、Epic 2、集成与复盘 | Antigravity | Gemini 4 | BMAD 6.12.1 | `docs/evidence/bmad-sessions/YaoZhengwei-Phase1-2/`、`YaoZhengwei-Phase3/`、`YaoZhengwei-US04-05/`、`YaoZhengwei-US06/`、`YaoZhengwei-Retrospective/` |
| 郑焰 | Epic 1（US-01~03）与 `NFR-03` | Codex | GPT-5 | BMAD 6.12.1 | `docs/evidence/bmad-sessions/ZhengYan-Phase1-3-review/`、`ZhengYan-US01/`、`ZhengYan-US02/`、`ZhengYan-Sprint1-closeout/`、`ZhengYan-US03/`、`ZhengYan-NFR03-final/` |
| 刘昊文 | Epic 3（US-07~09）与 `NFR-01` | Antigravity | Gemini 4 Carbon | BMAD 6.12.1 | `docs/evidence/bmad-sessions/LiuHaowen-Phase1-3-review/`、`LiuHaowen-US08/`、`LiuHaowen-US09/`、`LiuHaowen-US07/`、`LiuHaowen-CrossReview/` |
| 罗永煌 | Epic 4（US-10~12）、`NFR-02` 与实验 A | Codex | GPT-6.2 Sol | BMAD 6.12.1 | `docs/evidence/bmad-sessions/LuoYonghuang-Sprint1-preparation/`、`LuoYonghuang-Sprint1-seed-demo/`、`LuoYonghuang-US08-review/`、`LuoYonghuang-US10/`、`LuoYonghuang-US11/`、`LuoYonghuang-US12/`、[关键对话导出](docs/evidence/bmad-sessions/LuoYonghuang-Process/session-export.md) |

> 说明：所有 AI 生成内容均须经人类成员评审、测试与验证后方可合入 `main`；未发生的评审、测试或实验结果一律不提前预填。
