# 演示与性能数据准备

本计划用于 `scripts/seed_demo.py` 和 NFR-02。正式接入依赖 `app/db.py`、`app/schema.sql`、账号密码入口和预约时间规则。数据规划已形成，脚本和 SQLite 写入验证待公共基座入库。

## 数据生成规则

| 数据 | 生成规则 |
| --- | --- |
| 50 个账号 | 1 名管理员 `admin`，49 名成员，包含演示成员 `user`。登录凭据沿用正式账号创建和密码哈希入口。 |
| 30 台设备 | 使用固定演示编号 `DEMO-E001` 至 `DEMO-E030`，编号与显示名称可由序号复现。 |
| 1000 条预约 | 使用固定的种子日期和项目时区。预约序号 `i` 从 0 到 999，设备索引为 `i % 30`，设备内时段序号为 `i // 30`，成员索引为 `i % 49`。每天从 09:00 起安排 17 个连续半小时时段，前一天排满后顺延一天。 |

按此分配，前 10 台设备各 34 条，其余各 33 条。同一台设备的半开区间相邻且不重叠。实际造数时，种子日期和时区写入报告，时间合法性按团队最终规则校验。日期型日程页的测量记录所选日期和返回条数。

## 接入验收

1. 在专用的演示库或临时性能库运行脚本两次，同一日期和配置应得到同一组账号、设备及预约键，记录总数仍为 50、30、1000。
2. 检查所有预约指向有效成员和设备，并对每台设备按开始时间排序，逐条断言前一条的结束时间小于或等于后一条的开始时间。
3. 以已登录成员调用真实设备目录和真实单设备日程，确认响应确实来自该数据集。两页分别预热和采样，原始报告保存于 `docs/evidence/test-reports/`。见 [NFR-02 测量规格](../_bmad-output/implementation-artifacts/spec-nfr-02-measurement.md)。

同库重复运行的去重键等待公共表评审。数据脚本使用演示或测试库，不清空共享数据库。

## 性能框架调用点

用已经登录的测试客户端，禁止跟随重定向，分别传入真实设备目录和已选设备的日程路径。准备临时数据库、登录和验证数据规模都在计时区间外。下例的客户端和两个路径来自正式 pytest fixture。

```python
from scripts.benchmark_nfr02 import run_benchmark

report = run_benchmark(
    lambda path: client.get(path, follow_redirects=False).status_code,
    catalog_path=catalog_path,
    schedule_path=schedule_path,
    report_path=report_path,
)
assert report["passed"]
```

每页默认预热 5 次、串行采样 50 次。报告逐页列出样本、nearest-rank P95、HTTP 和传输错误，以及是否满足 300 ms。正式证据另记环境、数据行数、日期参数和实际代码提交。
