# US-04 查看共享设备列表、筛选与设备详情

- **BMAD Key**：`2-1-equipment-list-detail`
- **Epic**：E-02 共享设备目录与生命周期管理
- **Sprint**：Sprint 1（3 SP）
- **负责人**：姚政伟 ｜ **交叉复核人**：郑焰
- **关联需求与决策**：`FR-04`、`NFR-02`、`ADR-001`、`ADR-002`、`RULE-09`
- **负责模块**：`app/equipment/`、`app/templates/equipment/list.html`、`app/templates/equipment/detail.html`、`tests/test_equipment.py`

## 目标
为登录用户提供清晰的共享设备目录页（支持状态筛选与关键字搜索）与设备详情页，并满足 `NFR-02` 性能指标。

## 可自动验证验收标准
1. **Given** 数据库存在可用与已停用设备，**When** 已登录用户 `GET /equipment`，**Then** 返回 `200` 并展示每台设备的 `code`、`name`、`location`、`status`。
2. **Given** 携带 `?status=AVAILABLE` 或 `?q=E001`，**When** `GET /equipment`，**Then** 仅返回匹配条件的设备列表。
3. **Given** 数据库暂无设备，**When** `GET /equipment`，**Then** 返回 `200` 并展示清晰空状态提示。
4. **Given** 设备存在，**When** `GET /equipment/{id}`，**Then** 返回 `200`，展示完整描述、位置、状态及未来 `ACTIVE` 占用数量（含日程与预约入口链接）；访问不存在 ID 返回 `404`。
