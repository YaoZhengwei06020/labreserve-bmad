---
title: 'US-07 查看单设备预约与维护日程表'
type: 'feature'
created: '2026-12-07'
status: 'done'
route: 'oneshot'
review_loop_iteration: 2
context:
  - '{project-root}/_bmad-output/planning-artifacts/project-context.md'
  - '{project-root}/_bmad-output/implementation-artifacts/epic-3-context.md'
  - '{project-root}/_bmad-output/implementation-artifacts/stories/3-1-equipment-schedule.md'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**问题**：系统已完成认证鉴权（Epic 1）、设备目录与详情启停（Epic 2）以及预约创建与高并发原子写锁（US-08、US-09），但尚缺单台设备的按日预约与维护日程表路由 `GET /equipment/{id}/schedule` 及模板页面，导致用户无法在预约前直观浏览指定日期的有效占用与维护窗口，且 `tests/test_nfr_performance.py::test_nfr02_real_pages` 仍在等待该真实路由挂载后解锁 `NFR-02`（P95 ≤ 300ms）全量验收。

**做法**：在 `app/booking/service.py`、`app/booking/router.py`（只读复用已在 `app/main.py` 挂载的 `booking_router`，不触碰他人模块文件）与 `app/templates/booking/schedule.html` 中实现 `GET /equipment/{id}/schedule`：遵循 `RULE-05` 统一服务端权威鉴权（未登录页面 `302` 跳转 `/login?next=...`、JSON 请求返回 `401`），对不存在或超 SQLite `INT64` 范围设备返回 `404`、非法 `date` 参数返回 `400`、未传 `date` 默认取 `app.clock.now()` 所在北京日期；按单日左闭右开窗口 `[YYYY-MM-DDT00:00:00+08:00, 次日T00:00:00+08:00)` 套用 `RULE-03`（`equipment_id = ? AND status = 'ACTIVE' AND start_time < ? AND end_time > ?`）命中 `idx_time_slots_equip_active_range` 复合索引并兼容跨零点维护窗口（拒绝函数前缀过滤），按 `start_time ASC, id ASC` 升序展示 `ACTIVE` 预约与维护（分别标注“预约”与“维护”及 `HH:MM` 起止时间，隐藏 `CANCELLED` 记录，仅投影预约人 `display_name` 而不泄露 `username`/`password_hash` 等无关隐私字段），提供今日起 7 天快捷日期切换与跳预约入口；扩充 `tests/test_booking.py` 覆盖 US-07 全部验收标准，并跑通全量 `pytest` 解锁验证 `NFR-02` P95 ≤ 300ms。

</frozen-after-approval>

## Implementation Notes

