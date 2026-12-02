# LabReserve 实验室共享设备预约管理系统 · 项目协作计划（PROJECT_PLAN）

> **课程**：《软件工程管理》2026 秋  
> **最终截止时间**：**2026 年 12 月 12 日 23:59:59**（硬截止，共 9 天）  
> **提交方式**：将**公开访问的 GitHub 仓库链接**发送至老师邮箱 `420104736@qq.com`  
> **邮件主题（严格遵守）**：`软件工程管理2026大作业-学号-姓名`  
> **作业核心定位**：老师明确强调“**考察的是 BMAD 和敏捷过程的能力，不是只看最后软件写得多好**”。实验 B 已取消，课堂不需要汇报；**实验 A 必须完成**，且必须提供一份 **`README.docx`（Word 文件）** 说明与 BMAD 智能体交互的全过程及最终项目文件结构。

---

## 1. 项目概览与选题背景

### 1.1 我们解决什么真实问题
高校课题组 / 教学实验室有 10–30 台共享贵重仪器（如荧光显微镜、高速冷冻离心机、紫外分光光度计、共享 GPU 工作站等），目前靠微信群接龙或共享表格登记，经常出现：
1. **并发撞车**：两人同时登记同一设备重叠时段，到场才发现设备被占用；
2. **维护断层**：管理员临时安排检修/校准，成员不知情仍预约冲突时段；
3. **权责不清**：设备停用、异常取消缺少原因记录与审计追踪。

**目标真实用户**：高校单个实验室的**实验室成员（`MEMBER`）**与**设备管理员（`ADMIN`）**（约 20–50 人规模）。

### 1.2 为什么决定“轻量化重建”
前期尝试过 `Django + PostgreSQL 17` 方案，但在多台 Windows 电脑上本地配置 PostgreSQL 17、中文路径兼容与自定义校验脚本带来了大量环境摩擦，拖慢了全员协作与 BMAD 原生流程推进。  
本次新建干净仓库，坚持**三原则**：
1. **原生 BMAD 优先**：直接沿用 BMAD-Method `v6.12.1` 默认产物目录（`_bmad-output/`），全员开箱即用，不写繁琐的自定义过程脚手架；
2. **零外部服务依赖**：全员与评审老师只需 Python 3.11+，`pip install` 后一条命令即可启动并运行全量测试；
3. **真分工、真留痕**：4 人各自在自己电脑用各自 GitHub 账号提 PR、交叉 Review、记录真实人机决策与 BMAD 交互证据。

---

## 2. 评分权重与必须守住的“红线”

| 评分维度 | 分值 | 我们的拿分策略 |
| --- | :---: | --- |
| **人机决策日志（`decision-log.md`）** | **25** | 至少 **15 条**真实记录，其中至少 **5 条否决或实质修改了 AI 建议**；分摊到 4 人，**每人至少写 4 条（含 1–2 条真实否决/修改）** |
| **规划产物可追溯性** | **20** | 保证每条需求走通 `FR → ADR → Story → Test` 完整链条，编号严格一致 |
| **实现与质量** | **20** | 按 `README.md` 可一键运行；**3 条量化 NFR 全部有自动化测试证据**；每个 PR 经交叉 Review 闭环 |
| **工作拆分与敏捷执行** | **15** | 4 Epic / 12 Story 粒度清晰；验收标准可直接写成测试断言；`sprint-status.yaml` 随真实进度多次提交更新 |
| **必做实验（仅实验 A）** | **15** | 提前预留 2 条难度相当的 Story（`US-11` vs `US-12`），同一人同一天同宿主同模型跑完对照并如实汇报五项指标与局限性 |
| **团队协作与交付材料** | **5** | GitHub 多人真实提交/PR 分布清晰 + 根目录 **`README.docx`**（BMAD 交互全过程 + 最终项目文件结构） |

### ⚠️ 绝不能踩的 6 条扣分红线
1. **禁止“一个会话跑完所有工作流”**：BMAD 每个工作流 / 每个 Story **必须新开一个干净会话**，防止上下文污染。
2. **禁止 `sprint-status.yaml` 一次性从 `draft` 跳到 `done`**：必须按真实进展分多次提交 `backlog/ready-for-dev → in-progress → review → done`。
3. **禁止 Git 历史只有一两次大提交**：每完成一个 Story 或关键阶段就提一次规范 PR，**合并一律使用 `Create a merge commit`，严禁 Squash**。
4. **禁止 `decision-log.md` 全篇写“AI 建议 XX，我们同意了”**：每条必须有 FR/NFR/ADR 依据、改动产物和事后验证；绝不编造虚假记录。
5. **禁止文档与代码不一致**：代码改了接口/规则/目录结构，必须同步更新对应文档与最终 `README.docx`。
6. **禁止隐瞒 AI 使用**：必须如实声明每个人使用的 AI 宿主工具与模型版本，并保存关键交互截图/会话摘录。

