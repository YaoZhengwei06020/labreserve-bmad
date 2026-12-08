# LabReserve · 实验室共享设备预约管理系统

《软件工程管理》（2026 秋）课程项目，采用 **BMAD-Method v6.12.1** 完整工程方法，面向高校单个实验室的共享仪器预约场景（实验室成员与设备管理员）。

> **当前仓库阶段**：Sprint 1 已完成；Sprint 2 进行中，`US-03` 个人中心与 `US-06` 设备启停已完成，`US-10` 已评审合入，`US-07`（含 `NFR-02` 真实页基准解锁）处于 `review`，`NFR-03` 当前路由安全矩阵已完成并等待 `US-07`/Epic 4 路由合入后最终收口。当前正式决策 20 条（`D-001`–`D-020`）。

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

# 4. 启动本地开发服务（已接通 /、/health、/login、/equipment、/equipment/{id}/schedule、/equipment/{id}/book 及 /my-bookings，其余页面随 Sprint 2 合入）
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
| 冲刺跟踪与 12 张 Story 卡 | `_bmad-output/implementation-artifacts/` | `sprint-status.yaml`、`readiness-report.md` 与 12 张卡已跟踪（8 项 `done`、2 项 `review`、2 项 `backlog`） |
| 人机决策日志（总计 ≥15 条、每人 ≥4 条，含 ≥5 条否决/修改） | [decision-log.md](decision-log.md) | 总计 20 / 15（否决/修改 20 / 5；个人分布：姚政伟 10、郑焰 5、刘昊文 4、罗永煌 1，仍需补齐） |
| 复盘与实验 A 度量报告 | [retrospective.md](retrospective.md) | 待实验 A 与 Sprint 2 完成后填写 |
| BMAD 交互留痕与实验证据 | `docs/evidence/` | 随各阶段持续归档 |
| Word 版作业说明（BMAD 交互过程 + 最终文件结构） | `README.docx` | 待 12/11 终稿汇总 |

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
| 姚政伟 | 仓库初始化、协作计划、Phase 1–3、Epic 2 | Antigravity | Gemini 4 | BMAD 6.12.1 | `docs/evidence/bmad-sessions/YaoZhengwei-Phase1-2/`、`YaoZhengwei-Phase3/`、`YaoZhengwei-US04-05/`、`YaoZhengwei-US06/` |
| 郑焰 | Epic 1（US-01~03） | Codex | GPT-5 | BMAD 6.12.1 | `docs/evidence/bmad-sessions/ZhengYan-Phase1-3-review/`、`ZhengYan-US01/`、`ZhengYan-US02/`、`ZhengYan-Sprint1-closeout/`、`ZhengYan-US03/` |
| 刘昊文 | Epic 3（US-07~09） | Antigravity | Gemini 4 Carbon | BMAD 6.12.1 | `docs/evidence/bmad-sessions/LiuHaowen-Phase1-3-review/`、`LiuHaowen-US08/`、`LiuHaowen-US09/`、`LiuHaowen-US07/` |
| 罗永煌 | Epic 4（US-10~12）与实验 A | Codex | GPT-6.2 Sol | BMAD 6.12.1 | `docs/evidence/bmad-sessions/LuoYonghuang-Sprint1-preparation/`、`LuoYonghuang-Sprint1-seed-demo/`、`LuoYonghuang-US10/` |

> 说明：所有 AI 生成内容均须经人类成员评审、测试与验证后方可合入 `main`；未发生的评审、测试或实验结果一律不提前预填。
