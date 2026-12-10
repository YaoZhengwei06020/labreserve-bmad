# 人机决策日志（Decision Log）

> **当前进度**：正式记录总计 **23 / 15** 条（其中**否决或实质修改 AI 建议** **23 / 5** 条）。主决策分布为姚政伟 10、郑焰 5、刘昊文 4、罗永煌 4。
> **分摊目标**：4 位组员每人至少贡献 4 条真实决策（其中至少 1–2 条为真实的否决或实质修改）。  
> **纪律**：严禁空泛填写“AI 建议 XX，我们同意了”；严禁事后编造未发生的评审。每条记录必须按真实发生日期追加，并包含讲义第 36 页要求的全部五要素。

---

## 填写模板（仅供复制，不计入条数）

```markdown
## D-001  2026-12-0X  <简明决策标题，如：否决前后端分离方案>

- **参与者**：<决策者姓名>（复核：<复核人姓名>）
- **触发**：<工作流名，如 bmad-architecture / bmad-build> 第 X 轮（Story：US-XX）
- **智能体的建议**：<AI 给出了什么建议？理由是什么？>
- **判断与依据**：**否决 / 修改 / 接受**。依据 `FR-XX` / `NFR-XX` / `ADR-00X` 与项目约束：<具体工程依据>
- **结果**：<具体改动了哪份文档、哪段代码、哪个 Commit/PR>
- **事后验证**：<测试、评审或实际运行是否验证了该决定成立>
```

---

## 正式决策记录

## D-001  2026-12-04  否决多实验室平台化扩展，严格锁定单一实验室范围

- **参与者**：姚政伟（复核：郑焰，已确认 2026-12-04）
- **触发**：`bmad-create-product-brief` 第 1 轮（Phase 1 产品范围定义）
- **智能体的建议**：AI 提出构建覆盖“多学院/多实验室租户、设备扫码签到、机时计费与微信/邮件通知”的通用实验仪器预约平台，理由是功能完整、扩展性强。
- **判断与依据**：**否决**。依据 `product-brief.md` 第 3 节（9 天工期、4 人团队、零专职运维约束）及课程核心考核要求（聚焦高并发预约一致性与 BMAD 完整过程），多租户、计费与消息推送会严重挤占核心开发与测试验证时间，必须明确划入 `Out of Scope` 并在 `PRD.md` 中禁止蔓延。
- **结果**：定稿 `_bmad-output/planning-artifacts/product-brief.md` 第 5.2 节（Out of Scope）与第 6 节（选用标准 BMad Method 中档裁剪），未增加额外 Epic/Story。
- **事后验证**：**已闭环验证（2026-12-10）**——团队在 7 个自然日（12/3–12/9）内零范围蔓延交付全部 12 条 Story（38 SP）与 3 条 NFR，全量 `pytest` 203/203 通过且 `done` 后返工为 0，证明范围锁定决策成立。

## D-002  2026-12-04  否决自助注册与预约审批流，采用预置账号与免审批先到先得

- **参与者**：姚政伟（复核：郑焰，已确认 2026-12-04）
- **触发**：`bmad-prd` 第 1 轮（定义 `FR-01` 账户机制与 `FR-08` 预约流程）
- **智能体的建议**：AI 建议提供公开用户自助注册入口，并在提交预约后进入“待管理员审批”状态，经管理员手动批准后才占用时段，理由是符合通用预约系统流程。
- **判断与依据**：**否决**。依据 `FR-01`、`FR-08`、`NFR-01`、`NFR-03` 及单实验室固定成员场景约束：① 实验室成员名单固定，开放注册会引入恶意注册与账号核验风险；② 引入人工审批会把并发抢占压力退化为管理员串行点按钮，削弱本作业核心的并发冲突与锁定架构场景；③ 管理员无精力逐条审批日常预约，采用“免审批先到先得 + 异常原因取消”更贴合真实场景。
- **结果**：在 `_bmad-output/planning-artifacts/PRD.md` 固化 `BR-02`、`BR-05`、`FR-01`、`FR-08`，并将自助注册与审批流写入第 5 节 Out of Scope。
- **事后验证**：**已闭环验证（2026-12-10）**——`US-01`（PR #7）、`US-08`（PR #5）、`US-09`（PR #10，20 线程连续 10 轮压测每轮严格 1 成功 / 19 冲突）与 `US-12` 管理员异常取消（PR #22）全部通过自动化测试，证明预置账号与免审批先到先得模型成立。

## D-003  2026-12-04  修改预约时间规则为可测试的精确边界参数

- **参与者**：姚政伟（复核：刘昊文，已确认 2026-12-04）
- **触发**：`bmad-prd` 第 2 轮（细化 `FR-09` 预约合法性校验）
- **智能体的建议**：AI 最初仅笼统描述为“校验预约时间合法，避免过短或过长占用”，未给出明确时长阈值、粒度、时区及端点开闭约定。
- **判断与依据**：**修改**。依据 `FR-09`、`FR-10` 及课程“验收标准须可直接翻译为测试断言”的要求，含糊规则会导致不同组员在实现和评审时口径分裂（例如相邻时段是否算冲突）。团队明确修改为：单次 30 分钟–4 小时、提前 ≤7 天、30 分钟粒度、统一北京时间（`Asia/Shanghai`）、区间左闭右开 `[start, end)` 允许相邻时段。
- **结果**：写入 `_bmad-output/planning-artifacts/PRD.md` 的 `BR-03`、`BR-04` 与 `FR-09`，使全部边界值可直接映射为参数化单元测试。
- **事后验证**：**已闭环验证（2026-12-10）**——`tests/test_booking.py` 参数化边界全覆盖（29 分钟/30 分钟/240 分钟/241 分钟/第 8 天/相邻时段/跨零点）及 `tests/test_nfr_concurrency.py` 全量通过，零口径分歧。

## D-004  2026-12-04  否决停用设备与新建维护时自动批量取消已有预约

- **参与者**：姚政伟（复核：罗永煌，已确认 2026-12-04）
- **触发**：`bmad-prd` 第 3 轮（定义 `FR-06` 设备停用与 `FR-12` 维护窗口冲突规则）
- **智能体的建议**：AI 建议在管理员停用设备或新建维护时段时，自动将所有重叠的已有预约状态置为取消，理由是减少管理员二次操作步骤。
- **判断与依据**：**否决**。依据 `FR-06`、`FR-12`、`FR-13` 与高校实验室真实业务安全约束：成员往往提前准备生物样本或实验耗材，系统静默删除既有预约会引发严重实验事故。因此否决自动取消，改为：停用设备仅拒绝新预约并提示受影响的未来预约条数；新建维护与已有有效预约重叠时返回 `HTTP 409` 整体拒绝，必须先由管理员线下沟通并通过 `FR-13` 填写原因显式取消预约后再设维护。同时该边界使 `US-11` 与 `US-12` 职责解耦、复杂度对等，满足实验 A 可比前提。
- **结果**：在 `_bmad-output/planning-artifacts/PRD.md` 固化 `BR-06`、`BR-07`、`BR-08`、`FR-06`、`FR-12`、`FR-13`。
- **罗永煌复核意见** 确认停用设备只拒绝新预约并保留已有预约。新建维护与有效预约重叠时返回 HTTP 409，不自动取消预约。
- **事后验证**：**已闭环验证（2026-12-10）**——`US-06`（PR #11）、`US-11`（PR #23）与 `US-12`（PR #22）均通过跨模块集成与实验 A 对照验证：停用保留未来有效占用、维护重叠整体返回 `409`、异常取消须填原因并记审计，零自动删单事故。

