# OpsMind Query Runtime 设计方案

> 状态：CURRENT Runtime 核心合同；原第一阶段设计与迁移计划保留为历史依据
> 原始设计日期：2026-07-15
> 原第一阶段范围：Query Runtime 边界、并发隔离、入口迁移、测试门槛
> 原第一阶段不在范围：Task/Run 完整持久化、resume/rerun、CLI、MCP 标准化、目录大重排；最新局部持久能力见第 0 节

## 0. 当前边界（last_verified：2026-10-10）

工厂在统一 QueryRuntime 外围装配 AnalyticsQueryExecutor；确认口径的刷新/调查/重跑走分析工作台，其余请求委托 InvestigationQueryExecutor 与 Legacy。Web 默认 legacy，桌面显式 harness，investigate 使用严格策略。授权、Session lease、取消/超时与事件仍归 Runtime。

Legacy registry/lease 仅进程内；Harness 已有 SQLite checkpoint/resume；Agent Mode 另有持久 Task/Step DAG、审核账本与 rerun。统一 Product Run journal、Artifact registry、多进程 lease 和跨库一致恢复仍为 TARGET。不能把已有局部持久能力写成“完全未实现”，也不能把它们等同于统一恢复。

最近业务门禁为 2026-10-10 fast/coverage 各 276 passed；本轮仅做文档静态核对。完整 CURRENT/TARGET、证据与限制见 [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md)。第 1 节起保留原第一阶段决策与迁移合同，阶段性“不在范围”指当时范围。

### 第一阶段历史验收（2026-07-15）

2026-07-15 已完成第一阶段生产接线：

- `src/runtime/` 提供 `QueryRuntime`、`QueryRun`、`QueryRuntimeClient`、统一 factory、Principal 授权、Session lease、取消、超时、语义事件和有界缓冲。
- Web SSE/stop、MCP、飞书和三个评测 Adapter 复用同一 Runtime；`process_query()` 保留单向 legacy 兼容，不允许 Runtime 递归调用它。
- 生产 `LegacyQueryExecutor` 每 Run 创建独立 Core scope；Core、ContextManager、Agent、DataEngine 和 ArtifactNamer 不跨 Run 共享。兼容模式直接传单例 Core 时仍使用全局安全闸。
- 不同 Session 可并发；同一 Session、取消中的 Session 和超时但 worker 未退出的 Session 均拒绝重入。
- Agent 不再提前写 Evidence。Core 先保存 assistant message，再用真实 message ID 将 Evidence 与 event 原子写入当前项目数据库；取消/超时后阻止迟到 assistant/Evidence。
- Artifact 文件名包含 `run_id` namespace；静态 Matplotlib 渲染只锁临界区。
- fast/coverage 门禁为 48/48；`src/runtime` 行覆盖率 90.24%、分支覆盖率 68.48%。

实现与原设计的一个有意差异：第一阶段持久化仍是 **Legacy Core 单写 + Core finalize**，Runtime 本身不重复写消息。完整 `RUNTIME_MANAGED`、run_id 幂等列、Artifact registry、durable journal/outbox、resume/rerun 和多进程 lease 延后到 Task/Run 阶段，该历史第一阶段结论不得用来否认后续 Harness/Task 的局部持久能力；当前仍不得宣称统一跨进程恢复。

---

## 1. 决策摘要

原第一阶段采用的方案（已落地）：

> **进程级 `QueryRuntime` + 每次查询独立 `QueryRun` / `RunContext` + `OpsMindCore.process_query()` 兼容适配器。**

Runtime 对调用方只暴露两个入口：

1. `start(request) -> QueryRun`
2. `cancel(command) -> CancelResult`

`QueryRun` 提供事件流和最终结果。Web、未来 CLI、MCP 都通过同一个 Runtime 契约执行，SSE 只负责传输映射，不再拥有运行生命周期。

第一阶段不引入完整的持久化 Product Run、checkpoint、resume 或 rerun。此时的 `run_id` 只是不可伪造的执行关联 ID，不承诺跨进程恢复。这样可以先解决当前真实风险，又不把一次并发治理扩张成产品域重写。

### 1.1 选择理由

