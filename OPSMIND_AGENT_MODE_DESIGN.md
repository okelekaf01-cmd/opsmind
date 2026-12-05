# OpsMind Agent Mode：复杂任务可靠执行架构

原始设计日期：2026-09-13

状态：`BACKEND CURRENT / PRODUCT TARGET` · last_verified：2026-10-13（后台直接合同与 HTTP/SQLite 离线测试）。

Phase A/B/C 后端已有 Task Store、Step DAG、调度/Worker、Verifier、Approval、副作用账本、恢复与 rerun 实现。普通客户端 Task Center 已于 2026-09-19 移除，后端和数据保留。完整 Agent Mode 产品旅程未验收；本日 fast 276 passed 不能替代专项验收。已有后台审核账本不等于分析工作台统一提案/审核已经接通。
范围：在现有 QueryRuntime / Harness 上增加可持久化的复杂任务执行层；不替换普通问答与现有调查入口。

## 1. 结论

OpsMind 下一阶段不应继续扩张单条 ReAct 循环。复杂任务需要从“持续聊天直到模型说完成”升级为“先持久化 Task，再执行可恢复 Step DAG，最后由独立验收器判断是否完成”。

目标架构采用一个 Supervisor 和一组受限 Worker：

- Supervisor 负责拆解、依赖、预算、调度、恢复和收敛。
- Worker 只领取一个有输入、输出和验收条件的 Step，不持有权威任务状态。
- Durable Run Store 是任务状态唯一事实源，UI 断线或进程重启不丢任务。
- Tool Gateway 是所有外部动作的唯一出口，负责能力授权、幂等键、回执和未知状态对账。
- Verifier 根据预先保存的验收条件、证据和产物决定通过、补步或失败，模型不能自行宣布任务完成。

这不是“多 Agent 自由讨论”架构。并行只用于 DAG 中已经证明无依赖的步骤，并受共享预算和并发上限约束。

## 2. 当前能力与缺口

2026-10-13 更新：Task/Run/Step/Attempt、持久 DAG、调度/heartbeat/recovery 和终态 Verifier 已有实现，不能再将其写成未编码。Task 读取与过期 Planner/Verifier 提交缺陷已修复，FastAPI Task 调度器已接入真实 Evidence Pack 验收。具体内部 Claim 依赖、失效传播、验证边界和回滚见 [CLAIM_DEPENDENCY_DESIGN.md](CLAIM_DEPENDENCY_DESIGN.md)。下面的 CURRENT/GAP 列表保留原设计基线，当前事实以此补充及 PROJECT_CONTEXT 为准。

### CURRENT：可以复用

- `QueryRuntime` 已拥有 Session owner 校验、single-flight、取消、超时和有序事件。
- `InvestigationGraph` 已有结构化计划、预算预扣、检查点、有界核验和最多两次重规划。
- `SQLiteRunStore` 已有 State、Event、Checkpoint、Interrupt/Resume、Approval、Side-effect Claim/Receipt。
- `ToolGateway` 已有 CapabilityGrant、Policy、超时、取消、幂等缓存和输出限制。
- `WorkerCoordinator` 已有角色权限、总预算、并发上限、冲突合并与顺序降级。
- 桌面端已有任务状态区域、SSE、停止和退出前取消。

### 原设计 GAP（2026-09-13，部分已实现；不作为当前待办清单）

- Chat Session 仍承担过多语义；没有稳定的 `Task -> Run -> Step -> Attempt` 产品对象。
- `QueryRuntime` 的活动 Run 和 lease 仍是进程内状态，应用重启后不能认领并继续执行。
- `InvestigationGraph` 是一次同步调用链，不能把长任务拆成可独立重试和恢复的持久 Step。
- Worker 并行属于单次进程内协调，没有持久队列、租约、heartbeat 或 orphan recovery。
- UI 依赖当前 SSE；断线后缺少按事件游标重新订阅、读取快照和恢复控制。
- 外部副作用虽然已有 claim/receipt 基础，但没有统一 `UNKNOWN -> reconcile` 调度机制。
- 任务完成仍缺少产品级 Acceptance Contract；图和测试中的 verifier 尚未成为所有 Agent Task 的终态门禁。