## D-005  2026-12-04  否决 React/Vue 前后端分离，采用 FastAPI + Jinja2 SSR 模块化单体

- **参与者**：姚政伟（复核：郑焰，已确认 2026-12-04）
- **触发**：`bmad-architecture` 第 1 轮（确定系统整体架构与 `ADR-001`）
- **智能体的建议**：AI 默认建议采用 `React + TypeScript` 前端配合 `FastAPI REST API` 前后端分离架构，理由是交互更现代、前后端职责清晰。
- **判断与依据**：**否决**。依据 `ADR-001`、`NFR-02` 与 `product-brief.md` 约束 1–2（9 天工期、4 人团队、评审机 2 分钟一键复现），引入 Node 前端构建链、CORS 配置与接口联调会大幅增加偶然复杂度，且无助于本作业核心的并发一致性与敏捷过程考核；改用 `FastAPI + Jinja2 SSR` + 本地静态 CSS 可彻底消除前端构建与联调返工。
- **结果**：定稿 `_bmad-output/planning-artifacts/architecture.md` 的 `ADR-001` 与 `_bmad-output/planning-artifacts/project-context.md` 的 `RULE-09`。
- **事后验证**：**已闭环验证（2026-12-10）**——12 条 Story 零前后端构建与联调返工；`NFR-02` 主分支实测目录页 P95 `25.82 ms`、日程页 P95 `26.03 ms`（远优于 `300 ms` 阈值，见 `docs/evidence/test-reports/ly-nfr02-main-report.md`）。

## D-006  2026-12-04  否决本机部署 PostgreSQL 17，改用 SQLite（WAL 模式）单文件数据库

- **参与者**：姚政伟（复核：刘昊文，已确认 2026-12-04）
- **触发**：`bmad-architecture` 第 2 轮（数据库选型与 `ADR-002`）
- **智能体的建议**：AI 建议继续使用 `PostgreSQL 17` 配合 `btree_gist` 排斥约束处理预约时段互斥，理由是服务端数据库自带排斥约束且贴近生产级并发方案。
- **判断与依据**：**否决**。依据 `ADR-002`、`NFR-01`、`NFR-02` 与团队前期真实踩坑经历（前期尝试 PostgreSQL 17 在 Windows 中文路径初始化失败且需维护多份隔离运行包脚本，严重阻碍 3 位组员在各自电脑并行开发，且违反 `product-brief.md` 约束 2“管理员无专职数据库运维能力”）。在单实验室 20–50 人规模下，改用 Python 标准库内置的 `SQLite WAL + busy_timeout=5000 + BEGIN IMMEDIATE` 可实现零安装成本与可复现并发保护。
- **结果**：定稿 `architecture.md` 的 `ADR-002` 与冻结 4 表 `app/schema.sql`，全员仅需 Python 环境即可运行全量测试。
- **事后验证**：**已闭环验证（2026-12-10）**——4 位成员在多台 Windows / WSL 环境及 GitHub Actions Python 3.12/3.13 均零外部数据库配置跑通 203/203 测试，且 `NFR-01` 20 线程并发压测与 `NFR-02` P95 性能基准均大幅达标。

## D-007  2026-12-04  否决仅用应用层 `threading.Lock`，强制采用数据库级 `BEGIN IMMEDIATE` 事务锁

- **参与者**：姚政伟（复核：刘昊文，已确认 2026-12-04）
- **触发**：`bmad-architecture` 第 3 轮（细化 SQLite 并发保护机制与 `ADR-004`）
- **智能体的建议**：AI 在切换至 SQLite 后建议采用 Python 进程内全局 `threading.Lock` 保护预约创建函数，理由是实现简单、能避免 SQLite 并发写冲突。
- **判断与依据**：**否决**。依据 `FR-10`、`NFR-01` 与 `ADR-004`：① 进程内 `threading.Lock` 一旦在多进程/多 Worker 部署或独立连接并发写入时即完全失效；② 默认 SQLite `DEFERRED` 事务在并发“先查后插”升级写锁时会直接触发不可等待的 `database is locked` 异常。改由 `app/db.py` 统一封装 `write_transaction()` 显式执行 `BEGIN IMMEDIATE`（配合 `busy_timeout=5000ms`），同时对多线程和多进程强制串行化写事务，并辅以部分唯一索引兜底。
- **结果**：写入 `architecture.md` 的 `ADR-004` 及 `project-context.md` 的 `RULE-01`、`RULE-03`。
- **事后验证**：**已闭环验证（2026-12-10）**——基座并发用例与 `tests/test_nfr_concurrency.py` 20 独立线程同区间 5 轮 + 10 种异构重叠区间 5 轮压测均严格 `1 × 200` / `19 × 409` / `0 × 500`（见 `docs/evidence/test-reports/lhw-us09-nfr01-report.md`），且全站写操作均通过 `write_transaction()` 完成。

## D-008  2026-12-04  否决 JWT、`bcrypt` 扩展与异步审计队列，采用标准库安全原语与同事务审计

- **参与者**：姚政伟（复核：郑焰，已确认 2026-12-04；罗永煌，已确认 2026-12-04）
- **触发**：`bmad-architecture` 第 4 轮（认证会话与审计机制评审，`ADR-005`、`ADR-006`）
- **智能体的建议**：AI 建议使用 `passlib[bcrypt]` 做密码哈希、`JWT` 存前端 `localStorage` 做认证，并用 FastAPI `BackgroundTasks` 或消息队列异步写入审计日志以降低接口耗时。
- **判断与依据**：**否决**。依据 `FR-01`、`FR-02`、`NFR-03`、`BR-08` 与 `ADR-005`/`ADR-006`：① Windows + Python 3.13/3.15 下 `bcrypt`/`passlib` 易出现原生编译与版本兼容错误，改用标准库 `hashlib.scrypt` 零依赖且更稳健；② SSR 页面使用 `HttpOnly; SameSite=Lax` 签名 Cookie 并实时回查数据库角色可防 XSS 且使禁用账号立即生效；③ 审计日志必须与业务状态同事务提交/回滚，异步写入在异常回滚时会造成审计失真。
- **结果**：定稿 `architecture.md` 的 `ADR-005`、`ADR-006` 与 `project-context.md` 的 `RULE-05`、`RULE-06`、`RULE-07`、`RULE-08`。
- **罗永煌复核意见** 确认同事务审计（ADR-006）。业务变更和审计记录应一起提交或回滚，公共基座的事务回滚用例已通过。
- **事后验证**：**已闭环验证（2026-12-10）**——基座事务回滚、Epic 2/3/4 全部审计失败原子回滚用例，以及 `NFR-03` 全站安全回归（PR #26，`scrypt$` 哈希、`HttpOnly; SameSite=Lax` Cookie、全站 10 页 `302`/4 API `401`/10 管理端点 `403`，203/203 通过）全部成立。

