# 系统架构设计与决策记录（Architecture & ADRs）：LabReserve

> **BMAD 阶段**：Phase 3 · 方案设计（`bmad-architecture`）  
> **日期**：2026-12-04  
> **上游基线**：[product-brief.md](product-brief.md) · [PRD.md](PRD.md)  
> **负责人**：姚政伟  
> **状态**：`ACCEPTED`（作为 Story 拆分与 4 人并行实施的统一架构约束）

---

## 1. 架构总览与模块划分

LabReserve 采用**进程内模块化单体（Modular Monolith）+ 服务端模板渲染（SSR）+ 单文件 SQLite（WAL 模式）**架构。4 位成员分别负责 4 个高内聚、低耦合的业务包，共享冻结的公共核心层（`app/db.py`、`app/schema.sql`、`app/clock.py`、`app/security.py`、`app/config.py`），最大限度消除多人并行分支的代码与数据库迁移冲突。

```text
Browser / HTTP Client
        │
        ▼
┌──────────────────────────────────────────────────────────┐
│  FastAPI App (app/main.py) + Jinja2 SSR + Static CSS     │
├────────────┬─────────────┬──────────────┬────────────────┤
│ app/auth   │app/equipment│ app/booking  │ app/governance │
│ (郑焰)     │ (姚政伟)    │ (刘昊文)     │ (罗永煌)       │
│ Epic 1     │ Epic 2      │ Epic 3       │ Epic 4         │
└─────┬──────┴──────┬──────┴───────┬──────┴───────┬────────┘
      └─────────────┴──────┬───────┴──────────────┘
                           ▼
┌──────────────────────────────────────────────────────────┐
│  Shared Core: db.py (BEGIN IMMEDIATE) · clock.py ·       │
│               security.py (scrypt/cookie) · config.py    │
└──────────────────────────┬───────────────────────────────┘
                           ▼
┌──────────────────────────────────────────────────────────┐
│  SQLite3 (WAL + busy_timeout=5000 + foreign_keys=ON)     │
│  4 Frozen Tables: users · equipment · time_slots ·       │
│                   audit_logs                             │
└──────────────────────────────────────────────────────────┘
```

---

## 2. 冻结数据模型（`app/schema.sql`）

Phase 3 一次性冻结全部 4 张表，避免 4 人并行开发产生迁移脚本冲突：

### 2.1 `users`（用户表）
| 列名 | 类型与约束 | 说明 |
| --- | --- | --- |
| `id` | `INTEGER PRIMARY KEY AUTOINCREMENT` | 主键 |
| `username` | `TEXT NOT NULL UNIQUE` | 登录用户名（亦作为演示脚本幂等去重键） |
| `display_name` | `TEXT NOT NULL` | 页面展示姓名 |
| `password_hash` | `TEXT NOT NULL` | `scrypt$<salt_hex>$<hash_hex>` 加盐哈希 |
| `role` | `TEXT NOT NULL CHECK (role IN ('MEMBER', 'ADMIN'))` | 权威业务角色 |
| `is_active` | `INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))` | 1 启用，0 禁用 |
| `session_version` | `INTEGER NOT NULL DEFAULT 0 CHECK (session_version >= 0)` | 当前有效会话代次；退出登录时递增以吊销旧令牌 |
| `created_at` | `TEXT NOT NULL` | 北京时间 ISO-8601（`+08:00`） |

### 2.2 `equipment`（共享设备表）
| 列名 | 类型与约束 | 说明 |
| --- | --- | --- |
| `id` | `INTEGER PRIMARY KEY AUTOINCREMENT` | 主键 |
| `code` | `TEXT NOT NULL UNIQUE` | 全局唯一设备编号（如 `E001`、`DEMO-E001`，亦作去重键） |
| `name` | `TEXT NOT NULL` | 设备名称 |
| `location` | `TEXT NOT NULL DEFAULT ''` | 存放房间/位置 |
| `description` | `TEXT NOT NULL DEFAULT ''` | 规格与使用说明 |
| `status` | `TEXT NOT NULL DEFAULT 'AVAILABLE' CHECK (status IN ('AVAILABLE', 'DISABLED'))` | 设备可用状态 |
| `created_at` | `TEXT NOT NULL` | 创建时间（`+08:00`） |
| `updated_at` | `TEXT NOT NULL` | 最后更新时间（`+08:00`） |

