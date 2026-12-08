# NFR-02 主分支性能验收

- **执行人** 罗永煌
- **基线** PR #17 合并后的 `main`，[ca543ba](https://github.com/YaoZhengwei06020/labreserve-bmad/commit/ca543bae4e8466911745e2628324ace910d7b65c)
- **采样时间** 2026-12-08 22:59 +0800（北京时间）
- **运行环境** Windows 11、Python 3.13.15、pytest 9.2.0、SQLite 3.53.1。以本地 ASGI TestClient 请求真实业务路由。
- **数据与采样** 使用 50 名用户、30 台设备、1000 条有效预约的演示数据。登录后预检真实目录页和日程页，每页预热 5 次、采样 50 次，取升序第 48 个样本为 P95。

## 实测结果

| 页面 | 路径 | 最小值（ms） | P50（ms） | P95（ms） | 最大值（ms） | HTTP / 传输错误 |
| --- | --- | --- | --- | --- | --- | --- |
| 设备目录页 | `/equipment` | 12.1877 | 17.9176 | **25.8161** | 33.5034 | 0 / 0 |
| 单设备日程页 | `/equipment/1/schedule?date=2026-12-09` | 15.1383 | 19.5363 | **26.0272** | 27.6445 | 0 / 0 |

两页 P95 均满足 300 ms 上限。性能测试文件 11 项通过，有 1 条 Starlette TestClient 弃用提示。 [原始 JSON 采样](ly-nfr02-main.json) · [主分支 CI](https://github.com/YaoZhengwei06020/labreserve-bmad/actions/runs/48087808423)

## 复现命令

```powershell
$env:LABRESERVE_NFR02_REPORT = "docs/evidence/test-reports/ly-nfr02-main.json"
python -m pytest -o 'addopts=' -q -ra tests/test_nfr_performance.py
```

[PR #17](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/17) 的所选日期预填和缓存保护已完成交叉复核。 [罗永煌的正式评审](https://github.com/YaoZhengwei06020/labreserve-bmad/pull/17#pullrequestreview-6243161807)
