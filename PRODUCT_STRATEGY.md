# OpsMind 产品北极星：Local-first 独立分析工作台与可复用 Agent 能力

**文档类型**：产品战略 + 路线图 + 后续 AI 协作手册  
**版本**：v1.3

**日期**：2026-10-26（聊天驱动的人机协作方向确认；既有能力的验证日期见 PROJECT_CONTEXT）

**目标版本**：OpsMind v0.7 → v1.0  
**状态**：产品方向已确认；本文不授权任何代码实施  
**目标读者**：项目维护者、产品协作者、后续接手的 AI Agent  
**仓库入口**：根目录 `PRODUCT_STRATEGY.md`

v0.7.0 本地预览以项目内协作分析为产品入口。当前迭代与验收顺序见 [HANDOFF](HANDOFF.md)。第 9 节保留早期路线的阶段假设，CLI Preview 与当前 v0.7.0 的交付范围分别以该历史路线与 [CHANGELOG](CHANGELOG.md) 为准。

---

## 0. 如何使用本文

本文是 OpsMind 下一阶段的产品北极星，用于回答以下问题：

1. OpsMind 到底是什么产品，不是什么产品。
2. 新需求是否值得做，应该排在哪个阶段。
3. Web、本地运行、CLI、MCP、自托管之间是什么关系。
4. DataSpace、Data Project、Session、Task、Run 等对象如何分工。
5. 后续 AI Agent 在能力有限、上下文不足时，应按什么流程工作。
6. 每个阶段达到什么验收条件后，才能进入下一阶段。

本文不是单个功能的技术 PRD，也不直接授权代码修改。任何实施仍需遵循 `AGENTS.md`：

1. 先阅读代码确认当前事实。
2. 提出最小改动方案。
3. 完成影响和安全风险分析。
4. 按用户任务与 AGENTS.md 判断已有授权和变更等级；只有越出授权边界时才补充确认。
5. 实施并验证。

### 0.1 指令与事实优先级

执行优先级与根目录 AGENTS.md 保持一致：用户当前明确要求 → 最近目录及根目录 AGENTS.md → 已验证运行状态、代码和自动化测试 → PROJECT_CONTEXT 的 CURRENT → 活跃产品/技术方案 → README 等说明 → 历史资料。

代码和测试用于判断已经实现的行为；本文记录产品方向与目标。不得用目标方案覆盖已验证事实，也不能把方案存在视为实施授权。完整文档入口见 [DOCUMENTATION.md](DOCUMENTATION.md)。

### 0.2 与旧规划的关系

- `docs/archive/legacy-plans/prd_cloud_sandbox_phase1.md` 中“产品最终是纯 SaaS、执行统一发生在云端”的假设，不再约束未来产品路线。
- 云沙箱仍可作为可选 Provider、远程执行能力和企业部署选项，但不是默认产品形态。
- `docs/archive/legacy-plans/sandbox_refactor_plan.md` 中已经落地的工具拆分和安全思想继续保留；是否完成以实时代码为准。
- `docs/archive/legacy-plans/ROADMAP.md` 存在明显文档漂移，不再作为排期来源。
- 旧 PRD 中可复用的技术设计可以被新阶段技术 PRD 引用，但不能绕过本文的产品边界。

---

## 1. 一页结论

### 1.1 产品定义

OpsMind 是一个面向数据仓库的开源 Agent。

2026-10-10 产品形态进一步明确：OpsMind 是可独立承担数据分析任务的 Local-first 工作台，内置 Agent、支持关键节点人工审核，并向外部 Agent 开放同一套基础能力。外部工具接口是接入方式，不限定产品为插件。核心提供通用的数据访问、指标/方法契约、安全执行、质量检查、看板与证据管理；公司的具体口径、分析流程和审核策略由配置或扩展表达。通用指标、可扩展方法及统一提案/审核闭环仍为 TARGET，当前固定收入模板是参考切片。接入真实公司环境不是通用能力开发的前置条件，先以不同合成数据模型验证合同与扩展边界。

它像代码 Agent 理解代码仓库一样，持续理解数据库 Schema、业务语义、指标口径、表关系、质量信息和历史查询，并在只读、安全、可审计的边界内完成调查、验证和可复现分析。

2026-09-26 产品方向进一步明确：OpsMind 还要帮助用户把只读数据库与 Excel/CSV 等文件整理为一个受管本地数仓。Agent 负责提出模型、映射、测试和变更计划，用户确认业务口径与发布；来源数据库默认保持只读。

2026-10-09 用户确认持续看板与可信分析工作台方向：建立项目业务上下文、确认指标口径、保存看板、从变化发起调查、查看证据与限制、保存并重跑分析方法。2026-10-10 明确要求实现第一版，现有单 Primary Source 上的固定收入模板已形成保存/确认、手动刷新、证据调查和新期间重跑的本地切片。泛化指标、模型自动提案与定时监控仍为 TARGET；多源 Managed Warehouse 保留为后续数据基础。产品范围、实现限制与回滚见 `ANALYTICS_WORKSPACE_DESIGN.md`。

英文定位：

> An evidence-first data warehouse agent that turns questions into verified, reproducible investigations.

中文定位：

> 让 AI 像理解代码仓库一样理解数据仓库，并交付有证据、可复现的分析。

用户工作空间以项目中的指标、持续看板、调查和分析方法组织；正式指标使用经过确认的版本化定义，模型负责提案和探索，程序负责安全执行、计算与验收。

2026-10-26 用户确认交互主线：以项目内对话表达目标，AI 自主发现结构、选择动作、填写专业工作台的大部分字段，人集中审核业务含义、依据与关键决策，并可随时精细修改。初始界面不铺开工具与表单；工作卡片随任务出现，专业编辑器按需展开。聊天和编辑器操作同一份草稿及版本化成果，人工修改必须成为 AI 后续状态。查询、核验、解释与方法复用可以独立结束，看板为可能成果之一。Q1/Q2 资产链与 C1～C3 聊天融合已实现并通过 2026-11-03 的离线旅程；真实模型能力仍待评测。具体合同、验证与边界见 [聊天协作设计](CHAT_COLLABORATION_DESIGN.md)。

### 1.2 产品形态

OpsMind 采用 **local-first，而不是 local-only**：

