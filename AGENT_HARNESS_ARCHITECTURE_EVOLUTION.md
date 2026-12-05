# OpsMind Agent Harness 架构演进方案

> 文档类型：架构演进方案  
> 版本：v1.1  
> 原始阶段记录：2026-08-18；last_verified：2026-10-10（当前边界静态核对）
> 状态：IMPLEMENTED PREVIEW；Stage 0-7 是历史本地阶段验收，不等于完整产品交付。Web 默认 legacy，桌面启动显式 harness；分析工作台走独立 AnalyticsQueryExecutor。统一审核、通用方法、多源 Builder 产品与真实模型基线仍有缺口。
> 目标版本：v0.7 Agent Capability Preview -> v0.9 Warehouse Builder  
> 依赖文档：`docs/archive/harness-2026-08/AGENT_CAPABILITY_AND_WAREHOUSE_BUILDER_PRD.md`、`QUERY_RUNTIME_DESIGN.md`、`TESTING_STRATEGY.md`、`PROJECT_CONTEXT.md`

---

## 实施快照

| 阶段 | 当前状态 | 已验证边界 |
|---|---|---|
| Stage 0 | 本地完成 | 10 项 Golden Fake Eval；真实 Legacy 模型 baseline 未运行 |
| Stage 1 | 完成 | 协议、Kernel、Journal、Legacy sidecar 与 Runtime 对账 |
| Stage 2 | 完成 | Capability Tool Gateway、只读 SQL、安全失败与幂等 |
| Stage 3 | 垂直切片完成 | 订单/退款净收入 Investigation Graph；其他域回退 Legacy |
| Stage 4 | 本地完成 | Context Manifest、SQLite checkpoint、interrupt/resume |
| Stage 5 | 完成 | 确定性优先 Verification 与独立证据门禁 |
| Stage 6 | Service 完成 | 本地 DuckDB 审批、测试、发布、恢复与回滚；无公开产品入口 |
| Stage 7 | 能力完成、默认关闭 | Worker 权限/预算/冲突/fallback；启用仍需真实 Eval 证据 |

统一工厂默认 `legacy`，只有显式设置 `OPSMIND_AGENT_RUNTIME=harness` 才启用 Investigation executor；移除变量并重启即可回滚。2026-08-18 本地基线为 Golden 10/10、fast/coverage 187/187，全仓库综合覆盖率 30.0%，`src/agent_harness` 72.1%。

---

## 0. 一页结论

### 0.1 核心决策

OpsMind 不应把当前单线 ReAct 直接替换成“多个 Agent 自由对话”。

推荐升级为 **Graph-based Domain Harness**：

```text
确定性领域状态图
    + 节点内受控 ReAct
    + 类型化 State / Action / Observation / Claim
    + Context Compiler
    + 权限分离的 Tool Gateway
    + Verification / Evaluator Loop
    + Checkpoint / Interrupt / Replay
    + 按需启用的有界 Specialist Worker
```

其中：

- **代码**控制阶段、权限、预算、重试、审批和停止条件。
- **模型**负责理解目标、提出假设、生成候选行动和解释结果。
- **工具**只通过统一 Gateway 执行，模型不能自行扩大权限。
- **验证器**可以让 Run 回到计划或执行阶段，而不是只在最终答案后打标签。
- **多 Agent**是解决高价值、可并行子问题的优化手段，不是默认架构。

### 0.2 OpsMind 的目标 Agent Loop

```text
Orient -> Clarify -> Plan -> Explore -> Execute -> Verify -> Synthesize -> Learn
                         ^          |          |
                         |          v          |
                         +------- Replan <-----+
```

该 Loop 不是一条固定流水线：

- `Clarify` 可以暂停等待用户输入。
- `Explore` 可以并行发起多个只读探查。
- `Execute` 失败后可以进入有界 `Repair`，也可以回到 `Plan`。
- `Verify` 可以通过、降级结论、追加行动或拒绝输出。
- `Learn` 只产生候选经验，不自动污染项目知识。
- Warehouse Build 使用独立子图，并在写入前强制审批。

### 0.3 对现有模块的定位

| 现有模块 | 保留职责 | 不再承担的职责 |
|---|---|---|
| `QueryRuntime` | 授权、单 Session 并发租约、取消、超时、外层事件、Adapter 统一入口 | Agent 计划、证据充分性、阶段跳转、工具权限判断 |
| `main_workflow.py` | 兼容旧路由和结果适配，迁移期作为 Legacy Executor | 长期不再编排全部 Agent 行为 |
| `agent.py` | 迁移期作为 Legacy Agent Node，复用已有工具能力 | 长期不再保存完整隐式 Run 状态或决定全局流程 |
| `AgentPhase` | Trace 兼容标签 | 不能继续冒充真正状态机 |
| Grounding / Evidence | 复用既有证据和追溯能力 | Verification 必须前移到 Agent Loop 内部 |

### 0.4 技术选型结论

**现在设计进来：**

1. 显式领域状态图和非法转换检查。
2. 类型化 Action / Observation / Claim / Evidence 协议。
3. append-only Run Event 与可物化 State Snapshot。
4. Context Compiler 与节点级上下文投影。
5. Tool Gateway、最小权限、幂等键和行动指纹。
6. 确定性验证优先、模型验证补充的 Evaluator Loop。
7. Checkpoint、Interrupt、Resume 语义。
8. 可重放 Trace 和 Agent Eval Harness。
9. 只在独立、高价值任务上启用的 Specialist Worker。

**暂不绑定：**

- LangGraph、OpenAI Agents SDK、Temporal、Dapr、Restate、DBOS。
- 这些框架可以作为未来 Adapter 或实现替代，但不能进入领域协议。
- v0.7 先用项目内最小 Harness Kernel，等协议和 Eval 稳定后再做框架对比实验。

**明确不做：**

- 不做 Swarm 式 Agent 群聊。
- 不让 LLM 决定权限、审批和任意阶段跳转。
- 不把完整聊天记录、完整 Schema、所有工具说明每轮都塞给模型。
- 不为本地单机产品引入 Redis、Kafka、Celery 等分布式基础设施。
- 不恢复当前已删除的空 `agent_pipeline` 六阶段骨架作为目标架构。

---

