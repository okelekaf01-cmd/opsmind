# OpsMind Agent Harness Stage 1 Closure Design

> LEGACY · 归档于 2026-10-10。以下保留原阶段设计和当时状态；不作为当前实施任务或能力证明。现行说明见 [文档导航](../../../DOCUMENTATION.md)、[项目事实](../../../PROJECT_CONTEXT.md) 和 [Harness 架构](../../../AGENT_HARNESS_ARCHITECTURE_EVOLUTION.md)。

> 文档类型：Stage 1 收尾实施协议  
> 版本：v0.2  
> 日期：2026-08-15  
> 状态：IMPLEMENTED AND VERIFIED  
> 上位设计：`AGENT_HARNESS_ARCHITECTURE_EVOLUTION.md`、`AGENT_HARNESS_PROTOCOL_DESIGN.md`、`AGENT_HARNESS_RUNTIME_ADAPTER_DESIGN.md`  
> 范围：Runtime 权威终态、bounded in-memory Journal、`legacy_react` Node；不进入 Tool Gateway

## 1. 收尾目标

本阶段关闭进入正式 Stage 2 Tool Gateway 前的三个 Stage 1 缺口：

1. QueryRuntime 在禁止后续取消后确定唯一权威 `QueryResult`，再驱动 Harness terminal finalize。
2. `InMemoryRunJournal` 有明确容量上限，只淘汰最旧终态，不淘汰 active 或 `WAITING_INPUT` Run。
3. `legacy_react` Node 将 Legacy 结果转为类型化 Action、Observation、Failure 和 Harness 阶段结果。

默认 `src/runtime/factory.py` 继续使用 `LegacyQueryExecutor`。本阶段只完成可验证的接线能力，不切换生产默认路径。

## 2. Runtime Prepare / Finalize 契约

新增两个可选协议：

```python
@runtime_checkable
class QueryPreparer(Protocol):
    def prepare(self, request, context, emit) -> None:
        ...

@runtime_checkable
class QueryFinalizer(Protocol):
    def finalize(
        self,
        request: QueryRequest,
        context: RunContext,
        result: QueryResult,
        emit: Callable[[str, Mapping[str, Any]], None],
    ) -> None:
        ...
```

QueryRuntime 行为：

1. 若 executor 实现 `QueryPreparer`，Runtime 在线程中完成 `prepare()` 后才启动 worker 和 timeout clock，确保 sidecar Run 已存在。
2. worker 返回或抛错后，在 registry lock 内关闭取消入口并确定唯一权威 `QueryResult`；此前已接受的取消必须归约为 `CANCELLED`。
3. 正常完成路径在线程中等待 `finalize()`，再发布唯一 Runtime terminal event；finalizer 事件因此位于正常终态前。
4. finalizer 失败只写日志，不覆盖业务 `QueryResult`。
5. `prepare()` 与 `finalize()` 必须是快速、确定性的本地状态操作，不得包含模型、网络或长时间阻塞 I/O。

Timeout 行为：

- timeout claim 与 `cancel()` 共用 registry lock；deadline 前已接受的用户取消优先，结果为 `CANCELLED`，否则为 `TIMED_OUT`。
- timeout claim 同时关闭 worker 事件入口，迟到 token、trace 和结果不能越过终态。
- Runtime 立即发布权威终态并返回结果，finalizer 在后台执行，不能拖慢调用方。
- worker 仍未退出时 Session lease 不释放。
- timeout finalizer 的 trace 不保证出现在终态前；终态后的 trace 会被 Runtime 丢弃，Journal 对账仍继续执行。

## 3. Bounded Journal

`InMemoryRunJournal` 增加：

```python
InMemoryRunJournal(max_runs: int = 256)
```

规则：

- `max_runs` 必须是正整数。
- create 新 Run 达到容量时，按创建顺序淘汰最旧 terminal Run。
- `COMPLETED`、`FAILED`、`CANCELLED` 可淘汰；active 与 `WAITING_INPUT` 不可淘汰。
- 没有可淘汰 Run 时抛出 `RunCapacityError`。
- 状态与事件必须一起淘汰；旧 run_id 随后表现为 `RunNotFoundError`。
- `HarnessQueryExecutor` 捕获 `RunCapacityError` 后无 Harness 地原样执行 delegate，不能阻断业务请求。

本实现仍不是 durable checkpoint；SQLite Event Store 属于正式 Stage 4。

## 4. legacy_react Node

新增 `LegacyReactNode`，只做确定性适配，不调用模型或工具。

输入：

- 当前不可变 `AgentRunState`。
- Runtime 权威 `QueryResult`。

输出：

- `SUCCEEDED`：追加 `legacy_react` Action + Observation，转入 `SYNTHESIZE`。
- `WAITING_INPUT`：追加 Action + Observation，转入 `CLARIFY`。
- `FAILED`：追加 Action + Observation + `RunFailure("legacy_error", ...)`，转入 `FAILED`。
- `CANCELLED` / `TIMED_OUT`：由 executor 使用 Kernel `cancel()`，不伪造已完成的 Legacy Observation。