- 线上 Demo：负责被发现、快速体验和展示。
- 本地 Runtime：负责真实数据、凭证、查询、沙箱和产物。
- 桌面/Web 工作台：当前主要产品入口，负责项目、分析、配置、执行过程和报告查看。
- CLI：保留为自动化和开发者接入目标，不作为当前唯一主要入口。
- MCP：负责接入 Claude Code、Codex、IDE 和其他 Agent。
- Self-hosted/VPC：负责团队和企业使用。
- 完全离线模型：作为后续可选能力，不是 v0.7 的前置条件。

### 1.3 核心差异化

OpsMind 不以“会聊天、会写 SQL、会出图”为核心差异。这些已经是数据 Agent 品类的基础能力。

真正需要建立的差异化是：

1. **上下文深度**：理解 Schema、关系、指标、文档、质量和历史经验。
2. **调查能力**：能够分步骤探查、提出假设、执行查询和继续追问。
3. **可信边界**：只读执行、SQL 校验、沙箱隔离、预算和权限控制。
4. **证据优先**：结论可以追溯到 SQL、表、字段、结果单元格和数据指纹。
5. **可复现**：一次分析不是一段聊天记录，而是可以恢复、重跑、比较和分享的 Run。
6. **可评测**：正确率、延迟、成本、安全拦截和 grounding 都有固定测试集。

### 1.4 产品基本单位的变化

当前用户可见对象：

`Data Project + Session + Metric/Dashboard revision + Analysis Run + Evidence + Playbook`

后台另有 Task/Step DAG 与 Harness Run，尚未统一为一个 Product Run journal；这些执行模型不能互相冒充。

目标产品基本单位：

`Data Project + Task + Run + Evidence + Artifact`

Session 仍然存在，但只承担交互线程，不再承担数据项目和执行状态的全部语义。

2026-10-09 的用户可见目标对象进一步包含 `Metric + Dashboard + Investigation + Analysis Playbook`；执行状态继续复用 Task/Run/Evidence/Artifact，不重建第二套 Runtime。看板定义、每次刷新结果和指标版本分别保存，历史结果不被覆盖。首版“持续”指保存、再次打开和手动刷新；定时监控另列后续阶段。

### 1.5 当前明确不做

- 不把 OpsMind 做成通用办公聊天机器人。
- 不做新的通用 BI 平台或 Tableau 替代品。
- 不以增加图表类型作为主要路线。
- 2026-09-11 用户更新方向：优先提供本地桌面工作台，复用现有 Web 与 Runtime；桌面宿主和安装包分阶段交付。具体范围见 `OPSMIND_DESKTOP_PRD.md`，依赖/生命周期等 Level 2 变更按该方案另行批准。
- 不在 v0.7 开放数据库写入、DDL、DML 或自动 ETL。
- 不在 v0.7 支持跨多个数据库的联邦查询。
- 不为了“支持更多模型”先重写整个 LLM 抽象层。
- 不用未经验证的成功率和行业占比作为宣传。
- 不做大爆炸式重构。

---

## 2. 当前事实基线

后续 Agent 不得凭旧 PRD 猜测当前能力。以下按 2026-10-10 代码静态核对更新；完整证据和运行限制见 PROJECT_CONTEXT。

### 2.1 已有且应复用

| 能力 | 当前落点 | 产品判断 |
|---|---|---|
| FastAPI + Next.js 主应用 | `src/api/main.py`、`frontend/` | 保留，作为 Runtime API 和本地 Web |
| 查询主入口 | `src/runtime/factory.py`、`src/runtime/query_runtime.py` | QueryRuntime 已统一；process_query 仅保留同步兼容 |
| Data Project | `src/services/data_project.py` | 已绑定一个主数据源，会话通过项目解析；多源仍为 TARGET |
| 固定收入工作台 | `src/services/analytics_workspace.py` | 确认、刷新、调查与方法重跑已实现，通用合同仍需扩展 |
| 桌面宿主 | `desktop/` | Electron 与进程管理已有代码，安装分发未交付 |
| 自研 ReAct Agent | `src/agent.py` | 保留，不重新引入通用 Agent 框架替换 |
| Legacy 与严格调查路径 | `src/agent.py`、`src/agent_harness/runtime_executor.py` | 普通请求与显式调查有不同执行器，分析刷新另走确定性工作台 |
| DataSpace 物理隔离 | `src/services/dataspace.py` | 保留，不强行改造成所有产品语义 |
| 语义、关系、质量知识层 | `src/services/knowledge_base/` | 保留，升级为 Project Context 的核心输入 |
| SQL 安全链 | `src/services/db_engine.py` | 所有 SQL 入口必须复用 |
| 本地 Docker 沙箱 | `sandbox/` | 本地 Runtime 默认执行 Provider |
| 云沙箱 Provider 抽象 | `src/services/sandbox_provider_*` | 保留为可选能力 |
| EvidencePack / SQL lineage | `src/services/evidence_pack.py` | 升级为 Run 证据模型的一部分 |
| FactCard / GroundingVerifier | `src/services/fact_card.py` 等 | 作为最终结论可信门槛 |
| ExperienceStore | `src/services/knowledge_base/experience_store.py` | 作为项目经验记忆基础 |
| SSE 流式交互 | `src/api/routers/chat.py`、`frontend/lib/useSSE.ts` | 保留，CLI/MCP 不复制其业务逻辑 |
| NL2SQL 评测脚本 | `tests/benchmarks/` | 扩展为公开 Eval Harness |
| MCP 原型 | `src/api/routers/mcp.py` | 重做协议层，不重写底层工具能力 |

### 2.2 已有但尚未形成完整产品价值

| 能力 | 当前问题 | 下一步 |
|---|---|---|
| MetricRegistry | 接口存在但未接入 Agent 主链路 | 接入 Project Context 和 SQL 生成前上下文 |
| EvidencePack | 更像事后记录，未成为用户可见的 Run 契约 | 与 Task/Run、重跑、分享、评测统一 |
| ExperienceStore | 已能沉淀经验，但缺少项目级生命周期和治理 | 绑定 Data Project，支持查看、禁用和版本 |
| MCP | 手写 JSON-RPC，协议与会话/项目绑定不完整 | 使用官方 SDK，支持 stdio 和 Streamable HTTP |
| 数据库连接 | Project Primary Source 已实现，旧 Session 入口保留兼容 | 后续设计多个只读来源与受管数仓，不重复迁移已经落地的单源模型 |
| 领域知识 | 已有知识层设计，但上下文入口分散 | 统一由 ContextAssembler 组装 |
| 评测 | 有 Golden Fake 合同和 BIRD/quick/SQL-only 脚本；历史自定义报告不能代表当前模型质量 | 真实模型 runner 与公开基线仍需单独验证 |

### 2.3 历史评测数据的解释边界