### 2.3 `time_slots`（统一时段占用表：预约 + 维护）
| 列名 | 类型与约束 | 说明 |
| --- | --- | --- |
| `id` | `INTEGER PRIMARY KEY AUTOINCREMENT` | 主键 |
| `equipment_id` | `INTEGER NOT NULL REFERENCES equipment(id)` | 所属设备 |
| `user_id` | `INTEGER NOT NULL REFERENCES users(id)` | 预约人（维护记录为创建管理员） |
| `slot_type` | `TEXT NOT NULL CHECK (slot_type IN ('RESERVATION', 'MAINTENANCE'))` | 占用类型 |
| `status` | `TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'CANCELLED'))` | 占用状态 |
| `start_time` | `TEXT NOT NULL` | 区间起点（含，`YYYY-MM-DDTHH:MM:SS+08:00`） |
| `end_time` | `TEXT NOT NULL` | 区间终点（不含，`end_time > start_time`） |
| `purpose` | `TEXT NOT NULL DEFAULT ''` | 预约用途或维护说明 |
| `cancel_reason` | `TEXT` | 取消原因（管理员取消必填） |
| `cancelled_by` | `INTEGER REFERENCES users(id)` | 执行取消的操作人 |
| `cancelled_at` | `TEXT` | 取消时间（`+08:00`） |
| `created_at` | `TEXT NOT NULL` | 创建时间（`+08:00`） |

- **检查约束**：`start_time` 与 `end_time` 均通过 `length(...) = 25 AND ... GLOB 'YYYY-MM-DDTHH:MM:SS+08:00'` 强制为标准北京时间 ISO 字符串，且满足 `CHECK (end_time > start_time)`，从存储层保证 `RULE-03` 字典序区间比较与真实时间序严格一致。
- **核心索引**：
  - `idx_time_slots_equip_active_range ON time_slots(equipment_id, status, start_time, end_time)`（加速冲突检测与单设备日程查询，支撑 `NFR-01`、`NFR-02`）
  - `idx_time_slots_user_created ON time_slots(user_id, start_time DESC)`（加速“我的预约”查询）
  - `uq_time_slots_active_exact UNIQUE(equipment_id, start_time, end_time) WHERE status = 'ACTIVE'`（部分唯一索引，既是完全相同时段双订的数据库底线兜底，也为 `seed_demo.py` 重复运行提供天然去重键）

### 2.4 `audit_logs`（同事务业务审计表）
| 列名 | 类型与约束 | 说明 |
| --- | --- | --- |
| `id` | `INTEGER PRIMARY KEY AUTOINCREMENT` | 主键 |
| `actor_id` | `INTEGER NOT NULL REFERENCES users(id)` | 操作人 ID |
| `action` | `TEXT NOT NULL` | 动作码（`CREATE_EQUIPMENT` / `UPDATE_EQUIPMENT` / `ENABLE_EQUIPMENT` / `DISABLE_EQUIPMENT` / `CREATE_RESERVATION` / `CANCEL_RESERVATION` / `ADMIN_CANCEL_RESERVATION` / `CREATE_MAINTENANCE` / `CANCEL_MAINTENANCE`） |
| `target_type` | `TEXT NOT NULL` | `EQUIPMENT` 或 `TIME_SLOT` |
| `target_id` | `INTEGER NOT NULL` | 目标记录 ID |
| `reason` | `TEXT NOT NULL DEFAULT ''` | 变更/取消原因摘要 |
| `created_at` | `TEXT NOT NULL` | 记录时间（`+08:00`） |

---

## 3. 统一 URL 与路由契约（4 人并行防冲突约定）