- 接口足够小，调用方不需要理解 Agent、DataEngine、回调、线程或 SSE。
- 运行态边界明确，可验证不同 Session 并发不会串状态。
- 保留现有 `process_query()`、CHAT/RAG/SCHEMA/MIXED/ReAct 和结果字典，降低迁移风险。
- 为 CLI、MCP、Task/Run 和 Evidence 演进提供稳定入口，但不提前实现尚未需要的能力。
- 符合 `PRODUCT_STRATEGY.md` 的 Adapter-first、统一 Runtime、禁止大爆炸重构原则。

---

## 2. 实施前问题基线（历史）

### 2.1 请求级状态存放在进程级单例中

`src/api/deps.py` 返回全局 `OpsMindCore`。该对象又复用 `OpsMindAgent` 和 `DataAnalysisEngine`。

当前请求级状态包括但不限于：

- `OpsMindCore.current_state`
- `OpsMindCore.current_intent`
- `OpsMindCore._last_intent_result`
- `ContextManager._current_session_id`
- `OpsMindAgent._current_session_id`
- `OpsMindAgent._current_session_metadata`
- `OpsMindAgent._cancel_event`
- `OpsMindAgent._last_analysis_result`
- `OpsMindAgent._last_db_query_export`
- `OpsMindAgent._last_sandbox_shadow_result`
- Agent 的 chart/table plan 配置与 column mappings

这些字段会在一次查询开始时重置，并在工具执行过程中持续改写。两个 Session 同时运行时，后启动的查询可能覆盖前一个查询的上下文、取消信号、产物和最终结果。

### 2.2 并发控制与取消属于路由层

`src/api/routers/chat.py` 维护：

- `_ACTIVE_CHAT_SESSIONS`
- cancel event registry
- request ID
- worker thread 到 asyncio queue 的桥接
- timeout、清理和 SSE 生命周期

因此：

- Web 有单 Session 防重，MCP、飞书和直接 Python 调用没有等价约束。
- `/chat/stop` 通过 Session 查找取消信号，授权和运行所有权没有在统一边界内保证。
- `asyncio.wait_for(asyncio.to_thread(...))` 超时只停止等待，不能终止底层线程。
- 超时或取消后，如果过早释放 Session，旧 worker 可能与新请求同时写消息和产物。

实施前仅完成了 stream/stop 的 Session owner 前置校验。第一阶段现已将活动 Run 注册、取消所有权和 worker 退出前 lease 收归 Runtime。

### 2.3 持久化与 Evidence 时序不完整

`OpsMindAgent._build_result()` 会先创建 EvidencePack，并使用一个随机 `message_id`。真实助手消息之后才由 `OpsMindCore.process_query()` 持久化。

目标时序应为：

1. 授权并取得 Session 执行权。
2. 保存用户消息和 Run 开始记录。
3. 执行查询，不持有数据库事务。
4. 保存真实助手消息，获得真实 message ID。
5. 保存 Artifact、Evidence 和 Run 终态。

第一阶段采用 Legacy Core 单写，禁止 Runtime 重复保存消息；Evidence 时序已修正为先保存真实 assistant message，再由 Core finalize Evidence。完整 durable Run journal 仍留待后续阶段。

### 2.4 调用方不能一次切换

当前直接调用 `OpsMindCore.process_query()` 的调用方至少包括：

- FastAPI `/chat/stream`
- MCP 原型
- 飞书机器人
- BIRD、SQL-only、quick eval 等评测脚本
- `test_main_workflow_chat.py`
- `test_main_workflow_mixed.py`

因此 `process_query()` 的位置参数、callback 和返回字典必须保留到调用方迁移完成。

---

## 3. 必须保持的约束

### 3.1 行为约束

- 保留 CHAT、RAG、SCHEMA、DATA、MIXED 和 ReAct 的现有分派语义。
- 保留 fast、deep、pro 模型预设。
- 保留预处理确认和 `WAITING_FILE` / waiting-input 类结果。
- 保留图表、表格、response blocks、DB export、trace 和 pack ID 的现有输出。
- 所有 SQL 路径继续经过现有只读安全链，Runtime 不复制 SQL 执行逻辑。
- DataSpace、Knowledge Base、Sandbox Provider 保持现有边界。

### 3.2 安全约束

- Runtime 必须在注册活动 Run 和写用户消息之前验证 Session 所有权。
- start、cancel、未来 inspect/rerun/resume 都必须携带 Principal。
- 不能信任调用方传入的 roles；Runtime 应按 user ID 从存储重新解析权限。
- DB 凭证、原始连接配置和敏感环境变量不得进入通用事件、日志或 Evidence。
- 取消其他用户的 Session 必须在产生任何副作用前失败。

