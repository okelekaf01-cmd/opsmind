# OpsMind Agent Harness Protocol Design

> LEGACY · 归档于 2026-10-10。以下保留原阶段设计和当时状态；不作为当前实施任务或能力证明。现行说明见 [文档导航](../../../DOCUMENTATION.md)、[项目事实](../../../PROJECT_CONTEXT.md) 和 [Harness 架构](../../../AGENT_HARNESS_ARCHITECTURE_EVOLUTION.md)。

> 文档类型：Stage 1 实施协议  
> 版本：v0.1  
> 日期：2026-08-14  
> 状态：APPROVED FOR STAGE 1 IMPLEMENTATION  
> 上位设计：`AGENT_HARNESS_ARCHITECTURE_EVOLUTION.md`  
> 范围：纯领域协议、状态归约、合法转换、预算与单进程内存 Journal；不接入真实模型和工具

## 1. 目标

本阶段建立一个可测试、无外部依赖的 Harness 领域内核，为后续 `HarnessQueryExecutor`、Tool Gateway 和 Investigation Graph 提供稳定边界。

第一版必须证明：

1. Run 进度不依赖聊天历史或 Agent 实例字段。
2. Node 只能返回类型化结果，不能直接修改全局 State。
3. 所有阶段转换由代码校验。
4. 每次归约递增 State revision，并产生有序事件。
5. 终态、等待输入、预算耗尽和取消有明确语义。
6. 代码兼容项目 Python 3.10，不新增依赖。

## 2. 非目标

Stage 1 不实现：

- 模型调用和 Prompt。
- Tool Gateway 和真实 SQL/Sandbox 行动。
- SQLite Checkpoint。
- Human approval UI。
- LangGraph 或其他工作流依赖。
- `agent.py`、`main_workflow.py`、Runtime factory 接线。
- Warehouse Build 业务节点。

## 3. 模块边界

```text
src/agent_harness/
  __init__.py     # 只导出稳定公共类型
  protocol.py     # 值对象、枚举、异常
  kernel.py       # Start + Apply + Transition Guard + Reducer
  journal.py      # revision CAS、唯一提交和内存事件历史

tests/automated/unit/agent_harness/
  test_kernel.py  # 通过公共接口验证领域行为
  test_journal.py # 通过并发提交验证 revision 和唯一终态
```

禁止为了每个类型创建一个文件。

## 4. 公共类型

### 4.1 枚举

```python
class TaskKind(str, Enum):
    ASK = "ask"
    INVESTIGATION = "investigation"
    WAREHOUSE_BUILD = "warehouse_build"


class RunPhase(str, Enum):
    ORIENT = "orient"
    CLARIFY = "clarify"
    PLAN = "plan"
    EXPLORE = "explore"
    EXECUTE = "execute"
    REPAIR = "repair"
    VERIFY = "verify"
    SYNTHESIZE = "synthesize"
    LEARN = "learn"
    WAITING_INPUT = "waiting_input"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StopReason(str, Enum):
    COMPLETED = "completed"
    NEEDS_INPUT = "needs_input"
    BUDGET_EXHAUSTED = "budget_exhausted"
    POLICY_BLOCKED = "policy_blocked"
    CANCELLED = "cancelled"
    FAILED = "failed"
```

`WAITING_INPUT` 是可恢复暂停态，不是终态。终态只有 `COMPLETED`、`FAILED`、`CANCELLED`。

### 4.2 值对象

所有值对象使用 Python 3.10 标准库 `@dataclass(frozen=True, slots=True)`。

最小类型：

```text
Objective
PlanStep
Hypothesis
Action
Observation
Claim
ArtifactRef
RunFailure
InteractionInput
BudgetLedger
TransitionProposal
StatePatch
NodeResult
AgentRunState
HarnessEvent
KernelUpdate
```

大型 payload 只允许保存 `ArtifactRef`，不进入 State。

### 4.3 BudgetLedger

第一版只实现：

```text
max_steps
steps_used
max_model_calls
model_calls_used
max_tool_calls
tool_calls_used
```

所有上限必须为非负整数。`consume()` 返回新对象，不能原地修改；超过上限抛出 `BudgetExceededError`。

Stage 1 Kernel 每次成功 `apply()` 消耗一个 step。模型和工具预算只提供协议，由后续组件消费。

### 4.4 StatePatch

第一版采用明确的 append/replace 字段，不接受任意字典 patch：

```text
replace_plan
append_hypotheses
append_actions
append_observations
append_claims
append_artifacts
append_failures
```

- `replace_plan=None` 表示保留原计划。
- tuple 字段默认空 tuple。
- Reducer 负责合并，Node 不获得可变 State 引用。

### 4.5 NodeResult

```text
patch: StatePatch
transition: TransitionProposal
progress: str | None
```

Stage 1 不执行 `Action`。Action 只作为 proposed action 写入 State/Event，Stage 2 Tool Gateway 才消费。

### 4.6 AgentRunState

```text
schema_version
run_id
task_kind
phase
objective
revision
event_sequence
budget
plan
hypotheses
actions
observations
claims
artifacts
failures
inputs
stop_reason
```

约束：

- 新 Run 从 `ORIENT`、`revision=0` 开始。
- `run_id` 和 Objective 不能为空。
- 终态不可再次 `apply()`。
- `stop_reason` 只能出现在 `WAITING_INPUT` 或终态。
- `schema_version` 第一版固定为 `1`。