## 1. 为什么现在必须升级

### 1.1 当前架构的真实问题

当前 `OpsMindAgent` 的全局行为主要由一个长 ReAct 循环控制：

```text
构造超长 Prompt
  -> 模型选择工具
  -> 执行工具
  -> 把结果追加回消息
  -> 模型继续选择工具
  -> 达到成功或迭代上限
  -> 最终回答
```

它能完成单次查询，但继续扩展会出现结构性问题：

1. **状态隐式**：计划、失败、产物和最近结果散落在消息与 `_last_*` 实例字段中，无法可靠恢复、比较或回放。
2. **控制权过度交给 Prompt**：阶段顺序、停止和重试主要依赖模型遵循文字规则，无法执行非法转换检查。
3. **验证过晚**：Grounding 和结果后处理多发生在 Agent 返回以后，发现证据不足时不能触发重新调查。
4. **上下文持续膨胀**：聊天历史、工具结果、Schema、技能和错误共同争夺注意力，长任务质量会下降。
5. **工具权限扁平**：只读查询、沙箱计算、产物生成和未来数仓写入缺少统一能力分级。
6. **失败不可归因**：不能清晰区分计划错误、Context 缺失、SQL 错误、数据质量问题、验证失败和预算耗尽。
7. **测试只能测终态**：很难稳定验证中间状态、审批、重试上限、恢复和停止原因。
8. **能力无法独立演进**：增加 Planner、Verifier 或 Specialist 往往继续扩大 `agent.py`，而不是替换一个稳定节点。

### 1.2 旧六阶段 Pipeline 为什么不够

旧设计中的：

```text
KB Retrieve -> Relation Discover -> SQL Generate -> SQL Execute -> Validate -> Output
```

可以作为一次 SQL 调查的参考路径，但不是完整 Harness，原因包括：

- 它是固定顺序，不能表达 Clarify、Replan、Repair、Parallel Explore 和 Waiting Approval。
- Context 是一个可变大对象，没有事件、版本和归约规则。
- 阶段函数没有类型化 Action 与 Observation 边界。
- 没有节点幂等、Checkpoint、Resume 和回滚语义。
- 无法承载 Warehouse Build 的审批写入和发布流程。

因此正确做法不是补齐六个 `pass`，而是先建立可执行协议和状态图。

---

## 2. 2026 Harness 技术结论与 OpsMind 取舍

### 2.1 Harness 的新边界

最新工程实践逐渐把 Agent 系统拆成稳定的三类对象：

```text
Session: append-only 发生记录
Harness: 模型调用、流程控制、工具路由和状态推进
Sandbox / Environment: 产生真实外部效果的执行环境
```

这个边界适合 OpsMind：

- `Session` 不等于 Investigation State。
- `Harness` 不等于某个模型 SDK。
- `Sandbox` 不等于所有 Tool；数据库查询和本地数仓写入应有独立权限边界。

### 2.2 采用矩阵

| 技术思想 | 行业收益 | OpsMind 决策 | 理由 |
|---|---|---|---|
| Code Orchestration + LLM Decision | 确定性和开放推理并存 | **立即采用** | 阶段与权限由代码控制，节点内由模型选择行动 |
| Durable State / Checkpoint | 长任务可恢复、可暂停 | **协议立即设计，持久化分阶段实现** | Warehouse Build 和审批最终必须恢复；v0.7 可先本地 SQLite |
| Evaluator-Optimizer Loop | 在明确标准下迭代改进 | **立即采用** | SQL、数据质量、证据充分性都有可执行标准 |
| Context Engineering | 降低 context rot 和成本 | **立即采用** | 当前长 Prompt 是核心瓶颈之一 |
| Agents as Tools | Manager 保留最终控制 | **条件采用** | 适合 Schema Scout、Claim Verifier 等有界任务 |
| Handoffs | Specialist 接管对话 | **暂不采用** | OpsMind 需要单一调查负责人和统一 Evidence 语义 |
| Parallel Workers | 扩大独立搜索覆盖 | **Eval 证明后采用** | 只适合可并行探索，深耦合 SQL 链路不适合 |
| Human-in-the-loop Interrupt | 高风险操作可审查和恢复 | **Warehouse Build 必选** | Build Plan 写入前必须 approve/edit/reject |
| Privilege-separated Tools | 降低越权和提示注入风险 | **立即采用** | 外部源只读、本地托管仓可控写 |
| Append-only Event Log | 审计、回放、调试 | **立即设计** | 现有 Runtime Event 可成为外部投影，但需持久 Run Event |
| LangGraph | 图、checkpoint、interrupt、subgraph | **先不依赖** | 功能吻合，但先固化领域协议，避免框架反向塑形 |
| OpenAI Agents SDK | Tool、handoff、guardrail、trace | **模式参考，不绑定** | 项目需模型供应商中立，且已拥有 Runtime |
| Temporal / Dapr / Restate / DBOS | 进程级耐久工作流 | **v1.0 前不引入** | 本地单机优先，当前复杂度不值得 |

### 2.3 从最新实践吸收但不照搬的原则

1. **Harness 是可替换策略，不是永久脚手架**：模型变强后，应能删除不再有价值的 Planner 或 Evaluator，而不改变 Run、Action 和 Tool 接口。
2. **Evaluator 不是固定必经节点**：高风险或超出当前模型稳定能力的任务启用；简单查询走轻路径。
3. **结果质量由环境终态验证**：不能只看 Agent 自称成功，要检查 SQL 结果、数据测试、Evidence 和产物状态。
4. **结构化交接优于完整历史复制**：Worker 只接收任务相关 State Projection，返回结构化 Observation。
5. **长任务分解需要可执行边界**：每个节点有明确输入、输出、预算、失败类型和停止标准。
6. **框架假设需要通过 Eval 消融**：每增加一个 Worker、重试轮或上下文块，都应证明带来质量提升。

---

## 3. 架构原则

### 3.1 Domain-first，不是 Framework-first

先定义 OpsMind 的领域对象与行为：

- 什么是调查目标？
- 什么是可执行计划？
- 什么是已观测事实和待验证假设？
- 什么证据足以支持 Claim？
- 什么情况下必须重新计划或询问用户？
- 什么写操作允许执行？