| 模块（负责人） | 方法与路径 | 功能与对应需求 | 鉴权 |
| --- | --- | --- | --- |
| 公共（组长） | `GET /health` | 进程探活 | 公开 |
| 公共（组长） | `GET /` | 已登录跳 `/equipment`，未登录跳 `/login` | 公开 |
| `app/auth`（郑焰） | `GET /login`, `POST /login` | 登录页与凭证提交（`FR-01`） | 公开 |
| `app/auth`（郑焰） | `POST /logout` | 退出并清除会话（`FR-01`） | 登录 |
| `app/auth`（郑焰） | `GET /profile`, `GET /api/me` | 个人中心与当前用户 JSON（`FR-03`） | 登录 |
| `app/equipment`（姚政伟） | `GET /equipment` | 设备目录与状态/关键字筛选（`FR-04`、`NFR-02`） | 登录 |
| `app/equipment`（姚政伟） | `GET /equipment/{id}` | 设备详情与未来有效占用计数（`FR-04`、`FR-06`） | 登录 |
| `app/equipment`（姚政伟） | `GET/POST /equipment/new`, `GET/POST /equipment/{id}/edit` | 新增与编辑设备（`FR-05`） | `ADMIN` |
| `app/equipment`（姚政伟） | `POST /equipment/{id}/status` | 启用/停用设备并记审计（`FR-06`） | `ADMIN` |
| `app/booking`（刘昊文） | `GET /equipment/{id}/schedule` | 单设备按日/周日程页（`FR-07`、`NFR-02`） | 登录 |
| `app/booking`（刘昊文） | `POST /equipment/{id}/book` | 提交预约与并发原子锁定（`FR-08`、`FR-09`、`FR-10`、`NFR-01`） | 登录 |
| `app/governance`（罗永煌） | `GET /my-bookings`, `POST /bookings/{id}/cancel` | 我的预约与开始前自主取消（`FR-11`） | 登录 |
| `app/governance`（罗永煌） | `GET/POST /equipment/{id}/maintenance`, `POST /maintenance/{id}/cancel` | 管理员维护窗口创建与取消（`FR-12`，实验 A：X） | `ADMIN` |
| `app/governance`（罗永煌） | `GET /admin/bookings`, `POST /admin/bookings/{id}/cancel` | 管理员全量筛选、异常取消与审计日志（`FR-13`，实验 A：Y） | `ADMIN` |

---

## 4. 架构决策记录（ADR-001 ~ ADR-006）

> 按课程要求，每条 ADR 均明确记录**被否决的备选方案及否决理由**，并回指具体 `FR` / `NFR` / 约束。

### ADR-001：采用 FastAPI + Jinja2 服务端渲染模块化单体（`Status: ACCEPTED`）
- **背景**：项目需在 9 天内由 4 人交付涵盖认证、设备、预约、治理的完整系统，同时满足评审机按 `README.md` 快速启动和 `NFR-02`（P95 ≤ 300ms）。
- **决策**：采用 **FastAPI + Jinja2 服务端模板 + 本地静态 CSS** 的模块化单体架构，后端直接输出完整 HTML 页面及必要 JSON 状态码（如 `409`、`401`、`403`）。
- **被否决的备选方案与否决理由**：
  1. **React / Vue + REST API 前后端分离**：否决。引入 Node 构建链、跨域配置、前端状态管理与前后端接口联调，在 9 天 4 人小项目上显著增加偶然复杂度（对应 `product-brief.md` 约束 1、2 及决策 `D-005`）。
  2. **微服务拆分为用户/设备/预约三个服务**：否决。单实验室 ≤50 人规模完全不需要分布式服务治理，跨服务事务反而让并发一致性（`NFR-01`）变得更脆弱。
- **影响与代价**：页面交互以标准表单提交和轻量刷新为主，但零前端构建开销、模块边界清晰、测试可直接用 `TestClient` 端到端覆盖 HTML 与状态码。
- **追踪**：`FR-01`~`FR-13`、`NFR-02`、`D-005`。