## 3. 开源架构中应吸收的部分

### OpenHands：Client / Agent Server / Workspace 分层

OpenHands 将客户端、Agent Server 和隔离 Workspace 分开，Agent Server 管理执行并向客户端流式传递事件；本地和远程 Workspace 使用同一上层接口。OpsMind 应借鉴这种边界，把桌面端当作控制客户端，把工具和数据执行留在本地 Runtime/Workspace，而不是放进渲染进程。

来源：[OpenHands Agent Server Overview](https://docs.openhands.dev/sdk/guides/agent-server/overview)

### LangGraph：Checkpoint 与长期 Store 分离

LangGraph 区分 thread-scoped checkpoint 和跨 thread 的 Store。OpsMind 也应把 Run checkpoint、项目知识、业务事实和最终 Artifact 分开保存，避免把聊天 transcript 当成可恢复执行状态。

来源：[LangGraph Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)

### Temporal：Event History、Worker 与恢复语义

Temporal 的核心价值是 Workflow Execution 由 Event History 恢复，失败操作由 Worker 重试。OpsMind 首版不必立刻引入 Temporal 服务，但应先采用兼容的概念：确定性调度决策、append-only event、lease、heartbeat、attempt 和幂等 Activity 边界。

来源：[Temporal Workflows](https://docs.temporal.io/workflows)、[Temporal 开源服务](https://github.com/temporalio/temporal)

### SWE-agent / mini-SWE-agent：保持 Agent Loop 简单

SWE-agent 项目目前推荐更简单的 mini-SWE-agent。这印证一个重要取舍：模型循环应保持小而透明，可靠性放在循环外部的任务系统、工具协议和验证层，而不是把所有调度逻辑塞进 prompt。

来源：[SWE-agent repository](https://github.com/SWE-agent/SWE-agent)

## 4. 目标对象模型

### Task

用户可理解的长期目标。创建时固定：

- `task_id`, `project_id`, `principal_id`
- objective 与明确 non-goals
- Acceptance Contract
- Capability Policy
- 总预算、截止时间和优先级
- 当前状态与最新 `run_id`

Task 不保存执行中间状态；它引用 Run、Evidence 和 Artifact。

### Run

Task 的一次执行实例。保存：

- 输入快照与版本 manifest
- DAG revision
- 状态、事件游标、预算账本
- 当前 checkpoint
- cancel/pause 标记
- 创建、开始、heartbeat、结束时间

同一个 Task 可以 rerun；不得覆盖过去 Run。

### Step

DAG 中一个可调度单元：

- `step_id`, `kind`, dependencies
- typed input/output schema
- CapabilityGrant
- acceptance checks
- retry policy 与 timeout
- side-effect class：`READ_ONLY | IDEMPOTENT_WRITE | NON_IDEMPOTENT_WRITE`

Step 必须足够小，能够独立重试、跳过或人工接管。

### Attempt

Worker 对一个 Step 的一次领取和执行：

- lease owner、lease deadline、heartbeat
- attempt number、started/finished
- model/tool usage
- result/error classification
- receipt/evidence references

Attempt 超时不等于动作未发生。含副作用的 Attempt 在无回执时进入 `UNKNOWN`，必须 reconcile，禁止直接重试。

### Artifact / Evidence

Artifact 是用户结果；Evidence 是验收依据。二者都采用不可变 ID、内容摘要、生产 Step 和 Run lineage。聊天消息只做展示，不作为权威证据。

## 5. 运行时组件

### Agent Control API

首版公开契约：

- `POST /api/tasks`
- `GET /api/tasks/{task_id}`
- `GET /api/tasks/{task_id}/events?after=<sequence>`
- `POST /api/tasks/{task_id}/pause`
- `POST /api/tasks/{task_id}/resume`
- `POST /api/tasks/{task_id}/cancel`
- `POST /api/tasks/{task_id}/approvals/{approval_id}`
- `POST /api/tasks/{task_id}/rerun`

接口必须复用现有 Principal/Project 授权，不允许桌面端获得特殊绕过权限。

### Task Service

Task Service 是状态机唯一写入口：

- 接收目标、约束和 Acceptance Contract。
- 在事务中创建 Task、Run 和初始事件。
- 校验合法状态转换与 revision。
- 聚合 Run 快照供桌面端 inspect。
- 只有 Verifier 通过后才写 `SUCCEEDED`。

### Durable Scheduler

单机首版用 SQLite 实现，无需先引入 Redis/Temporal：

- 查询 ready Step 并以 compare-and-set 领取 lease。
- Worker 定期 heartbeat；过期 lease 进入 recovery。
- READ_ONLY Step 可按策略重试。
- 写 Step 必须查询 Side-effect Ledger 决定重试、对账或等待人工。
- 同一 Step 同一时刻最多一个有效 lease；旧 lease 的迟到结果不得提交。

### Supervisor

Supervisor 是可恢复控制循环：

1. 将目标和 Acceptance Contract 编译为 versioned DAG。
2. 只把依赖完成的 Step 标记 ready。
3. 为每个 Step 分配预算、模型档位与 CapabilityGrant。
4. 读取 Worker 结果和 Verifier 反馈，选择完成、补步或有界重规划。
5. 每次调度决定先写 Event/Checkpoint，再触发 Worker。

Supervisor 不直接调用工具，也不保留仅存在内存中的关键决策。

### Bounded Worker Pool

Worker 使用统一协议：

```text
execute(step_input, capability_grant, budget, cancellation_token)
  -> StepResult(output_refs, evidence_refs, usage, status)
```

建议首版角色：

- `planner_worker`：生成或修订 DAG，不执行外部动作。
- `sql_worker`：只读元数据与 SQL 调查。
- `research_worker`：在明确网络授权下读取外部资料。
- `report_worker`：从已验证 Evidence 生成最终报告。

角色不是独立人格；角色只代表工具权限、输入输出 Schema 和预算。

### Policy & Approval / Tool Gateway

所有 ToolRequest 需要：

- `task_id`, `run_id`, `step_id`, `attempt_id`
- capability + target scope
- deterministic idempotency key
- action fingerprint
- timeout 与输出上限

执行结果统一为：

- `SUCCEEDED(receipt)`
- `FAILED_RETRYABLE`
- `FAILED_FINAL`
- `DENIED`
- `UNKNOWN(reconcile_required)`

高影响操作先持久化 Approval Request；批准绑定 DAG revision、Step 和 action fingerprint，计划变化后自动失效。

### Verifier

Verifier 分三层：

1. 结构检查：产物存在、Schema 正确、预算与授权未越界。
2. 确定性检查：SQL 结果、数据质量测试、文件摘要、引用完整性。
3. 模型审阅：只用于无法完全规则化的内容质量，并受独立预算限制。

Verifier 输出 `PASS | NEED_MORE_EVIDENCE | REPLAN | WAITING_INPUT | FAIL`。`PASS` 是 Task 成功的必要条件。

## 6. 状态机

Task/Run 建议状态：

```text
CREATED -> PLANNING -> READY -> RUNNING
RUNNING -> WAITING_APPROVAL -> RUNNING
RUNNING -> WAITING_INPUT -> RUNNING
RUNNING -> VERIFYING -> SUCCEEDED
VERIFYING -> REPLANNING -> RUNNING
RUNNING -> PAUSED -> RUNNING
RUNNING -> CANCELLING -> CANCELLED
任意活动态 -> FAILED
副作用结果不明 -> RECONCILING -> RUNNING | WAITING_INPUT | FAILED
```

所有状态转换携带 `expected_revision`。重复命令返回同一结果；迟到 Worker 不能覆盖终态。

## 7. 为什么它能处理复杂任务

复杂任务不是因为模型一次能思考更久，而是因为系统允许它安全地：

- 把大目标拆成显式依赖图。
- 在步骤边界保存状态并释放进程。
- 对确定失败进行有限重试。
- 对不确定副作用先对账。
- 等待用户数小时后继续，而不是重跑整个任务。
- 并行执行真正独立的调查。
- 用证据和测试判断完成。
- 在 UI、API 或进程断线后继续 inspect/resume。

现有 ReAct 可以继续作为某个 Worker 内部的短循环，但不再承担整个任务生命周期。

## 8. 实施顺序

Phase A/B/C 是已写入的后端合同，保留下面的范围作为验收依据，不能重复列为尚未编码的任务。完整产品旅程与专项门禁仍待验收，Phase D 是后续选型条件。

### Phase A：单机 Durable Task 垂直切片

不增加外部基础设施。扩展独立版本化 SQLite 存储，完成：

- Task/Run/Step/Attempt/Event/Lease 表。
- Task Service 与 Scheduler。
- 一个 `sql_investigation` Task 模板。
- 桌面端 Task 列表、详情、事件重连、暂停/恢复/取消。
- 进程中断后 orphan lease 恢复。

验收：强制杀死 Worker 后重启应用，任务从最后 checkpoint 继续；不重复已确认的工具动作。

### Phase B：验收驱动与副作用对账

- Acceptance Contract 编译。
- Verifier 成为唯一成功门禁。
- Side-effect Ledger 接入所有写工具。
- Approval 与 DAG revision/action fingerprint 绑定。
- `UNKNOWN` 对账队列和人工处理 UI。

验收：模拟“动作成功但响应丢失”，系统不得盲目重试；任务停在 RECONCILING 并展示可核对信息。

### Phase C：有界并行 Worker

- 将现有 `WorkerCoordinator` 接到持久 Step/Attempt。
- 基于 DAG dependency 调度，不接受模型自行声明并行。
- 共享总预算、每角色上限和公平取消。
- 冲突产物由 Verifier 处理。

验收：两个无依赖 Step 可并行；有依赖 Step 不得提前执行；任一失败不会破坏其他已完成证据。

### Phase D：是否引入 Temporal 的退出条件

先测量再决定。满足任一条件后评估 Temporal：

- 需要多进程或多机器 Worker。
- SQLite lease 竞争或恢复延迟成为真实瓶颈。
- 需要数天级任务、定时器、Child Workflow 或跨服务 durable execution。
- 自研 Scheduler 的维护成本已高于部署额外服务。

未满足前保持单机 SQLite，避免为了“像成熟 Agent”增加无证据的运维负担。

## 9. 自动化验收

### Contract

- Task 状态转换、revision 冲突和唯一终态。
- 事件 sequence 单调、断线游标重放、快照一致性。
- lease 领取、heartbeat、超时和 stale attempt 拒绝。
- pause/resume/cancel 在各阶段线性化。

### Integration

- 临时 SQLite + DuckDB + Fake Model 跑完整 Task。
- 规划后崩溃、工具前崩溃、工具后回执前崩溃、核验中崩溃。
- 幂等读重试、写动作 UNKNOWN、reconcile 成功/失败。
- WAITING_APPROVAL 和 WAITING_INPUT 重启恢复。

### Desktop E2E

- 创建任务后关闭页面，后台继续运行。
- 重开桌面端后按事件游标恢复进度。
- 用户能看到当前 Step、Attempt、预算、证据和失败分类。
- 停止任务后不残留有效 lease；旧 Worker 的迟到结果被拒绝。

## 10. 本阶段不做

- 不把多个模型聊天室当作 Multi-Agent。
- 不让 Worker 绕过 Tool Gateway 直接访问文件、数据库或网络。
- 不用 transcript 作为 checkpoint。
- 不默认自动批准写操作。
- 不先引入 Temporal、Redis 或 Kubernetes。
- 不改变 Legacy/普通问答默认路径。
- 不在完成离线可靠性验收前宣称复杂任务生产可用。

## 11. Level 2 变更边界

实施会涉及持久化格式、公开 Task API、后台调度与桌面任务模型，属于 `AGENTS.md` Level 2。进入代码阶段前需将 Phase A 的 Schema、API、回滚方式和迁移策略固定并获得单独批准。

推荐回滚点：Agent Mode 使用独立版本化数据库和 feature flag；关闭后保留历史 Task/Event/Artifact 只读查看，现有 Chat、Legacy 和 Investigation 入口继续工作。
