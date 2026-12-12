# LiuHaowen · US-07（3-1-equipment-schedule）BMAD 构建与复核留痕

- **日期**：2026-12-07
- **负责人**：刘昊文（Epic 3）｜ **交叉复核人**：罗永煌
- **AI 宿主工具与模型版本**：Antigravity / Gemini 4 Carbon (High)（BMAD-Method v6.12.1）
- **所用 BMAD 工作流**：`bmad-build`（`render_skill.py` → `step-01-clarify-and-route` 复用有效 `epic-3-context.md` 与 `US-08`/`US-09` 连续性上下文 → `step-02-plan` `oneshot` → `step-oneshot` 实现与 `blind-hunter` 独立静态盲审）
- **基线与分支轨迹**：
  - 远端基线提交：`61b8a3f3c6e2c37cdaaca0512c910d13062fb265`（`origin/main`）
  - 功能分支：`feat/us07-equipment-schedule`
  - 状态跃迁提交 1：`69ed9803c294e493e11af4234131b215d9c985e5`（`chore(US-07): mark 3-1-equipment-schedule as in-progress`，严守红线 2 单独提交）
- **对话轮数**：2 轮（第 1 轮完成 `GET /equipment/{id}/schedule` 实现、77 项单测、`NFR-02` 1000 条预约实测、`blind-hunter` 11 项盲审修补与 PR #17 提交；第 2 轮同步 `origin/main` `bc95059` 顺延 `D-020`，并响应罗永煌 PR #17 交叉评审修补主按钮 `?date=` 衔接、超出窗口空态提示与 `Cache-Control: no-store` 缓存头，全仓 164 项回归全绿）

## 1. 交付产物与过程证据

- **BMAD 规格与盲审处置表**：
  - [spec-3-1-equipment-schedule.md](../../../../_bmad-output/implementation-artifacts/spec-3-1-equipment-schedule.md)
- **业务实现（严格遵守 `RULE-10` 模块边界，零触碰他人模块文件）**：
  - `app/booking/service.py`（`parse_schedule_date`、`build_schedule_quick_dates`、`default_booking_slot_for_date`、`get_equipment_schedule`：同一 WAL 只读事务快照内先验设备存在性 `404` 再验严格 `YYYY-MM-DD` 日期 `400`，按单日左闭右开窗口 `[YYYY-MM-DDT00:00:00+08:00, 次日T00:00:00+08:00)` 套用 `RULE-03` 命中 `idx_time_slots_equip_active_range` 并覆盖跨零点/跨多日维护，SQL 白名单仅关联 `users.display_name` 并对普通 `MEMBER` 隐藏他人预约备注）
  - `app/booking/router.py`（`GET /equipment/{equipment_id}/schedule`：遵循 `RULE-05` 权威会话鉴权、未登录浏览器 `302` 跳 `/login?next=...`、JSON 请求 `401`；单次捕获请求时钟 `request_now` 并通过 `run_in_threadpool` 卸载同步 SQLite 读取；对 HTML 与 JSON 日程响应统一设置 `Cache-Control: no-store`；支持 `GET /equipment/{id}/book?date=YYYY-MM-DD` 日期上下文预填）
  - `app/booking/__init__.py`（导出 `get_equipment_schedule`、`parse_schedule_date`、`build_schedule_quick_dates`）
  - `app/templates/booking/schedule.html`（遵循 `RULE-09` 继承 `base.html` 并仅引用本地 `/static/style.css`，清晰区分“预约”与“维护”徽章及 `HH:MM`/跨日时间标签，提供今日起 7 天快捷切换、前后天与日期选择器；主按钮“申请预约”在可预约日期自动携带 `?date=YYYY-MM-DD`，空日程文案区分可预约日与超出窗口日期，停用设备保留既有占用展示）
- **自动化测试与 `NFR-02` 性能实测证据**：
  - 功能、索引计划与隐私脱敏测试：`tests/test_booking.py`（全文件共 **78 项**通过，新增 US-07 鉴权门禁、有效预约/维护升序与已取消隐藏、相邻时段与零点边界、跨零点/跨多日维护及 `EXPLAIN QUERY PLAN` 索引命中、可控北京时钟默认日期与 7 天快捷链接、12 组非法日期 `400`、5 组无效/超 `INT64` 设备 ID `404`、成员/本人/管理员分级隐私脱敏、`Cache-Control: no-store` 缓存头、主按钮 `?date=` 跳预约预填与超出窗口空态提示、以及 `detail.html` → 日程页 → 预约创建 → 日程回显端到端联调）
  - `NFR-02` 真实页面响应压测：`tests/test_nfr_performance.py::test_nfr02_real_pages`（自动解锁通过，在 50 用户 / 30 设备 / 1000 预约负载下连续预热 5 次 + 采样 50 次：`/equipment` `P95 = 6.701 ms`、`/equipment/1/schedule?date=2026-12-08` `P95 = 7.041 ms`，均远低于 `300 ms` 上限）
  - 性能实测报告：[lhw-us07-nfr02-report.md](../../test-reports/lhw-us07-nfr02-report.md)
  - 结构化采样数据：[lhw-us07-nfr02.json](../../test-reports/lhw-us07-nfr02.json)
  - 全仓 JUnit XML（`164 passed, 0 skipped, 0 failed`）：[lhw-us07.xml](../../test-reports/lhw-us07.xml)
