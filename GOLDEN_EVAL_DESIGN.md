# OpsMind Golden Investigation Eval Design

> 文档类型：Stage 0 实施协议  
> 版本：v0.1  
> 日期：2026-08-18  
> 状态：CURRENT FAKE BASELINE / REAL-MODEL UNKNOWN
> last_verified：2026-10-10（脚本、用例与报告路径静态核对）；10 项 Golden Fake 已实现，真实 Legacy/Harness 模型基线未完成。以下保留原评测合同，不再作为待搭建的平台任务。
> 上位设计：`AGENT_HARNESS_ARCHITECTURE_EVOLUTION.md`  
> 范围：固定“订单 + 退款 -> 净收入”能力基线；不修改生产 Runtime 或公开协议

## 1. 目标

Stage 0 必须回答一个可比较的问题：相同数据、任务和评分规则下，Legacy Agent、后续 Harness Graph 和消融版本分别完成了什么，失败发生在哪一层。

首个 Golden Suite 固定为本地合成订单项目，包含 10 个任务。它覆盖净收入、退款、分组、时间口径、一对多退款、取消订单和口径澄清，不读取真实业务数据。

## 2. 评测边界

```text
GoldenSuite
  project.sql       固定 DuckDB 数据项目
  cases.json        任务、期望 Claim、Evidence 和 Trace

GoldenRunner
  Fake              离线验证评测基础设施
  Legacy            显式 external，调用当前 QueryRuntime
  Future Harness    Stage 3 后接入同一协议

GoldenGrader
  outcome + claims + evidence + ordered trace
  -> component failure: agent | harness | tool | grader

GoldenReport
  versioned JSON + console summary
```

Fake Runner 不是能力分数。它必须在真实临时 DuckDB 上执行 case 的只读 reference SQL，用于证明 fixture、runner、grader 和报告可重复工作。

## 3. Case 契约

每个 case 至少包含：

- `id`、`prompt`、`expected_outcome`。
- `reference_sql`：成功任务必须为只读 `SELECT/WITH`，输出 `claim_key`、`claim_value`；等待输入任务为空。
- `expected_claims`：`key`、`value`、`unit`、`tolerance`。
- `required_evidence`：当前标准类型为 `sql_result` 或 `clarification`。
- `required_trace_phases`：按发生顺序验证，不要求相邻。

Suite 加载时拒绝重复 case、重复 Claim、非法 outcome、可写 SQL 和缺失字段。Grader 不从自然语言猜数字。

## 4. Report 契约

报告只写入 `.test-results/`，最少包含：

- `schema_version`、`suite_id`、`runner`、执行时间。
- 总数、通过数、失败数、通过率。
- `agent/harness/tool/grader` 失败计数。
- token、延迟、工具调用汇总。
- 每个 case 的 outcome、Claim/Evidence/Trace 评分、失败原因和 component。

生成报告不提交到 Git；只有 fixture、case 和评分协议版本化。

## 5. 统一命令

```powershell
# 离线、确定性、进入开发门禁
D:\anaconda\envs\opmind\python.exe scripts\test.py golden --runner fake

# 当前 Legacy Agent 真实模型 baseline，必须显式允许 external
D:\anaconda\envs\opmind\python.exe scripts\test.py golden --runner legacy --allow-external --model-preset fast
```

两个 runner 必须产生相同 JSON 结构。Stage 3 的新 Graph 只有在同一 Suite 上不低于 Legacy baseline 且失败更可诊断时，才允许扩大默认流量。

## 6. 验收

1. Fake Runner 一条命令执行全部 10 个 case 并生成 JSON report。
2. Fixture、case loader、grader、失败归因和 CLI 有离线自动化测试。
3. 修改 Claim、Evidence、Trace 或 SQL 能得到对应 component 的确定性失败。
4. Legacy Runner 没有 `--allow-external` 时硬拒绝。
5. fast 门禁不调用真实模型、网络或个人 DataSpace。

## 7. 风险与回滚

主要风险：Fake Runner 产生虚假的能力信心、reference SQL 自身错误、grader 把格式差异当能力失败，以及真实模型报告污染仓库。

控制：Fake 分数明确标记为 contract-only；SQL 在真实 DuckDB 执行；grader 使用结构化 Claim 而非自由文本；报告目录已被 Git 忽略；Legacy 显式 external。

回滚：移除 Golden Eval 模块、fixture、契约测试和 `scripts/test.py golden` 子命令。生产 Runtime、数据库 Schema、依赖和 HTTP/SSE 行为均不受影响。