## D-009  2026-12-04  修改签名 Cookie 退出机制，引入服务端会话代次校验

- **参与者**：郑焰（复核：姚政伟，已确认 2026-12-04）
- **触发**：Phase 1–3 规划交叉评审（`ADR-005`、`US-01`）
- **智能体的建议**：继续采用仅携带 `user_id` 的签名 `HttpOnly` Cookie；退出登录时清除浏览器 Cookie，并在每次请求回查数据库角色与启用状态。
- **判断与依据**：**修改**。依据 `FR-01`、`NFR-03` 与 `US-01` 第 4 条验收标准：仅清除客户端 Cookie 不能吊销已复制的旧令牌，重放攻击仍可通过签名校验。为继续满足“无新增会话表”的四表约束，在 `users` 增加 `session_version`，令牌同时绑定 `user_id` 与该代次；退出时在写事务内递增代次，鉴权守卫要求令牌代次与数据库一致。
- **结果**：修改 `app/schema.sql`、`app/security.py`、`tests/test_db_foundation.py`、`PRD.md` 的 `FR-01`、`ADR-005`、`RULE-05`、`US-01` Story 卡及就绪报告；新增旧 Cookie 重放失效测试。
- **事后验证**：公共基座与 `US-01` 集成测试均已通过；保存登录 Cookie、执行 `POST /logout` 后，旧 Token 的会话代次与数据库不一致，鉴权解析返回未登录，满足旧 Cookie 重放拦截。

## D-010  2026-12-04  修改 `time_slots` 时间约束与解析逻辑，强制标准 `+08:00` ISO 格式保障字典序区间互斥

- **参与者**：刘昊文（复核：罗永煌，已确认 2026-12-04）
- **触发**：Phase 1–3 规划与并发基座交叉评审（`ADR-003`、`ADR-004`、`RULE-02`、`RULE-03`、`US-08`/`US-09`）
- **智能体的建议**：公共基座初稿仅在 `time_slots` 设置 `CHECK (end_time > start_time)`，且 `app.clock.parse_iso()` 直接调用 `datetime.fromisoformat()` 未拦截缺失时分秒的纯日期输入或亚秒精度，默认假定上层传入的任意合法 ISO 字符串都可直接参与 SQLite `TEXT` 区间比较。
- **判断与依据**：**修改**。依据 `BR-03`、`BR-04`、`FR-09`、`FR-10`、`NFR-01`、`RULE-02` 与 `RULE-03`：SQLite 无原生带时区时间类型，`RULE-03` 的重叠判定 `start_time < ? AND end_time > ?` 完全建立在“所有存储与查询值均为定长 25 位 `YYYY-MM-DDTHH:MM:SS+08:00` 字符串，字典序严格等价于时间序”的前提上。一旦前端 `<input type="datetime-local">` 提交的无秒串（`YYYY-MM-DDTHH:MM`）、空格分隔串或 `Z` 时区串未经归一化直接写入（尤其在实验 A 对照组 `US-12` 不提供 `project-context.md` 的场景下），字典序比较将静默失真并引发预约与维护双订；同时 Python 3.11+ 的 `fromisoformat("YYYY-MM-DD")` 会将纯日期静默解析为 `00:00:00`。必须在表级约束与时钟工具双层兜底。
- **结果**：修改 `app/schema.sql` 为 `time_slots.start_time`/`end_time` 增加 25 位 `+08:00` ISO 格式 `GLOB` `CHECK` 约束；修改 `app/clock.py` 收紧 `parse_iso()`（拒绝不含显式时间部分的纯日期串）并新增 `normalize_iso()`（拒绝亚秒精度并统一输出 `+08:00` 标准串）；同步对齐 `PRD.md`（`FR-09` 秒位约束）、`architecture.md`、`3-2-create-reservation.md` 与 `tests/test_db_foundation.py`。
- **罗永煌复核意见** 确认带秒的北京时间 +08:00 存储约定及基座验证。依据最新版 main（899d527）的时钟和数据库格式约束用例。真实预约并发验收仍按 US-09 记录。
- **事后验证**：全量 `pytest`（19 passed, 1 skipped）通过；新增基座单测验证空格分隔、缺秒及 `Z` 后缀非标字符串均被 `sqlite3.IntegrityError` 阻断，且与 `seed_demo.py` 的 1000 条预约及维护测试数据 100% 兼容。

## D-011  2026-12-04  否决 FastAPI 默认 Form 422 校验与盲目 PRG 跳转，采用显式载荷解析与状态码保持 SSR 渲染