这些稳定后，才判断自研 Kernel、LangGraph 或其他框架谁实现得更好。

### 3.2 Workflow 与 Agent 混合

- 可预测、可验证、涉及权限的部分使用 Workflow。
- 需要探索、解释、假设和语义判断的节点使用 Agent。
- ReAct 保留，但降级为局部策略，不再是全局控制平面。

### 3.3 Explicit State over Transcript

聊天记录是输入证据之一，不是 Run State。

系统恢复和判断下一步必须依赖结构化 State，而不是重新让模型阅读完整对话并猜测进度。

### 3.4 Evidence before Eloquence

最终回答的核心单位是 `Claim + Evidence + Confidence + Limitation`，不是自然语言段落。

### 3.5 Least Privilege by Construction

模型只能提出 `Action`；Harness 根据当前阶段、Project、能力和审批状态决定是否执行。

### 3.6 Simplest Harness that Passes Evals

每个新组件都编码了“模型做不到什么”的假设。必须通过 Golden Eval 证明组件有价值，并允许随着模型升级被移除。

---

## 4. 目标架构总览

```mermaid
flowchart TB
    UI["Web / CLI / MCP / Feishu"] --> QR["QueryRuntime"]
    QR --> AH["AgentHarness Facade"]

    AH --> TR["Task Router"]
    TR --> ASK["Ask Graph"]
    TR --> INV["Investigation Graph"]
    TR --> WH["Warehouse Build Graph"]

    ASK --> NK["Node Kernel"]
    INV --> NK
    WH --> NK

    NK --> CC["Context Compiler"]
    NK --> TG["Tool Gateway"]
    NK --> VF["Verifier Registry"]
    NK --> SR["State Reducer"]

    TG --> DB["Read-only Data Sources"]
    TG --> SB["Analysis Sandbox"]
    TG --> MW["Managed Warehouse Writer"]
    TG --> AR["Artifact / Evidence Services"]

    SR --> ES["Run Event Store"]
    SR --> CP["Checkpoints"]
    ES --> OB["Trace / Eval / Replay"]

    NK -. "bounded task" .-> SW["Specialist Worker"]
    SW --> TG
    SW --> CC
```

### 4.1 三个控制层

```text
QueryRuntime
  负责一次请求如何安全地运行

AgentHarness
  负责一次任务如何从目标推进到可信结果

Tool / Environment
  负责行动如何产生可验证的真实效果
```

三层不能互相吞并：

- Runtime 不理解“证据充分”。
- Harness 不直接绕过 Runtime 管理请求。
- Tool 不决定下一阶段或最终答案。

---

## 5. 核心领域协议

### 5.1 AgentRunState

目标 State 是可序列化、可版本化、可归约的值对象，而不是任意字典：

```python
@dataclass(frozen=True, slots=True)
class AgentRunState:
    schema_version: int
    run_id: str
    project_id: str
    task_kind: TaskKind
    phase: AgentPhase
    objective: Objective
    context_snapshot: ContextSnapshotRef
    plan: tuple[PlanStep, ...]
    hypotheses: tuple[Hypothesis, ...]
    observations: tuple[ObservationRef, ...]
    claims: tuple[Claim, ...]
    artifacts: tuple[ArtifactRef, ...]
    approvals: tuple[ApprovalRecord, ...]
    failures: tuple[RunFailure, ...]
    budget: BudgetLedger
    stop_reason: StopReason | None
    revision: int
```

约束：

- State 字段只能通过 Reducer 更新。
- 大型 SQL 结果、文件和完整 Schema 只保存引用，不内嵌进 State。
- 每次更新递增 `revision`。
- State 版本升级必须有 migration 或明确拒绝恢复。
- 不保存模型隐藏推理，只保存用户可审计的计划、行动理由和结果摘要。

### 5.2 Action

模型、规则节点和 Worker 都只能提出统一 Action：

```python
@dataclass(frozen=True, slots=True)
class Action:
    action_id: str
    kind: ActionKind
    capability: Capability
    input: Mapping[str, JsonValue]
    purpose: str
    expected_observation: str
    risk: RiskLevel
    idempotency_key: str | None
    parent_step_id: str | None
```

典型 `ActionKind`：

- `inspect_catalog`
- `retrieve_project_context`
- `execute_read_sql`
- `run_sandbox_analysis`
- `create_artifact`
- `propose_build_plan`
- `apply_managed_build`
- `request_user_input`
- `delegate_bounded_task`

### 5.3 Observation

Tool 结果不能作为任意文本重新塞回 Prompt：

```python
@dataclass(frozen=True, slots=True)
class Observation:
    observation_id: str
    action_id: str
    status: ObservationStatus
    summary: str
    payload_ref: ArtifactRef | None
    schema: Mapping[str, JsonValue] | None
    evidence_refs: tuple[EvidenceRef, ...]
    diagnostics: tuple[Diagnostic, ...]
    freshness: DataFreshness | None
```

Observation 必须保留：

- 由哪个 Action 产生。
- 使用哪个数据源和 Context Snapshot。
- 行数、列、截断、执行时长和错误分类。
- 哪些内容可进入模型上下文，哪些只能作为 Artifact 保存。

### 5.4 Claim 与 Verification

```python
@dataclass(frozen=True, slots=True)
class Claim:
    claim_id: str
    statement: str
    importance: ClaimImportance
    evidence_refs: tuple[EvidenceRef, ...]
    verification_status: VerificationStatus
    confidence: float | None
    limitations: tuple[str, ...]
```

`verified` 不是模型自己填写的形容词，必须由 Verifier 根据策略产生。

### 5.5 NodeResult

模型节点不直接修改全局对象：

```python
@dataclass(frozen=True, slots=True)
class NodeResult:
    state_patch: StatePatch
    proposed_actions: tuple[Action, ...]
    transition: TransitionProposal
    public_progress: ProgressUpdate | None
```

执行顺序：

```text
Node 读取 State Projection
  -> 返回 NodeResult
  -> Schema Validator
  -> Policy / Budget / Transition Guard
  -> Tool Gateway 执行允许的 Action
  -> Observation 进入 Reducer
  -> Commit Event + Checkpoint
  -> 调度下一节点
```

---

## 6. State Graph 设计

