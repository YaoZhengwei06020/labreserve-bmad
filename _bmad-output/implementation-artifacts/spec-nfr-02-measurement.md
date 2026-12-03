---
title: 'NFR-02 两个页面的性能测量准备'
type: 'chore'
created: '2026-12-03'
status: 'done'
route: 'oneshot'
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**问题**　NFR-02 要求设备目录和单设备日程在规定数据集下各自达到 P95 ≤ 300 ms。当前只有探活接口，已经能够独立验证采样策略及判定逻辑。

**做法**　在 `scripts/benchmark_nfr02.py` 增加接受 HTTP 状态回调和两个路径的采样器。默认每页预热 5 次、采样 50 次，使用 nearest-rank P95 并写入 JSON，保留每个页面的样本与非 200 响应。用 `tests/test_nfr_performance.py` 和可控时间验证独立统计、阈值边界及请求错误。真实页面、数据库和正式 NFR 验收在后续接入。

</frozen-after-approval>

## Implementation Notes

- 2026-12-03 在 `scripts/benchmark_nfr02.py` 注入请求状态回调并保存两页 JSON 样本。预热不计入 P95，预热或采样中的非 200 都计为失败。
- `tests/test_nfr_performance.py` 使用固定时钟，覆盖阈值 300/301 ms、重定向和服务端异常状态。

- 首轮定向测试 6 项通过。独立盲审提出 3 项，修订后定向测试 10 项通过。
- 本次验证采样器行为。涉及真实数据库规模与页面的验收仍待接入。

## Review Triage Log

| 独立盲审发现 | 判定及证据 |
| --- | --- |
| 请求超时会提前退出，留下旧的通过报告。 | 中。捕获预期请求异常并继续采另一页，覆盖旧报告为失败。新增用例验证超时、空样本与另一页结果。 |
| URL 片段和等价路径可能测到同一业务页。 | 中。拒绝片段，按解码后的 URL 路径判重，覆盖带片段、编码和查询参数的输入。 |
| 有序样本无法验证排序，原测试未覆盖默认 50 次采样。 | 低。补充乱序样本，核对默认预热 5 次、采 50 次及第 48 位的 P95。 |