- **参与者**：刘昊文（复核：罗永煌，已确认 2026-12-07）
- **触发**：`bmad-build` 第 1 轮（Story：`US-08` `3-2-create-reservation`）
- **智能体的建议**：AI 默认按 FastAPI 常规写法将 `POST /equipment/{id}/book` 声明为 `equipment_id: int` 路径绑定 + `Form(...)` 必填参数，在预约创建成功后返回 `302/303` 重定向至 `/equipment/{id}` 或 `/my-bookings`，并直接调用当时 `main` 基线上的 `app.clock.parse_iso()`（底层 `datetime.fromisoformat()`）解析时间输入，理由是符合框架默认习惯与标准 Web 表单 PRG 模式。
- **判断与依据**：**否决 / 修改**。依据 `FR-02`、`FR-08`、`FR-09`、`FR-10`、`NFR-03`、`ADR-001`、`RULE-02`、`RULE-05`、`RULE-09`、`RULE-10` 及多人并行分支约束：① FastAPI 默认路径整数转换与 `Form(...)` 绑定会在进入鉴权与业务规则前直接抛出 `HTTP 422`，既使未登录访问 `/equipment/E001/book` 绕过 `302`/`401` 鉴权门禁（违反 `FR-02`/`NFR-03`），又使缺失字段或 JSON 请求返回 `422` 而非 `FR-09`/`US-08` 强制要求的 `HTTP 400`；② Sprint 1 并行开发期间 Epic 2（`/equipment/{id}`）与 Epic 4（`/my-bookings`）尚未合入且 `base.html` 无 Flash 会话存储，盲目 `302` 跳转会导致 `TestClient` 默认跟随跳转触发 `404` 并丢失预约编号回执；③ 在 `fix/epic3-iso-slot-guard` 合入前，Python 3.11 的 `fromisoformat("2026-12-06")` 会将不含时间部分的纯日期串静默解析为 `00:00:00`，绕过 30 分钟粒度校验；同时 `<input type="datetime-local">` 无法回显带 `+08:00` 偏移的字符串。因此修改为：先执行兼容 `int` 与 `SessionPayload`（含 `session_version` 代次核验）的服务端鉴权，再显式解析表单/JSON 载荷；在 `BEGIN IMMEDIATE` 锁前完成静态格式、秒位、时长与半点粒度校验，锁内完成可控时钟窗口、设备门禁与区间互斥校验；按内容协商直接返回保持精确状态码（`200`/`400`/`404`/`409`）的 SSR 页面或 JSON，并将回填值归一化为 `YYYY-MM-DDTHH:MM`。
- **结果**：新增 `app/booking/service.py`、`app/booking/router.py`、`app/booking/__init__.py`、`app/templates/booking/create.html`，在 `app/main.py` 挂载 `booking_router`，并编写 `tests/test_booking.py`（43 项正向/反向参数化与安全回归用例）。
- **事后验证**：合入 `origin/main`（`899d527`）后全量 `pytest`（63 passed, 1 skipped）通过，生成测试报告 `docs/evidence/test-reports/lhw-us08.xml`；经 `bmad-build` 独立 `blind-hunter` 盲审验证无 `422` 泄露、无登出旧令牌绕过、无锁前无效写竞争。
- **合并后交叉复核（2026-12-05，Codex 辅助）** 核对 PR #5（`4700bb0`）及接入 `US-02` 后的 `main`（`a1642f5`）。补审结论为**待修复后复核**。
  - 预约提交先校验签名会话及数据库中的账号状态，再解析设备编号和请求体。现有缺字段、非法 JSON 和预约时间边界用例均返回 `400`，且预约与审计零新增。成功时返回预约编号，预约与 `CREATE_RESERVATION` 通过同一个 `write_transaction()` 连接写入，审计写入失败时预约回滚。
  - `app/booking/service.py` 的时间解析未将时区转换溢出映射为 `400`，用途校验也未拦截无法写入 SQLite 的文本。`app/booking/router.py` 的设备编号解析未覆盖整数转换失败或超出 SQLite 整数范围的情况，可能返回 `500`，预期为 `404`。当设备不存在且时段输入也无效时，HTML 和 JSON 对 `400` 与 `404` 的优先级不一致，需统一并补回归用例。
  - 预约事务内复查了账号启用状态。若会话在入口鉴权后、预约事务开始前被注销，事务内缺少对应的会话代次复查，需覆盖这一并发场景。
  - 本地全量 `pytest` 为 96 项通过、1 项跳过。跳过项是等待 `US-07` 日程路由的 `NFR-02`。预约、鉴权及数据库专项回归 67 项通过。
  - **设备编号转换修复与复验（2026-12-07，罗永煌，Codex 辅助）** 基于 PR #10 合入后的 `6bb0ec6`，新增用例先确认整数转换异常会离开预约路由。将 `int()` 的 `ValueError` 映射到既有的 `EquipmentNotFoundError`，使预约页面及表单和 JSON 提交在登录后都返回 `404`，预约与审计零新增。未登录仍先触发鉴权。复验同时覆盖 SQLite 整数上限。修复 PR 待刘昊文交叉评审，D-011 待合入后确认。
  - [Codex 补审会话摘录](docs/evidence/bmad-sessions/LuoYonghuang-US08-review/summary.md)

## D-012  2026-12-05  否决设备编辑自动全字段绑定，强制字段白名单、静态路由优先与搜索通配符转义

