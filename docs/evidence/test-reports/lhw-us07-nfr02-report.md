# US-07 / NFR-02 单设备日程与设备目录响应性能实测报告

- **关联需求与故事**：`US-07`（`3-1-equipment-schedule`）· `US-04`（`2-1-equipment-list-detail`）· `FR-04` · `FR-07` · `BR-03` · `BR-05` · `NFR-02` · `ADR-001` · `ADR-002` · `ADR-003` · `RULE-02` · `RULE-03` · `RULE-09`
- **执行人**：刘昊文 ｜ **交叉复核人**：罗永煌
- **执行日期**：2026-12-07（Windows 11 / Python 3.11.0 / pytest 9.2.0 / SQLite WAL 真实磁盘文件）
- **结构化指标附件**：[lhw-us07-nfr02.json](lhw-us07-nfr02.json) ｜ **全仓回归 XML（0 skipped, 0 failed）**：[lhw-us07.xml](lhw-us07.xml)

## 1. 测量方法与数据规模（对齐 `PRD.md` §4 `NFR-02` 与 `scripts/benchmark_nfr02.py`）

1. **标准合成数据集（`scripts/seed_demo.py`）**：在独立临时磁盘 SQLite WAL 数据库中幂等初始化 **50 名用户**（1 名管理员 + 49 名成员）、**30 台可用共享设备**（`DEMO-E001` ~ `DEMO-E030`）与 **1000 条有效预约记录**（`status='ACTIVE'`、`slot_type='RESERVATION'`，首日 `DEMO-E001` 共 **17 条**连续相邻 30 分钟时段 `[09:00, 17:30)`）。
2. **驱动链路说明**：故事卡 `3-1-equipment-schedule.md` AC 4 所指 `scripts/benchmark_nfr02.py` 为纯测量库函数 `run_benchmark()`，由罗永煌编写的 `tests/test_nfr_performance.py::test_nfr02_real_pages` 在检测到 `POST /login`、`GET /equipment`、`GET /equipment/1/schedule` 三条真实业务路由全部挂载后**自动解锁执行**（全仓自此实现 `0 skipped`）。
3. **预检查与采样口径**：
   - 使用真实 `POST /login` 登录演示成员会话（拒绝跟随 `302` 重定向假通过）；
   - 预检 `GET /equipment` 返回 `HTTP 200` 且包含 `DEMO-E001`；
   - 预检 `GET /equipment/{id}/schedule?date=YYYY-MM-DD` 返回 `HTTP 200`，页面渲染“预约”标签次数 `>= 17` 且完整包含当日全部 17 条时段的 `HH:MM` 起止时刻；
   - 每个页面先执行 **5 次预热请求**（不计入统计），随后连续采样 **50 次请求**，取排序后第 48 个样本（`ceil(0.95 * 50) = 48`）作为严格 P95 延迟，要求 `P95 <= 300 ms` 且 `0` 次 HTTP 非 `200` 错误、`0` 次传输异常。
4. **索引与查询计划保障**：`app/booking/service.py::get_equipment_schedule` 摒弃 `substr(start_time, 1, 10) = ?` 函数前缀扫描，改用当日左闭右开区间 `[YYYY-MM-DDT00:00:00+08:00, 次日T00:00:00+08:00)` 套用 `RULE-03`（`equipment_id = ? AND status = 'ACTIVE' AND start_time < ? AND end_time > ?`），经 `EXPLAIN QUERY PLAN` 自动化断言直接命中复合索引 `idx_time_slots_equip_active_range (equipment_id, status, start_time, end_time)`。

## 2. 50 次采样实测结果汇总（源自 `lhw-us07-nfr02.json`）

| 被测真实业务页面 | 请求路径 | 预热次数 | 采样次数 | 最小耗时 (ms) | 中位耗时 P50 (ms) | **实测 P95 (ms)** | 最大耗时 (ms) | NFR-02 阈值 | HTTP/传输错误 | 结论 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 设备目录页（Epic 2） | `/equipment` | 5 | 50 | 5.285 | 5.959 | **6.701** | 7.005 | `≤ 300 ms` | `0` | **PASS**（余量 44.8×） |
| 单设备日程页（Epic 3 · US-07） | `/equipment/1/schedule?date=2026-12-08` | 5 | 50 | 6.087 | 6.530 | **7.041** | 7.231 | `≤ 300 ms` | `0` | **PASS**（余量 42.6×） |

## 3. 真实运行命令与全仓回归输出摘录

```text
> Set-Location e:\project\Bmad\labreserve-bmad
> $env:LABRESERVE_NFR02_REPORT = "e:\project\Bmad\labreserve-bmad\docs\evidence\test-reports\lhw-us07-nfr02.json"
> .\.venv\Scripts\python.exe -m pytest tests -v --junitxml="docs/evidence/test-reports/lhw-us07.xml"

============================= test session starts =============================
platform win32 -- Python 3.11.0, pytest-9.2.0, pluggy-1.7.0
rootdir: E:\project\Bmad\labreserve-bmad
configfile: pytest.ini
plugins: anyio-4.16.0
collected 145 items

tests\test_auth.py .................                                     [ 11%]
tests\test_booking.py .................................................. [ 46%]
...........................                                              [ 64%]
tests\test_db_foundation.py .......                                      [ 69%]
tests\test_equipment.py ...................                              [ 82%]
tests\test_nfr_concurrency.py ......                                     [ 86%]
tests\test_nfr_performance.py ...........                                [ 94%]
tests\test_seed_demo.py .....                                            [ 97%]
tests\test_smoke.py ...                                                  [100%]

- generated xml file: E:\project\Bmad\labreserve-bmad\docs\evidence\test-reports\lhw-us07.xml -
======================= 145 passed, 1 warning in 41.04s =======================
```