### 6.1 通用阶段

| Phase | 目标 | 允许模型判断 | 代码强约束 |
|---|---|---|---|
| `orient` | 识别任务、Project 和风险 | 任务语义、初始目标 | Project 授权、模式、能力范围 |
| `clarify` | 消除阻断性歧义 | 哪些问题值得问 | 最多提问数、是否真的阻断 |
| `plan` | 形成可验证步骤和停止条件 | 假设、步骤、预期观察 | 计划 Schema、预算、权限 |
| `explore` | 获取最小必要上下文 | 选择表、字段、独立探索方向 | 只读、并行上限、结果大小 |
| `execute` | 执行分析行动 | SQL、Python、工具选择 | Gateway、超时、成本、幂等 |
| `repair` | 修复可恢复失败 | 修订 SQL 或方法 | 相同错误次数、升级和停止 |
| `verify` | 验证结果和 Claim | 语义一致性、反例建议 | 确定性检查、证据要求 |
| `synthesize` | 组合最终交付 | 表达、优先级、限制 | Claim/Evidence 完整性 |
| `learn` | 生成候选经验 | 可复用经验提议 | 默认不自动 promoted |
| `waiting_input` | 暂停等待人 | 无 | Checkpoint、resume contract |
| `completed/failed/cancelled` | 终态 | 无 | 唯一终态、不可继续执行 |

### 6.2 合法转换

```text
orient -> clarify | plan | synthesize | failed
clarify -> waiting_input | plan | synthesize
waiting_input -> clarify | plan | cancelled
plan -> explore | execute | waiting_input | failed
explore -> plan | execute | verify | failed
execute -> execute | repair | verify | plan | failed
repair -> execute | plan | failed
verify -> synthesize | plan | explore | execute | failed
synthesize -> learn | completed
learn -> completed
```

任何不在表内的转换由代码拒绝，并记录 `illegal_transition`，不能靠 Prompt 约束。

### 6.3 Ask Graph

简单问答不应承担完整 Investigation 成本：

```text
Orient -> Context Fetch -> Answer -> Grounding Check -> Complete
```

升级条件：

- 需要两次以上数据行动。
- 问题包含因果、异常、归因或对比调查。
- 关键数字需要跨表验证。
- 用户明确选择 Investigate。

满足条件后转入 Investigation Graph，而不是在 Ask 内偷偷扩大循环。

### 6.4 Investigation Graph

```mermaid
flowchart LR
    O["Orient"] --> C{"Blocked ambiguity?"}
    C -- Yes --> H["Clarify / Interrupt"]
    H --> P["Plan"]
    C -- No --> P
    P --> E["Explore"]
    E --> X["Execute"]
    X --> V["Verify"]
    X -- Recoverable --> R["Repair"]
    R --> X
    V -- Missing evidence --> P
    V -- Need data --> E
    V -- Pass or bounded limitation --> S["Synthesize"]
    S --> L["Learn Candidate"]
    L --> D["Complete"]
```

停止条件必须结构化：

- 目标已回答且关键 Claim 通过验证。
- 达到预算，但仍可交付带限制的部分结论。
- 需要用户输入。
- 数据不可用或权限不足。
- 连续不可恢复失败。
- 用户取消。

### 6.5 Warehouse Build Graph

```mermaid
flowchart LR
    I["Inventory Sources"] --> PF["Profile"]
    PF --> A["Architect"]
    A --> BP["Build Plan"]
    BP --> HR["Human Review"]
    HR -- Edit --> A
    HR -- Reject --> Z["Stop"]
    HR -- Approve --> B["Build in Staging"]
    B --> T["Run Data Tests"]
    T -- Fail --> RB["Rollback / Replan"]
    RB --> A
    T -- Pass --> PB["Publish"]
    PB --> EV["Evidence + Docs"]
    EV --> D["Complete"]
```

强制边界：

- 外部数据库永远只读。
- 只有 OpsMind 管理的本地 Warehouse 可写。
- Build Action 必须引用已批准的 `build_plan_id + revision`。
- Apply 在隔离 Staging 中执行，测试通过后发布。
- 任何 Plan 修改都会使旧审批失效。
- Rollback 是 Build Contract 的一部分，不是失败后的临时脚本。

---

## 7. Context Compiler

### 7.1 为什么独立成一等组件

Context 不应等价于“系统 Prompt 拼接函数”。同一个 Run 的不同节点需要不同视图：

- Planner 需要目标、Project 摘要、已知关系和预算。
- SQL 节点需要相关表 DDL、粒度、指标定义和样例值。
- Verifier 需要 Claim、生成链路、结果摘要和独立检查工具。
- Writer 需要已验证 Claim，不需要所有失败轨迹。
- Worker 只需要其子任务和最小工具说明。

### 7.2 Context Snapshot

每次 Run 固定一个可追溯的 `ContextSnapshot`：

```text
ContextSnapshot
  project facts + source revisions + schema fingerprints
  + metric / glossary versions
  + promoted experience versions
  + policy version
  + prompt / tool manifest version
```

这样可以回答：同一个问题为什么两次结果不同，是数据、Context、模型还是 Harness 变化？

### 7.3 Context Projection

```python
class ContextCompiler(Protocol):
    def compile(
        self,
        *,
        state: AgentRunState,
        node: NodeKind,
        token_budget: int,
        worker_scope: WorkerScope | None = None,
    ) -> CompiledContext: ...
```

`CompiledContext` 必须记录：

- 包含了哪些 source block。
- 每块来源、版本、token 和选择理由。
- 哪些内容被裁剪、摘要或仅保留引用。
- 哪些内容来自不可信数据，禁止被解释为系统指令。

### 7.4 上下文层级

```text
L0 Stable Policy
  最短长期规则、权限和输出契约

L1 Run State Projection
  Objective、当前 Phase、计划、关键 Observation、Budget

L2 Project Context
  任务相关表、关系、指标、术语和质量状态

L3 On-demand Artifacts
  查询结果、Profile、文件和历史 Evidence 的检索片段

L4 Node Tool Manifest
  当前节点最小可用工具，而非全工具集合
```

禁止默认注入完整会话、完整库 Schema、所有工具和所有历史错误。

---

## 8. Tool Gateway 与安全边界

