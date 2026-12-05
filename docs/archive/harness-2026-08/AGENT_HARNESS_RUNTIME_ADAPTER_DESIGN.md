# OpsMind Agent Harness Runtime Adapter Design

> LEGACY · 归档于 2026-10-10。以下保留原阶段设计和当时状态；不作为当前实施任务或能力证明。现行说明见 [文档导航](../../../DOCUMENTATION.md)、[项目事实](../../../PROJECT_CONTEXT.md) 和 [Harness 架构](../../../AGENT_HARNESS_ARCHITECTURE_EVOLUTION.md)。

> 文档类型：Stage 1 Runtime Adapter 实施协议  
> 版本：v0.2  
> 日期：2026-08-14  
> 状态：IMPLEMENTED  
> 上位设计：`AGENT_HARNESS_ARCHITECTURE_EVOLUTION.md`、`AGENT_HARNESS_PROTOCOL_DESIGN.md`  
> 范围：旁路 `HarnessQueryExecutor`、Legacy Executor 适配和 Runtime Contract；不切换默认查询路径

## 1. 目标

本阶段在不改变现有查询结果、事件协议和 Runtime factory 默认值的前提下，将 Stage 1 Harness 领域内核接到统一 `QueryExecutor` 边界。

第一版必须证明：

1. `HarnessQueryExecutor` 可以包装任意满足 `QueryExecutor` 协议的 Legacy delegate。
2. 只有显式 `request.mode == "investigate"` 的请求进入 Harness 旁路记录。
3. `auto` 和 `ask` 请求原样旁路，不创建 Harness Run。
4. delegate 的请求、Context、事件和返回 payload 不被复制或改写。
5. Harness 事件只投影为现有 `agent_trace`，不伪造或重复 Runtime 生命周期事件。
6. Runtime 的 `QueryResult` 是对外权威终态；Harness Journal 通过 Runtime prepare/finalize 与其对账。
7. 不新增依赖，不修改 HTTP、SSE、MCP、飞书或 Runtime factory。

## 2. 非目标

本适配器不实现：

- 默认启用 Harness 查询路径。
- Investigation Graph、Planner、Verifier 或模型调用。
- Tool Gateway、SQL 执行代理或工具预算统计。
- `WAITING_INPUT` 跨 Runtime Run 恢复。
- SQLite Checkpoint、跨进程 Journal 或多进程 lease。
- `auto` 模式意图分类到 Harness `TaskKind`。
- HTTP/SSE/MCP 公共协议变更。

## 3. 模块边界

```text
src/agent_harness/
  executor.py     # QueryExecutor sidecar adapter
  __init__.py     # 导出 HarnessQueryExecutor

tests/automated/contracts/
  test_harness_query_executor_contract.py
```

`src/runtime/factory.py` 保持使用 `LegacyQueryExecutor`。Stage 1 只提供可显式构造、可独立验证的适配器。

## 4. 公共接口

```python
class HarnessQueryExecutor:
    def __init__(
        self,
        delegate: QueryExecutor,
        *,
        kernel: HarnessKernel | None = None,
        journal: InMemoryRunJournal,
    ) -> None:
        ...

    def execute(
        self,
        request: QueryRequest,
        context: RunContext,
        emit: LegacyEmit,
    ) -> Mapping[str, Any]:
        ...
```

设计约束：

- `HarnessQueryExecutor` 自身不拥有 Runtime lifecycle、授权、single-flight、超时或取消策略。
- `kernel` 无共享可变状态；`journal` 必须显式注入，由调用方明确承担生命周期与保留策略，便于 Contract Test 和未来替换持久化实现。
- 本阶段不提供可配置 mode 集合，避免把未定义的 `auto` 分类行为变成公共 API。
- 每个 eligible Run 使用 `context.run_id` 作为 Harness `run_id`。
- 初始任务类型固定为 `TaskKind.INVESTIGATION`。
- 本阶段的预算只统计适配器状态推进 step；`max_model_calls` 和 `max_tool_calls` 为 `0`，不得暗示已经治理真实模型或工具调用。

## 5. 执行流程

### 5.1 旁路请求

```text
request.mode in {auto, ask} 或 query 为空白
  -> delegate.execute(request, context, emit)
  -> 原样返回
```

不创建 Journal、不投影 Harness trace、不增加额外错误面。

### 5.2 investigate 请求

```text
Kernel.start(ORIENT)
  -> Journal.create
  -> 投影已提交 start events
  -> delegate.execute(request, context, emit)
  -> 原样返回 delegate payload

QueryRuntime 确定权威 QueryResult
  -> HarnessQueryExecutor.finalize
  -> legacy_react / cancel 归约 Harness State
  -> Journal.commit
  -> 投影已提交 transition events
```

Journal commit 必须先于 trace 投影，避免暴露尚未提交的候选状态。内部 trace 投影失败只能记录日志，不能改变 delegate 的业务结果。

## 6. Legacy 状态映射