### 3.3 并发约束

- 同一 Session 同时最多一个实际执行中的 Run。
- 收到取消请求不等于 worker 已退出；worker 退出前不得释放 Session lease。
- 不同 Session 只有在 Agent、DataEngine 和 Core 的请求级状态隔离后才能真正并发。
- 第一阶段允许用全局 single-flight gate 暂时串行，以正确性换吞吐。
- 进程内活动 Run 注册表只支持单 Runtime 进程；多 Uvicorn worker 不在第一阶段支持范围。

### 3.4 兼容约束

- 前端 SSE 事件名和 payload 在首轮迁移中保持不变。
- SSE keepalive、序列化和模拟 token 分块属于 HTTP Adapter，不进入领域 Runtime。
- `OpsMindCore.process_query()` 继续支持同步调用。
- 第一阶段不得重写 `main_workflow.py` 中的业务 handler。

---

## 4. 备选设计比较

### 4.1 方案 A：最小异步事件流

接口仅为 `run(command) -> AsyncIterator[Event]` 和 `cancel(command)`。

优点：接口最深、最难误用，Web/CLI/MCP 都可以消费同一事件流。  
缺点：同步调用方必须收集终态；如果未来需要多个订阅者或 inspect，单个 iterator 不够表达。

### 4.2 方案 B：命令总线 + RunHandle

接口提供 `execute`、`submit`、`inspect`、`cancel`，并提前加入 `StartQuery`、`RerunQuery`、`ResumeQuery`。

优点：适合完整 Task/Run、事件重放和多入口自动化。  
缺点：当前还没有 durable RunStore 和 checkpoint，提前暴露 resume/rerun 会形成虚假能力和更大的兼容负担。

### 4.3 方案 C：当前 FastAPI 调用方优先

进程级 Runtime 创建每次查询独立的 `QueryRunScope`，保留 `process_query()` 兼容入口，先迁移 `/chat/stream` 和 `/chat/stop`。

优点：迁移成本最低，能尽快收回路由层生命周期。  
缺点：如果 Scope 只是 thread-local/contextvar，而底层仍共享 Agent/DataEngine，可变状态问题并没有真正解决。

### 4.4 方案 D：Ports & Adapters

明确区分 Session Repository、Query Kernel、Evidence Writer、Model/DB/Sandbox Port，以及 Process/Run/Operation 生命周期。

优点：并发、授权和事务边界最清楚。  
缺点：一次性实现全部端口会增加大量浅接口，违背最小改动原则。

### 4.5 最终选择

采用 **A 的小接口 + C 的兼容迁移 + D 的生命周期和安全原则**。

暂不采用 B 的完整命令总线；当 durable Task/Run 进入实施阶段，再增加 inspect、rerun、resume，而不是现在预留空实现。

---

## 5. 推荐接口

以下是目标契约，不是本轮代码实现。

```python
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any, Literal, Protocol


@dataclass(frozen=True, slots=True)
class Principal:
    subject: str
    kind: Literal["user", "service", "legacy"] = "user"


@dataclass(frozen=True, slots=True)
class QueryRequest:
    session_id: str
    query: str
    principal: Principal
    model_preset: Literal["fast", "deep", "pro"] = "fast"
    mode: Literal["auto", "ask", "investigate"] = "auto"


@dataclass(frozen=True, slots=True)
class CancelQuery:
    principal: Principal
    session_id: str
    run_id: str | None = None


class QueryOutcome(str, Enum):
    SUCCEEDED = "succeeded"
    WAITING_INPUT = "waiting_input"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class QueryEvent:
    run_id: str
    session_id: str
    sequence: int
    kind: str
    data: Mapping[str, Any]
    occurred_at: datetime


@dataclass(frozen=True, slots=True)
class QueryResult:
    run_id: str
    session_id: str
    outcome: QueryOutcome
    response: str
    intent: str | None
    response_blocks: tuple[Mapping[str, Any], ...]
    artifacts: tuple[Mapping[str, Any], ...]
    evidence_id: str | None
    error: Mapping[str, Any] | None
    legacy_payload: Mapping[str, Any]


class QueryRun(Protocol):
    @property
    def run_id(self) -> str: ...

    def events(self) -> AsyncIterator[QueryEvent]: ...

    async def result(self) -> QueryResult: ...


class QueryRuntime(Protocol):
    async def start(self, request: QueryRequest) -> QueryRun: ...

    async def cancel(self, command: CancelQuery) -> bool: ...
```