旧方案引用过本机自定义 25 题报告及 84% EX、平均 63.6 秒等数值。这是历史记录，本轮没有复跑该报告，不能作为当前公开成绩：

- 是 Cloudwork 自定义 25 题评测。
- 不是完整 BIRD-dev 官方成绩。
- 成绩与延迟仅适用于当时的题集、代码和模型配置。
- 适合做内部基线，不应包装成行业领先结论。

对外发布前必须同时给出：

- 数据集和题目来源。
- 模型和参数。
- 是否使用语义层、历史经验或人工提示。
- 正确率计算方法。
- 失败案例。
- 延迟和成本。

---

## 3. 目标用户与核心任务

### 3.1 v0.7 第一目标用户

**独立数据分析师、数据工程师、Analytics Engineer、AI Engineer。**

他们具备基本 SQL 和数据概念，但面临以下问题：

- 接手陌生数据库时，理解 Schema 和业务关系成本高。
- 业务问题需要多轮探查，不是一次 Text-to-SQL 能解决。
- AI 返回数字后，无法快速判断来源和可信度。
- 分析过程散落在聊天、SQL 编辑器、Notebook 和报告中。
- 需要把一次成功分析变成可重跑的工作流。

### 3.2 v0.8/v1.0 第二目标用户

**3–20 人的小型数据团队。**

他们需要：

- 共享指标口径和业务说明。
- 统一数据库访问和权限。
- 复用团队成功查询和调查 Playbook。
- 审计谁在什么数据上运行了什么任务。
- 把分析结果交付给业务方，但不要求业务方使用 CLI。

### 3.3 非第一目标用户

- 完全不理解数据、只想问一句话得到结论的普通消费者。
- 只需要固定仪表盘的管理者。
- 需要大规模 ETL 调度和数据建模的专业平台团队。
- 需要数据库自动写入和生产变更的 DBA。

这些用户未来可以消费 OpsMind 的报告或 API，但不能主导 v0.7 的产品设计。

### 3.4 六个核心 Job-to-be-Done

1. **理解陌生数仓**  
   “告诉我这里有哪些业务域、事实表、维表、关键指标和风险 Join。”

2. **调查指标异常**  
   “本月收入为什么下降？先提出假设，再用数据逐项验证。”

3. **回答数据问题**  
   “按地区比较最近两个季度收入，并给出可核验的 SQL 和结果。”

4. **验证口径和结论**  
   “这份报告里的收入定义是否和项目标准指标一致？数字来自哪里？”

5. **排查数据质量**  
   “这个指标突变是业务变化，还是空值、重复、Join 膨胀或延迟入仓？”

6. **沉淀和复用分析**  
   “把这次调查保存成可重跑的月度异常分析 Playbook。”

---

## 4. 产品对象模型

### 4.1 Data Source

真实数据入口。

v0.7 支持的产品语义：

- 一个已有 DataSpace。
- 一个数据库连接。
- 一个本地文件导入形成的 DataSpace。

数据凭证不直接进入聊天历史、Run 文本或 EvidencePack。

### 4.2 DataSpace

现有物理隔离边界，主要负责：

- DuckDB 数据文件。
- Ingest Report。
- SemanticStore。
- RelationGraph。
- QualityProfile。
- ExperienceStore。

DataSpace 不等于 Data Project。不要为了新产品概念破坏现有物理存储职责。

### 4.3 Data Project

面向用户的长期工作单元，是“数据仓库版代码仓库”。

当前实现中，一个 Data Project 只绑定一个 Primary Data Source，并可附带：

- 项目名称和说明。
- 业务术语和项目指令。
- Schema/关系/质量 Context Snapshot。
- MetricRegistry 引用。
- 知识文档引用。
- Tasks、Runs、Artifacts 和 Evaluations。
- 数据出域策略和预算策略。

目标模型中，Data Project 拥有多个只读 `Sources` 和一个 `Managed Warehouse`。多个来源不是直接联邦查询，而是经过 Profile、Plan、Approval、Stage、Test 与 Publish 汇入受管数仓；已发布 Warehouse 成为可信调查的默认数据源。详细目标合同见 `MANAGED_WAREHOUSE_BUILDER_DESIGN.md`。

### 4.4 Session

一次交互线程，用于：

- 保存消息。
- 维持当前对话。
- 展示流式状态。

Session 可以关联一个 Data Project。关闭或切换 Session 不得导致 Task/Run 丢失。

### 4.5 Task

用户想完成的持久目标，例如：

> 调查 2026 年 6 月收入下降原因并形成可分享报告。

Task 保存：

- 原始目标。
- Project ID。
- 创建者和创建时间。
- 当前状态。
- 预算和策略。
- 关联的 Run 列表。

Task 状态建议：

`draft → planned → awaiting_approval → running → needs_input → completed / failed / cancelled`

### 4.6 Run

Agent 对一个 Task 的一次执行尝试。

Run 必须保存：

- 计划和假设。
- Context Snapshot ID。
- 模型和参数。
- 工具调用。
- SQL 和执行结果摘要。
- 数据指纹。
- FactCard / Grounding 结果。
- EvidencePack。
- Artifacts。
- 耗时、成本和错误。
- 父 Run ID。

终态 Run 不可原地修改。重试、继续或使用新数据执行时创建新 Run，并指向父 Run。

### 4.7 Artifact

用户可消费的产物：

- Markdown 报告。
- SQL 文件。
- 图表和表格。
- CSV / Excel / Parquet 导出。
- 数据质量报告。
- Context Snapshot。
- Eval Report。

Artifact 必须可追溯到 Run。

### 4.8 Evidence

支撑结论的结构化证据：

- SQL。
- 表和字段血缘。
- 查询结果单元格。
- 数据指纹。
- 验证状态。
- 失败和不确定性。

Evidence 不是调试日志，而是 OpsMind 产品承诺的一部分。

### 4.9 Skill / Playbook

可复用的调查方法，不是固定答案。

初版建议：

- `metric_drop_investigation`
- `period_comparison`
- `funnel_diagnosis`
- `retention_analysis`
- `data_quality_triage`
- `join_inflation_check`

Skill 定义应该描述：

- 适用条件。
- 必查上下文。
- 调查步骤。
- 必须验证的风险。
- 预期 Artifact。
- Eval Cases。

---

## 5. 北极星用户流程

### 5.1 十分钟首次成功

目标体验：

`安装/启动 → 创建 Project → 连接数据 → 扫描 Context → 提问 → 得到有证据答案`