---

## 3. 统一技术栈与核心架构约定

> **设计原则**：用最轻的依赖承载最硬核的并发一致性设计，让 4 台组员电脑和老师评审电脑都能在 2 分钟内跑起来。

| 层级 | 选型 | 选型理由（将沉淀为 Phase 3 的正式 ADR） |
| --- | --- | --- |
| **语言与运行时** | **Python 3.11 / 3.12 / 3.13** | 团队上手最快、跨 Windows/macOS 一致 |
| **Web 框架** | **FastAPI + Uvicorn** | 同时提供 SSR 页面路由与清晰 HTTP/JSON 响应，路由直观、易于自动化测试 |
| **页面视图** | **Jinja2 服务端模板 + 本地静态 CSS** | 否决 React/Vue 前后端分离（`ADR-001`）：零 Node 构建、零跨域联调，9 天内聚焦工程过程 |
| **数据库与并发** | **SQLite（WAL 模式）+ `BEGIN IMMEDIATE` 事务锁** | 否决本机部署 PostgreSQL 17（`ADR-002`）与仅用内存 `threading.Lock`（`ADR-004`）：单文件零运维，且通过数据库级写事务串行化 + `busy_timeout` 彻底解决并发双订 |
| **核心数据模型** | **4 张表**：`users`、`equipment`、`time_slots`、`audit_logs` | `ADR-003`：预约（`RESERVATION`）与维护（`MAINTENANCE`）统一存入 `time_slots` 表互斥；`ADR-006`：业务写入与 `audit_logs` 同事务提交/回滚 |
| **认证与密码** | **签名 HttpOnly Session Cookie（`itsdangerous`）+ 标准库 `hashlib.scrypt`** | `ADR-005`：纯标准库哈希（避开 Windows 上 `bcrypt` 编译坑），服务端会话防篡改 |
| **自动化测试** | **pytest + httpx (`TestClient`) + `ThreadPoolExecutor`** | 覆盖功能验收、20 线程并发压测、P95 性能基准与越权安全回归 |
| **AI 与 BMAD** | **BMAD-Method `v6.12.1`（核心 `core` + `bmm`）**，宿主自选（Codex / Cursor / Claude Code / Antigravity 等） | 统一使用 `v6.12.1` 对齐课程讲义；宿主自选，须在 `README.md` 与 `README.docx` 中如实声明 |

> **关键防冲突机制**：Phase 3 架构定稿时一次性冻结 `app/db.py` 与 `app/schema.sql`（4 张表结构），4 位组员各自在不同业务子模块文件下开发，**无需处理复杂的数据库迁移文件冲突**。

---

## 4. 需求范围、4 Epic / 12 Story 拆分与 4 人分工

### 4.1 三条可自动化验证的非功能需求（NFR）
- **NFR-01（并发一致性）**：20 个并发线程同时预约同一设备重叠时段，**严格有且仅有 1 个成功**，其余 19 个返回 `HTTP 409`，数据库仅存 1 条 `ACTIVE` 记录，且 0 次 `database is locked` 500 错误。
- **NFR-02（查询响应性能）**：在 50 用户、30 台设备、1000 条预约数据规模下，设备目录页与单设备日程页的 **P95 响应时间 ≤ 300ms**。
- **NFR-03（认证与权限安全）**：未登录访问业务页一律跳转登录或返回 `401`；普通成员越权访问管理接口或取消他人预约一律返回 `403`；密码加盐哈希存储，Cookie 开启 `HttpOnly` 与 `SameSite=Lax`。

### 4.2 团队分工与交叉评审矩阵（每人负责 1 个 Epic = 3 条 Story）

