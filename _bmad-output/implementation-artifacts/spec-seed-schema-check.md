---
title: '旧 SQLite 演示库写入前检查'
type: 'bugfix'
created: '2026-12-04'
status: 'done'
route: 'oneshot'
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**问题**　PR #2 为 `users` 增加了 `session_version`。旧演示库已有 `users` 表，`init_db()` 不会为它补列。种子脚本此前可能向旧库写入数据并报告成功，后续登录仍缺少所需列。

**做法**　在 `scripts/seed_demo.py` 初始化前只读检查已有库的 `users` 表。识别到缺少 `session_version` 时明确提示使用新路径，现有文件与数据保留。空库继续初始化，新版演示库保留原有幂等行为。用 `tests/test_seed_demo.py` 验证旧库提示和数据保护，并更新演示数据说明。

</frozen-after-approval>

## Implementation Notes

- 从 `899d527070e350a8ac56ca5b52721745b8b84a55` 确认会话代次列已合入，公共 `init_db` 不会补列。
- 使用 SQLite 只读 URI 核对已有 `users` 表列。文件名含空格、井号及中文的旧演示库纳入回归测试。


- 盲审后补上写事务内的结构复核。正式 CLI 验证旧库退出码为 1，原主库逐字节一致。
- 修订后全量 pytest 23 项通过、1 项跳过。跳过项为等待正式页面的 NFR-02。

## Review Triage Log

| 独立盲审发现 | 判定及处置 |
| --- | --- |
| 只读预检结束后若出现旧数据库，可能绕过检查。 | 中。在正式 SQLite 写事务内复核列后再创建种子数据。回归测试在两步间初始化旧库，确认未新增业务行或审计。 |
| WAL 模式的只读检查可能生成 SQLite 协调文件。 | 低。保留 SQLite 对 WAL 副文件的管理，补测 WAL 模式与回滚日志模式下原数据库主文件均逐字节保留。[SQLite WAL 只读模式说明](https://www.sqlite.org/wal.html#read_only_databases) |
| D-008 同时写了基座回滚用例通过和待验证。 | 低。明确已通过的是基座回滚用例，US-01/US-02 的业务集成验收待后续执行。 |
| 改了生成数据的路径，应用仍可能打开原数据库。 | 低。演示说明补充用同一路径设置 LABRESERVE_DB_PATH。 |