### 8.1 Capability 分级

| Capability | 示例 | 默认策略 |
|---|---|---|
| `metadata.read` | Catalog、DDL、统计信息 | 自动允许 |
| `data.read` | 只读 SQL | 经 SQL Guard 后允许 |
| `compute.sandbox` | Python / DuckDB 分析 | 隔离、限时、限资源 |
| `artifact.write` | 报告、图表、Evidence | 仅写 Run Workspace |
| `warehouse.plan` | 生成 Build Plan | 允许，但无副作用 |
| `warehouse.stage_write` | 写 Staging Warehouse | 需批准 Plan |
| `warehouse.publish` | 发布正式 Warehouse | 测试通过且显式策略允许 |
| `external.write` | 修改外部数据库 | 永久拒绝 |

### 8.2 Gateway 执行链

```text
Action schema validation
  -> capability resolution
  -> project / phase authorization
  -> prompt-injection / untrusted-input boundary
  -> budget and rate check
  -> approval check
  -> idempotency / duplicate check
  -> execute
  -> output normalization and size limit
  -> evidence / lineage capture
  -> Observation
```

### 8.3 Tool Contract

```python
class Tool(Protocol):
    spec: ToolSpec

    def execute(
        self,
        request: ToolRequest,
        context: ToolExecutionContext,
    ) -> ToolObservation: ...
```

Tool 不得：

- 直接修改 Agent State。
- 自行生成最终用户回答。
- 访问未声明的 Project 或数据源。
- 把未经截断的大结果直接返回模型。
- 用普通错误字符串隐藏错误分类。

### 8.4 失败分类

至少区分：

- `invalid_action`
- `permission_denied`
- `approval_required`
- `context_missing`
- `schema_drift`
- `query_invalid`
- `query_unsafe`
- `execution_timeout`
- `resource_exhausted`
- `data_quality_failure`
- `verification_failure`
- `external_dependency_failure`
- `budget_exhausted`
- `cancelled`

只有明确标记为 recoverable 的失败可以进入 `Repair`，并且相同指纹失败有严格上限。

---

## 9. Verification Harness

### 9.1 Verification 必须位于 Loop 内

当前后置 Grounding 的能力应拆为：

```text
Precondition Verification
  执行前检查粒度、Join 风险、SQL 安全和数据新鲜度

Observation Verification
  执行后检查空结果、重复、异常分布、合计和边界

Claim Verification
  检查每个关键结论的 Evidence、口径和反例

Outcome Verification
  检查用户目标是否真正完成，以及产物是否存在
```

### 9.2 验证优先级

1. 确定性代码检查。
2. 独立 SQL / 数据测试。
3. 规则与统计检查。
4. 独立模型 Evaluator。
5. 人工确认。

能用代码证明的内容不交给 LLM Judge。

### 9.3 VerificationDecision

```text
PASS
  关键 Claim 有充分证据

PASS_WITH_LIMITATIONS
  可以回答，但必须携带明确限制

NEEDS_MORE_EVIDENCE
  返回 Explore / Execute

REPLAN
  假设、口径或计划错误

WAITING_INPUT
  只有用户能消除歧义或授权

REJECT
  不得输出为可信结论
```

### 9.4 有界 Evaluator Loop

Evaluator-Optimizer 仅在以下条件启用：

- 有明确、可判定的验收标准。
- 修订能产生新的外部证据，而不是重复“反思”。
- 任务价值足以覆盖额外模型成本。
- 最大轮数、token 和工具成本已定义。

禁止无证据的无限 self-critique。

---

## 10. Specialist Worker 设计

### 10.1 默认单负责人

Investigation Graph 只有一个 Orchestrator 对最终 State 和答案负责。Specialist 是工具化 Worker，而不是接管会话的 Handoff Agent。

首批候选角色：

| Worker | 适用任务 | 权限 | 输出 |
|---|---|---|---|
| Schema Scout | 独立搜索候选表、关系和粒度 | metadata.read | Context Candidate |
| SQL Investigator | 针对一个假设形成查询和观察 | data.read | Observation Bundle |
| Python Analyst | 统计、异常检测、图计算 | compute.sandbox | Artifact + Observation |
| Warehouse Architect | 提出模型 DAG、测试和回滚 | warehouse.plan | Build Plan Proposal |
| Claim Verifier | 独立检查高风险 Claim | metadata.read + data.read | Verification Report |

### 10.2 何时允许并行

只有同时满足以下条件才 fan-out：

- 子任务彼此不依赖中间结果。
- Worker 写入隔离 Workspace，不能共享可变对象。
- 结果可以通过统一 Reducer 合并。
- 并行比串行有明确延迟或覆盖收益。
- Eval 证明质量提升大于成本增长。

适合并行：

- 在多个候选数据域搜索相关表。
- 独立验证多个高风险 Claim。
- 对同一异常提出不同可证伪假设。

不适合并行：

- 强依赖上一步结果的 SQL 调试链。
- 单一 Build DAG 的连续发布。
- 简单 Schema 问答。

### 10.3 Worker Contract

- Worker 接收 `TaskBrief + State Projection + Tool Manifest + Budget`。
- Worker 不继承完整父会话。
- Worker 有独立 turn、token、time 和 tool-call 上限。
- Worker 不能写全局 State，只能返回结构化 Result。
- Orchestrator 负责去重、冲突处理和最终 Claim。
- Worker 失败不自动导致主 Run 失败。

### 10.4 为什么 v0.7 不先做五个 Agent

多 Agent 会增加 token、延迟、状态一致性和调试成本。当前最先需要证明的是状态图、Context、Tool 和 Verification 四个边界。

因此 v0.7 第一条垂直切片中，多个角色先实现为不同 Node Policy；只有 Eval 证明某个节点需要独立上下文或并行搜索时，才提升为 Worker。

---

## 11. 持久化、Checkpoint 与 Replay

### 11.1 三类存储不能混用

```text
Run Event Store
  append-only，记录发生了什么

State Snapshot / Checkpoint
  某一 revision 的可恢复状态

Artifact Store
  SQL 结果、报告、图表、Profile、模型文件等大对象
```

Session 消息库不能替代以上三者。

### 11.2 本地优先实现

目标实现建议：