| 成员 | 角色与职责 | 负责 Epic & Stories | 交叉 Code-Review 人 | 专项职责 |
| --- | --- | --- | :---: | --- |
| **姚政伟（组长）** | 建仓、Phase 1–3 牵头、集成合并、交付汇总 | **Epic 2：设备管理**<br>`US-04` 设备列表与详情（S1, 3SP）<br>`US-05` 新增与编辑设备（S1, 3SP）<br>`US-06` 启用与停用设备（S2, 3SP） | **郑焰** | 建库初始化、PR 合并协调、汇总 `README.docx` 与邮件提交 |
| **郑焰** | 认证安全模块负责人 | **Epic 1：认证与权限**<br>`US-01` 用户登录与退出（S1, 2SP）<br>`US-02` 角色权限中间件/守卫（S1, 3SP）<br>`US-03` 个人中心与账户信息（S2, 2SP） | **姚政伟** | 负责 `NFR-03` 安全与越权自动化测试 |
| **刘昊文** | 预约与并发核心负责人 | **Epic 3：日程与核心预约**<br>`US-08` 创建合法预约与规则校验（S1, 5SP）<br>`US-09` 并发冲突检测与原子锁定（S1, 5SP）<br>`US-07` 单设备预约与维护日程页（S2, 3SP） | **罗永煌** | 负责 `NFR-01` 20 线程并发压测脚本与报告 |
| **罗永煌** | 个人预约、治理模块 & **实验 A 主持人** | **Epic 4：取消、维护与治理**<br>`US-10` 我的预约与自主取消（S2, 3SP）<br>`US-11` 管理员维护时段管理【**实验 A：实验组 X**】（S2, 3SP）<br>`US-12` 管理员异常预约取消与审计【**实验 A：对照组 Y**】（S2, 3SP） | **刘昊文** | S1 编写 `seed_demo.py` 与 `NFR-02` 性能基准；**S2 独立执行实验 A** 并产出原始度量表 |

### 4.3 两个 Sprint 的任务划分（共 12 Story，38 SP）
- **Sprint 1（核心闭环 · 6 Story，21 SP）**：`US-01`、`US-02`、`US-04`、`US-05`、`US-08`、`US-09`（+ `seed_demo.py` 与公共基座）。Sprint 1 结束时即可跑通“登录 → 看设备 → 抢预约 → 并发防双订”完整 Demo。
- **Sprint 2（完整功能 + 实验 A · 6 Story，17 SP）**：`US-03`、`US-06`、`US-07`、`US-10`、`US-11`（实验 X）、`US-12`（实验 Y），并完成 3 条 NFR 全量验证与复盘。

---

## 5. 实验 A（规划深度对照实验）提前冻结方案

> ⚠️ **极重要纪律**：在 12 月 8 日正式开展实验 A 之前，**严禁任何人提前实现 `US-11` 或 `US-12`**，也不要让实验操作者提前偷看 `US-12` 的详细设计实现，以免破坏对照有效性。

- **对照设计**：
  - **对照组 Y（先做）**：`US-12`（管理员异常预约查询、填写原因取消预约及审计记录）—— **新开完全干净的 AI 会话**，不喂任何 PRD/ADR/project-context/Story 卡，**仅口述业务需求**让 AI 实现。
  - **实验组 X（同日后做）**：`US-11`（管理员设置/取消设备维护时段及冲突拦截、审计记录）—— 走完整 BMAD 路径，把 `PRD.md`、`architecture.md`、`project-context.md` 和 `US-11` 故事卡交给 `bmad-build` 实现。
- **为什么 X 与 Y 难度相当**：同属 Sprint 2 管理员功能（均为 3 SP），同样涉及 `ADMIN` 权限校验、操作 `time_slots` 与 `audit_logs` 表的原子事务、冲突/前置条件校验、1 个前端页面表单与后端测试。
- **变量控制**：同一操作者（罗永煌）、同一天完成、同一 AI 宿主工具与同一模型版本；完成后由同一复核人（刘昊文）按**完全相同的 `bmad-code-review` 标准**核查两条分支。
- **必测 5 项指标（严格对齐讲义第 29 页）**：
  1. 平均单故事会话轮数（从开始到置 `done` 共开几次对话/几轮纠偏）
  2. 代码评审首轮通过率（首次 `code-review` 是否零变更请求）
  3. 违反 `project-context.md` 规则的次数（按评审命中条数计）
  4. 与 `ADR` 冲突的实现次数（评审或集成时发现的架构偏离）
  5. 返工故事数（置 `done` 后又被改动，或首轮打回返工的次数）
- **诚实汇报**：不放水对照组；如实分析差异来源（需求 / 架构 / 项目规约）、推广到 12 个故事后的规划净收益（正或负均可拿满分），并明确指出样本量 N=2、无随机化与学习顺序效应等局限。

---

## 6. 规划中的仓库标准目录结构