Action/Observation ID 必须由 run_id/revision 确定性生成。Observation 只保存有界摘要，不复制 response、表格或工具原始 payload。

## 5. HarnessQueryExecutor 生命周期

```text
prepare:
  eligible -> create ORIENT Run

execute:
  direct caller 会幂等 prepare -> delegate.execute -> 原样返回/抛出
  不提交 terminal state

Runtime:
  构建权威 QueryResult -> executor.finalize(...)

finalize:
  success -> legacy_react -> SYNTHESIZE -> COMPLETED
  waiting -> legacy_react -> CLARIFY -> WAITING_INPUT
  failed  -> legacy_react -> FAILED
  cancelled/timed_out -> CANCELLED
```

Runtime 在 timeout clock 前调用 `prepare()`，因此 `timeout_seconds=0` 也无需暂存未创建 Run 的 finalization。`prepare()` 必须幂等；相同 outcome 的重复 finalize 必须幂等；冲突 outcome 或 run/session 身份不一致必须拒绝，不能改写已提交终态。容量降级标记和已终态 outcome cache 均为有界 LRU，只承担进程内对账辅助。

## 6. Contract Test

### Runtime

1. success、waiting、failure、cancel、timeout 都把权威 `QueryResult` 传给 finalizer。
2. cancel 在 completion claim 前成功并产生 `CANCELLED`；claim 后 cancel 返回 `False`。
3. 正常 finalizer trace 位于 Runtime terminal event 前；timeout 结果不等待后台 finalizer。
4. finalizer 异常不覆盖业务结果。
5. deadline 前已接受的 cancel 不被 timeout 覆盖。
6. timeout claim 后的 worker 事件被丢弃，lease 仍等待 worker 真正退出。
7. `QueryPreparer` 在 worker 与 timeout clock 前执行。

### Journal

1. 非正容量被拒绝。
2. 满容量时淘汰最旧 terminal Run，状态和事件同时移除。
3. active 与 `WAITING_INPUT` 不被淘汰。
4. 全部不可淘汰时抛出 `RunCapacityError`。
5. 并发 create 后容量不超过上限。

### Harness / legacy_react

1. execute 不再自行终态；Runtime finalize 后 State 与 `QueryResult` 一致。
2. success/waiting/failed 生成确定性 Action/Observation，摘要有界且不复制原 payload。
3. cancel/timeout 不生成虚假 Legacy Observation。
4. `timeout_seconds=0` 时 Runtime 仍先 prepare，后台对账最终得到 `CANCELLED`。
5. Journal capacity exhausted 时请求原样降级到 delegate。
6. auto、ask、空白 query 继续完全旁路。

## 7. 风险与回滚

主要风险：Runtime terminal 事件顺序变化、恶意或错误的 preparer/finalizer 阻塞线程、进程退出时后台 timeout 对账尚未完成、淘汰非终态 Run，以及 adapter 改写 Legacy payload。

控制：prepare/finalize 无外部 I/O且异常隔离；completion、timeout claim 和 cancel 使用同一 registry lock；timeout 后关闭 worker event gate；Journal 只淘汰终态；辅助 cache 有界；delegate 参数、callback 和返回 Mapping 身份由契约测试锁定。

回滚：移除 `QueryFinalizer` 调用和 completion claim，恢复 executor 内 best-effort 终态；移除 Journal 容量逻辑和 `legacy_react.py`。默认 factory 未切换，因此回滚不需要迁移生产数据或公共 HTTP/SSE 协议。

剩余边界：通用 Journal 对单个非终态 Run 没有 event/byte 上限；当前 sidecar 的 `max_steps=4` 将事件规模限制在很小范围。超过 256 个同时 capacity fallback 且 finalizer 长时间延迟时，最旧辅助标记会被淘汰，该 Run 只损失 Harness 对账，Runtime 权威结果不受影响。两项在 durable Journal / Stage 4 设计时重新处理。

## 8. 验证记录

- 定向 closure：49/49。
- Runtime、Adapter、SSE、授权/持久化/隔离与 Harness 组合：116/116。
- `scripts/test.py fast`：134/134。
- `scripts/test.py coverage`：134/134；全仓库 20.7%，`src/runtime` 90.5%，`src/agent_harness` 88.9%。
- 独立 Terra 只读复审：no blocking findings；复审定向测试 96/96。

Stage 1 工程收尾不等于可以跳过能力基线。仓库现有 BIRD、quick 和 sql-only benchmark，但尚未形成架构方案定义的 Golden Investigation 固定数据、Legacy 基线与 grader；下一任务应先完成 Stage 0 Golden Eval baseline，再实施 Stage 2 Tool Gateway。