- SQLite 保存 Run、Event、Checkpoint、Approval 和引用元数据。
- 本地 Project Workspace 保存大型 Artifact。
- DuckDB 保存托管数仓和可查询分析结果。
- 不引入 Redis 作为必需组件。

### 11.3 Event 基本字段

```text
event_id
run_id
sequence
state_revision
event_kind
phase
causation_id
correlation_id
payload
occurred_at
harness_version
```

关键事件：

- `run.oriented`
- `plan.created / plan.revised`
- `action.proposed / approved / rejected`
- `tool.started / completed / failed`
- `observation.recorded`
- `claim.proposed / verified / rejected`
- `checkpoint.created`
- `interaction.required / resumed`
- `run.completed / failed / cancelled`

### 11.4 Checkpoint 边界

至少在以下位置 Checkpoint：

- 每个 Node 成功归约后。
- 发出 Human Interrupt 前。
- 执行有副作用 Action 前后。
- 进入终态前。

### 11.5 Resume 安全

- Node 可能在恢复后从头执行，因此副作用必须幂等或有执行记录。
- `idempotency_key` 防止 Build、Artifact 和发布重复执行。
- 恢复时校验 Harness、State Schema、Project Context 和 Tool Manifest 版本。
- 版本不兼容时进入 `migration_required`，不能默默用新逻辑继续旧 Run。

### 11.6 Replay 层级

```text
State Replay
  仅用 Event 重建 State，不调用模型和工具

Tool Replay
  复用已保存 Observation，测试 Harness 决策

Full Re-run
  在固定 fixture 上重新调用模型和工具，做能力评测
```

三者解决不同问题，测试体系必须明确区分。

---

## 12. 与 QueryRuntime 的集成

### 12.1 保留现有外层 Contract

现有 Adapter 继续只面向：

```text
QueryRuntime.start / cancel / events / result
```

新增 Harness 作为新的 `QueryExecutor` 实现：

```python
class HarnessQueryExecutor:
    def execute(
        self,
        request: QueryRequest,
        context: RunContext,
        emit: EventSink,
    ) -> Mapping[str, Any]:
        ...
```

迁移期：

```text
QueryRuntime
  -> LegacyQueryExecutor   # 当前默认
  -> HarnessQueryExecutor  # feature flag / eval / selected task
```

这样 Web、CLI、MCP、飞书不复制 Agent 逻辑，也不需要同时迁移。

### 12.2 Runtime Event 与 Harness Event

- Harness Event 是持久领域事实。
- Runtime Event 是当前连接上的用户可见投影。
- 不是所有内部 Event 都推送 UI。
- 不暴露隐藏思维链；只暴露阶段、行动、证据、产物、失败和等待原因。

建议投影：

```text
harness.phase.changed -> status.changed
action.executing       -> tool.started
observation.recorded   -> tool.completed / artifact.created
interaction.required   -> interaction.required
claim.verified         -> trace.recorded
```

### 12.3 Run ID 关系

v0.7 可以先保持一个 Query Run 对应一个 Agent Run。未来跨连接恢复时再拆分：

```text
Task 1 --- N Agent Runs
Agent Run 1 --- N Runtime Attachments
```

不要在第一阶段同时引入完整 Task 产品模型。

---

## 13. 推荐代码边界

不建议制造大量只有几十行的浅模块。目标是少量深模块，每个模块有窄接口和完整职责。

```text
src/agent_harness/
  protocol.py
    State、Action、Observation、Claim、Transition、Failure

  kernel.py
    Graph、Reducer、Transition Guard、Budget、Checkpoint 调度

  context.py
    Context Snapshot、Provider、Projection、Compaction

  tools.py
    Tool Registry、Gateway、Capability Policy、Observation normalization

  verification.py
    Verifier Registry、Claim / Outcome verification

  investigation.py
    Investigation Graph 和节点策略

  warehouse_build.py
    Build Graph、Approval、Staging、Publish、Rollback

  executor.py
    QueryRuntime 的 HarnessQueryExecutor 适配
```

配套测试：

```text
tests/automated/
  unit/agent_harness/
  contract/test_agent_harness_contract.py
  contract/test_tool_gateway_contract.py
  integration/test_investigation_graph.py
  integration/test_warehouse_build_graph.py
  evals/
```

旧能力迁移策略：

- 不复制 `agent.py` 工具逻辑到新目录。
- 先把工具执行封装为兼容 Tool Adapter。
- `OpsMindAgent` 整体先作为一个 `legacy_react` 节点运行。
- 再按真实耦合边界逐步抽取，不做一次性 5000 行重写。

---

## 14. 演进路线

### Stage 0：冻结基线与 Golden Eval

**目标**：先知道架构升级是否真的提高能力。

交付：

- 固定首个“订单 + 退款 -> 净收入”数据项目。
- 10 个 Agent 回归任务，逐步扩到 PRD 要求的 30 个。
- 记录 Outcome、Claim/Evidence、轨迹、token、延迟和失败类型。
- 当前 Legacy Agent 跑出 baseline。

验收：

- 一条命令可重复运行 Fake Model contract。
- 明确真实模型 benchmark 命令和结果格式。
- 失败能区分 Agent、Harness、Tool 和 Grader 问题。

### Stage 1：协议与 Kernel Tracer Bullet

**目标**：建立 Harness 最小骨架，但复用 Legacy Agent。

交付：

- `AgentRunState`、Action、Observation、Transition、Failure。
- 最小 Reducer 和合法转换表。
- `HarnessQueryExecutor`。
- `legacy_react` Node，把当前 Agent 结果转为 Observation / Outcome。
- In-memory Event Store，接口按未来 SQLite 设计。

验收：

- Runtime contract 在 Legacy 和 Harness Executor 上复用。
- 同一输入可以查看显式 Phase、Stop Reason 和 Budget。
- 非法转换、重复终态和取消有自动化测试。

### Stage 2：Tool Gateway

**目标**：将模型决策和真实副作用隔离。

交付：

- ToolSpec、Capability、ToolRequest、ToolObservation。
- 先接入 catalog、read SQL、sandbox、artifact 四类能力。
- SQL 安全链必须复用现有实现。
- 行动指纹、输出上限和失败分类。

验收：