```text
labreserve-bmad/                          # 新建的公开 GitHub 仓库（建议使用纯英文路径克隆！）
├── PROJECT_PLAN.md                       # 本团队协作计划
├── README.md                             # 项目说明、一键启动命令、团队分工、AI 使用声明
├── README.docx                           # 【老师最新必交】Word 版说明（BMAD交互过程 + 最终项目文件结构）
├── decision-log.md                       # 【25分核心】人机决策日志（≥15条，含≥5条否决/实质修改）
├── retrospective.md                      # 【15分核心】项目度量表、实验A结论、规则拦截复盘
├── requirements.txt                      # 精简 Python 依赖（~7个包，10秒装完）
├── .gitignore                            # 忽略 .venv/、*.db、_bmad/（保留自定义配置）、本地临时文件
│
├── _bmad-output/                         # BMAD 原生标准产物目录（对齐讲义第33页）
│   ├── planning-artifacts/               # 阶段 1–3 规划产物
│   │   ├── product-brief.md              # 阶段 1：产品简报
│   │   ├── PRD.md                        # 阶段 2：编号化 FR-01~13 + NFR-01~03 + 范围外
│   │   ├── architecture.md               # 阶段 3：架构设计与 6 条 ADR（含被否决备选方案）
│   │   ├── epics.md                      # 阶段 3：4 Epic 与 12 Story 总表（可测验收标准）
│   │   └── project-context.md            # 阶段 3：技术栈版本 + 10 条“智能体猜不到”的实现规则
│   └── implementation-artifacts/         # 阶段 3–4 实施与过程产物
│       ├── sprint-status.yaml            # 冲刺状态文件（随真实进展多次提交更新！）
│       ├── readiness-report.md           # 实施前就绪门禁报告（PASS/CONCERNS 记录）
│       └── stories/                      # 12 张独立 Story 卡（1-1-*.md ~ 4-3-*.md）
│
├── docs/
│   ├── traceability.md                   # FR → ADR → Story → Test 双向可追溯矩阵
│   └── evidence/                         # 过程留痕材料（供评分核查及写入 README.docx）
│       ├── bmad-sessions/                # 4位成员各阶段关键 BMAD 交互截图与脱敏会话记录
│       ├── experiment-a/                 # 实验A 原始 Prompt、计时、Review 记录与对比表
│       └── test-reports/                 # NFR-01/02/03 实测输出与 pytest 报告
│
├── app/                                  # 模块化单体源码（4人分模块开发，极少冲突）
│   ├── main.py                           # FastAPI 应用入口与路由挂载
│   ├── config.py                         # 配置与业务参数（时长/提前天数/时区）
│   ├── db.py                             # SQLite WAL 连接与 BEGIN IMMEDIATE 事务封装
│   ├── schema.sql                        # 冻结的 4 张核心表定义
│   ├── auth/                             # 【郑焰】Epic 1：登录、会话、权限守卫、个人中心
│   ├── equipment/                        # 【姚政伟】Epic 2：设备列表、详情、新增编辑、启停
│   ├── booking/                          # 【刘昊文】Epic 3：设备日程、创建预约、并发锁定服务
│   ├── governance/                       # 【罗永煌】Epic 4：我的预约、取消、维护时段、异常治理
│   ├── templates/                        # Jinja2 HTML 模板（按模块分目录）
│   └── static/                           # 轻量 CSS 样式表（无外部 CDN 依赖）
│
├── scripts/
│   └── seed_demo.py                      # 初始化演示账号（user / admin）、示例设备与预约数据
│
└── tests/                                # 自动化测试（每条 Story 和 NFR 均有对应测试）
    ├── conftest.py                       # 独立临时 SQLite 测试库 Fixture
    ├── test_auth.py                      # US-01 / US-02 / US-03 + NFR-03
    ├── test_equipment.py                 # US-04 / US-05 / US-06
    ├── test_booking.py                   # US-07 / US-08 / US-09
    ├── test_governance.py                # US-10 / US-11 / US-12
    ├── test_nfr_concurrency.py           # NFR-01：20线程并发抢预约专项压测
    └── test_nfr_performance.py           # NFR-02：1000条数据下 P95 延迟专项测试
```

---

## 7. 9 天倒排里程碑（2026 年 12 月 3 日 – 12 月 12 日）