## 5. 合法转换

```text
orient -> clarify | plan | synthesize | failed | cancelled
clarify -> waiting_input | plan | synthesize | failed | cancelled
waiting_input -> clarify | plan | cancelled
plan -> explore | execute | waiting_input | failed | cancelled
explore -> plan | execute | verify | failed | cancelled
execute -> execute | repair | verify | plan | failed | cancelled
repair -> execute | plan | failed | cancelled
verify -> synthesize | plan | explore | execute | failed | cancelled
synthesize -> learn | completed | failed | cancelled
learn -> completed | failed | cancelled
```

系统因预算耗尽可从任意非终态强制进入 `FAILED`；用户取消可从任意非终态进入 `CANCELLED`。

## 6. Kernel 公共接口

```python
class HarnessKernel:
    def start(
        self,
        *,
        run_id: str,
        task_kind: TaskKind,
        objective: Objective,
        budget: BudgetLedger,
    ) -> KernelUpdate:
        ...

    def apply(
        self,
        state: AgentRunState,
        result: NodeResult,
    ) -> KernelUpdate:
        ...

    def cancel(
        self,
        state: AgentRunState,
        *,
        reason: str | None = None,
    ) -> KernelUpdate:
        ...

    def resume(
        self,
        state: AgentRunState,
        user_input: InteractionInput,
        next_phase: RunPhase = RunPhase.PLAN,
    ) -> KernelUpdate:
        ...
```

`KernelUpdate` 包含：

```text
state: AgentRunState
events: tuple[HarnessEvent, ...]
```

Kernel 自身无共享可变状态，因此同一实例可安全服务不同 Run。

`WAITING_INPUT` 不能通过 `apply()` 继续推进。调用方必须使用 `resume()` 提交类型化 `InteractionInput`；该操作递增 revision，但不消耗 Agent step。

### 6.1 InMemoryRunJournal

```python
class InMemoryRunJournal:
    def create(self, initial: KernelUpdate) -> AgentRunState: ...
    def commit(
        self,
        expected_revision: int,
        update: KernelUpdate,
    ) -> AgentRunState: ...
    def snapshot(self, run_id: str) -> AgentRunState: ...
    def events(self, run_id: str) -> tuple[HarnessEvent, ...]: ...
```

- Kernel 生成不可变候选 Update，Journal 才是提交边界。
- `commit()` 在锁内比较 `expected_revision`，拒绝旧快照。
- Run 身份和预算上限不可更改，预算 usage 不可回退。
- 相同终态候选只有一次提交成功，从而保证 Journal 内唯一终态。
- 本实现只保证单进程一致性；SQLite durability 属于后续阶段。

## 7. 事件规则

`start()` 产生：

```text
run.started
phase.entered
```

`apply()` 至少产生：

```text
node.applied
phase.changed       # phase 改变时
interaction.required  # 进入 waiting_input 时
run.completed | run.failed | run.cancelled  # 进入终态时
```

包含 Action、Observation、Claim、Artifact 或 Failure 时，分别产生对应的记录事件。

事件要求：

- `sequence` 在单 Run 内严格递增。
- `state_revision` 指向事件提交后的 revision。
- 一个 Run 只允许一个终态事件。
- Event payload 只包含结构化公开事实，不包含模型隐藏推理。

## 8. 错误类型

```text
HarnessProtocolError
InvalidStateError
IllegalTransitionError
InteractionRequiredError
TerminalStateError
BudgetExceededError
RunAlreadyExistsError
RunNotFoundError
RunRevisionConflictError
InvalidJournalUpdateError
```

编程错误使用异常，不伪装成业务 Observation。

## 9. 第一组验收测试

测试必须通过 `src.agent_harness` 公共接口完成，不调用私有方法。

1. `start()` 创建 ORIENT State，并产生 sequence 1、2 的事件。
2. `ORIENT -> PLAN` 成功，revision 和 step 各增加 1。
3. `ORIENT -> VERIFY` 抛出 `IllegalTransitionError`，原 State 不变。
4. Patch 正确 replace plan，并 append hypothesis/observation/claim/failure。
5. 进入 `WAITING_INPUT` 必须设置 `NEEDS_INPUT`；无输入不能推进，提交 `InteractionInput` 后才可 resume。
6. `SYNTHESIZE -> COMPLETED` 产生且只产生一个 `run.completed`。
7. 终态再次 apply 抛出 `TerminalStateError`。
8. `cancel()` 可从任意非终态进入 CANCELLED，重复取消被拒绝。
9. step 预算耗尽后不能执行下一次 NodeResult，并产生可审计 FAILED State。
10. 两个 Run 复用同一个 Kernel 时 sequence、revision 和内容互不污染。
11. 两个线程从同一 revision 提交时恰好一个成功。
12. 旧快照不能重复提交终态，Journal 中只有一个 terminal event。
13. Journal 拒绝身份、sequence、revision 和预算篡改。

## 10. 验证命令

```powershell
D:\anaconda\envs\opmind\python.exe -m pytest tests/automated/unit/agent_harness -q
D:\anaconda\envs\opmind\python.exe scripts/test.py fast
D:\anaconda\envs\opmind\python.exe scripts/test.py coverage
```

## 11. 回滚点

Stage 1 新代码没有接入 Runtime factory，不影响现有查询行为。若协议不合适，可删除 `src/agent_harness/` 和对应测试，现有 `LegacyQueryExecutor` 保持原状。