### 5.1 为什么保留 `legacy_payload`

首轮迁移不能同时完成强类型结果模型和所有调用方改造。`legacy_payload` 允许：

- `process_query()` 返回原字典。
- SSE Adapter 继续投影现有 charts/tables/blocks/export 字段。
- 新调用方优先读取稳定字段。
- 后续按字段逐步消除原始字典，而不是复制两套结果组装逻辑。

它是有退出计划的兼容字段，不允许成为新业务逻辑的唯一输入。

### 5.2 领域事件与 SSE 事件

Runtime 目标事件：

- `run.started`
- `status.changed`
- `route.decided`
- `tool.started`
- `tool.completed`
- `tool.failed`
- `text.delta`
- `interaction.required`
- `artifact.created`
- `run.completed`
- `run.cancelled`
- `run.failed`

`LegacySseMapper` 负责映射为现有：

- `status`
- `intent`
- `tool`
- `agent_trace`
- `token`
- `preprocessing_issues`
- `charts`
- `tables`
- `response_blocks`
- `error`
- `done`

每个被接受的 Run 必须有递增的 sequence，并且只能有一个终态事件。终态之后不得再产生事件。

---

## 6. 内部生命周期

### 6.1 Process 生命周期

允许复用：

- `QueryRuntime`
- 活动 Run 注册表
- Session/Message Repository
- DataSpace Registry
- KB/DataSpace 只读 Store cache
- 明确线程安全的 LLM/HTTP client 或 client factory
- DB connector pool/factory
- Sandbox client/provider factory
- 配置与模型目录

### 6.2 Run 生命周期

每次 `start()` 必须独占：

- `run_id`
- `SessionSnapshot`
- cancellation token
- deadline/budget
- event sequence 和有界事件通道
- route、intent 和 workflow state
- Agent 实例或完整 `AgentRunState`
- DataEngine 实例或不可变 `AnalysisOptions`
- analysis result、DB export、sandbox result
- chart/table plan 与 mappings
- artifact collector
- persistence mode

仅新建 Agent 而继续共享可变 DataEngine 不算完成隔离。

### 6.3 Operation 生命周期

- 单次 LLM 请求
- 单次只读数据库连接/事务
- 单次 sandbox job
- 单次外部知识库调用

外部调用必须接受 deadline/cancellation；如果 Provider 不支持强制取消，Runtime 至少要做到超时、忽略迟到结果，并在 worker 真正退出前保留 Session lease。

### 6.4 Session Snapshot

Run 开始时读取一次经过授权的 Session Snapshot，包括：

- Session ID 和 owner
- 消息历史与摘要
- DataSpace/数据源引用
- 文件引用
- 预处理确认配置
- 安全的模型和上下文策略
- 版本号

Snapshot 不包含可直接泄漏的数据库密码。运行期间 Session 配置变化不应静默混入当前 Run；finalize 时可用版本号检测冲突。

---

## 7. 执行时序

```mermaid
sequenceDiagram
    participant A as Web/CLI/MCP Adapter
    participant R as QueryRuntime
    participant S as Session Repository
    participant L as Active Run Registry
    participant E as Legacy/Query Executor
    participant P as Message/Evidence Finalizer

    A->>R: start(QueryRequest)
    R->>S: authorize + load snapshot
    S-->>R: SessionSnapshot
    R->>L: acquire session lease
    L-->>R: run_id + cancellation token
    R-->>A: QueryRun
    R->>E: execute(RunContext)
    E-->>R: ordered semantic events
    R-->>A: events()
    E-->>R: execution outcome
    R->>P: finalize exactly once
    P-->>R: assistant message + Evidence refs
    R->>L: release after worker exits
    R-->>A: terminal event + result
```

### 7.1 同 Session 策略

首版使用 reject，而不是隐式排队：第二个 Run 返回明确冲突。原因：

- 用户不会误以为任务已经开始。
- 不需要处理队列取消、顺序和过期问题。
- 与现有 Web 的 409 行为一致。

未来 Task/Run 系统可以显式提供队列，但不放入本次重构。

### 7.2 超时和取消策略

