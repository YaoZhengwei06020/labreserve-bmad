# US-07 查看单设备预约与维护日程表

- **BMAD Key**：`3-1-equipment-schedule`
- **Epic**：E-03 设备日程、核心预约与并发保护
- **Sprint**：Sprint 2（3 SP）
- **负责人**：刘昊文 ｜ **交叉复核人**：罗永煌
- **关联需求与决策**：`FR-07`、`BR-03`、`BR-05`、`NFR-02`、`ADR-003`、`RULE-02`、`RULE-09`
- **负责模块**：`app/booking/`、`app/templates/booking/schedule.html`、`tests/test_booking.py`

## 目标
为登录用户提供按日期查看单台设备全部有效预约与维护窗口的日程页，区分两类占用并在 1000 条预约数据规模下满足 `NFR-02`（P95 ≤ 300ms）。

## 可自动验证验收标准
1. **Given** 设备某日存在有效预约、有效维护及已取消预约，**When** 已登录用户 `GET /equipment/{id}/schedule?date=YYYY-MM-DD`，**Then** 返回 `200`，按 `start_time` 升序展示 `ACTIVE` 预约与维护（分别标注“预约”与“维护”），不出现 `CANCELLED` 记录。
2. **Given** 同一设备存在相邻时段 `[10:00, 11:00)` 与 `[11:00, 12:00)`，**When** 查看该日日程，**Then** 两条记录均完整展示且无顺序错乱。
3. **Given** 未传 `date` 参数，**When** 访问日程页，**Then** 默认按 `app.clock.now()` 所在北京日期查询；访问不存在设备 ID 返回 `404`。
4. **Given** 50 用户 / 30 设备 / 1000 预约性能数据集，**When** 运行 `scripts/benchmark_nfr02.py`，**Then** 单设备日程页 P95 响应时间 ≤ 300ms。