### ADR-002：采用单文件 SQLite（WAL 模式）替代 PostgreSQL 17（`Status: ACCEPTED`）
- **背景**：项目前期方案曾尝试使用 PostgreSQL 17（GiST 排斥约束），但在多台 Windows 学生机上暴露了运行包部署繁琐、中文路径初始化失败及依赖外部服务等问题；同时 `product-brief.md` 约束 2 明确实验室管理员无专职数据库运维能力。
- **决策**：采用 Python 标准库内置的 **SQLite3**，开启 **WAL（Write-Ahead Logging）模式**、`PRAGMA foreign_keys = ON` 与 `PRAGMA busy_timeout = 5000`，通过统一 `app/schema.sql` 建表。
- **被否决的备选方案与否决理由**：
  1. **PostgreSQL 17（本机或 Docker 部署）**：否决。虽有 GiST 排斥约束优势，但要求 4 位组员和评审老师均具备 PostgreSQL/Docker 运行环境，违反“零专职运维 + 2 分钟可复现”约束（见决策 `D-006`）。
  2. **MySQL 8 / 外部托管云数据库**：否决。同样引入外部服务配置与网络依赖，不利于离线可复现测试。
- **影响与代价**：SQLite 写操作为库级串行化，不适合跨多机水平扩展；但在单实验室 20–50 人、10–30 台设备场景下，WAL 支持高并发读 + 毫秒级事务写，完全满足 `NFR-01` 与 `NFR-02`。
- **追踪**：`FR-04`~`FR-13`、`NFR-01`、`NFR-02`、`D-006`。

### ADR-003：预约与维护统一存入 `time_slots` 表实现单一互斥真相源（`Status: ACCEPTED`）
- **背景**：`BR-05`、`FR-10`、`FR-12` 要求同一设备的有效预约（`RESERVATION`）与有效维护（`MAINTENANCE`）彼此完全互斥。
- **决策**：将预约与维护统一建模为 `time_slots` 表的记录，通过 `slot_type`（`RESERVATION`/`MAINTENANCE`）和 `status`（`ACTIVE`/`CANCELLED`）区分，冲突检测只需对单表执行同一条区间查询。
- **被否决的备选方案与否决理由**：
  1. **拆分为 `reservations` 与 `maintenance_windows` 两张独立表**：否决。每次预约和维护写入都要同时锁查两张表，极易在多人开发时出现一侧漏查另一张表的集成缺陷，且日程查询需要做 `UNION`。
- **影响与代价**：维护记录复用了 `user_id`（存创建管理员）与 `purpose`（存维护说明），换取全系统唯一冲突检测逻辑与简洁日程查询。
- **追踪**：`FR-06`、`FR-07`、`FR-08`、`FR-10`、`FR-11`、`FR-12`、`NFR-01`。

### ADR-004：采用数据库级 `BEGIN IMMEDIATE` 写事务锁保障并发防双订（`Status: ACCEPTED`）
- **背景**：`FR-10` 与 `NFR-01` 要求 20 个并发请求同时抢占同一设备重叠时段时，严格 1 成功、19 返回 `HTTP 409`，且 0 次 `database is locked` 500 错误。
- **决策**：在 `app/db.py` 统一封装 `write_transaction()` 上下文管理器：每个写操作开启独立连接（`isolation_level=None`），显式执行 `BEGIN IMMEDIATE` 在进入检查前即获取 SQLite RESERVED 写锁，配合 `busy_timeout=5000ms` 排队等待，在事务内依次校验设备 `AVAILABLE` → 查询 `time_slots` 重叠 → 插入记录 → 写入 `audit_logs` → `COMMIT`。
- **被否决的备选方案与否决理由**：
  1. **仅使用 SQLite 默认 `DEFERRED` 事务（先 `SELECT` 后 `INSERT`）**：否决。并发连接会同时通过 `SELECT` 读快照并试图升级为写锁，直接触发不可等待的 `SQLITE_BUSY` 死锁（`database is locked`）或竞态双订。
  2. **仅使用 Python 进程内 `threading.Lock`**：否决。一旦使用多 Worker 进程部署或跨进程测试，进程内锁立刻失效；数据库级 `BEGIN IMMEDIATE` 同时对多线程和多进程均生效（见决策 `D-007`）。
- **影响与代价**：写请求在数据库层串行排队，单次写耗时约 1–3ms，20 并发请求可在 100ms 内全部安全完成并准确返回 1 次成功 + 19 次 `409`。
- **追踪**：`FR-06`、`FR-08`、`FR-10`、`FR-11`、`FR-12`、`NFR-01`、`D-007`。

