# LiuHaowen · US-08（3-2-create-reservation）BMAD 构建与复核留痕

- **日期**：2026-12-04
- **负责人**：刘昊文（Epic 3）｜ **交叉复核人**：罗永煌
- **AI 宿主工具与模型版本**：Antigravity / Gemini 4 Carbon（BMAD-Method v6.12.1）
- **所用 BMAD 工作流**：`bmad-build`（`render_skill.py` → `step-01-clarify-and-route` → 子代理 `compile-epic-context` → `step-02-plan` `oneshot` → `step-oneshot` 实现与 `blind-hunter` 独立盲审）
- **基线与分支轨迹**：
  - 远端基线提交：`f56f97704400200fce19fe494404e1990b854940`（`origin/main`，已合入 `fix/us01-session-revocation`；`fix/epic3-iso-slot-guard` 仍在途，故本分支同时兼容 `int` 与 `SessionPayload` 会话返回并内建纯日期/秒位拦截，避免合并冲突）
  - 功能分支：`feat/us08-create-reservation`
  - 状态跃迁提交 1：`549c1df`（`chore(US-08): mark 3-2-create-reservation as in-progress`）
- **对话轮数**：2 轮（第 1 轮完成基线评估、状态流转提交、Epic 3 上下文编译、规格与业务/测试实现；第 2 轮针对 Windows 回环套接字环境切至宿主运行 `pytest`，完成 `blind-hunter` 12 项盲审意见分级修订、决策归档与推送）

## 1. 交付产物与过程证据

- **BMAD 上下文与规格产物**：
  - Epic 3 蒸馏上下文：[epic-3-context.md](../../../../_bmad-output/implementation-artifacts/epic-3-context.md)
  - `US-08` 构建规格与盲审处置表：[spec-3-2-create-reservation.md](../../../../_bmad-output/implementation-artifacts/spec-3-2-create-reservation.md)
- **业务实现**：
  - `app/booking/service.py`（静态时间与粒度预检、`write_transaction` `BEGIN IMMEDIATE` 原子写锁、设备状态门禁、`RULE-03` 严格左闭右开重叠判重、`CREATE_RESERVATION` 同连接审计）
  - `app/booking/router.py`（`GET/POST /equipment/{id}/book`、`int`/`SessionPayload` 双契约与 `session_version` 代次鉴权、表单/JSON 显式解析防 `422`、`<input type="datetime-local">` 归一化回显）
  - `app/templates/booking/create.html`（继承 `base.html`，零外部 CDN、零 `localStorage`，含停用禁用态与生效预约凭证回执）
  - `app/main.py`（挂载 `booking_router`，严格遵守 `RULE-10`）
- **自动化测试与实测报告**：
  - 测试套件：`tests/test_booking.py`（43 项参数化正向/反向与安全边界用例；合入 PR #3 后全仓 `63 passed, 1 skipped`）
  - JUnit XML 报告：[lhw-us08.xml](../../test-reports/lhw-us08.xml)
- **人机决策记录**：`decision-log.md` 新增 `D-011`（合入 PR #3 `899d527` 的 `D-010` 后顺延编号；否决 FastAPI 默认 `Form(...)` `422` 校验与盲目 PRG `302` 跳转）

## 2. 对照罗永煌 Sprint 1 待复核清单自检结果

| 清单检查项（源自 `LuoYonghuang-Sprint1-seed-demo/summary.md`） | 自检验证结果 | 对应自动化用例（`tests/test_booking.py`） |
| --- | --- | --- |
| 合法 `30` 分钟和 `240` 分钟、首尾相邻 `[10:00,11:00)` + `[11:00,12:00)`、跨设备同一时段预约及审计成功 | **通过**（含正好 `+7 天` 上界、开始前 1 秒、`Z` 时区折算北京时间） | `test_create_valid_reservation_via_form_writes_slot_and_audit`、`test_valid_boundary_windows_succeed`、`test_adjacent_slots_and_same_member_across_different_equipment_allowed` |
| 起止相同、逆序、`29` 和 `241` 分钟（含 `270` 分钟半点超长）、非半点（`15`/`45` 分）、非 `00` 秒/亚秒、纯日期串、已过去/正当前时刻、超过 `7` 天返回 `HTTP 400` 且预约与审计零新增；停用设备返回 `409`；不存在设备返回 `404` | **通过**（22 组参数化非法时间窗口 + 缺失字段/畸形 JSON/重复字段/控制字符均返回 `400` 且零写入） | `test_invalid_time_windows_return_400_and_write_nothing`、`test_missing_fields_and_invalid_json_return_400_instead_of_422`、`test_disabled_equipment_returns_409_and_missing_equipment_returns_404` |
| 预约与维护重叠返回 `409` 且无新增；已取消时段可重新预约 | **通过**（覆盖 `RESERVATION` 与 `MAINTENANCE` 5 种部分/完全/包含重叠及取消后重约；20 线程压测将在 `US-09` 专项落地） | `test_overlapping_active_reservation_or_maintenance_returns_409_while_cancelled_allows_rebook` |
| 服务使用 `write_transaction`、读取当前时间用 `app.clock.now()`、严格使用 `start_time < end AND end_time > start` 且审计随预约同事务提交/回滚 | **通过**（静态核验 `app/booking/` 零 `datetime.now()` 调用，模拟审计异常验证主表同步回滚） | `test_audit_failure_rolls_back_reservation_in_same_transaction` |

## 3. 人机协作小结（供 `README.docx` 汇总）

- **BMAD 与智能体帮助点**：`compile-epic-context` 将 PRD、6 条 ADR 与 10 条 `project-context` 硬规则高度浓缩为统一实现契约；`step-oneshot` 内置的独立 `blind-hunter` 盲审子代理抓出了非整数路径参数在鉴权前触发 FastAPI `422`、`<input type="datetime-local">` 无法识别 `+08:00` 偏移导致表单清空、以及锁前静态预检未覆盖时长/粒度等深层边界细节。
- **人类与规约纠偏点**：① 否决了框架默认的 `Form(...)` `422` 校验与未挂载跨模块路由时的盲目 `302` 跳转（记录为 `D-011`）；② 针对 `fix/epic3-iso-slot-guard` 与 `origin/main` 并行在途状态，显式实现 `int` / `SessionPayload`（含 `session_version` 代次失效）双兼容鉴权与纯日期串拦截；③ 识别出本机 Windows 沙盒下 `TestClient` 回环 `socketpair` 阻塞问题并切换至宿主环境完成全量验证。

## 关键交互截图

- `01-us08-bmad-build-files.png`：`bmad-build` 产出规格、`app/booking/` 服务路由、模板与测试并运行（路径列已脱敏）
- `02-us08-blind-hunter-review.png`：独立 `blind-hunter` 子代理对变更文件执行静态盲审（路径列已脱敏）
- `03-us08-d011-conflict-and-pytest.png`：同步主干、顺延 `D-011`，全量 63 项回归通过
