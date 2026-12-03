# US-05 管理员新增与编辑共享设备

- **BMAD Key**：`2-2-equipment-create-edit`
- **Epic**：E-02 共享设备目录与生命周期管理
- **Sprint**：Sprint 1（3 SP）
- **负责人**：姚政伟 ｜ **交叉复核人**：郑焰
- **关联需求与决策**：`FR-05`、`ADR-002`、`ADR-005`、`ADR-006`、`RULE-05`、`RULE-07`
- **负责模块**：`app/equipment/`、`app/templates/equipment/form.html`、`tests/test_equipment.py`

## 目标
允许设备管理员新增和修改共享设备档案，校验设备编号全局唯一并同事务写入审计日志，同时防止通过编辑表单绕过启停接口篡改设备状态。

## 可自动验证验收标准
1. **Given** `ADMIN` 登录，**When** `POST /equipment/new` 提交唯一 `code` 与非空 `name`，**Then** 数据库新增 `status='AVAILABLE'` 设备、同事务写入 `CREATE_EQUIPMENT` 审计日志并 `302` 跳转设备详情。
2. **Given** `code` 与已有设备重复或 `name` 为空，**When** `POST /equipment/new`，**Then** 返回校验错误提示（`400`），数据库记录数不变，无新增审计日志。
3. **Given** `ADMIN` 登录，**When** `POST /equipment/{id}/edit` 修改名称/位置/描述（即便请求体夹带 `status=DISABLED`），**Then** 更新基础字段、写入 `UPDATE_EQUIPMENT` 日志，且 `equipment.status` 保持原值不被绕过修改。
4. **Given** `MEMBER` 登录，**When** 访问新增或编辑接口，**Then** 返回 `403` 且数据库零变更。