- **人机决策与追踪更新**：
  - `decision-log.md` 新增 `D-020`（合入 PR #16 `D-017`、PR #14 `D-018` 与 PR #18 `D-019` 后顺延编号；刘昊文个人主决策累计达 **4 条**：`D-010`、`D-011`、`D-016`、`D-020`）
  - 同步更新 `docs/traceability.md`（`FR-07`、`NFR-02` 置为 `review`）与 `_bmad-output/implementation-artifacts/sprint-status.yaml`（`US-07` / `3-1-equipment-schedule` 置为 `review`）

## 2. US-07 验收标准与跨模块契约自检表

| 验收/契约检查项 | 自检结果 | 对应自动化用例与证据 |
| --- | --- | --- |
| AC 1：按 `start_time` 升序展示 `ACTIVE` 预约与维护（分别标注“预约”与“维护”），隐藏 `CANCELLED` 记录 | **通过** | `tests/test_booking.py::test_us07_ac1_active_reservation_and_maintenance_ordered_while_cancelled_hidden` |
| AC 2：同一设备相邻时段 `[10:00, 11:00)` 与 `[11:00, 12:00)` 完整有序展示，零点边界不串日 | **通过** | `tests/test_booking.py::test_us07_ac2_adjacent_slots_and_midnight_boundaries_preserved_in_order` |
| AC 3：未传 `date` 默认按 `app.clock.now()` 北京日期查询；不存在或超 `INT64` 设备返回 `404`；非法 `date` 返回 `400` | **通过** | `test_us07_ac3_default_controllable_beijing_clock_quick_7days_and_disabled_equipment`、`test_us07_invalid_date_returns_400_in_html_and_json`、`test_us07_nonexistent_or_overflow_equipment_returns_404_consistently` |
| AC 4 & NFR-02：50 用户 / 30 设备 / 1000 预约下 `test_nfr02_real_pages` 自动解锁，单设备日程页 P95 ≤ 300ms | **通过**（`P95 = 7.041 ms`） | `tests/test_nfr_performance.py::test_nfr02_real_pages`、[lhw-us07-nfr02-report.md](../../test-reports/lhw-us07-nfr02-report.md) |
| `RULE-03` & `FR-07`：半开区间命中 `idx_time_slots_equip_active_range` 兼容跨零点维护；普通成员仅见预约人 `display_name` 与公开维护说明，不泄露 `username`/`password_hash`/他人课题备注 | **通过** | `test_us07_cross_midnight_and_multiday_maintenance_visible_and_hits_composite_index`、`test_us07_privacy_projection_hides_username_hash_and_private_purpose_from_members` |

## 3. 人机协作小结（供 `README.docx` 汇总）

- **BMAD 与智能体帮助点**：`bmad-build` 的 `blind-hunter` 独立静态盲审精准捕获了单日晚间至零点时段 `[22:00, 次日 00:00)` 因 `end_time` 日期部分为次日而被误标为 `（跨日）` 的 `BR-03` 左闭右开边界问题，同时识别出普通成员查看日程时本人预约备注被一并屏蔽、未来日期跳预约缺少 `?date=` 上下文传递及单次请求多次调用 `now()` 的边界一致性细节。
- **人类与工程纠偏点**：① 否决用 `substr(start_time, 1, 10) = ?` 函数前缀按日查表及 `SELECT ts.*, u.*` 全列透出的常规写法，强制改用当日左闭右开窗口套用 `RULE-03` 命中 `idx_time_slots_equip_active_range` 复合索引（兼顾跨零点维护可见性与 `7.04 ms` 极低 P95 延迟）、实施 SQL 白名单最小隐私投影并为日程 HTML/JSON 响应补加 `Cache-Control: no-store`（记录为 `D-020`）；② 严格恪守 `RULE-10` 模块隔离纪律，只读对齐 `detail.html` 与 `tests/test_nfr_performance.py` 契约而不触碰他人业务模块文件，合入 `main`（`bc95059`）后全仓 164 项测试实现 `0 skipped, 0 failed` 全绿闭环。

## 关键交互截图

- `01-us07-bmad-build-and-nfr02.png`：独立会话按 `bmad-build` 交付日程页，自动解锁 `NFR-02`（日程页 P95 = 7.04 ms）
- `02-us07-pr17-ci-passed.png`：PR #17 提交画面（该时点 CI 尚为 0；双版本全量 CI 通过证据见 `04`）
- `03-us07-pr17-review-response.png`：响应 `CHANGES_REQUESTED`：补 `?date=` 预填、空态文案与 `Cache-Control: no-store`
- `04-us07-pr17-sync-d020-ci-green.png`：同步主干并顺延为 `D-020`，164 项测试与双版本 CI 全绿