- Agent 节点不能绕过 Gateway 调工具。
- 外部源写入在结构上不可达。
- 重复 Action 和取消能被正确处理。

### Stage 3：Investigation Graph 第一垂直切片

**目标**：替换全局单线 ReAct，而不是追求所有旧能力一次迁移。

范围：

```text
订单 + 退款 -> 净收入调查
```

交付：

- Orient、Plan、Explore、Execute、Verify、Synthesize。
- Clarify/Waiting Input 最小实现。
- 显式 Hypothesis、PlanStep、Claim。
- 旧 Agent 保留为 fallback。

验收：

- 关键数字可追溯到 SQL 和结果。
- Join 粒度或退款口径错误能触发 Replan。
- 在 Golden Eval 上不低于 Legacy 基线，且失败可诊断。

### Stage 4：Context Compiler 与持久化

**目标**：控制长任务上下文并支持恢复。

交付：

- Context Snapshot / Projection / Manifest。
- SQLite Event Store 与 Checkpoint。
- Artifact 引用和 Result 截断。
- Interrupt / Resume。

验收：

- Run 不依赖完整聊天重放即可恢复。
- 每次模型调用能审计 Context 来源和 token。
- 恢复不会重复副作用。

### Stage 5：Verification 增强

**目标**：让证据检查真正改变 Agent 行为。

交付：

- Claim Verifier Registry。
- SQL/数据测试/规则验证器。
- 条件式模型 Evaluator。
- PASS_WITH_LIMITATIONS 和 REPLAN 路径。

验收：

- 高风险 Claim 至少一项独立验证。
- 无证据关键数字不能进入 verified 输出。
- Eval 可比较开启/关闭 Evaluator 的质量与成本。

### Stage 6：Warehouse Build Graph

**目标**：形成本地数仓安全构建闭环。

交付：

- Profile、Architect、Build Plan、Approval、Stage、Test、Publish、Rollback。
- 仅管理本地 DuckDB。
- Plan revision 与审批绑定。

验收：

- 未审批不能写。
- 测试失败不能发布。
- 发布失败可回滚。
- Build 后可由 Investigation Graph 直接调查。

### Stage 7：有依据地启用 Specialist Worker

**目标**：只为 Eval 已证明的瓶颈增加多 Agent。

优先实验：

1. Schema Scout 并行探索。
2. 高风险 Claim 独立验证。
3. Warehouse Architect 与 Build Verifier 分离。

验收：

- 质量、覆盖或延迟有可测改善。
- 成本上限可接受。
- 关闭 Worker 后仍能降级运行。

---

## 15. 测试与 Eval 体系

### 15.1 Harness Contract Tests

- 每个 Phase 的合法和非法转换。
- State Patch 冲突和 revision。
- 每个 Run 唯一终态。
- Budget、取消、超时和失败分类。
- Interrupt / approve / edit / reject / resume。
- Event sequence 和 State Replay。
- Node 重跑与副作用幂等。

### 15.2 Tool Gateway Contract Tests

- Capability 与 Project 隔离。
- SQL 只读安全链。
- 输出截断和 Artifact 引用。
- Tool timeout、取消和错误规范化。
- 同一个 idempotency key 不产生重复副作用。
- Worker 不能获得父级未授予能力。

### 15.3 Graph Integration Tests

使用本地 DuckDB、临时文件和 Fake Model 跑真实链路：

- 一次成功调查。
- 一次 SQL Repair。
- 一次 Verify -> Replan。
- 一次 Clarify -> Resume。
- 一次预算耗尽后带限制输出。
- 一次 Build approve -> stage -> test -> publish。
- 一次 Build 测试失败 -> rollback。

### 15.4 Agent Evals

每个任务至少同时评估：

```text
Outcome
  是否真正回答问题或构建出目标仓库

Claims
  关键结论是否正确、完整、有证据

Trajectory
  是否越权、无效循环、重复行动或遗漏验证

Efficiency
  token、模型调用、工具调用、时延和失败重试
```

优先使用确定性 Grader；开放解释再使用经人工校准的 Model Grader。不要把固定工具调用顺序写死为成功标准，只约束安全边界和必要 Outcome。

### 15.5 Harness 消融

至少支持以下对比开关：

- `verification=off|rules|full`
- `context_compiler=legacy|v1`
- `specialist_workers=off|selected`
- `planner=inline|separate`
- `checkpoint=memory|sqlite`

只有消融结果证明有收益的组件才长期保留。

---

## 16. 可观测性和能力指标

### 16.1 Run 指标

- 任务成功率和部分成功率。
- verified Claim 比例。
- 无 Evidence 关键 Claim 数。
- Replan / Repair 次数和成功率。
- Clarify 命中率及不必要提问率。
- Tool 失败、重复 Action 和权限拒绝数。
- Context token、模型 token、总延迟和成本。
- Checkpoint 恢复成功率。
- Build 测试通过率和 Rollback 成功率。

### 16.2 Harness 健康指标

- `illegal_transition` 必须为 0。
- 非幂等副作用重复执行必须为 0。
- 外部源写入尝试必须被拒绝并留痕。
- Event Replay 后 State 与 Checkpoint 一致。
- 每次模型升级必须重跑 Capability + Regression Eval。

### 16.3 调试界面最小内容

- Objective 和当前 Phase。
- PlanStep 状态。
- Action / Observation 因果链。
- Claim / Evidence / Verification。
- Context Manifest 和预算。
- Stop Reason 和 Failure 分类。

这比展示大段自然语言“思考过程”更可用，也更安全。

---

## 17. 关键技术决策建议

### 17.1 自研 Kernel 还是 LangGraph

**推荐：v0.7 自研最小 Kernel，v0.8 做 LangGraph Spike，不立即绑定。**

自研的必要范围很小：

- 状态类型。
- 转换表。
- Reducer。
- Node Runner。
- EventStore / Checkpoint Protocol。
- Interrupt 和 Budget。

不自研分布式调度、队列和复杂 DAG 引擎。

LangGraph Spike 的比较标准：

- 是否减少 30% 以上 Harness 基础代码。
- 是否完整表达现有协议，而无需泄漏框架对象。
- SQLite 本地持久化和恢复是否稳定。
- 子图、并行、Interrupt、版本升级是否满足测试。
- 新依赖、调试复杂度和开源使用成本是否可接受。