- **参与者**：姚政伟（复核：郑焰，已确认 2026-12-05）
- **触发**：`bmad-build` 第 1 轮（Story：`US-04` `2-1-equipment-list-detail`、`US-05` `2-2-equipment-create-edit`）
- **智能体的建议**：AI 默认按 FastAPI 常规写法将新增/编辑接口声明为 `Form(...)` 参数绑定 + `equipment_id: int` 路径参数，并在编辑服务中直接更新传入的设备字段（可能包含 `status`），同时搜索框直接以 `%q%` 拼接 SQLite `LIKE` 查询。
- **判断与依据**：**否决 / 修改**。依据 `FR-02`、`FR-04`、`FR-05`、`FR-06`、`NFR-03`、`RULE-04`、`RULE-05`、`RULE-09` 及 `US-05` 第 3 条验收标准：① 编辑档案接口绝不能接受 `status` 参数，否则会绕过 `US-06` 专用启停事务及未来占用提醒，必须在表单提取与 SQL `UPDATE` 双层物理剔除 `status`；② 静态路由 `/equipment/new` 必须先于 `/equipment/{equipment_id}` 注册，且将 `equipment_id` 作为 `str` 在鉴权后解析、显式拦截空白与重复表单键，既避免未登录访问非法 ID 泄露 `422` 绕过 `302/401` 鉴权，又确保校验错误稳定返回 `HTTP 400`；③ 搜索关键字须对 SQLite `LIKE` 的 `%`、`_`、`\` 转义，并移除搜索框占位文本中的样例编号 `E001` 防止污染筛选断言。
- **结果**：新增 `app/equipment/service.py`、`app/equipment/router.py`、`app/templates/equipment/{list,detail,form}.html`，在 `app/main.py` 挂载 `equipment_router`，并编写 `tests/test_equipment.py`（13 项功能、安全、防状态绕过及 `seed_demo` 兼容回归测试）。
- **事后验证**：本地全仓 `pytest`（79 passed, 1 skipped）全绿，生成 `docs/evidence/test-reports/yzw-us04-05.xml`；郑焰已完成交叉评审并确认本决策，PR #6 以 merge commit `4fbc132` 合入。

## D-013  2026-12-05  修改 `US-01` 实现边界，角色权限守卫延后至 `US-02`

- **参与者**：郑焰（复核：姚政伟，已确认 2026-12-05）
- **触发**：`US-01` 独立实现会话（`1-1-login-and-logout`）
- **智能体的建议**：发现 `app/booking/router.py` 已预留对 `app.auth.deps.get_current_user` 的兼容调用后，建议在 `US-01` 一并创建认证依赖模块与角色守卫，减少后续集成改动。
- **判断与依据**：**修改**。依据 `US-01` Story 的“负责模块”仅包含登录、退出与 `tests/test_auth.py`，以及 `RULE-10` 的模块和测试边界：角色守卫、未登录页面拦截与 `require_admin` 属于 `US-02`；提前合入会让同一 Story 混入两条 Epic 级验收，扩大 PR 并增加姚政伟的交叉评审范围。`US-01` 仅暴露 `resolve_session_user` 作为后续守卫可复用的权威身份解析服务，`app/auth/deps.py` 不在本 PR 实现。
- **结果**：新增 `app/auth/service.py`、`app/auth/router.py`、`app/templates/auth/login.html` 与 `tests/test_auth.py`，未创建 `app/auth/deps.py`，也未实现任何 ADMIN 角色门禁。
- **事后验证**：`tests/test_auth.py` 12 项通过；全量 `pytest` 通过且仅有等待设备路由的 NFR-02 性能测试跳过，证明本 Story 可在不依赖 `US-02` 的前提下独立验收。

## D-014  2026-12-05  修改预约模块兼容测试，统一验证生产 `SessionPayload` 鉴权契约

- **参与者**：郑焰（复核：姚政伟，已确认 2026-12-05）
- **触发**：`US-02` 与现有 `US-08` 预约鉴权路径的跨模块集成回归
- **智能体的建议**：继续保留 `tests/test_booking.py` 中对 `booking.router.unsign_session` 返回整数或伪造对象 `DummyPayload` 的 monkeypatch，以证明预约模块兼容 US-01 合入前的临时解码返回格式。
- **判断与依据**：**修改**。依据 `ADR-005`、`RULE-05`、`US-02` 公开接口及实际生产调用链：`booking.router.get_authenticated_user()` 已优先委托 `app.auth.deps.get_current_user()`，而后者统一使用 `app.security.unsign_session()` 的真实 `SessionPayload` 并回查 `session_version`。继续 monkeypatch 预约模块内部函数会绕过正式守卫，测试可通过但生产路径未被覆盖，属于假阳性；仅保留对独立兼容函数返回类型的纯单元断言，集成测试改用真实签名 Token、真实数据库代次与禁用状态。
- **结果**：新增 `app/auth/deps.py` 的 `get_current_user`、`require_user`、`require_admin`；扩展 `tests/test_auth.py` 到 17 项；调整 `tests/test_booking.py` 的两条鉴权回归，使其通过真实 `SessionPayload` Token 验证有效会话、代次吊销和禁用账号。
- **事后验证**：认证与预约联合回归 60 项通过；与已合入的 US-04/US-05 设备模块整合后，全量 `pytest` 97 项中 96 passed、1 skipped、0 failed，唯一跳过项为等待设备日程路由的 NFR-02 性能测试；PR #8 经姚政伟批准后以 merge commit `a1642f5` 合入。

## D-015  2026-12-06  否决盲目切换（toggle）启停接口与重复审计写入，采用显式目标状态、幂等空转保护与事件循环解耦

- **参与者**：姚政伟（复核：郑焰，已确认 2026-12-06）
- **触发**：`bmad-build`（Story：`US-06` `2-3-equipment-availability`）
- **智能体的建议**：AI 默认按常见管理后台习惯建议提供布尔翻转式 `toggle` 启停接口（读取当前状态后直接取反），每次 `POST /equipment/{id}/status` 无论设备是否已处于目标状态均执行 `UPDATE` 并追加一条审计日志，同时在 `async def` 路由内直接同步调用 SQLite 写事务，并在未登录 `POST` 时按默认路径重定向至 `/login?next=/equipment/{id}/status`。
- **判断与依据**：**否决 / 修改**。依据 `FR-06`、`BR-06`、`BR-08`、`ADR-004`、`ADR-006`、`RULE-01`、`RULE-04`、`RULE-07`、`RULE-08`：① 盲目翻转在管理员双击按钮或双标签页重复点击“停用设备”时会将刚停用的设备意外重新启用，存在误操作风险；必须强制显式传入目标状态 `status ∈ {AVAILABLE, DISABLED}`，并在 `write_transaction()` 的 `BEGIN IMMEDIATE` 锁内校验幂等——当现态已等于目标态时直接成功返回（`changed=false`），保留原 `updated_at` 且**禁止新增重复审计日志**；② 停用事务严禁触碰 `time_slots` 表（`RULE-04`），确保未来有效预约与维护 100% 保留、历史 `CANCELLED` 记录在重新启用后永不复活，同时在详情页无论未来占用为 `> 0` 还是 `0` 均明确呈现停用警告与保留条数；③ 通过 `starlette.concurrency.run_in_threadpool` 将 `BEGIN IMMEDIATE` 写事务移出 ASGI 事件循环，避免停用设备与并发预约争用 SQLite 写锁时阻塞事件循环；④ 未登录 `POST /equipment/{id}/status` 将 `next` 归一为 `GET` 可达的 `/equipment/{id}`（非法 ID 归一为 `/equipment`），防止登录后重定向触发 `HTTP 405`。
- **结果**：在 `app/equipment/service.py` 新增 `validate_status_change()`、复用 `_count_future_active_slots()` 并实现 `set_equipment_status()`；在 `app/equipment/router.py` 新增兼容 HTML 表单与 JSON 的 `POST /equipment/{id}/status`；在 `app/templates/equipment/detail.html` 增加管理员显式目标状态表单与全覆盖停用提示；在 `tests/test_equipment.py` 新增 6 项 `US-06` 验收、跨模块 `409` 预约阻断、幂等防重复审计与原子回滚回归用例。
- **事后验证**：全量 `pytest` 共 **104 passed, 1 skipped, 0 failed**（`tests/test_equipment.py` 19 项全部通过，唯一跳过项仍为等待 `US-07` 日程路由的 `NFR-02` 真实页测试），生成脱敏测试报告 `docs/evidence/test-reports/yzw-us06.xml`；郑焰已完成交叉复核并确认本决策，PR #11 经批准后以 merge commit `41be3dc` 合入 `main`。

## D-016  2026-12-05  修改并发压测拓扑与异步路由事务调度，消除单循环串行与唯一索引假阳性掩蔽

- **参与者**：刘昊文（复核：罗永煌，已确认 2026-12-07）
- **触发**：`bmad-build` 第 1 轮（Story：`US-09` `3-3-concurrent-reservation` · `NFR-01`）
- **智能体的建议**：AI 默认实现直接在 `async def submit_booking` 协程内同步调用 `create_reservation()` 与 `read_connection()`，在 SSR `409` 冲突分支二次调用 `get_equipment_for_booking()` 重开读连接；且默认压测方案建议由 20 个线程共享同一个 `TestClient` 实例与同一账号会话，仅重复提交完全相同的 `[10:00, 12:00)` 参数完成 5 轮测试，理由是代码最少即可跑通 `1` 成功 + `19` 个 `409` 断言。
- **判断与依据**：**否决 / 修改**。依据 `FR-10`、`BR-05`、`NFR-01`、`ADR-002`、`ADR-003`、`ADR-004`、`RULE-01`、`RULE-03` 与表结构约束（`app/schema.sql`）：① 在 FastAPI `async def` 路由内直接同步执行 SQLite `BEGIN IMMEDIATE` 会阻塞单 ASGI 事件循环并在协程层串行化调用，且 SSR `409` 分支在事务外重查设备会在 20 线程冲突风暴下凭空放大 19 次多余连接竞争；② 多线程共享单个 `TestClient` 会共用同一个 `CookieJar` 与客户端状态，无法真实模拟 20 名独立登录成员同时发包；③ `time_slots` 表建有 `uq_time_slots_active_exact UNIQUE(equipment_id, start_time, end_time) WHERE status = 'ACTIVE'` 部分唯一索引，若压测仅发送完全相同的 `(start_time, end_time)`，即使区间重叠锁逻辑在部分重叠场景失效也会被唯一索引兜底掩盖（假阳性）。因此修改为：在 `app/booking/router.py` 通过 `run_in_threadpool` 将同步 SQLite 读写卸载至工作线程池，在 `BookingError`/`SlotConflictError` 携带事务内 `equipment` 与冲突区间快照消除 `409` 二次读库；在 `tests/test_nfr_concurrency.py` 使用真实磁盘 WAL 文件、20 个独立账号与 20 个独立 `TestClient` + `Barrier(20)`，同时覆盖连续 5 轮完全相同时段抢占、连续 5 轮含公共核心 `[11:00, 11:30)` 的 10 种异构区间两两重叠抢占、维护窗口并发拦截与取消释放重抢、以及单 ASGI 事件循环 20 协程并发验证。
- **结果**：基于分支 `feat/us09-concurrent-reservation`（状态流转提交 `8930145`）完善 `app/booking/service.py`、`app/booking/router.py` 与 `app/templates/booking/create.html`（含锁内 `session_version` TOCTOU 复核、时区溢出防护、超 `INT64` 设备 ID `404`、UTF-16 代理字符拦截及最晚时段预填结束时间窗口裁剪）；扩充 `tests/test_booking.py`（共 52 项用例）；新增 `tests/test_nfr_concurrency.py`（6 项并发与事件循环卸载验证套件）并归档实测证据 `docs/evidence/test-reports/lhw-us09-nfr01.json`、`lhw-us09-nfr01-report.md`、`lhw-us09-nfr01.xml` 及全仓报告 `lhw-us09.xml`。
- **事后验证**：与 `origin/main`（`3a77e8b`，已合入 `US-01`、`US-02`、`US-04`、`US-05`、`US-06` 及 PR #13）集成并完成 PR #10 首轮交叉评审修订后，全仓 `pytest`（`119 passed, 1 skipped`）与连续多轮 20 并发压测 100% 通过（每轮严格 `1` 次 `HTTP 200`、`19` 次 `HTTP 409`、`0` 次 `500` 或 `database is locked`，外部持有 `BEGIN IMMEDIATE` 写锁期间单事件循环 `/health` 探活即时返回 `200`），同时闭环验证了架构决策 `D-006` 与 `D-007`。
- **罗永煌复核意见（2026-12-07，Codex 辅助）** 确认 `FR-10` / `NFR-01` 对应的线程池卸载、重叠判定与同事务审计。对 `31b1dba` 本地复验 10 项通过，其中包含 6 项并发用例。SQLite 写锁仍被占用时同一事件循环的探活能响应。将写入临时改作同步执行时，新增断言按预期失败。Python 3.12 / 3.13 的 CI 通过，PR #10 已合入 `6bb0ec6`。 [PR #10](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/10) · [CI](https://github.com/YaoZhengwei06020/labreserve-bmad/actions/runs/47739918537)

## D-017  2026-12-07  修改 Sprint 1 收口判定，要求测试绿灯与评审/合并事件链同时成立

- **参与者**：郑焰（复核：姚政伟，已确认 2026-12-07）
- **触发**：Sprint 1 收口集成验证（`US-08`、`US-09`、`NFR-01`）
- **智能体的建议**：既然 `main` 上六条 Story 的代码与 121 项自动化测试均已存在，可仅凭测试绿灯直接把 US-08/US-09 和 Sprint 1 全部置为 `done`。
- **判断与依据**：**修改**。依据 `PROJECT_PLAN.md` 的 Sprint 1 收口定义、`RULE-10` 及课程对真实 PR 交叉评审的要求：`done` 必须同时具备实现、自动化证据、评审意见处理和合并记录。PR #10 的罗永煌曾提出 `CHANGES_REQUESTED`，作者在 `31b1dba` 修复后由罗永煌本人在最终提交上执行合并，故以“评审提出修改 → 修复 → 同一评审人合并”作为闭环证据；US-08 的剩余非法 ID 修复 PR #15 再由郑焰额外复核并合并。该判定保留原 Review 事件，不伪造不存在的 Approve。
- **结果**：核验主分支 `61b8a3f`，将 Sprint 1、US-08、US-09 与 NFR-01 推进为 `done`；生成 `docs/evidence/test-reports/sprint1-closeout.xml` 和郑焰 Sprint 1 收口报告。
- **事后验证**：最终全量 `pytest` 共 **121 项：120 passed、1 skipped、0 failed**；唯一跳过项为等待 US-07 日程页的 NFR-02 性能测试。Sprint 1 核心闭环“登录 → 设备目录 → 合法预约 → 20 线程并发防双订”全部通过。

## D-018  2026-12-07  将预约取消的权限、幂等判断和审计放入同一写事务

- **参与者** 罗永煌（复核：刘昊文，已确认 2026-12-07）
- **触发** `bmad-build` 实施 `US-10`（`4-1-my-reservations-and-cancel`）时，需要确定重复提交及进入事务前后状态变化的处理顺序。
- **智能体备选建议** 在事务前读取预约状态，已取消时快速返回成功，只有新的取消才打开写事务，以减少无效锁请求。
- **判断与依据** **修改**。按照 `FR-11`、`BR-08`、`ADR-004`、`ADR-006`、`RULE-05`、`RULE-07` 和 `RULE-08`，幂等成功必须在权限校验之后。事务外的状态也可能在等待 SQLite 写锁时过期。先取得 `BEGIN IMMEDIATE` 写锁，再复核账号状态、会话代次、成员角色与预约归属。本人重复取消直接成功并保留首次元数据。首次取消在锁内判断开始时间，用同一连接更新 `CANCELLED` 并写 `CANCEL_RESERVATION`。
- **结果** 新增个人预约列表与自主取消入口。首次成功后原记录退出有效占用，仍保留在个人历史。取消原因记录为“成员自主取消”。
- **事后验证** `tests/test_governance.py` 专项 13 项通过。真实接口覆盖越权访问已取消记录、开始时刻、两次并发提交只写一条审计、审计插入后异常导致两笔写入同回滚，以及取消后其他成员可重约。 [测试报告](docs/evidence/test-reports/ly-us10.xml) · [BMAD 会话摘录](docs/evidence/bmad-sessions/LuoYonghuang-US10/summary.md)
- **交叉复核** 刘昊文在 PR #14 对提交 01f9f77 完成 `US10-AC1` 至 `US10-AC4` 的交叉评审，确认权限检查、事务顺序与幂等审计决策。评审时该条目编号为 D-017，因 PR #16 先合入而顺延。 [正式评审](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/14#pullrequestreview-6217561263)

## D-019  2026-12-08  修改日期敏感的演示数据兼容测试，使用冻结时钟替代放宽业务窗口

- **参与者**：郑焰（复核：姚政伟，已确认 2026-12-08）
- **触发**：US-03/NFR-03 实施后的全量回归
- **智能体的建议**：现有 seed 数据兼容测试在 2026-12-08 下午执行时，将固定日期 `2026-12-08 09:00` 当作未来预约而失败；可调整测试日期或放宽种子数据的预约时间窗口以恢复通过。
- **判断与依据**：**修改**。依据 `RULE-02`、`RULE-10` 与测试可重复性要求：业务时间窗口和 `seed_demo` 的校验本身正确，不能为使测试通过而放宽规则。改为使用项目统一的 `frozen_clock(2026-12-08 08:00 +08:00)` 固定测试基时，既保留真实生产校验，又消除测试随实际运行日期漂移的不稳定假失败。
- **结果**：修改 `tests/test_equipment.py` 的 seed 数据兼容测试；US-03 与 NFR-03 同时新增个人中心、账户 API、全站受保护路由、MEMBER 越权及取消他人预约测试。
- **事后验证**：`tests/test_auth.py` 22 项通过；全量 `pytest` 139 项中 138 passed、1 skipped、0 failed，唯一跳过项仍为等待 US-07 日程路由的 NFR-02 性能测试。

## D-020  2026-12-07  否决函数前缀按日过滤与全列透出，采用单日左闭右开区间扫描与分级最小隐私投影

- **参与者**：刘昊文（复核：罗永煌，已确认 2026-12-08）
- **触发**：`bmad-build` 第 1 轮（Story：`US-07` `3-1-equipment-schedule` · `FR-07` · `NFR-02`）
- **智能体的建议**：AI 默认按常规日期列表写法以 `WHERE equipment_id = ? AND status = 'ACTIVE' AND substr(start_time, 1, 10) = ?`（或 `start_time LIKE 'YYYY-MM-DD%'`）检索某日排期，并以 `SELECT ts.*, u.*` 关联用户表将预约人账号字段与全部 `purpose` 直接渲染到日程模板及 JSON 响应中，同时用起止日期前缀是否等于所选日期判断“跨日”标签，理由是 SQL 简短且与常见按日筛选直觉一致。
- **判断与依据**：**否决 / 修改**。依据 `FR-07`、`BR-03`、`BR-05`、`NFR-02`、`ADR-002`、`ADR-003`、`RULE-02`、`RULE-03`、`RULE-05` 与表结构索引约束（`app/schema.sql`）：① 对 `start_time` 套用 `substr(start_time, 1, 10) = ?` 列函数会破坏复合索引 `idx_time_slots_equip_active_range(equipment_id, status, start_time, end_time)` 在第 3 列 `start_time` 上的 B-Tree 范围定位，退化为扫描该设备全部历史/未来 `ACTIVE` 记录，且会彻底漏检前一日跨零点延续至当日（如 `[前日 22:00, 当日 02:30)`）或跨多日的 `MAINTENANCE` 维护窗口，导致成员误判该时段空闲并在提交预约时撞上 `HTTP 409`；② 用 `end_time[:10] != selected_date` 判定跨日会将完全落在当日半开窗口内的合法晚间时段 `[22:00, 次日 00:00)` 误标为“跨日”，违背 `BR-03` 左闭右开语义；③ `SELECT ts.*, u.*` 全列关联会在服务层和 JSON/HTML 通道暴露 `username`、`password_hash`、`session_version`、`user_id` 及其他成员的课题实验备注，违反 `FR-07`（“对普通成员仅展示预约人显示名，不暴露无关隐私字段”）与 `RULE-05`。因此修改为：按单日左闭右开窗口 `[YYYY-MM-DDT00:00:00+08:00, 次日T00:00:00+08:00)` 套用 `RULE-03`（`status = 'ACTIVE' AND start_time < ? AND end_time > ?`）在同一 WAL 只读事务快照内命中复合索引范围扫描；按 `start_iso < window_start_iso or end_iso > window_end_iso` 严格判定跨日；SQL 层仅关联白名单列 `u.display_name`（物理不读取 `username`/`password_hash`/`session_version`），并对普通 `MEMBER` 隐藏他人 `RESERVATION` 备注（仅展示公开 `MAINTENANCE` 说明与本人预约备注）。
- **结果**：基于分支 `feat/us07-equipment-schedule`（基线 `61b8a3f`，红线 2 状态提交 `69ed980`）在 `app/booking/service.py`、`app/booking/router.py`、`app/booking/__init__.py` 与 `app/templates/booking/schedule.html` 完成 `GET /equipment/{id}/schedule` 实现（含 HTML/JSON `Cache-Control: no-store` 防缓存保护与主按钮可约日期 `?date=` 预填衔接）；扩充 `tests/test_booking.py` 至 78 项（含 `EXPLAIN QUERY PLAN` 索引命中、跨零点/跨多日维护、单日晚间至零点边界、双向隐私脱敏及缓存头断言），并归档 `docs/evidence/test-reports/lhw-us07-nfr02.json`、`lhw-us07-nfr02-report.md` 与 `lhw-us07.xml`。
- **事后验证**：自动解锁并通过 `tests/test_nfr_performance.py::test_nfr02_real_pages`，在 50 用户 / 30 设备 / 1000 条有效预约数据集下连续预热 5 次 + 采样 50 次，设备目录页 `P95 = 6.701 ms`、单设备日程页 `P95 = 7.041 ms`（均远优于 `NFR-02` 的 `300 ms` 上限；合入 `main` `bc95059` 后全仓 `pytest` 164 项 `0 skipped, 0 failed`），同时闭环验证了架构决策 `D-005` 与 `D-006`。
- **罗永煌交叉复核与主分支验收（2026-12-08）** 确认日程按半开区间查询并分级展示备注。复验所选日期预填、HTML/JSON 缓存保护、日期边界和权限投影，专项 26 项通过。针对 `9ba4e1d` 的正式评审通过，PR #17 以 Merge Commit 合入 [ca543ba](https://github.com/YaoZhengwei06020/labreserve-bmad/commit/ca543bae4e8466911745e2628324ace910d7b65c)。合入后性能测试 11 项通过，目录页 P95 25.8161 ms，日程页 P95 26.0272 ms，均满足 300 ms 上限。 [正式评审](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/17#pullrequestreview-6243161807) · [主分支验收报告](docs/evidence/test-reports/ly-nfr02-main-report.md)


## D-021  2026-12-08  修改实验 A 开工门槛，先留存同基线实现与独立复核记录

- **参与者** 罗永煌（复核：刘昊文，已确认 2026-12-08）
- **触发** 实验 A 开工时，操作者已核定基线、顺序和输入隔离，独立复核人尚未回复 [Issue #21](https://github.com/YaoZhengwei06020/labreserve-bmad/issues/21)。
- **智能体的建议** 等复核人在 Issue 确认协议和共用评审清单，再冻结协议并启动两组开发。
- **判断与依据** **修改**。罗永煌决定先开始开发，保留复核人的确认状态与评审职责。两组继续使用同一基线、宿主、模型和共用评审清单。对照组仅接收口述需求和源代码，先留存首次实现，再启动实验组。
- **结果** 开工条件见 [实验协议](docs/evidence/experiment-a/protocol-start-record.md)。Y 的首轮实现为 [891faf6](https://github.com/YaoZhengwei06020/labreserve-bmad/commit/891faf697d6596bf3f1d504765d0c3e45e8e673f)，后续通过实际 PR 评审确认差异和补齐项。
- **事后验证** 已核对 Y 的基线文件一致性、规划文件隔离和首次实现结束时间。Y 专项测试 19 项通过，全量 144 项通过、1 项已知性能测试跳过。刘昊文已确认开工协议与时间线，Y 首轮评审已归档，最终指标待两组完成。 [对照组原始记录](docs/evidence/experiment-a/control-Y-US12-log.md)

- **复核确认（2026-12-08 22:29:54）** 刘昊文确认共同基线、模型、执行顺序、输入隔离、两组共用评审及评分口径。该回复发生在两组实施后、独立首轮评审前。 [确认回复](https://github.com/YaoZhengwei06020/labreserve-bmad/issues/21#issuecomment-7520136268) · [协议归档](docs/evidence/experiment-a/protocol-frozen.md)

## D-022  2026-12-08  修改维护数据库选择，使预约和维护共享同一占用库

- **参与者** 罗永煌（复核：刘昊文，已确认 2026-12-08）
- **触发** 实验 A X 组 US-11 的 BMAD 盲审发现，预约支持 app.state.db_path 覆盖，初版维护的鉴权、读取和写入使用默认库。
- **智能体初版方案** 在维护服务直接复用默认库的 read_connection 与 write_transaction。普通启动时能读写同一库，配置覆盖时可能分别检查不同库的有效占用。
- **判断与依据** **修改**。FR-12、BR-05、ADR-003 和 ADR-004 要求预约和维护使用同一占用表和锁，ADR-006 要求审计与业务同事务。维护路由解析并传递同一个有效数据库路径，用于会话复核、查询和写入。共享会话解析增加可选路径参数，保留旧调用默认行为。
- **结果** 在审计和写操作共享的事务中校验冲突并保存维护结果。盲审其余发现和修订逐条列入 [实施规格](_bmad-output/implementation-artifacts/spec-4-2-maintenance-slots.md)。
- **事后验证** 两个库使用同 ID 的不同角色，验证创建、重叠冲突、取消和重新预约均落在覆盖库，默认库零业务和审计变更。治理专项 43 项通过，全量 168 项通过、1 项日程页性能测试跳过。 [实施提交](https://github.com/YaoZhengwei06020/labreserve-bmad/commit/6d1cb06defc6c4ccfe4343500626be44b8150009) · [实验组原始记录](docs/evidence/experiment-a/treatment-X-US11-log.md)
- **交叉复核（2026-12-08 23:48:53，北京时间）** 刘昊文复核实现提交 6d1cb06，确认维护鉴权、读取和写入与预约使用同一数据库，同设备预约与维护的写锁互斥及双库同 ID 不同角色用例通过。共享会话解析的可选参数和设备详情入口符合 RULE-10 的最小集成边界。四项故事验收均通过，正式评审为 Approve。 [刘昊文的正式评审](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/23#pullrequestreview-6244096094)

## D-023  2026-12-08  修正管理员取消顺序与统一占用审计视图

- **参与者** 罗永煌（复核：刘昊文，已确认 2026-12-09）
- **触发** US-12 的对照组首轮独立评审给出 Request changes，指出全局筛选、审计动作及取消幂等与正式故事验收条件存在差异。 [首轮评审](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/22#pullrequestreview-6243766518)
- **智能体首版方案** 口述需求只要求查询预约、取消他人的预约并记日志。首版因此按预约和成员 ID 筛选，取消前校验原因及排除本人，并复用成员取消动作码。
- **判断与依据** **修改**。FR-13 与 ADR-003 要求从统一占用表查询预约和维护，按用户名和类型等条件筛选。BR-08、RULE-08 要求在事务内先验证会话和管理员角色，再对已取消记录幂等返回；首次取消允许处理本人预约且必须有原因。按 ADR-006 与匹配的数据库连接写 ADMIN_CANCEL_RESERVATION，并在管理页展示最近审计。
- **结果** 管理页增加用户名、类型组合筛选及最近 20 条审计；管理会话、读取与写入统一选择请求的数据库路径。修订独立提交在首版和首轮评分之后。 [代码修订](https://github.com/YaoZhengwei06020/labreserve-bmad/commit/f570d51736db4a8227bb7c8b8a51a01d91238bfa)
- **事后验证** Windows 治理与认证专项 44 项通过，WSL 全量 173 项通过、零跳过。覆盖审计顺序、说明转义、本人取消、空原因重试幂等、锁前会话失效、混合 Accept 登录跳转、隔离库与原子回滚。 [实验过程](docs/evidence/experiment-a/control-Y-US12-log.md)

- **复验确认（2026-12-09 00:16:45，北京时间）** 刘昊文对修订后的四项验收均给出通过，复跑全量 173 项通过、零跳过，并确认 D-021 与 D-023。 [正式复验](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/22#pullrequestreview-6244589497)
- **主分支集成（2026-12-09）** [PR #23](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/23) 后以 Merge Commit 合入 [PR #22](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/22)，保留两组路由、事务和测试。主分支 [49fd078](https://github.com/YaoZhengwei06020/labreserve-bmad/commit/49fd078fbc57bdd6e6a32b4cff39751139cdc8fd) 全量 203 项通过、零跳过；维护占用、预约互斥、取消释放与两类审计联调通过。 [实验度量](docs/evidence/experiment-a/metrics-summary.md) · [主分支 CI](https://github.com/YaoZhengwei06020/labreserve-bmad/actions/runs/48106214492)