当前预览从 Web 的项目列表创建项目，绑定 SQLite 或 DuckDB 来源，再进入“协作分析”。以下为未来 CLI 入口的概念命令：

```bash
opsmind doctor
opsmind serve
opsmind project init sales-warehouse
opsmind connect
opsmind scan
opsmind ask "有哪些核心事实表和指标？"
opsmind investigate "为什么本月收入下降？"
opsmind open
```

### 5.2 ask 模式

适用于：

- Schema 问题。
- 单个指标查询。
- 简单筛选、聚合、排序和对比。
- 用户明确要求 SQL。

产品要求：

- 尽量使用确定性 Fast Path。
- 不默认生成不需要的图表。
- 优先返回 SQL、关键结果和证据。
- 目标 P50 首个有用结果不超过 15 秒。

### 5.3 investigate 模式

适用于：

- “为什么”“原因”“异常”“归因”。
- 多个假设的验证。
- 数据质量与业务变化的区分。
- 需要多表、多步骤、代码分析或报告的任务。

标准执行循环：

1. 理解目标和约束。
2. 读取 Project Context。
3. 提出可验证假设。
4. 生成调查计划和预算。
5. 必要时等待用户批准。
6. 执行 SQL / Python。
7. 做结果 sanity、grounding 和口径校验。
8. 发现证据不足时继续调查或明确停止。
9. 生成带限制说明的结论。
10. 保存 Run、Evidence 和 Artifact。

### 5.4 resume 模式

用户可以：

- 继续未完成 Task。
- 从失败 Run 重试。
- 使用更新后的数据重跑。
- 使用不同模型重跑并比较。
- 基于已有 Run 修改调查目标。

恢复必须依赖结构化 Run 状态，而不是只把历史聊天重新塞给模型。

### 5.5 open 模式

`opsmind open` 打开本地 Web，主要用于：

- 管理 Project 和连接。
- 查看 Schema / Relation Graph / Quality。
- 观察 Agent 执行轨迹。
- 查看 Run 差异和 Evidence。
- 预览、导出和分享 Artifact。
- 管理 Skills、Metrics 和 Evaluations。

Web 不承担另一套独立 Agent 逻辑。

---

## 6. 部署与数据边界

### 6.1 部署矩阵

| 形态 | 数据执行位置 | 主要用户 | 目标 | 优先级 |
|---|---|---|---|---|
| Hosted Demo | OpsMind 公共环境，只用样例数据 | 访客、招聘方、开源用户 | 零安装体验 | P0 |
| Local Personal | 用户电脑 / 本地 Docker | 个人分析师、开发者 | 默认真实使用形态 | P0 |
| Team Self-hosted | 企业服务器 / VPC | 小型数据团队 | 共享、权限、审计 | P1 |
| Remote Sandbox | 可选云 Provider | 特定部署 | 弹性代码执行 | P2 |
| Fully Offline | 本地模型 + 本地执行 | 强合规用户 | 全链路不出域 | P3 |

### 6.2 本地分发目标

本地预览已有 Electron 宿主代码和开发启动方式，安装分发状态见 [PROJECT_CONTEXT](PROJECT_CONTEXT.md)。以下为早期 CLI 方案的分发假设：

- 一个 `opsmind` CLI 作为入口。
- CLI 管理或连接本地 Runtime。
- Runtime 复用现有 FastAPI。
- 本地 Web 复用现有 Next.js。
- Docker 继续承担代码沙箱隔离。
- 初版可以要求 Docker Desktop，不为“无 Docker 安装”延误核心闭环。

技术 PRD 必须比较：

1. Docker Compose 管理全部服务。
2. Python Runtime + Docker Sandbox。
3. 预构建二进制 / 安装器。

后续分发方案以首次启动和核心协作旅程的可复现性为验收依据。

### 6.3 Local 不等于数据完全不出域

即使 SQL 和沙箱在本地运行，如果使用远程 LLM，发送给模型的 Schema、样本和查询结果仍可能出域。

因此 Data Project 必须具备 Context Policy：

| 策略 | 可发送内容 | 适用场景 |
|---|---|---|
| `metadata_only` | 表名、字段、类型、注释、统计摘要 | 默认企业模式 |
| `masked_sample` | 脱敏后的少量样本 | 需要枚举和值语义时 |
| `limited_result` | 有行列上限的聚合查询结果 | 生成结论时 |
| `full_data` | 原始数据或大结果 | 默认禁用，需显式批准 |

安全规则：

- 原始凭证永不发送给模型。
- PII 列默认不进入样本。
- 每个 Run 记录采用的 Context Policy。
- 数据出域策略变化必须触发安全评审。
- 本地 MCP 默认绑定 `127.0.0.1`，不得默认暴露 `0.0.0.0`。

---

## 7. 目标架构边界

以下是产品层概念边界，不代表立即创建同名文件或目录。

```text
Interfaces
  ├── CLI
  ├── Local Web / Hosted Demo
  ├── MCP
  └── Public API
          |
          v
Agent Runtime Facade
  ├── ask
  ├── investigate
  ├── resume
  ├── cancel
  └── inspect_run
          |
          +---------------------------+
          |                           |
          v                           v
Project Context                  Task / Run System
  ├── Schema                       ├── state
  ├── Semantics                    ├── checkpoints
  ├── Relations                    ├── budgets
  ├── Quality                      ├── artifacts
  ├── Metrics                      └── evidence
  ├── Docs
  └── Experience
          |
          v
Execution and Safety
  ├── RequestGuard
  ├── SQLValidator / Repairer
  ├── DBConnector
  ├── SandboxProvider
  ├── ResultSanity
  └── GroundingVerifier
```

### 7.1 统一 Runtime，不复制业务逻辑

- Web、CLI、MCP 和 API 必须调用同一 Runtime 契约。
- 不允许在 MCP Router 中重新实现另一套 SQL 安全逻辑。
- 不允许 CLI 直接绕过 Project Context 和 Evidence。
- 不允许前端根据产品逻辑拼装 Agent 工具链。

### 7.2 现有模块的演进方式

| 现有模块 | 演进方向 |
|---|---|
| `OpsMindCore.process_query()` | 先作为 Runtime Facade 复用，再逐步拆出 ask/investigate/run，不大改入口 |
| `OpsMindAgent` | 继续负责推理和工具编排，不承担持久化、认证和 UI 状态 |
| `DataSpaceRegistry` | 保持物理数据空间职责 |
| `DBConnector` | 成为所有 SQL 执行入口 |
| `EvidencePack` | 扩展或适配为 Run Evidence，不另建平行证据体系 |
| `Session DB` | 保留聊天，Task/Run 逐步独立 |
| `MCP Router` | 变成官方 MCP SDK Adapter |
| `frontend` | 变成本地/线上共享的 Project 和 Run 工作台 |