- 基线提交 `61b8a3f3c6e2c37cdaaca0512c910d13062fb265`（`origin/main`），切出功能分支 `feat/us07-equipment-schedule`，单独提交 `69ed9803c294e493e11af4234131b215d9c985e5`（`chore(US-07): mark 3-1-equipment-schedule as in-progress`，严守红线 2）。
- 在 `app/booking/service.py` 新增 `parse_schedule_date()`、`build_schedule_quick_dates()`、`default_booking_slot_for_date()` 与 `get_equipment_schedule()`（并在 `app/booking/__init__.py` 导出日程服务接口）：在同一 SQLite WAL 显式只读事务快照内先校验设备存在性（不存在或超 SQLite `INT64` 范围返回 `404`），再严格校验 `YYYY-MM-DD` 公历日期（拦截空白、非定长、紧凑型 `YYYYMMDD`、ISO 周日期、`9999-12-31` 次日上界溢出及重复 `date` 参数并返回 `400`；未传 `date` 默认取 `app.clock.now()` 所在北京日期）；摒弃 `substr(start_time, 1, 10) = ?` 前缀函数过滤，改按单日左闭右开窗口 `[YYYY-MM-DDT00:00:00+08:00, 次日T00:00:00+08:00)` 套用 `RULE-03`（`status = 'ACTIVE' AND start_time < ? AND end_time > ?`）命中 `idx_time_slots_equip_active_range` 复合索引并兼容跨零点及跨多日 `MAINTENANCE` 窗口；SQL 层仅关联投影 `users.display_name`（物理不读取 `username`/`password_hash`/`session_version`），对普通 `MEMBER` 隐藏他人 `RESERVATION` 用途备注而保留公开 `MAINTENANCE` 维护说明与本人预约备注（记录为工程决策 `D-020`，合入 PR #16 `D-017`、PR #14 `D-018` 与 PR #18 `D-019` 后顺延）。
- 在 `app/booking/router.py` 新增 `GET /equipment/{equipment_id}/schedule`（单次捕获请求基准时钟 `request_now`，先执行 `RULE-05` 权威鉴权：未登录页面 `302` 跳转 `/login?next=...`、JSON 请求 `401`，并通过 `run_in_threadpool` 卸载同步 SQLite 读取；对全部 HTML 与 JSON 日程响应统一设置 `Cache-Control: no-store` 防止浏览器/中间缓存留存按账号分级脱敏的备注内容；同时在 `GET /equipment/{equipment_id}/book` 支持可选 `?date=YYYY-MM-DD` 预填未来合法日期时段），同步创建纯净 SSR 模板 `app/templates/booking/schedule.html`（继承 `base.html`、仅引用 `/static/style.css`，区分“预约”与“维护”徽章及 `HH:MM`/跨日起止时间，提供今日起 7 天快捷日期切换、前后天与日期选择器；可用设备主按钮“申请预约”在所选日期可预约时自动携带 `?date=YYYY-MM-DD` 衔接预约表单预填，空日程文案区分可预约日与超出预约窗口日期，停用设备保留既有有效占用展示）。
- 扩充 `tests/test_booking.py` 至 78 项参数化与端到端联调用例（含 PR #17 评审补充的主按钮携带 `?date=` 跳预约预填、超出预约窗口空态文案及 `Cache-Control: no-store` 响应头回归测试），并自动解锁通过 `tests/test_nfr_performance.py::test_nfr02_real_pages`（驱动 `scripts/benchmark_nfr02.py::run_benchmark` 在 50 用户 / 30 设备 / 1000 预约负载下实测：目录页 `P95 = 6.701 ms`、单设备日程页 `P95 = 7.041 ms`，均远优于 `300 ms` 阈值）。合入 `origin/main`（`bc95059`）后全仓 `pytest` 共 `164 passed, 0 skipped, 0 failed`，归档 `docs/evidence/test-reports/lhw-us07-nfr02.json`、`lhw-us07-nfr02-report.md` 与脱敏 `lhw-us07.xml`。

## Review Triage Log

