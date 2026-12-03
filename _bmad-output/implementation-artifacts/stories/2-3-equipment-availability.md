# US-06 管理员启用与停用共享设备

- **BMAD Key**：`2-3-equipment-availability`
- **Epic**：E-02 共享设备目录与生命周期管理
- **Sprint**：Sprint 2（3 SP）
- **负责人**：姚政伟 ｜ **交叉复核人**：郑焰
- **关联需求与决策**：`FR-06`、`BR-06`、`BR-08`、`ADR-004`、`ADR-006`、`RULE-01`、`RULE-04`、`RULE-07`
- **负责模块**：`app/equipment/`、`tests/test_equipment.py`

## 目标
允许管理员通过专用事务接口停用与重新启用设备：停用阻止后续新增预约与维护，但绝不静默删除已有预约，并在界面明确提示受影响的未来有效占用数。

## 可自动验证验收标准
1. **Given** 一台 `AVAILABLE` 设备存在 1 条未来 `ACTIVE` 预约，**When** `ADMIN` 调用 `POST /equipment/{id}/status` 设为 `DISABLED`，**Then** 在 `write_transaction()` 内将设备置为 `DISABLED` 并写 `DISABLE_EQUIPMENT` 审计日志，该未来预约仍保持 `ACTIVE`。
2. **Given** 设备处于 `DISABLED`，**When** 查看 `GET /equipment/{id}`，**Then** 页面显示“已停用”状态及当前仍保留的未来有效占用数量提示。
3. **Given** 设备处于 `DISABLED`，**When** 尝试新增预约或维护，**Then** 被拒绝（`409`）；当 `ADMIN` 重新启用为 `AVAILABLE`（写 `ENABLE_EQUIPMENT` 日志）后，允许新增预约，且此前已取消的历史记录保持 `CANCELLED` 不被恢复。
4. **Given** `MEMBER` 登录，**When** `POST /equipment/{id}/status`，**Then** 返回 `403` 且无变更。