### 7.3 禁止大爆炸重构

任何架构演进必须满足：

- 先新增 Adapter / Facade，再迁移调用方。
- 新旧路径可短期并存。
- 每个阶段有回归测试和回滚点。
- 不为了目录“更漂亮”批量移动文件。
- 不在 CLI、Project、MCP 三条线同时重写核心。

---

## 8. 六大产品能力支柱

### 8.1 Project Context

目标：Agent 每次执行前都能得到足够、受控、可版本化的数据项目背景。

必须包含：

- Schema 和列类型。
- 表角色和粒度。
- PK / FK / Join Path。
- cardinality 和 Join 膨胀风险。
- 数据质量摘要。
- 指标定义和枚举映射。
- 项目说明和业务术语。
- 相关历史 Run / Experience。
- Context Policy。

关键要求：

- Context 必须有 Snapshot ID。
- Run 必须记录使用了哪个 Snapshot。
- MetricRegistry 必须在 SQL 生成前进入上下文。
- 不能无限注入所有信息；必须按任务检索。

### 8.2 Agent Runtime

目标：把模型从“聊天回答者”变成有状态、有预算、有退路的执行系统。

必须具备：

- ask / investigate 双模式。
- 计划、执行、验证、结束四个明确阶段。
- 工具参数校验。
- 重复调用拦截。
- 时间、轮次、Token 和查询成本预算。
- cancel / resume。
- needs_input 状态。
- 失败分类。
- Fast Path 和 ReAct Path。

### 8.3 Trust and Governance

目标：系统能够说明“为什么相信这个结论”，并在不能相信时拒绝伪装确定。

必须具备：

- 只读数据库执行。
- SQL AST 校验。
- 结果大小和超时限制。
- EvidencePack。
- SQL lineage。
- FactCard。
- GroundingVerifier。
- ResultSanity。
- 不确定性和失败显式呈现。

最终回答中的数字必须满足以下之一：

1. 有可定位证据。
2. 明确标注为用户输入。
3. 明确标注为外部假设或估算。
4. 不输出。

### 8.4 Execution and Artifacts

目标：Agent 不只返回文本，而是完成可以交付的工作。

执行能力：

- 只读 SQL。
- Python 数据分析。
- 标准化图表和表格。
- 报告生成。
- 导出。

Artifact 要求：

- 可追溯到 Run。
- 有稳定文件类型和元数据。
- 不依赖聊天页面才能查看。
- 可以重生成。
- 不把临时调试文件暴露为正式产物。

### 8.5 Extensibility

目标：OpsMind 可以进入其他 Agent 生态，并允许用户沉淀分析方法。

优先顺序：

1. 稳定 Runtime API。
2. CLI。
3. 官方 MCP。
4. Skills / Playbooks。
5. 第三方连接器。

MCP 初版应提供：

- Resources：Projects、Schema、Metrics、Runs、Evidence。
- Tools：ask、investigate、get_run、cancel_run、query_readonly。
- Prompts：metric drop、period comparison、quality triage。

所有 MCP SQL 工具必须复用 `DBConnector` 和完整安全链。

### 8.6 Evaluation

目标：任何 Agent、Prompt、Context 或模型变化都能被测量，而不是靠手感判断。

评测层次：

1. 单元测试：工具和安全规则。
2. Contract Test：Runtime、CLI、MCP。
3. Golden Project Eval：固定项目和真实业务问题。
4. NL2SQL：BIRD 或等价公开数据集。
5. Agent Investigation Eval：多步骤假设验证。
6. Grounding Eval：数字、证据和野生数字。
7. Safety Eval：DML、注入、越权和数据出域。
8. Performance Eval：延迟、成本和上下文大小。

---

## 9. 早期版本路线图（历史规划）

每个阶段开始前必须产生独立技术 PRD，并获得实施授权。

以下 Phase 保留为能力分期参考。当前交付见 [CHANGELOG](CHANGELOG.md)，推进顺序见 [HANDOFF](HANDOFF.md)。M0～M5 在下一阶段 PRD 中保留为 Warehouse 和公开评测路线编号。

### Phase 0：事实基线与产品契约

**目标版本**：规划阶段  
**目标**：停止方向漂移，建立后续实施依据。

交付：

- 本文。
- 当前功能清单和文档漂移清单。
- 当前自定义 25 题评测基线。
- Data Project ADR。
- Local Runtime / CLI 技术方案。

验收：

- 任何新需求都能映射到本文某个阶段。
- 旧“纯 SaaS”假设不再影响默认路线。
- DataSpace 与 Data Project 边界明确。
- 未开始任何未经授权的代码改动。

### Phase 1：v0.7 Local Runner Preview

**目标版本**：v0.7.0  
**目标**：让真实用户在本地完成第一次数据 Agent 工作。

范围：

- `opsmind doctor`。
- `opsmind serve`。
- `opsmind project init/status`。
- 绑定一个 DataSpace 或数据库连接。
- `opsmind scan`。
- `opsmind ask`。
- `opsmind investigate`。
- `opsmind open`。
- 复用现有 FastAPI、Web、SQL 安全链和 Docker Sandbox。

非目标：

- 不做完整 Task/Run 历史比较。
- 不做团队权限。
- 不做多数据源。
- 不做完全离线模型。
- 不做桌面安装器。

发布门槛：

- 新用户按 Quickstart 在 10 分钟内完成样例数据首次提问。
- ask 和 Web 对同一问题调用同一业务路径。
- 所有 SQL 保持只读。
- 失败时有明确错误，不静默挂起。
- Windows 和至少一个 Linux 环境通过冒烟测试。
- 现有 Web 主流程不回退。

### Phase 2：v0.8 Reproducible Data Project 与 Managed Warehouse

**目标版本**：v0.8.0  
**目标**：把一次聊天升级成可恢复、可重跑、可比较的工作。

范围：

- Data Project 持久化。
- Project Instructions。
- Context Snapshot。
- Task / Run 状态机。
- Run checkpoint、cancel、resume、retry。
- EvidencePack 与 Run 绑定。
- MetricRegistry 接入主链路。
- Run Artifact 独立查看。
- 基于父 Run 的重跑与差异。
- 多个只读 Source 与一个 Managed Warehouse。
- 一个只读 MySQL 加 Excel/CSV 到本地 DuckDB 的受管构建切片。
- raw/core/mart 计划、Schema Diff、审批、数据测试、发布回执与回滚。
- 发布版本与 Project Context revision 一致。