| 日期 | 阶段 | 核心任务与产出 | 负责人 | 当日检查点 |
| --- | --- | --- | --- | --- |
| **12/3（周四）** | **启动与建仓** | 确认本计划；组长新建公开 GitHub 仓库并邀请 3 位组员为 Collaborator；全员完成环境安装（Python + BMAD 6.12.1） | 姚政伟牵头、全员配置 | 全员克隆成功、均能跑通 `bmad-help` |
| **12/4（周五）** | **Phase 1–3 规划定稿** | 依次独立会话跑完 `product-brief` → `PRD` → `architecture(6 ADR)` → `epics/stories(12)` → `project-context(10规则)` → `sprint-planning` 就绪门禁；**全员线上评审拍板**，写入首批 **5–6 条决策日志** | 姚政伟主跑规划，全员评审签字 | `_bmad-output/planning-artifacts/` 齐备；`sprint-status.yaml` 首次入库；`app/db.py` + `schema.sql` 基座合入 `main` |
| **12/5 – 12/6（周末）** | **Sprint 1 开发** | 各自建分支，独立会话按 Story 跑 `bmad-build` + 写单测：<br>• 郑焰：`US-01`、`US-02`<br>• 姚政伟：`US-04`、`US-05`<br>• 刘昊文：`US-08`、`US-09`<br>• 罗永煌：`seed_demo.py` + 预搭性能测试 | 全员并行 | 各 Story 状态推进至 `in-progress` / `review`；每人补充 1–2 条决策日志与交互截图 |
| **12/7（周一）** | **Sprint 1 收口** | 互相在 GitHub 上做 `bmad-code-review` 并提修改意见 → 修复 → Merge Commit 合入 `main` → 更新 `sprint-status.yaml` 至 `done` | 全员交叉评审 | **Sprint 1 的 6 条 Story 全部 `done`**，核心预约+并发 Demo 可完整运行 |
| **12/8（周二）** | **Sprint 2 开发 + 实验 A** | • 郑焰：`US-03` + `NFR-03` 测试<br>• 姚政伟：`US-06`<br>• 刘昊文：`US-07` + `NFR-01` 压测<br>• 罗永煌：`US-10` + **正式执行实验 A（先 Y `US-12` 后 X `US-11`）** | 全员并行（罗永煌专项实验 A） | 实验 A 原始记录入库 `docs/evidence/experiment-a/`；刘昊文完成同标准 Review |
| **12/9（周三）** | **Sprint 2 收口** | 完成 Sprint 2 全部 PR 交叉评审、修订与合入；推进全部 12 条 Story 至 `done`；补齐每人决策日志（确保总计 **≥15 条、否决/修改 ≥5 条**） | 全员 | 全量 `pytest`（含 NFR-01/02/03）全绿；`decision-log.md` 达标 |
| **12/10（周四）** | **集成与复盘** | 端到端联调 + 核对 `docs/traceability.md` 双向追踪 + 跑 `bmad-retrospective` 撰写 `retrospective.md`（度量表 + 实验 A 分析 + 规则拦截复盘） | 罗永煌 + 姚政伟牵头，全员补充 | `retrospective.md` 定稿；无文档与代码不一致项 |
| **12/11（周五）** | **撰写 `README.docx` 与总检** | 汇总全员 BMAD 交互截图/记录，生成最终版 **`README.docx`**（① 与 BMAD 智能体交互全过程；② 最终项目文件结构）与 `README.md`；在干净目录验证按 README 从零启动 | 姚政伟汇总、全员校对 | `README.docx` 内容完整、排版清晰、与仓库文件树 100% 对应 |
| **12/12（周六）** | **最终交付** | 再次确认仓库为 **Public（公开）**、清理无关临时文件、最终 `git push`；按严格格式 `软件工程管理2026大作业-学号-姓名` 发送邮件至 `420104736@qq.com`（建议 **18:00 前**提交，留出容错缓冲） | 姚政伟提交（或按老师要求每人/组长发送，**提交前再核对一次是否需全员分别发邮件**） | 邮件发送成功并截图留底 |

---

## 8. 组员 5 分钟上手指南（各自电脑照做即可）