### ADR-005：采用标准库 `hashlib.scrypt` + `itsdangerous` 签名 HttpOnly 会话 Cookie（`Status: ACCEPTED`）
- **背景**：`FR-01`、`FR-02`、`NFR-03` 要求安全密码存储、不可篡改会话与零环境安装坑。
- **决策**：密码哈希封装在 `app/security.py`，采用 Python 标准库 `hashlib.scrypt`（随机 16 字节盐 + `hmac.compare_digest` 恒定时间比对）；登录态使用 `itsdangerous.URLSafeTimedSerializer` 签名的 `HttpOnly; SameSite=Lax` Cookie，令牌同时携带 `user_id` 与 `session_version`。每次受保护请求必须回查数据库 `users` 表的 `is_active`、`role` 与 `session_version`；`POST /logout` 在同一事务内递增 `session_version` 后再清除 Cookie，使被重放的旧 Cookie 立即失效。
- **被否决的备选方案与否决理由**：
  1. **前端 `localStorage` 存 JWT**：否决。SSR 表单页面无需前端 JS 管理令牌，且 `localStorage` 易受 XSS 窃取，同时无状态 JWT 难以立即感知账号禁用或角色变更。
  2. **第三方 `passlib[bcrypt]` 扩展**：否决。在 Windows 与新版 Python 环境下 `bcrypt`/`passlib` 常出现兼容与编译故障；标准库 `scrypt` 零外部依赖且密码学强度更高（见决策 `D-008`）。
  3. **仅清除浏览器 Cookie、不维护会话代次**：否决。清除客户端 Cookie 不能阻止攻击者重放已复制的旧令牌，无法满足 `US-01` 的退出失效验收标准（见决策 `D-009`）。
- **影响与代价**：每次受保护请求多一次按主键查询 `users`（微秒级），并以一次轻量 `UPDATE` 换取账号禁用及退出登录立即生效。
- **追踪**：`FR-01`、`FR-02`、`FR-03`、`NFR-03`、`D-008`、`D-009`。

### ADR-006：业务写入与审计日志同步同事务提交/回滚（`Status: ACCEPTED`）
- **背景**：`BR-08`、`FR-06`、`FR-11`、`FR-12`、`FR-13` 要求每次预约、取消、设备启停与维护变更均留下可信审计记录，不能出现“业务成功但审计丢失”或“业务失败却多出审计”。
- **决策**：在 `app/db.py` 提供 `record_audit(conn, ...)`，要求所有状态变更必须在同一 `write_transaction()` 的同一个 `conn` 内写业务表和 `audit_logs` 表，同提交同回滚。
- **被否决的备选方案与否决理由**：
  1. **异步消息队列（Celery / Redis）或 FastAPI `BackgroundTasks` 异步写日志**：否决。引入 Redis/Broker 违背零运维约束，而 `BackgroundTasks` 脱离原数据库事务，主事务回滚或进程异常退出时会导致审计与业务状态不一致（见决策 `D-008`）。
- **影响与代价**：单次写操作多一条轻量 `INSERT INTO audit_logs`，延迟增加不足 0.5ms，换取 100% 强一致审计追踪。
- **追踪**：`FR-05`、`FR-06`、`FR-08`、`FR-11`、`FR-12`、`FR-13`、`D-008`。

---

## 5. 可测试性设计（时钟注入与隔离测试库）

- **可控时钟（`app/clock.py`）**：统一暴露 `now() -> datetime`（固定 `Asia/Shanghai` 时区），支持测试中通过 `set_clock(fixed_dt)` / `reset_clock()` 精确冻结当前时间，直接满足 `FR-09`（提前 7 天边界）和罗永煌 `docs/us-10-acceptance-draft.md` 中“预约正好开始 / 已开始禁止取消”的确定性测试。
- **隔离测试库（`tests/conftest.py`）**：通过 `LABRESERVE_DB_PATH` 环境变量或 `app.state.db_path` 将每个测试用例指向 `tmp_path` 下独立临时 SQLite 文件，保证测试互不污染且不触碰本地演示库。