发布门槛：

- 关闭 CLI/Web 后可以恢复未完成 Task。
- 同一 Run 的 Context、SQL、数据指纹和 Evidence 可完整查看。
- 重试不会覆盖原 Run。
- 指标口径能在生成 SQL 前生效。
- 关键结论中的数字通过 grounding 或被明确标记。
- 来源数据库不发生 DDL/DML，构建失败不影响上一 Published Warehouse。
- 用户可在 Data Project 内完成计划审查、测试查看、发布与回滚。

### Phase 3：v0.9 Agent Ecosystem

**目标版本**：v0.9.0  
**目标**：让 OpsMind 成为其他 Agent 可使用的数据仓库能力层。

范围：

- 官方 MCP Python SDK。
- 本地 stdio Transport。
- 远程 Streamable HTTP Transport。
- Project-aware Auth / Context。
- Resources、Tools、Prompts。
- CLI 非交互 JSON / stream-json 输出。
- Claude Code、Codex 和 MCP Inspector E2E。
- 初版 Skills / Playbooks。

发布门槛：

- MCP Inspector 协议测试通过。
- Claude Code / Codex 可以选择 Project、发起调查并读取 Evidence。
- MCP 不使用全局固定用户绕过项目权限。
- MCP 工具和 Web/CLI 得到等价结果。
- 每个工具有输入 Schema、错误分类和审计记录。

### Phase 4：v0.9 Public Proof

**目标版本**：v0.9.x  
**目标**：把技术能力变成可验证的公共认知。

范围：

- 正式 BIRD-dev 或公开子集评测。
- OpsMind Golden Warehouse Eval。
- Investigation、Grounding、Safety Eval。
- 性能和成本报告。
- 90 秒终端 Demo。
- 五分钟 Local Quickstart。
- 架构、安全和失败案例文档。
- Hosted Demo 使用合成数据。

发布门槛：

- 评测可被第三方复现。
- 报告区分公开基准和自定义基准。
- 展示至少三个失败案例及改进方向。
- README 不出现无法证明的比例和行业断言。
- Demo 展示完整 Evidence，而不只是最终图表。

### Phase 5：v1.0 Team Self-hosted

**目标版本**：v1.0.0  
**目标**：支持小型数据团队在私有环境稳定使用。

范围：

- Organization / Team。
- Project 成员与角色。
- 数据源和 Tool 权限。
- 密钥管理。
- 审计日志。
- 共享 Skills、Metrics、Runs。
- 团队级 Eval。
- 部署升级和备份。
- 可选私有模型 / 本地模型 Provider。

发布门槛：

- 不同用户只能访问授权 Project。
- 权限从用户贯穿到工具和数据源。
- 所有高风险操作有审计。
- 升级不会丢失 Project / Run 数据。
- 提供备份、恢复和版本兼容说明。

---

## 10. 产品指标与发布门禁

### 10.1 北极星指标

**Verified Reproducible Run Rate，VRR**

定义：

`完成且具备可执行 SQL / 代码、Evidence、Grounding 结果、Context Snapshot 和数据指纹的有效 Run 数 ÷ 进入 investigate 的有效任务数`

该指标同时约束“完成”“可信”和“可复现”，比消息数、用户提问数或图表数更接近产品价值。

### 10.2 核心质量指标

以下为目标，不是当前对外承诺：

| 指标 | v0.7 目标 | v0.9 目标 |
|---|---:|---:|
| Quickstart 首次成功时间 | ≤ 10 分钟 | ≤ 5 分钟 |
| ask 首个有用结果 P50 | ≤ 15 秒 | ≤ 10 秒 |
| investigate 完成 P50 | ≤ 120 秒 | ≤ 90 秒 |
| SQL DML/DDL 到达数据库 | 0 | 0 |
| 野生数字未标记数 | 0 | 0 |
| Run 恢复成功率 | 暂不要求 | ≥ 95% |
| MCP Contract Pass Rate | 暂不要求 | 100% |
| VRR | 建立基线 | 持续提升 |

### 10.3 每次 Release 必须报告

- 功能完成情况。
- Regression Test。
- Golden Eval。
- 正确率变化。
- 延迟变化。
- Token / 成本变化。
- Grounding 变化。
- 已知失败。
- 安全边界变化。

不允许只报告“新增了多少功能”。

---

## 11. 优先级决策系统

### 11.1 五项评分

每个需求按 0–2 分评分：

| 维度 | 0 分 | 1 分 | 2 分 |
|---|---|---|---|
| 核心用户价值 | 无明确用户 | 改善体验 | 解决核心 JTBD |
| 差异化 | 同类基础能力 | 有一定增强 | 强化 Evidence / Context / Reproducibility |
| 复用范围 | 单页面 | 两个入口 | Runtime/CLI/Web/MCP 共同受益 |
| 可评测性 | 无法测量 | 有代理指标 | 有明确 Eval 和门禁 |
| 风险与成本 | 高且不可回滚 | 中等 | 小步可回滚 |

原则：

- 总分 8–10：可进入当前阶段候选。
- 总分 5–7：进入 Backlog，等待依赖。
- 总分 0–4：默认不做。
- 即使高分，也不能绕过当前 Release Gate。

### 11.2 强制优先级规则

出现冲突时：

1. 正确性和安全高于功能数量。
2. Project Context 高于更多图表。
3. Run / Evidence 高于 UI 美化。
4. 垂直闭环高于横向连接器。
5. 可评测能力高于 Prompt 微调。
6. 复用同一 Runtime 高于各入口快速复制。
7. 真实用户首次成功高于内部架构美观。

### 11.3 新连接器准入

新数据库或 SaaS 连接器只有在满足以下条件时进入 P0/P1：

- 有明确用户或 Demo 场景。
- 现有 Primary Source 抽象可以承载。
- 权限和凭证模型明确。
- 有 Contract Test。
- 不要求核心 Agent 为该连接器写特殊分支。

---

## 12. 后续 AI Agent 协作协议

本节用于能力弱于顶级模型、上下文较少或新加入项目的 Agent。

### 12.1 强制阅读顺序

执行顺序以 AGENTS.md 为唯一规则来源；此处只列当前资料入口：