### 第一步：本地环境准备（只需做一次）
1. **重要提醒**：请将仓库克隆到**纯英文路径**下（例如 `D:\projects\labreserve-bmad`），避免 Windows 中文路径引发工具报错。
2. 安装 **Python 3.11+** 与 **Node.js 20+**（安装 BMAD CLI 需要 `npx`）。
3. 克隆仓库并安装依赖：
   ```powershell
   git clone <组长新建的仓库地址>
   cd labreserve-bmad
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
4. 安装课程参考版本 **BMAD-Method v6.12.1**（核心模块选 `BMad Method`，宿主选你电脑上用的 AI 工具）：
   ```powershell
   npx bmad-method@6.12.1 install
   ```
   安装完成后在你的 AI 工具里输入 `bmad-help`，能正常响应即安装成功。

### 第二步：每个 Story 的标准开发与提交流程
1. **拉最新 `main` 并建任务分支**：
   ```powershell
   git checkout main
   git pull origin main
   git checkout -b feat/us01-login   # 分支命名：feat/us编号-简短英文
   ```
2. **更新状态为 `in-progress`**：修改 `_bmad-output/implementation-artifacts/sprint-status.yaml` 中自己这条 Story 的状态，单独提交或随开发初期提交。
3. **新开一个干净的 AI 会话跑 `bmad-build`**：喂给智能体 `PRD.md`、`architecture.md`、`project-context.md` 和对应的 Story 卡，不要复用上一个 Story 的旧会话！
4. **批判性介入 + 记录证据**：
   - AI 提出任何不合理假设、违反 `project-context.md` 或忽略边界条件的地方，**立刻纠偏或否决**，并随手记下这条决策！
   - 顺手保存 **1–2 张关键交互截图或对话摘录**放到 `docs/evidence/bmad-sessions/<姓名>-<Story编号>/`，作为最终 `README.docx` 的一手素材。
5. **本地跑测试确认通过**：
   ```powershell
   pytest
   ```
6. **推送分支、提 PR 并邀请指定 Reviewer 评审**：
   - 提交信息规范：`feat(US-01): implement login and logout with tests`
   - 在 GitHub 创建 Pull Request，把对应 `sprint-status.yaml` 改为 `review`，@ 你的交叉评审人。
   - 评审人在 PR 里运行 `bmad-code-review` 并留下具体意见；有修改意见则在原分支补充提交（**保留真实修改轨迹**）。
   - 评审通过后，将状态改为 `done` 并填上验收测试路径，由组长/评审人点击 **`Create a merge commit`** 合并（**不要点 Squash**）。

---

## 9. 每人必交的两份个人留痕模板

### 9.1 `decision-log.md` 填写模板（每人至少 4 条，含 1–2 条“否决”或“修改”）

> 严格对齐讲义第 36 页五要素，缺任何一项都可能被扣分：

```markdown
## D-00X  2026-12-0X  <一句话概括决策，如：否决使用内存锁处理预约并发>

- **参与者**：<你的姓名>（复核：<复核人姓名>）
- **触发**：<工作流名，如 bmad-build / bmad-architecture> 第 X 轮（Story：US-XX）
- **智能体的建议**：<AI 提出了什么方案？它的理由是什么？>
- **判断与依据**：**否决 / 修改 / 接受**。依据 `FR-XX` / `NFR-XX` / `ADR-00X` 与具体项目约束：<写清具体工程理由，禁止只写“我觉得更好”>
- **结果**：<具体改动了哪份文档、哪段代码、哪个 Commit/PR>
- **事后验证**：<后续测试、评审或运行结果证明这个决定是对是错，如：20 线程并发压测 20/20 轮零双订，决定成立>
```

### 9.2 给最终 `README.docx` 收集的“BMAD 交互素材”清单（每人顺手存）
每完成一个阶段或 Story，请在 `docs/evidence/bmad-sessions/` 留存：
1. **工具声明**：你使用的宿主工具名称 + 模型版本（如 `Codex / gpt-x`、`Cursor / Claude ...`、`Antigravity / ...`）；
2. **关键交互截图（2–3 张即可）**：调用 `bmad-*` 工作流指令、智能体读取上游文档、你否决/纠正智能体输出、以及 `bmad-code-review` 抓出问题的关键瞬间；
3. **2–3 句话小结**：这个阶段 BMAD 哪里帮到了你、哪里误导了你（汇总后直接支撑 `README.docx` 第一部分与 `retrospective.md`）。

---

## 10. 组员确认回执（发群里后请大家回复确认）

请 3 位组员看完本计划后，在群里回复以下 4 项信息以便组长拉通权限：
1. **GitHub 用户名**（组长邀请加入新建仓库 Collaborator）；
2. **计划使用的 AI 宿主工具**（自选，能安装运行 BMAD 6.12.1 即可）；
3. **对上述 Epic / Story 分工与交叉评审安排是否确认**（如需微调请直接提出）；
4. **个人学号与姓名**（用于核对最终邮件提交及 `README.md` / `README.docx` 署名；并共同确认老师要求的邮件是由组长统一发还是每人分别发）。