| 独立盲审发现（`blind-hunter`） | 判定及处置 |
| --- | --- |
| `is_cross_day` 以日期字符串前缀判定，导致合法单日晚间时段 `[22:00, 次日 00:00)` 在当日被误标为 `（跨日）`，违背 `BR-03` 左闭右开语义。 | `medium`（已修补）。改为 `start_iso < window_start_iso or end_iso > window_end_iso` 严格按当日左闭右开窗口 `[00:00, 次日 00:00)` 判定跨日，单日晚间至零点时段展示 `22:00 – 次日日期 00:00` 且不标 `（跨日）`，补充回归单测。 |
| `get_equipment_schedule()` 未接收 `viewer_user_id` 区分记录归属，导致普通 `MEMBER` 查看日程时连本人提交的预约 `purpose` 也被隐藏，与文档描述不符。 | `medium`（已修补）。新增可选 `viewer_user_id` 参数并在内部比对归属（仍不向输出字典暴露 `user_id`），使普通成员可见公开维护说明与本人预约备注、隐藏他人预约备注，`ADMIN` 可见全部备注，补充本人与他人的双向断言。 |
| 从日程页切换至未来日期后点击预约缺少日期上下文传递，`GET /equipment/{id}/book` 不支持 `?date=YYYY-MM-DD` 预填；以及 PR #17 交叉评审（`yonghuangluo`）指出主按钮“申请预约”本身未携带 `?date=` 且超出预约窗口日期的空态提示仍引导点击“申请预约”。 | `medium`（已修补）。新增 `default_booking_slot_for_date()` 支持 `/book?date=YYYY-MM-DD` 预填，并按 PR #17 评审意见令主按钮“申请预约”在 `can_book_selected_date` 为真时直接携带 `?date=YYYY-MM-DD`，同时将超出预约窗口日期的空态文案更新为“不在可预约时间窗口内”，补充跟进主按钮 `href` 至预约表单预填的回归测试。 |
| `build_schedule_quick_dates()` 仅生成 `today` 至 `today + 6` 共 7 个自然日，未单独列出第 8 个自然日 `today + 7`。 | `false`（不成立）。`FR-07` 与需求规约明确要求“今日起 7 天快捷日期切换”（即今日起连续 7 个自然日按钮），且页面紧邻提供“后一天”按钮与 `<input type="date">` 日期选择器，可一键直达 `today + 7` 及任意公历日期。 |
| 单次 HTTP 请求内多次调用 `app.clock.now()` 存在跨零点/跨半点边界抖动风险，且非法日期 `400` 页 `<title>` 回退渲染 `today_date` 误标为今日日程。 | `medium`（已修补）。在 `equipment_schedule_page` 与 `booking_form_page` 入口单次捕获 `request_now` 并透传至查询、快捷日期与表单上下界计算；修正 `schedule.html` `<title>` 仅在 `selected_date` 非空时拼接日期。 |
| `get_equipment_schedule()` 先查 `equipment` 再查 `time_slots` 未置于同一只读事务快照；另指出鉴权与查询分两次建连及 `app/db.py` 重复执行 `PRAGMA`。 | 前半 `low`（已修补）：在 `read_connection` 内显式开启 `BEGIN` / `ROLLBACK` 只读事务固定单一 WAL 快照；后半 `false`（不采纳）：`app/db.py` 与 `app/auth/deps.py` 属冻结公共层与 Epic 1 模块（受 `RULE-10` 边界约束禁止跨模块改动），且 1000 条数据下实测 P95 仅 `7.04 ms`（阈值 `300 ms`）。 |
| 日程 JSON 响应缺少 `display_start`、`display_end`、`prev_date`、`next_date`、`quick_dates`，`viewer_role` 未做枚举白名单校验，`__init__.py` 漏导出 `build_schedule_quick_dates`。 | `low`（已修补）。补齐 JSON 响应展示字段与分页导航元数据，在 `get_equipment_schedule()` 对非法 `viewer_role` 显式抛出 `BookingValidationError`，并在 `app/booking/__init__.py` 导出 `build_schedule_quick_dates`。 |
| `_extract_booking_payload()` 未显式调用 `await form.close()`；另质疑 `_normalize_user_candidate` 缺省属性处理及未登录 `POST` 默认 `Accept: */*` 返回 `401` JSON。 | 前项 `low`（已修补）：通过 `try ... finally: await form.close()` 及时释放表单临时句柄；后两项 `false`（不成立）：`app/auth/service.py:20-28,69-75` 已强制校验并返回权威 `is_active` 与 `session_version`，现有兼容分支与 `POST` `401` 响应均由 `US-08`/`US-09` 契约测试锁定。 |
| `schedule.html` 日期输入框缺少 `min="0001-01-01"`，停用设备常态提示复用红色 `alert-error` 与 `400` 错误框视觉冲突，表头 `<th>` 缺少 `scope="col"`。 | `low`（已修补）。补充 `min="0001-01-01"` 与表头 `scope="col"`，并将停用设备常态提示调整为琥珀色警告样式以区分表单错误横幅。 |
| `tests/test_booking.py` 缺少从 `detail.html` → 日程页 → 预约提交 → 日程回显的端到端联调、单日晚间至零点时段当日非跨日断言、极值日期前后天按钮隐藏断言，且 `app.state.db_path` 还原未 `delattr`。 | `medium`（已修补）。修正 `delattr(client.app.state, "db_path")` 清理逻辑，补充本人预约备注可见性断言，并新增 `test_us07_end_to_end_detail_to_schedule_to_book_evening_midnight_and_date_extremes` 完整覆盖上述场景。 |
| `spec-3-1-equipment-schedule.md` 状态待收口为 `done`，且需在文档中说明 `scripts/benchmark_nfr02.py` 由 `test_nfr02_real_pages` 驱动及半开区间替代 `substr` 决策。 | `medium`（已修补）。本规格已收口为 `done`，并在 `lhw-us07-nfr02-report.md`、`decision-log.md`（`D-020`）、`docs/traceability.md` 与 `LiuHaowen-US07/summary.md` 完整记录。 |
| PR #17 交叉评审（`yonghuangluo`）：同一日程地址会按登录账号分级展示本人/管理员可见的预约用途备注，但 HTML 与 JSON 响应未设置禁止缓存头。 | `medium`（已修补）。在 `app/booking/router.py` 对 `GET /equipment/{id}/schedule` 的全部 HTML 与 JSON 响应统一设置 `Cache-Control: no-store`，并在 `tests/test_booking.py` 增加响应头断言。 |