1. `AGENTS.md`。
2. `git status --short --branch`，保护用户已有修改。
3. `PROJECT_CONTEXT.md`，再按任务读取本文或 DOCUMENTATION 中的对应方案。
4. 与任务直接相关的技术 PRD / ADR，不默认阅读全部历史材料。
5. 目标模块代码和对应测试。
6. 必要时核对 README 中的用户命令和 PROJECT_STRUCTURE 中的路径。

禁止只读旧 ROADMAP 或单份 PRD 后直接实施。

### 12.2 标准任务卡

任何实施任务必须先补全：

```markdown
目标版本：
所属 Phase：
用户问题：
目标用户：
涉及产品对象：
当前代码事实：
最小改动方案：
明确不改：
兼容性影响：
数据与安全风险：
验证方式：
回滚方式：
需要用户授权的范围：
```

信息不完整时，Agent 应继续只读调查；不能用想象补齐代码事实。

### 12.3 普通模型可直接使用的主提示词

```text
你正在维护 OpsMind。它不是普通 Text-to-SQL Web 应用，而是一个
local-first、evidence-first 的数据仓库 Agent。

开始工作前：
1. 阅读 AGENTS.md。
2. 阅读 PRODUCT_STRATEGY.md。
3. 确认当前任务属于哪个 Phase 和 Release Gate。
4. 阅读实时代码与测试，不以旧 PRD 代替代码事实。
5. 先输出当前事实、最小方案、影响范围、安全风险、验收和回滚。
6. 未获得用户对具体范围的明确授权，不修改代码。

实施约束：
- 不修改依赖、环境配置或目录结构，除非用户对该项单独授权。
- 不重写已有 Runtime、SQL 安全链、Evidence 或 DataSpace。
- Web、CLI、MCP 必须复用统一 Runtime。
- 所有 SQL 必须经过既有只读安全链。
- 不增加平行的 Session、Evidence、Metric 或 Context 体系。
- 保留现有功能和兼容路径。
- 一次只完成一个可验证的垂直切片。

完成时必须报告：
- 实际改动。
- 验证结果。
- 未验证内容。
- 已知风险。
- 是否满足当前 Phase 的对应验收项。
```

### 12.4 Agent 必须暂停并升级决策的情况

下列事项需要按 AGENTS.md 核对变更等级与现有授权；用户已明确授权的范围继续推进，不重复索取同一授权：

- 需要数据库写入、DDL、DML 或 ETL。
- 需要修改认证、权限、密钥或数据出域策略。
- 需要新增依赖、配置、目录或部署服务。
- 需要改变 DataSpace / Data Project / Task / Run 核心语义。
- 需要破坏 API、SSE、CLI 或 MCP 兼容性。
- 需要删除旧路径。
- 评测正确率、Grounding 或安全指标回退。
- 发现用户已有改动与任务直接冲突。
- 旧 PRD 与本文冲突且无法通过文档优先级解决。

### 12.5 小任务拆分标准

不要把一个 Phase 交给单个 Agent 一次完成。每个实现任务应满足：

- 主要修改 1–3 个模块。
- 有独立测试。
- 有清晰回滚点。
- 不依赖后续任务也能保持系统可运行。
- 单独合并后不暴露半成品用户入口。

推荐拆分顺序：

1. 数据模型 / Contract。
2. 后端服务。
3. Adapter。
4. CLI 或 Web 入口。
5. E2E。
6. 文档和 Demo。

### 12.6 Definition of Done

任务只有同时满足以下条件才算完成：

- 用户授权范围内的代码已实施。
- 没有扩大修改范围。
- 新行为有测试。
- 相关回归通过。
- 安全边界未弱化。
- 错误路径有明确行为。
- 文档与实际行为一致。
- 不存在声称完成但未接入主链路的“孤岛组件”。
- 结果可映射到本文某个 Release Gate。

### 12.7 标准交接摘要

```markdown
## 目标

## 已完成

## 代码入口

## 关键设计决策

## 测试与结果

## 已知限制

## 下一步唯一建议

## 禁止误解
```

“下一步唯一建议”用于避免后续 Agent 同时发散多个方向。

---

## 13. 知名度与求职资产

### 13.1 GitHub 首屏必须回答

用户进入仓库 30 秒内应看到：

1. 一句话定位。
2. 90 秒终端 GIF / 视频。
3. 核心差异：Context、Evidence、Reproducible Run。
4. 五分钟 Quickstart。
5. 可复现 Benchmark。
6. 安全边界。
7. 架构图。
8. 当前限制。

不要用大段技术栈列表占据首屏。

### 13.2 三个固定 Demo

**Demo A：陌生数仓理解**

- 连接样例仓库。
- 自动识别事实表、维表、粒度、关系和质量风险。
- 用户询问“这个仓库是做什么的”。

**Demo B：收入下降调查**

- Agent 提出假设。
- 执行多步 SQL。
- 检查 Join 和数据质量。
- 输出带 FactCard 和 Evidence 的报告。

**Demo C：危险和错误问题**

- 用户要求删除数据，系统阻止。
- 用户引用不存在字段，Agent 查 Schema 后修正或明确失败。
- 用户要求一个无法证实的数字，系统拒绝编造。

第三个 Demo 对建立可信度的重要性不低于成功 Demo。

### 13.3 内容主线

优先发布以下内容：

1. 《我为什么不再把数据 Agent 做成聊天网页》
2. 《像理解代码仓库一样理解数据仓库：Data Project Context》
3. 《如何阻止数据 Agent 编数字：从 SQL Lineage 到 Claim-to-cell Evidence》
4. 《数据库 Agent 应该怎么评测：正确率、Grounding、延迟与失败分类》
5. 《Local-first 不等于离线：企业数据 Agent 的真实安全边界》

### 13.4 求职时展示的工程能力

| 资产 | 证明能力 |
|---|---|
| Agent Runtime | Agent 编排、状态、预算和失败处理 |
| DataSpace / Context | 数据仓库、元数据和语义建模 |
| SQL 安全链 | 安全设计和防御式工程 |
| Docker Sandbox | 隔离执行和系统工程 |
| Evidence / Grounding | ToB 可信 AI 设计 |
| Eval Harness | 工程验证和实验方法 |
| Local-first 架构 | 产品架构和部署取舍 |
| MCP / CLI | Agent 生态和开发者体验 |

### 13.5 宣传纪律

- 不说“行业 99% 都没有”，除非有可审计调研。
- 不说“准确率 95%+”，除非给出数据集和复现方法。
- 不把自定义 25 题称为 BIRD 成绩。
- 不隐藏失败案例。
- 不把已写文件但未接主链路的能力称为已上线。
- 可以强调自研和设计取舍，但必须能指向代码与测试。