| 条件 | Harness 路径 | 最终 Harness Phase |
|---|---|---|
| Runtime outcome 为 `CANCELLED` / `TIMED_OUT` | `ORIENT -> CANCELLED` | `CANCELLED` |
| `payload.status == "success"` | `ORIENT -> SYNTHESIZE -> COMPLETED` | `COMPLETED` |
| `payload.status == "waiting"` | `ORIENT -> CLARIFY -> WAITING_INPUT` | `WAITING_INPUT` |
| 其他 status | `ORIENT -> FAILED`，记录 `legacy_error` | `FAILED` |
| delegate 抛异常 | Runtime 归约为 `FAILED`，记录 `legacy_error` | `FAILED` |

权威 outcome 由 QueryRuntime 统一决定；Harness 不再从 token 和 payload 独立猜测终态。

## 7. 事件投影

Harness Event 通过现有 callback 投影为：

```python
emit(
    "agent_trace",
    {
        **event.data,
        "harness_event": event.kind,
        "message": "可渲染的确定性事件说明",
        "phase": committed_state.phase.value,
        "level": "info | warning | error",
        "sequence": event.sequence,
        "state_revision": event.state_revision,
    },
)
```

约束：

- 只发送结构化公开事实，不发送隐藏推理。
- `message` 和 `level` 满足现有 Web `AgentTraceEntry` 契约；文案只描述事件与阶段，不生成模型推理。
- 不发送 `run.started`、`run.completed` 等 Runtime 事件名；QueryRuntime 仍只产生一套外层生命周期事件。
- delegate 自己发出的 event name 和 payload 必须原样传给 callback。
- QueryRuntime 会把 `agent_trace` 映射为 `trace.recorded`；这是兼容投影，不是新公共协议。

## 8. 已知语义边界

1. QueryRuntime 当前把 Legacy `waiting` 作为本次外层 Run 的 `WAITING_INPUT` 结果并释放 session lease；Stage 1 Journal 的 `WAITING_INPUT` 还不能跨下一次 Runtime Run 恢复。
2. QueryRuntime 将 `TIMED_OUT` 作为权威 outcome 传给 finalizer；Harness 统一归约为 `CANCELLED`，取消原因记录为 `runtime timeout`。
3. Stage 1 sidecar 只观察 Legacy 终态，尚未把真实计划、Action、Observation、Claim 或工具调用归约进 State。
4. `InMemoryRunJournal` 只在单进程生命周期内可见，不构成 durable checkpoint。
5. `InMemoryRunJournal` 默认最多保存 256 个 Run，只淘汰最旧 `COMPLETED`、`FAILED` 或 `CANCELLED`；没有可淘汰项时 sidecar 降级，Legacy 请求继续执行。
6. Runtime 在 timeout clock 前调用可选 `QueryPreparer`，并在确定权威 `QueryOutcome` 后调用 `QueryFinalizer`；取消与完成终态不再由 sidecar 竞态决定。
7. timeout finalizer 在后台执行，进程异常退出时最后一次内存对账可能丢失；当前 Journal 本身也不提供 durable 保证。
8. 通用 Journal 对单个非终态 Run 没有 event/byte 上限；当前 sidecar 通过四步预算约束规模。超过 256 个同时 capacity fallback 时，最旧对账辅助标记可被淘汰，但不影响 Runtime 权威结果。

## 9. Contract Test

测试从公开 `HarnessQueryExecutor`、`InMemoryRunJournal` 和 `QueryRuntime` 接口验证：

1. `auto`、`ask` 各调用 delegate 一次，不创建 Journal。
2. 空白 investigate query 保持 Legacy 处理方式，不创建 Harness Run。
3. investigate success 返回同一个 payload 对象，Journal 为 `COMPLETED`，只有一个 terminal Harness Event。
4. delegate 事件 name/payload 原样通过；Harness 事件只使用 `agent_trace`，且包含非空 `message` 和合法 `level`。
5. waiting payload 原样返回，Journal 为 `WAITING_INPUT`，不会自动恢复。
6. error payload 原样返回，Journal 为 `FAILED` 且包含 `legacy_error`。
7. delegate exception 由 Runtime 归约为 `FAILED`，Harness 记录有界错误摘要。
8. 已接受的取消优先于迟到 success；timeout claim 后 worker 事件不再发布。
9. 不同 `run_id` 并发执行时 State 和 Events 互不污染。
10. 通过真实 `QueryRuntime` 包装后，`QueryResult` outcome/response 与 Legacy 一致，Harness trace 映射为 `trace.recorded`，外层生命周期事件不重复。
11. Harness trace callback 失败不改变 delegate 返回结果。

## 10. 验证命令

```powershell
D:\anaconda\envs\opmind\python.exe -m pytest tests/automated/contracts/test_harness_query_executor_contract.py -q
D:\anaconda\envs\opmind\python.exe scripts/test.py fast
D:\anaconda\envs\opmind\python.exe scripts/test.py coverage
```

## 11. 风险与回滚

主要风险是 payload 漂移、重复 Runtime lifecycle、后台 timeout 对账在进程退出时丢失和并发 Run 污染。Contract Test 必须针对这些边界，而不是只断言 Happy Path。Runtime-owned prepare/finalize 与 bounded Journal 已完成；默认 factory 仍保持 Legacy，正式下一阶段是 Tool Gateway。

本阶段不修改 factory 和公共 API。回滚时删除 `src/agent_harness/executor.py`、对应测试和本设计文档，并移除 `src/agent_harness/__init__.py` 的导出，即可回到纯 Kernel 状态。
