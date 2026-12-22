# OpsMind 架构与 Agent 框架选型

基于 `v0.7.0`（`d4fb920`）静态核对，2026-12-04。当前验收和下一项里程碑见 [开发交接](HANDOFF.md)。

## 工程板块

| 板块 | OpsMind 当前承担的工程职责 | 代码入口 |
|---|---|---|
| **工作台与入口** | Next.js 项目页、协作对话、专业编辑和资产查看。Electron 管理本地服务并承载同一套 Web 工作台。FastAPI 还接入 MCP 与飞书查询。 | [frontend](frontend/)、[desktop](desktop/)、[API](src/api/) |
| **项目与数据上下文** | Data Project 管理单一主来源。DataSpace 负责文件入库和隔离，知识层提供结构、关系、质量及产品手册检索。 | [data_project.py](src/services/data_project.py)、[dataspace.py](src/services/dataspace.py)、[knowledge_base](src/services/knowledge_base/) |
| **查询 Runtime 与 Agent** | Runtime 管授权、会话互斥、取消、超时、事件与最终发布。Legacy 负责普通聊天中的 ReAct，Harness 负责受控调查，协作分析使用结构化动作计划。 | [runtime](src/runtime/)、[agent.py](src/agent.py)、[agent_harness](src/agent_harness/) |
| **工具与执行边界** | 只读 SQL、参数绑定、有界取数、工具授权、独立 Python 沙箱、声明式表格和图表渲染。 | [db_engine.py](src/services/db_engine.py)、[tools.py](src/agent_harness/tools.py)、[sandbox](sandbox/)、[declare_renderer.py](src/services/declare_renderer.py) |
| **分析成果与证据** | 共享草稿、查询版本、结果快照、看板批次、收入模板、证据和方法重跑。版本校验保护人工修改和成功结果。 | [chat_collaboration.py](src/services/chat_collaboration.py)、[analyst_workspace.py](src/services/analyst_workspace.py)、[dashboard_workspace.py](src/services/dashboard_workspace.py)、[analytics_workspace.py](src/services/analytics_workspace.py) |
| **任务、恢复与质量** | 后台 Task DAG、租约、重试、审批和证据验收。Harness 有本地 checkpoint，测试体系覆盖授权、API、业务合同和离线旅程。 | [agent_tasks](src/agent_tasks/)、[task_runtime.py](src/api/task_runtime.py)、[tests/automated](tests/automated/)、[TESTING.md](TESTING.md) |

按 Git 跟踪的源文件物理行计，`src` 的 Python 约 6.15 万行，`frontend` 的 TS/JS/CSS 约 1.82 万行，`desktop` 与 `sandbox` 约 1,200 行，`tests/automated` 的测试脚本和 JSON 场景约 9,600 行。合计约 9 万行，包含注释、空行和测试数据，排除依赖、构建输出、文档和历史测试。`src/agent.py` 约 5,400 行，其中还包含领域工具实现、提示、结果组织和兼容分支。行数只用于量级判断，评估可迁移范围要看接口和行为。

## 当前系统架构

```mermaid
flowchart TB
    desktop["Electron 本地宿主"] --> web["Next.js 项目工作台"]
    web --> api["FastAPI · 项目 API · Chat SSE"]
    adapters["MCP / 飞书"] --> api
    api --> runtime["QueryRuntime · 授权 / 取消 / 超时 / 事件"]
    api --> source["Data Project · 主来源解析"]
    api --> tasks["后台 Task DAG · 租约 / 重试 / 审批"]
    tasks -->|调查步骤| runtime
    tasks --> taskdb[("Task SQLite")]

    runtime --> collab["协作分析 · 结构化计划 + 共享草稿"]
    runtime --> workspace["专业工作区 · 查询 / 图表 / 看板"]
    runtime --> revenue["固定收入模板 · 刷新 / 调查 / 重跑"]
    runtime --> harness["显式调查 · Harness Graph"]
    runtime --> legacy["普通聊天 · Legacy / ReAct"]
    collab --> workspace
    workspace --> tool["ToolGateway + ReadSqlTool"]
    revenue --> tool
    harness --> tool
    tool --> sql["DBConnector · 共享只读 SQL 边界"]
    legacy -->|数据库工具| sql
    legacy -->|代码执行| sandbox["独立 Docker Python 沙箱"]
    legacy -->|知识检索| kb["Chroma / 知识资产"]
    collab --> llm["配置的模型服务"]
    workspace -->|AI 查询提案| llm
    harness --> llm
    legacy --> llm
    source --> data[("单主来源 · DataSpace 或数据库")]
    sql --> data

    workspace --> workdb[("协作资产 SQLite + 文件")]
    collab --> workdb
    revenue --> revdb[("固定收入 SQLite")]
    harness --> rundb[("Harness checkpoint SQLite")]
    runtime --> appdb[("应用 SQLite · 项目 / 会话 / Evidence")]
    source --> appdb
```

- Runtime 工厂按协作分析、专业工作区、固定收入、显式调查、Legacy 的顺序委托；图上的多条分支是同一入口的不同请求类型。Web 默认 `legacy`，桌面显式启用 `harness`。两种配置均装配协作与专业工作区，模型提案依赖 PLAN 配置。 [执行器工厂](src/runtime/factory.py) · [协作执行器](src/runtime/collaboration_executor.py)
- 项目支持绑定多种来源类型。新协作的结果快照执行目前启用 SQLite/DuckDB，旧数据库查询有独立兼容路径。应用会话库、分析资产库、Task 与 Harness 各有持久化边界。共享草稿发布校验 revision，请求重放可补消息投影；多个存储之间各自提交。 [协作设计](CHAT_COLLABORATION_DESIGN.md) · [项目现状](PROJECT_CONTEXT.md)
- 数仓 Graph 已有内部构建能力。多源注册、受管发布和分析接入的完整产品流程仍是目标。 [数仓构建设计](MANAGED_WAREHOUSE_BUILDER_DESIGN.md)