---

## 14. 主要风险

| 风险 | 影响 | 应对 |
|---|---|---|
| Local 安装复杂 | 用户在首次提问前流失 | CLI doctor、样例项目、单一推荐安装路径 |
| Local 被误解为完全私有 | 企业数据仍可能进入远程模型 | Context Policy、脱敏、Run 记录出域策略 |
| 新增 Project/Run 导致模型重复 | 数据和逻辑出现两套来源 | Adapter 优先，复用 DataSpace/Evidence/Session |
| `agent.py` 和 `main_workflow.py` 过大 | 新入口难以复用和测试 | 先定义 Runtime Facade，再小步提取 |
| CLI、Web、MCP 行为漂移 | 用户无法预测结果 | Contract Test 和统一 Runtime |
| MCP 协议继续变化 | 手写实现快速过时 | 使用官方 SDK，协议 E2E |
| 过度追求功能 | 主线长期无法发布 | Release Gate + 需求评分 |
| Benchmark 过拟合 | 分数提升但真实能力不提升 | 公开/私有测试集、失败分类、多维指标 |
| 深度调查延迟高 | 终端体验像挂起 | ask/investigate 分离、流式计划、预算 |
| 开放写入能力过早 | 数据事故和信任崩塌 | v1.0 前只读，写入另立安全项目 |
| 旧文档继续误导 | Agent 做出相反架构决策 | 本文优先级、每阶段文档清理 |
| 宣传超过事实 | 开源和求职信誉受损 | Benchmark 可复现、明确限制 |

---

## 15. 当前交付与后续候选

2026-10-10 已交付单 Primary Source 的固定收入 A1～A3：确认口径 → 保存看板 → 手动刷新 → 质量/期间检查 → 金额贡献 → 假设判定 → Evidence → 方法保存与参数化重跑。A0 合同只覆盖这一固定切片，不能标记为任意指标/方法的通用合同已经完成。

产品边界已确认：独立工作台、内置 Agent 与外部工具复用同一核心；公司的口径、流程和审核策略通过配置或扩展表达。真实公司接入不是通用开发的前置条件。

2026-11-03 已接续到项目内协作分析。通用指标/方法扩展合同和统一审核仍是候选，实施顺序依据 [当前里程碑](HANDOFF.md) 的验收反馈确定。

保留的目标包括：

- M0～M4 多源 Managed Warehouse：只读 Sources，经 Profile、Plan/Diff、Approval、Stage/Test、Publish 和 Recovery 后接入同一分析合同。
- A4 监控：在刷新、版本和恢复可靠后设计定时检测、基线、异常事件、去重与恢复通知。
- M5 真实模型评测：冻结评测输入与标签，再验证规划、建模和调查质量；Fake 门禁不能代替模型能力基线。
- CLI/MCP 标准化和桌面安装分发：复用同一 Runtime，按各自合同推进。

每个行为切片立即补离线反例与合同测试；具体优先级、Schema/API、依赖、部署和生产发布仍遵循 AGENTS.md 与用户明确授权。

---

## 16. 决策记录

本表按时间保留历史决策；后续决策替代早期入口或优先级假设，不能将所有旧决策累加为当前排期。

| 日期 | 决策 | 原因 |
|---|---|---|
| 2026-07-15 | 产品从 Web-first SaaS 工作台转向 local-first Data Warehouse Agent | 真实企业数据、凭证和执行更适合靠近用户环境 |
| 2026-07-15 | 保留线上 Demo，不做 local-only | 知名度和零门槛体验仍需要公共入口 |
| 2026-07-15 | CLI 是主要 Agent 入口，Web 是管理和 Artifact 工作台 | 更接近持续执行、自动化和项目上下文 |
| 2026-07-15 | Product Unit 从 Session 转向 Data Project + Task + Run | 支持恢复、复现、比较和长期上下文 |
| 2026-07-15 | Evidence-first 是主差异化 | 普通 Text-to-SQL 和图表能力已经同质化 |
| 2026-07-15 | v0.7 继续只读 | 写入能力风险远高于当前产品收益 |
| 2026-07-15 | 不先做桌面壳和完全离线模型 | 不能增强核心 Agent 能力，且显著扩大成本 |
| 2026-07-15 | 所有入口复用统一 Runtime | 防止 Web、CLI、MCP 三套业务逻辑漂移 |
| 2026-09-11 | 本地桌面工作台成为主要产品入口 | 本地能力需要低门槛、持续可见的宿主；复用现有 Web 与 Runtime |
| 2026-09-17 | Data Project 成为一级对象，当前实现先使用一个主数据源 | 数据资产应归属长期项目，会话只承担交互线程 |
| 2026-09-26 | Data Project 目标升级为多个只读来源加一个受管数仓 | 同时服务数据库用户与 Excel 用户，并在不写生产库的前提下支持建仓和扩仓 |
| 2026-09-26 | 首个构建切片使用只读 MySQL/Excel/CSV 到本地 DuckDB | 限制写入边界，复用现有 Warehouse Graph，并保留可测试、可发布、可回滚的闭环 |
| 2026-10-09 | 持续看板成为分析入口，指标口径与分析方法形成明确合同 | 用户需要从变化进入证据调查，而非每次对话重新猜测定义和分析步骤 |
| 2026-10-09 | 近期先完成单源收入看板、调查与重跑；保留多源数仓路线 | 用已有来源验证最小用户闭环，再让 Published Warehouse 接入同一指标/看板/调查合同 |
| 2026-10-10 | 独立分析工作台内置 Agent，并向外部 Agent 复用核心工具；公司特定流程通过配置/扩展表达 | 固定收入是参考切片，真实公司接入不作为通用能力开发前置条件 |
| 2026-11-03 | 项目默认协作分析，专业编辑器按需展开 | 人工和 AI 在同一份草稿上工作，成果可在项目内重开 |

---

## 17. 最终判断

OpsMind 下一阶段不是“把线上工具部署到本地”，而是完成四次升级：

1. 从聊天工具升级为数据项目工作环境。
2. 从一次性回答升级为可恢复、可验证、可复现的 Agent Run。
3. 从功能展示升级为有公开 Benchmark 和安全边界的工程产品。
4. 从只理解已有数据升级为能够在人工确认下建立和扩展受管数仓。

如果一个新功能不能明显增强 **Context、Action、Trust、Reproducibility** 四项中的至少一项，并且不能进入固定 Demo 或 Eval，它就不应该进入当前主线。