- Adapter 断开、用户 stop、Runtime deadline 都设置同一个 cancellation token。
- 取消请求必须验证 Principal 对 Session/Run 的所有权。
- Runtime 可以停止向客户端输出，但不得假设 worker 已终止。
- worker 未退出前，Session lease 保持占用。
- 迟到结果不得覆盖已经确定的终态。
- 在持久化从 Legacy Core 迁出前，无法完全阻止旧 worker 的迟到写入；这是移除 global gate 前必须解决的风险。

---

## 8. 兼容层

### 8.1 `OpsMindCore.process_query()`

迁移期间保持原签名：

```python
def process_query(
    self,
    query: str,
    session_id: str | None = None,
    status_callback=None,
    user_id: str | None = None,
    model_preset: str = "fast",
    cancel_event=None,
) -> dict:
    ...
```

兼容迁移顺序：

1. 将当前方法体机械移动到 `_process_query_legacy()`，行为不变。
2. `LegacyQueryExecutor` 只调用 `_process_query_legacy()`。
3. Web 先调用 `QueryRuntime`。
4. 当 Runtime 稳定后，`process_query()` 变成同步 collector，通过 Runtime 执行并返回 `legacy_payload`。

禁止 Runtime 调用 `process_query()`，同时 `process_query()` 又调用 Runtime，否则会形成递归。兼容方向必须始终唯一。

### 8.2 SSE Adapter

HTTP 层保留：

- `StreamingResponse`
- SSE frame 编码
- keepalive
- 客户端断开检测
- 旧事件名称和 payload 兼容

HTTP 层移除：

- 活动 Run 所有权
- cancel event registry
- 同 Session admission
- worker 终态判断
- 业务级 timeout 状态

### 8.3 Legacy Persistence Mode

迁移期存在两个模式，但每次 Run 只能选择一个：

- `LEGACY_SELF_MANAGED`：旧 Core 保存消息、Artifact 和 Evidence；Runtime 只投影结果。
- `RUNTIME_MANAGED`：Runtime 负责 begin/finalize；旧 Core/Agent 不再写入。

禁止双写。切换到 `RUNTIME_MANAGED` 之前必须增加 exactly-once 测试。

---

## 9. 增量实施切片

当前状态：Slice 1-6、Adapter 迁移和第一阶段 Evidence 时序修复已完成。Slice 0 已覆盖 Runtime/SSE/compatibility 核心行为，但 CHAT/RAG/SCHEMA/MIXED/ReAct 全矩阵仍需继续迁移历史测试。Slice 7 的 durable `RUNTIME_MANAGED` 部分与完整 Artifact registry 延后到 Task/Run 持久化阶段。

每个切片都应独立可回滚，不修改依赖、环境配置或目录结构。

### Slice 0：行为刻画测试

目标：在重构前冻结当前外部行为。

- 冻结 `process_query()` 的位置参数、callback 和结果字典。
- 冻结 SSE 事件名称、关键 payload、error 和 done。
- 参数化覆盖 CHAT、RAG、SCHEMA、MIXED、ReAct、预处理等待。
- 使用 fake model/engine，不调用真实远程模型。

退出条件：测试能在当前代码上稳定通过。

### Slice 1：Runtime contract 与内存 Run registry

目标：建立新边界，但不切换生产调用方。

- 增加 `QueryRequest`、`QueryEvent`、`QueryResult`、`QueryRun`、`QueryRuntime`。
- 增加 Principal 授权前置。
- 增加 run ID、事件序号、同 Session single-flight 和取消注册。
- 使用 fake executor 完成 Runtime contract tests。

退出条件：未授权请求零副作用；同 Session 冲突；事件唯一终态。

### Slice 2：Legacy executor 与安全闸

目标：让 Runtime 能执行现有主链路，但先保证正确性。

- 将现有主流程机械提取为 `_process_query_legacy()`。
- `LegacyQueryExecutor` 调用旧流程。
- 使用全局 single-flight gate 串行所有 Legacy Run。
- 标记 `LEGACY_SELF_MANAGED`，禁止 Runtime 重复持久化。

退出条件：所有 characterization tests 通过；结果和 SSE 无行为回归。

### Slice 3：迁移 Web Adapter

目标：生命周期从 `chat.py` 收归 Runtime。

- `/chat/stream` 调用 `QueryRuntime.start()`。
- `/chat/stop` 调用授权后的 `QueryRuntime.cancel()`。
- 路由移除活动 Session 和 cancel registry。
- `LegacySseMapper` 保持前端协议。

退出条件：现有前端无需改动；stop/timeout/断开测试通过。

