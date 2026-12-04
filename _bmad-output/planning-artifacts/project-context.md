# 项目实现上下文与硬性规约（Project Context）

> **BMAD 阶段**：Phase 3 · 方案设计（供 `bmad-build` 与 `bmad-code-review` 必读）  
> **日期**：2026-12-04  
> **状态**：`ACTIVE`（全组 4 人与全部 AI 智能体必须严格遵守；`bmad-code-review` 与实验 A 按本文件逐条统计违规次数）

---

## 1. 锁定技术栈与版本范围

| 组件 | 版本约定 | 说明 |
| --- | --- | --- |
| Python | `3.11 / 3.12 / 3.13+`（CI 覆盖 3.12、3.13） | 统一 UTF-8 编码与纯英文仓库路径 |
| FastAPI | `>=0.115, <1.0` | 模块化 `APIRouter` 注册 |
| Uvicorn | `>=0.32, <1.0` | 本地开发与评审启动服务 |
| Jinja2 | `>=3.1, <4.0` | 服务端 HTML 模板渲染 |
| python-multipart | `>=0.0.12, <1.0` | HTML Form 提交解析 |
| itsdangerous | `>=2.2, <3.0` | 签名 Session Cookie |
| SQLite3 | Python 内置标准库 | 启用 `WAL` + `busy_timeout=5000` + `foreign_keys=ON` |
| pytest + httpx | `pytest >=8.3`, `httpx >=0.27` | 功能、并发、性能与安全全量回归 |
| BMAD-Method | `6.12.1`（`core` + `bmm`） | 团队共享配置位于 `_bmad/custom/config.toml` |

---

## 2. 10 条“智能体猜不到”的强制实现规约（RULE-01 ~ RULE-10）

> 以下规则均对应具体工程约束或容易翻车的坑；任何违反都会在 `bmad-code-review` 中被直接标为缺陷并要求返工。

- **RULE-01（强制使用 `write_transaction` 获取 `BEGIN IMMEDIATE` 锁）**：所有写入 `time_slots` 或修改 `equipment.status` 的业务操作，必须使用 `app.db.write_transaction()`（内部执行 `BEGIN IMMEDIATE`）；**禁止**在路由函数内直接用默认 `sqlite3.connect()` 隐式事务执行“先查后插”，也**禁止**仅用 Python `threading.Lock` 代替数据库写事务锁。（关联 `ADR-004`、`NFR-01`）
- **RULE-02（北京时间 ISO 字符串与可控时钟）**：所有时间字段在数据库统一存为带 `+08:00` 的 ISO-8601 字符串（`YYYY-MM-DDTHH:MM:SS+08:00`），业务层获取“当前时间”**必须**调用 `app.clock.now()`；**禁止**在 `app/` 业务代码中直接调用 `datetime.now()` 或 `datetime.utcnow()`，确保时间边界测试可控。（关联 `BR-03`、`FR-09`、`US-10`）
- **RULE-03（左闭右开严格区间重叠公式）**：判定两个时段 `[a_start, a_end)` 与 `[b_start, b_end)` 重叠时，SQL 必须严格写为 `status = 'ACTIVE' AND start_time < ? AND end_time > ?`；**禁止**使用 `<=` 或 `>=`，确保 `10:00–11:00` 与 `11:00–12:00` 相邻预约不被误判为冲突。（关联 `BR-03`、`FR-10`）
- **RULE-04（禁止静默自动取消他人预约）**：管理员停用设备（`FR-06`）或新建维护时段（`FR-12`）时，**严禁**自动将冲突或未来已有预约改为 `CANCELLED`；停用仅拒新单并提示未来占用数，维护冲突一律返回 `HTTP 409` 整体拒绝。（关联 `D-004`、`BR-06`、`BR-07`）
- **RULE-05（服务端实时回查权威身份与会话代次）**：所有鉴权必须从已验签会话取出 `user_id` 与 `session_version`，回查 `users` 表的 `role`、`is_active` 与当前 `session_version`；任一不匹配即视为未登录。**严禁**读取表单/查询参数/Header 里的 `role`、`username`、`user_id` 来替代当前用户身份，且**严禁**返回他人数据或允许 `MEMBER` 调用 `ADMIN` 接口。（关联 `ADR-005`、`FR-02`、`FR-03`、`NFR-03`、`D-009`）
- **RULE-06（禁用第三方密码 C 扩展，统一使用 `app/security.py`）**：密码哈希与校验必须统一调用 `app.security.hash_password()` 和 `app.security.verify_password()`（基于标准库 `hashlib.scrypt`）；**禁止**在 `requirements.txt` 引入 `bcrypt`、`passlib`、`argon2-cffi` 等编译依赖，**禁止**在错误提示、模板或日志中回显明文密码或区分“用户不存在/密码错误”。（关联 `ADR-005`、`FR-01`、`NFR-03`）
- **RULE-07（同连接同事务写审计日志）**：每次创建/编辑/启停设备、创建/取消预约、创建/取消维护，必须在同一个 `write_transaction()` 连接内调用 `app.db.record_audit(conn, ...)`；**禁止**在主事务 `commit` 之后另起连接或使用 `BackgroundTasks` 异步写审计。（关联 `ADR-006`、`BR-08`）
- **RULE-08（取消操作先鉴权再幂等，不重复写审计）**：取消预约或取消维护时，必须**先校验归属与角色权限**（越权优先返回 `HTTP 403`）；若记录已处于 `CANCELLED` 状态，保持幂等返回成功且保留原始 `cancel_reason`/`cancelled_at`，**禁止**新增第二条成功审计日志。（关联 `BR-08`、`FR-11`、`FR-12`、`FR-13`）
- **RULE-09（SSR 纯净约束，禁止 CDN 与前端构建）**：所有 HTML 页面必须继承 `app/templates/base.html` 并仅引用本地 `/static/style.css`；**禁止**在模板中引入外部 CDN（如 `cdn.jsdelivr.net`、`unpkg.com`），**禁止**引入 `npm`/React/Vue 打包构建或使用 `localStorage` 存令牌。（关联 `ADR-001`、`ADR-005`）
- **RULE-10（模块边界与测试先行纪律）**：各成员业务代码必须放在自己负责的子包（`app/auth/`、`app/equipment/`、`app/booking/`、`app/governance/`）及对应模板子目录，仅在 `app/main.py` 追加一行 `app.include_router(...)`；每个 Story PR 必须附带可自动验证的 `pytest` 测试用例，**禁止**将“手动浏览器点过”当作唯一验收证据。（关联 `PROJECT_PLAN.md`）