## 最该验收的业务链

```mermaid
sequenceDiagram
    participant U as 用户 / 项目协作
    participant R as QueryRuntime
    participant C as 协作服务
    participant M as PLAN 模型
    participant D as 只读取数
    participant S as 工作区存储

    U->>R: 比较两期收入
    R->>C: 在已授权项目的 Run 内执行
    C->>M: 提供有界结构、共享草稿和问题
    M-->>C: 返回结构化动作或澄清
    C->>D: 校验并执行取数动作
    D-->>C: 返回实际结果
    C-->>R: 交回候选资产和待发布结果
    R->>S: 成功或待输入时校验 revision 并发布
    R-->>U: SSE 返回成果卡片或澄清
    U->>C: 修正退款口径，保存共享草稿
    U->>R: 提交下一轮
    R->>C: 基于新 revision 继续分析
```

图示成功取数分支，模型也可直接返回澄清。展示修改可复用结果，SQL 或参数变化需要重新取数。整批看板刷新由用户从协作看板显式发起。 [协作服务](src/services/chat_collaboration.py) · [验收设计](CHAT_COLLABORATION_DESIGN.md)

## 自研与框架的成本判断

过去投入无法收回，选型应比较**从现在起**的维护成本、迁移成本和可验证收益。OpsMind 没引入通用 Agent Runner 来接管核心编排，模型通信复用了 OpenAI Python SDK。新协作通过结构化计划驱动有限动作，旧 ReAct 才走 `tool_calls` 解析、指纹去重、工具执行及回答生成的通用循环。 [依赖清单](requirements.txt) · [Legacy 循环](src/agent.py#L1218) · [协作规划](src/services/chat_collaboration.py#L317)

| 选项 | 框架可以接管的部分 | OpsMind 仍承担的工作 | 当前判断 |
|---|---|---|---|
| **继续现有实现** | 沿用已有 SDK，保持模型、计划或执行器边界可替换 | 维护 Legacy 的模型协议兼容、取消、重试、事件，以及和其他路径有重叠的编排 | 当前最小改动，可直接验证真实产品链路。新增通用能力前先确认是否已有实现可复用。 |
| **局部引入 OpenAI Agents SDK** | 通用 Runner、函数工具定义与调用、流式事件、会话历史和 tracing | 保留项目权限、只读工具、证据和业务发布。需要验证当前 PLAN 对应的供应商兼容性，并适配取消与 SSE、明确 tracing 的数据范围 | 适合给 Legacy 的一小段通用工具循环做对照。对已有的协作结构化动作链收益待测。 [Runner](https://openai.github.io/openai-agents-python/ref/run/) · [Tracing](https://openai.github.io/openai-agents-python/tracing/) |
| **局部引入 LangGraph** | 图编排、checkpoint、暂停与恢复 | 对齐已有 Run 与状态版本，保留应用授权、产物提交、审阅和幂等；迁移已上线能力时还需处理旧 checkpoint 及事件兼容 | 适合在跨重启长任务或人工暂停恢复成为明确需求时试一条图。现有 Harness 已覆盖一部分本地能力。 [Persistence](https://docs.langchain.com/oss/python/langgraph/persistence) · [Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) |

**有价值的自研投入**集中在业务规则和系统边界，例如同一项目的人工修改如何进入下一轮，什么证据允许发布，换期结果怎样对账，以及取消或版本冲突时如何保留旧结果。框架可以执行这些规则，规则与验收仍由应用维护。

**最可能拖高后续维护成本**的是多个执行路径都要跟进供应商变动、取消、恢复和观测。`agent.py` 的体量也提示了通用循环与领域工具混在一处的维护风险。当前 QueryRuntime 有进程内运行状态，且部分模型调用是同步的。并发吞吐、慢请求和取消释放速度都需要实际测量，换 Runner 后仍需验证。

## 性能怎么判

目前没有可比的真实模型结果。已有离线门禁验证行为和边界，无法估算选型能省多少耗时、调用费用或维护工时。单次请求优先拆分模型往返、输入与输出 token、SQL 和渲染、落库及排队。旧循环可能因串行工具、重试和兜底增加等待；协作路径当前用一次规划执行多步动作，也存在因模型一次计划错误而返工的可能。二者都需要把成功质量和用时一起测。 [现有评测设计](GOLDEN_EVAL_DESIGN.md) · [延迟优化指南](https://developers.openai.com/api/docs/guides/latency-optimization)

1. **先建立自研基线。** 用已知答案的单源数据验证收入对比、退款口径修正、保存和换期重跑。记录最终对账、模型调用数、输入/输出 token、首个可用反馈时间、完成时间和失败原因。
2. **先找耗时来源，再选对照。** 只对有证据的瓶颈做一条可替换执行器的对照。使用同一模型、工具能力、输入、权限和预算。用固定模型回复隔离本地编排开销，用真实模型测整体质量和成本。少量运行报告明细与中位数，有足够样本再比较 P95。
3. **按结果决定是否迁移。** 框架候选先通过相同的权限、取消、草稿冲突和发布合同，再比较每次正确完成的成本、P95、需要自维护的代码和升级兼容负担。当前优先完成自研基线，保留局部接入框架的机会。