### Slice 4：抽离 Core Run 状态

目标：去除 Core 的请求级共享字段。

- `current_state`、`current_intent`、`_last_intent_result` 移入 RunContext。
- 查询主链路显式传递 Session ID，不依赖隐式 current Session。
- 管理类 API 仍保留在 Core，不进入 Query Runtime。

退出条件：两个 Session 的 Core route/state 隔离测试通过。

### Slice 5：抽离 Agent 和 DataEngine Run 状态

目标：支持真正的跨 Session 并发。

- Agent 的 `_current_*`、`_last_*`、cancel、plan 和 artifact 字段移入 `AgentRunState`，或每 Run 创建 Agent。
- DataEngine 的预处理、表格配置和查询级产物改为 Run 参数，或每 Run 创建 DataEngine。
- 昂贵但只读、线程安全的依赖通过 factory/cache 复用。
- 不使用浅拷贝 Core/Agent 作为隔离方案。

退出条件：barrier 测试证明两个 Session 真正重叠执行且状态完全隔离。

### Slice 6：移除全局安全闸

目标：恢复不同 Session 并发。

- global single-flight 替换为 per-session lease。
- 同 Session 仍 reject。
- worker 真正退出后才释放 lease。

退出条件：并发、取消、迟到结果和资源清理测试全部通过。

### Slice 7：Runtime 统一持久化与 Evidence

目标：修复 exactly-once 和真实 message ID。

- 切换为 `RUNTIME_MANAGED`。
- begin/finalize 使用短事务，不在模型/DB/沙箱调用时持有事务。
- 先保存真实 assistant message，再写 Evidence。
- Artifact 失败残留登记为 orphan，后续 TTL 清理。
- Evidence 查询按用户/Session 校验所有权。

退出条件：消息、Artifact、Evidence 只写一次；Evidence 绑定真实 message ID。

### Slice 8：迁移非 Web 调用方

目标：所有入口复用统一 Runtime。

- 评测脚本迁移到同步 collector 或 Runtime client。
- 飞书迁移到 Runtime。
- 正式 MCP Adapter 迁移到 Runtime。
- 保留 `process_query()` 到兼容调用方全部迁出。

退出条件：Web、评测、飞书和 MCP 的 contract parity 通过。

---

## 10. 测试策略

### 10.1 Runtime contract tests

- 接受请求后返回唯一 run ID。
- 未授权请求在 registry、消息和事件产生前失败。
- 同一 Session 第二个 Run 被拒绝。
- 不同 Session 在解除 global gate 后可以真实并发。
- sequence 严格递增。
- 每个 Run 只有一个终态，终态之后无事件。
- `result()` 与终态事件内容一致。

### 10.2 并发隔离测试

使用 barrier fake 同时阻塞两个 Run，分别设置：

- 不同 user/session
- 不同 model preset
- 不同 query/history
- 不同 DataSpace/文件
- 不同 preprocess options
- 不同 artifact/export
- 不同 cancel token

断言两个 worker 真实重叠，并且任何状态、事件、消息、产物和 Evidence 都不交叉。

### 10.3 路由兼容矩阵

- CHAT 快路径
- RAG 快路径
- SCHEMA 快路径
- DATA / ReAct
- MIXED：KB -> DATA
- MIXED：DATA -> KB
- MIXED fallback
- Agent decides
- 预处理需要用户确认
- 数据库模式与 SQL 安全链

每条至少断言：最终 intent、核心 response 字段、关键事件、消息数量和 artifact 投影。

### 10.4 取消与超时

- stop 只影响目标 Run。
- 用户 B 不能取消用户 A。
- 取消后 worker 退出前不能启动同 Session 新 Run。
- 超时设置取消 token，但不提前宣称线程已停止。
- 迟到 success 不得覆盖 cancelled/timed-out 终态。
- 客户端断开不造成无界事件队列。

### 10.5 持久化

- 用户消息恰好一次。
- success/waiting assistant 消息恰好一次。
- 明确失败策略：失败是否保存 assistant error message 必须固定。
- Artifact 与 Run/message 可追踪。
- Evidence 使用真实 assistant message ID。
- Evidence 写入失败不丢失已成功的答案，但必须显式标记 unverified。

### 10.6 适配器

- SSE keepalive 不进入 Runtime 事件。
- 前端已有 SSE 名称和 payload 不变。
- `process_query()` 原位置参数和 callback 可用。
- 同一 fake executor 通过 Web、同步 adapter、未来 CLI/MCP 得到等价结果。