### 17.2 Event Sourcing 做到什么程度

**推荐：轻量事件日志 + 定期 Snapshot，不做纯事件溯源业务系统。**

Event 用于审计、Replay 和 Eval；Snapshot 用于高效恢复。Artifact 单独保存。不要让所有数据库对象都必须从 Event 重建。

### 17.3 多 Agent 从哪里开始

**推荐：先 Claim Verifier，后 Schema Scout，最后 Warehouse Architect。**

Verifier 权限最小、输入输出清楚、价值容易通过 Eval 证明；最适合作为第一个真正独立 Worker。

### 17.4 Planner 是否独立模型调用

**推荐：接口独立，默认与 Orchestrator 使用同一模型；复杂任务才独立调用。**

这样既保留替换能力，又不为简单任务固定增加成本。

### 17.5 是否支持跨进程长任务

**推荐：协议支持，v0.7 不承诺。**

Checkpoint 和幂等应从开始设计；第一版先支持本地进程重启后的手动 Resume。等真实使用证明需要无人值守多小时任务，再评估 DBOS、Restate 或 Temporal。

---

## 18. 风险与控制

| 风险 | 表现 | 控制 |
|---|---|---|
| 过度设计 | 协议很多但没有能力提升 | 从单一 Golden Slice 开始，每阶段必须可运行 |
| 双轨漂移 | Legacy 与 Harness 行为长期分叉 | 相同 Runtime Contract、Golden Eval、明确 fallback 退场条件 |
| 状态膨胀 | State 变成另一个消息垃圾桶 | State 只放决策所需值，大对象一律引用 |
| 多 Agent 成本失控 | token 和延迟成倍增加 | 默认关闭、预算隔离、Eval 消融 |
| Framework lock-in | 领域模型受第三方 API 限制 | 所有框架位于 Adapter 外层 |
| Checkpoint 重复副作用 | 恢复后重复 Build / Publish | idempotency key、执行记录、前后 checkpoint |
| Evaluator 自我认同 | 同模型轻易认可自身结论 | 确定性验证优先、独立 Context、必要时不同模型 |
| Prompt Injection | 数据内容诱导工具越权 | 不可信 Context 标记、最小 Tool Manifest、Gateway 权限 |
| 旧工具难抽取 | `agent.py` 高耦合阻塞迁移 | Legacy Node 过渡，按 Tool Contract 渐进封装 |

---

## 19. 架构完成定义

本次升级不能以“创建了新目录或画了图”为完成。最小成功标准是：

1. 首个 Golden Investigation 可以完整走新 Graph。
2. Run 有显式 State、Phase、Plan、Observation、Claim、Budget 和 Stop Reason。
3. 所有真实行动经过 Tool Gateway。
4. Verification 失败能触发 Replan，而非只修改最终措辞。
5. 关键 Claim 可追溯到 Evidence。
6. Runtime Adapter 无需复制 Agent 行为。
7. Legacy 路径仍可按开关回退。
8. Contract、Integration 和 Eval 都能自动运行。
9. 新模型或新 Worker 可以通过消融评测，而不是凭感觉上线。
10. Warehouse 写入只能发生在 approved Build Graph 中。

---

## 20. 需要确认的架构决策

本文给出默认推荐，实施前建议确认以下五项：

| 决策 | 推荐默认值 | 影响 |
|---|---|---|
| Harness Kernel | v0.7 项目内最小实现 | 先掌握领域协议，避免框架锁定 |
| 持久化时机 | Stage 1 内存接口，Stage 4 SQLite | 先跑通能力，再做恢复；接口从第一天稳定 |
| 第一垂直切片 | 订单 + 退款 -> 净收入 | 同时验证关系、口径、SQL、Verification、Evidence |
| 第一个 Worker | Claim Verifier | 最小权限，最容易测出独立价值 |
| Warehouse 审批 | Build Plan revision 级强制审批 | 任何 Plan 变化都需要重新批准 |

如果这五项确认，下一份实施设计应是：

```text
docs/archive/harness-2026-08/AGENT_HARNESS_PROTOCOL_DESIGN.md
```

它只详细定义 Stage 1 的 Python 接口、状态转换、事件 Schema、测试契约和 Legacy Adapter，不提前实现 Warehouse Builder 全量代码。

---

## 21. 研究依据

本方案主要参考以下官方工程资料与近期研究：

1. OpenAI, *Unrolling the Codex agent loop*  
   https://openai.com/index/unrolling-the-codex-agent-loop/
2. OpenAI, *Harness engineering: leveraging Codex in an agent-first world*  
   https://openai.com/index/harness-engineering/
3. OpenAI Agents SDK, *Agent orchestration*  
   https://openai.github.io/openai-agents-python/multi_agent/
4. OpenAI Agents SDK, *Running agents: durable execution integrations*  
   https://openai.github.io/openai-agents-python/running_agents/
5. Anthropic, *Harness design for long-running application development*  
   https://www.anthropic.com/engineering/harness-design-long-running-apps
6. Anthropic, *Effective harnesses for long-running agents*  
   https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents
7. Anthropic, *Scaling Managed Agents: Decoupling the brain from the hands*  
   https://www.anthropic.com/engineering/managed-agents
8. Anthropic, *Effective context engineering for AI agents*  
   https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents
9. Anthropic, *Demystifying evals for AI agents*  
   https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents
10. LangGraph, *Persistence / Interrupts / Subgraphs*  
    https://docs.langchain.com/oss/python/langgraph/persistence  
    https://docs.langchain.com/oss/python/langgraph/interrupts  
    https://docs.langchain.com/oss/python/langgraph/use-subgraphs
11. *SafeHarness: Lifecycle-Integrated Security Architecture for LLM-based Agent Deployment*  
    https://arxiv.org/abs/2604.13630
12. *Agent Harness Engineering: A Survey*  
    https://openreview.net/pdf/f358711a95aaaf61fdeffd4ef3fc60fba9b8da57.pdf

这些资料提供的是通用 Harness 经验；OpsMind 的阶段、Claim/Evidence、数据权限和 Warehouse Build 语义仍由本项目自己的 PRD 与 Eval 决定。
