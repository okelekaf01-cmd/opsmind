# 如何复验 OpsMind

2026-12-29 在 v0.7.0 本地预览的基础上增加渠道汇总用例。以下命令从仓库根目录执行，依赖见[测试指南](../TESTING.md)。

| 检查 | 本次结果 | 能回答的问题 |
|---|---|---|
| 后端 fast | 403 项通过，2 项外部用例未选中 | 离线行为、权限、执行和发布合同能否通过 |
| Golden Investigation，fake | 10/10 | 合成 DuckDB 数据、参考 SQL 与评分规则是否一致 |
| 协作查询，fixture | SQLite、DuckDB 各 1 项通过，已计入 fast | 固定模型响应经真实 Runtime 执行后，能否从持久化结果取回正确金额 |
| 协作查询，PLAN | 待运行 | 当前供应商在同一合成任务上能否生成可执行、可对账的查询 |

## 离线复现

```bash
python scripts/test.py golden --runner fake
python scripts/test.py integration tests/automated/integration/test_collaboration_eval.py -k fixture
python scripts/test.py fast
```

检查 `.test-results/golden-eval.json` 与 `.test-results/junit-fast.xml`。Golden 的参考答案是[订单和退款](../tests/automated/evals/golden_investigation/)的人工规则，首题全期净收入应为 555 美元。fake 成绩只反映离线校验。Windows 临时目录问题见 [TESTING.md](../TESTING.md)。

## 可选的真实模型对照

[渠道汇总用例](../tests/automated/integration/test_collaboration_eval.py)使用独立临时项目，每种数据库含三笔合成订单。web 为 10 和 20，ads 为 5。验收要求模型发起查询，应用发布一个结果，且两行金额分别为 30 和 5。两种数据库各请求一次规划，正常情况下共两次，可能产生费用。调用前确认所用服务允许接收合成结构、提示和问题。

在当前进程环境中显式设置可信的 OpenAI 兼容端点 `DEEPSEEK_API_BASE` 与对应的 `DEEPSEEK_API_KEY`，使用项目 fast 预设的 PLAN 角色。仅在明确允许外部调用时运行：

```bash
python scripts/test.py external --allow-external -- tests/automated/integration/test_collaboration_eval.py
```

报告位于 `.test-results/junit-external.xml`。记录 Git 提交、模型标识、日期、数据库类型、成功数与失败原因。JUnit 时间包括测试准备与执行。单次双库检查只覆盖这道题，不能推断整体 SQL 正确率、P95、跨期复现能力或框架性能排名。后续验收见 [HANDOFF](../HANDOFF.md)。