---

## 11. 风险与控制

### 11.1 吞吐暂时下降

Slice 2 的全局 gate 会串行所有 Legacy Run。它是显式的过渡安全措施，不是最终架构。

控制：记录 gate 等待时间；Slice 5 并发隔离通过后立即进入 Slice 6，不长期保留。

### 11.2 每 Run 创建引擎增加成本

Agent/DataEngine 每 Run 创建可能增加延迟和内存。

控制：先保证正确性；之后只共享已经证明无状态或线程安全的重依赖，不共享 Run scratch。

### 11.3 取消是协作式

LLM SDK、数据库驱动或 sandbox 调用可能无法被强制终止。

控制：统一 deadline、provider timeout、取消 token；worker 退出前保持 lease；忽略迟到结果。

### 11.4 多 worker 不一致

进程内 registry 无法协调多个 Uvicorn worker。

控制：v0.7 Local Runner 明确单 Runtime 进程。需要多 worker 时，再引入持久化 Run journal/lease，而不是偷偷依赖进程内状态。

### 11.5 兼容层变成永久负担

`legacy_payload`、`LegacySseMapper` 和 `process_query()` 可能长期存在。

控制：每个兼容层记录移除条件；新功能不得只写入 legacy 字典；Slice 8 完成后评估删除。

### 11.6 双写和迟到写入

Runtime 与旧 Core 同时保存消息会重复；超时 worker 可能迟到写入。

控制：显式 Persistence Mode；迁移期只能有一个 writer；移除 global gate 前完成 Runtime-managed finalize。

---

## 12. 明确不做

- 不在本轮实现 Task/Run 数据表。
- 不实现 checkpoint、resume、rerun、事件持久化或跨进程恢复。
- 不重写 CHAT/RAG/SCHEMA/MIXED handler。
- 不替换自研 Agent 框架。
- 不复制 SQL 安全链。
- 不重排整个 `src/services/`。
- 不移动 `knowledge_base/` 或 `sandbox/`。
- 不同时启动 CLI 和 MCP 大改。
- 不通过一把永久全局锁掩盖状态所有权问题。

---

## 13. 实施文件边界

在当前“不得创建目录结构”的约束下，首轮建议使用现有目录中的少量文件：

- 新增 `src/query_runtime.py`：Runtime contract、registry、legacy executor 和 run handle。
- 修改 `src/main_workflow.py`：机械提取 legacy body，后续迁移 Core Run 状态。
- 修改 `src/api/deps.py`：提供 Runtime 单例依赖。
- 修改 `src/api/routers/chat.py`：改为 Runtime/SSE adapter。
- 后续修改 `src/agent.py`：抽离 AgentRunState。
- 后续修改 `src/services/data_engine.py`：移除请求级共享配置。
- 测试优先放入现有 `tests/`，不新增测试目录。

每个 Slice 实施前都要重新检查 dirty worktree，不能覆盖当前已有删除项和未跟踪文件。

---

## 14. 实施验收门槛

只有同时满足以下条件，才能认为 Query Runtime 第一阶段完成：

1. `/chat/stream` 与 `/chat/stop` 不再维护业务级活动 Run/cancel registry。
2. 所有 start/cancel 都在 Runtime 内校验所有权。
3. `process_query()` 行为兼容测试通过。
4. SSE golden tests 通过，前端不需要同步修改。
5. 同 Session 重入被拒绝，worker 退出前不释放 lease。
6. 两个 Session 的 barrier 测试证明无状态串扰。
7. Agent/DataEngine 不再共享请求级 mutable state。
8. 消息和 Evidence 不双写，Evidence 使用真实 message ID。
9. SQL、DataSpace、KB、sandbox 仍复用原实现。
10. global single-flight 已移除，或被明确标注为尚未完成的临时安全模式。

---

## 15. 推荐授权范围

首次实施只授权 **Slice 0-2**：

- 先补行为刻画测试。
- 新增 Runtime contract 和 fake contract tests。
- 接入 Legacy executor 与全局安全闸。
- 暂不切换 Web 路由。
- 暂不改变消息/Evidence 持久化。

这样能先建立可验证的新边界，且回滚只需移除未被生产调用的 Runtime 与 legacy adapter，不影响当前前端和 API。

Slice 0-2 验证通过后，再单独申请 Slice 3 的 Web 迁移授权。
