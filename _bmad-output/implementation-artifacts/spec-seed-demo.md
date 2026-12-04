---
title: 'Sprint 1 SQLite 演示数据和性能数据接入'
type: 'feature'
created: '2026-12-04'
status: 'done'
route: 'oneshot'
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**问题**　SQLite 公共基座已入库，BR-02 仍缺少演示账号初始化脚本，NFR-02 也缺少可验证的真实数据集。

**做法**　通过 `scripts/seed_demo.py` 在指定 SQLite 库初始化 50 个账号、30 台设备和 1,000 条不重叠预约，复用项目的密码哈希、时钟、写事务与审计。对同一日期重复运行，账目保持稳定。另用该脚本作为 NFR-02 测试的数据源，校验数据规模并接入真实登录、目录和日程的测量入口。路由缺失时清楚报告待接入状态。

**验收**　空库运行后确认角色、哈希、时区、数量和无重叠，再运行一次确认无新增业务行与审计。预置其他占用与种子预约冲突时，整批写入回滚，原占用保留。使用隔离数据库实测。

</frozen-after-approval>

## Implementation Notes

- 起始版本 `265f35fab781b83a3929d9ae7b39f69dd634f122`，放行报告允许启动 Sprint 1。
- 数据写入复用 `init_db`、`create_user`、`write_transaction`、`record_audit`。复跑键结合账号、设备、起止时间及种子来源，避免将冲突记录误判为种子。
- NFR-02 集成入口要求正式登录、目录和日程路由，当前基线显式跳过该真实页面用例。



- 修订后全量 pytest 18 项通过、1 项跳过。临时 SQLite 库 CLI 实跑 50/30/1000，复跑新增 0/0/0。
- NFR-02 真实页面用例等待三条路由，显式用已有通过报告验证本次状态写为 not-measured。

## Review Triage Log

| 独立盲审发现 | 判定及处置 |
| --- | --- |
| 只凭 HTTP 200 即验收，空页面可能通过。 | 中。计时前校验目录展示目标设备，日程展示指定日期的预约类型与预期起止时间。 |
| 路由缺失、登录失败或预检查异常会留下旧的通过报告。 | 中。预先写入 `not-measured`，测量使用可记录 HTTP 500 的客户端；以旧通过报告验证真实路由缺失时会覆盖。 |
| 普通预约可用相同的目的文字冒充种子预约。 | 中。改由同事务创建审计中的种子来源标记判定，测试同文本无标记预约仍冲突。 |
| 已取消的种子预约跳过后，可能漏查新维护占用。 | 中。跳过前先检查其余活动时段，覆盖取消记录不恢复及后来维护冲突时两条原记录都保留。 |
| README 依赖工作站时区计算明日。 | 低。使用项目 `app.clock.now()`，与库内北京时间一致。 |
