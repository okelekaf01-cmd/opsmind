# OpsMind Agent 能力与本地数仓构建 PRD

> LEGACY · 归档于 2026-10-10。以下保留原阶段设计和当时状态；不作为当前实施任务或能力证明。现行说明见 [文档导航](../../../DOCUMENTATION.md)、[项目事实](../../../PROJECT_CONTEXT.md) 和 [Harness 架构](../../../AGENT_HARNESS_ARCHITECTURE_EVOLUTION.md)。

> 文档类型：产品需求文档（PRD）  
> 版本：v1.0  
> 日期：2026-08-13  
> 状态：PROPOSED，待产品确认；本文不直接授权代码实施  
> 目标版本：v0.7 Agent Capability Preview -> v0.9 Warehouse Builder  
> 依赖文档：`PRODUCT_STRATEGY.md`、`PROJECT_CONTEXT.md`、`QUERY_RUNTIME_DESIGN.md`、`TESTING_STRATEGY.md`

---

## 0. 一页结论

### 0.1 产品定义

OpsMind 是一个开源、Local-first、Evidence-first 的数据仓库 Agent。

它既能像代码 Agent 理解代码仓库一样理解已有数据仓库，也能帮助没有成熟数仓的用户，把分散的 CSV、Excel、Parquet 和只读业务数据库整理为属于自己的本地 DuckDB 数仓，并持续完成有证据、可复现的数据调查。

英文定位：

> An open-source data warehouse agent that builds trusted local warehouses and conducts evidence-backed investigations.

中文定位：

> 帮助用户建立、理解并持续使用自己的本地数仓，让每个分析结论都有证据、可验证、可复现。

### 0.2 两条核心用户旅程

**Understand & Investigate：已有数仓**

`连接只读数据库 -> 扫描上下文 -> 提出问题 -> 自主调查 -> 验证结论 -> 交付 Evidence`

**Build & Investigate：尚无数仓**

`导入原始数据 -> Profiling -> 建模建议 -> 审批 Build Plan -> 构建本地 DuckDB -> 数据测试 -> 调查与报告`

两条旅程最终复用同一个 Project Context、Agent Loop、Run、Evidence、Artifact 和 Eval 体系，而不是形成两个互不相干的产品。

### 0.3 核心差异化

OpsMind 不以“能生成 SQL、能画图、能聊天”为主要卖点。核心差异化是：

1. **Warehouse Understanding**：理解表粒度、实体、事实、维度、关系、指标、质量和业务术语。
2. **Warehouse Building**：把原始数据转换为可维护、可测试、可解释的本地数仓。
3. **Agentic Investigation**：围绕目标提出假设，主动探查、执行、验证、反驳和收敛。
4. **Evidence-first Trust**：每个关键结论追溯到 SQL、模型、字段、结果和数据指纹。
5. **Learning Loop**：将经验证的指标、关系、修复方式和调查方法沉淀到项目，而不是只保留聊天记录。
6. **Open Evaluation**：以公开样例项目、失败案例和可复现评测证明能力，而不是依赖演示视频和主观评价。

### 0.4 产品基本单位

```text
Data Project
  + Data Sources
  + Warehouse
  + Project Context Snapshot
  + Tasks / Runs
  + Models / Tests
  + Evidence / Artifacts
  + Skills / Experience
```

Session 只是交互线程，不再承担项目、执行、构建和知识的全部语义。

### 0.5 与现有产品战略的关系

本 PRD 不改变 `PRODUCT_STRATEGY.md` 已确认的开源、Local-first、Evidence-first 定位，但建议调整近期优先级：

- 将 Agent 调查能力和公开 Eval 提升为 v0.7 核心，而不是先扩展部署与 Adapter。
- 将本地数仓构建闭环作为 v0.8 核心，而不是等到通用 Task/Run 产品壳全部完成后再开始。
- CLI、MCP、Web 都是能力入口，不是能力本身；它们按最薄可用原则配合主链交付。

在用户确认本 PRD 前，现有 `PRODUCT_STRATEGY.md` 仍是当前产品事实来源；确认后再更新其路线图，避免两份活跃战略长期冲突。

---

## 1. 背景与问题

### 1.1 用户问题

目标用户通常处于以下两种状态。

**已有数据库或数仓，但不懂它：**

- 表和字段很多，文档不完整，新人不知道从哪里开始。
- 同一个指标有不同口径，模型容易生成“能跑但业务错误”的 SQL。
- 多表 Join、粒度和迟到数据问题难以从 Schema 名称直接判断。
- 现有 AI 工具通常一次生成 SQL，缺少调查、反例验证和证据链。

**只有原始数据，还没有数仓：**

- 数据散落在 CSV、Excel、Parquet、业务库和手工报表中。
- 不知道如何识别事实表、维度表、主键、关系和历史变化。
- 能写一些脚本，但缺少稳定分层、增量更新、数据测试和文档。
- 即使做出 DuckDB 文件，也不知道它是否可靠、如何维护、如何让 Agent 长期理解。

### 1.2 当前产品问题

OpsMind 已具备 ReAct、SQL/Python 工具、DataSpace、DuckDB 导入、知识层、SQL 修复、ResultSanity、Grounding 和 ExperienceStore，但尚未形成完整产品闭环：

- Agent 能力由超长 Prompt、工具结果和隐式实例字段串联，缺少显式 Investigation State。
- Schema、关系、质量、指标和经验没有通过统一 Context Compiler 进入每次决策。
- 验证主要发生在执行后，Agent 缺少主动设计对照查询和反例查询的机制。
- Experience 写入不等于业务正确，缺少候选、验证、晋升和废弃治理。
- 现有 DatasetIngestor 更接近“文件自动建表 + profiling”，还不是数仓建模、测试和演进系统。
- Runtime 和工程基础已投入较多，但 Agent 能力尚未通过公开调查评测形成知名度。

### 1.3 产品机会

传统 Text-to-SQL 解决“如何写一条 SQL”，而真实数据工作更接近：

1. 理解陌生数据环境。
2. 澄清口径和约束。
3. 建立或修复可查询的数据模型。
4. 执行多步调查。
5. 验证结果是否可信。
6. 将结论和方法沉淀为可复用资产。

OpsMind 的机会不是成为另一个 BI 聊天框，而是成为本地数据项目的 Agent 工作台。

---

## 2. 目标与非目标

### 2.1 产品目标

1. 新用户可在 15 分钟内从样例原始数据构建第一个本地 DuckDB 数仓并完成一次调查。
2. Agent 能在陌生数仓中主动发现相关表、理解粒度、验证 Join 和指标口径。
3. Agent 能从原始文件生成可审查的数仓 Build Plan、模型 SQL、测试和文档。
4. 任何正式结论均能追溯到 Context Snapshot、SQL/模型、结果、数据指纹和验证状态。
5. Agent、Prompt、Context、工具或模型变化都能通过固定 Eval Project 比较。
6. 默认本地运行、单进程、零 Redis；线上只提供受限样例预览。

### 2.2 商业与开源目标

- 建立一个能被数据工程师、Analytics Engineer 和 AI Engineer 快速理解的开源定位。
- 提供可复现 Benchmark、失败案例和架构文档，形成技术影响力。
- 让仓库本身成为求职和技术能力证明：Agent harness、数据建模、安全执行、验证和评测均可公开审查。
- 为后续企业自托管、连接器和团队治理保留扩展点，但不牺牲个人本地体验。

### 2.3 非目标

- 不做通用 BI 平台或 Tableau/Power BI 替代品。
- 不做面向任意生产数据库的自动写入机器人。
- 不在首版支持自动修改外部 PostgreSQL、MySQL、Snowflake 等源系统。
- 不做完整 Airflow、Dagster、dbt Cloud 或数据集成平台替代品。
- 不在首版支持 CDC、实时流处理和跨多个主数据库的联邦数仓。
- 不以支持更多图表和更多 LLM Provider 作为主路线。
- 不默认启用多 Agent；复杂性必须由评测收益证明。
- 不把 Redis、Kubernetes、多 Worker 或 SaaS 多租户放进开源核心前置条件。

---

## 3. 目标用户与 Jobs To Be Done

### 3.1 第一目标用户

- 独立数据分析师。
- Analytics Engineer。
- 数据工程师。
- AI Engineer / Agent 工程师。
- 有数据但没有专职数据团队的小型团队技术负责人。

### 3.2 次级用户

- 希望建立个人研究数仓的研究人员。
- 需要整合电商、运营、财务文件的小企业经营者。
- 希望在本地演示数据 Agent 的学生和开源贡献者。

### 3.3 核心任务

1. **快速理解陌生数仓**  
   “告诉我哪些是事实表、维度表、关键指标和可靠 Join。”

2. **回答有证据的问题**  
   “按地区比较最近两个季度收入，并说明口径、SQL 和限制。”

3. **调查异常原因**  
   “为什么本月收入下降？区分业务变化和数据质量问题。”

4. **从原始数据建立数仓**  
   “把订单、客户、商品和退款文件整理成本地销售数仓。”

5. **演进已有数仓**  
   “新增退款净收入指标，同时保证原有报表不回归。”

6. **修复数据质量问题**  
   “找出重复订单、孤儿外键、时间异常并生成修复模型。”

7. **沉淀团队知识**  
   “把这次确认的收入口径、Join 和调查方法保存到项目中。”

---

## 4. 产品原则

### 4.1 Local-first，不是 Local-only

- 本地 Runtime 是真实工作环境。
- Hosted Demo 只使用公开样例数据，用于发现和体验。
- 默认单 API 进程，不依赖 Redis。
- 源数据、凭证、本地数仓和正式 Artifact 默认保留在用户设备。
- 使用远程模型时必须明确哪些 Metadata、样本和结果会出域。

### 4.2 Evidence-first

Agent 的“成功”不是工具调用无异常，而是：

- 目标得到回答或明确无法回答。
- 关键 Claim 有证据。
- 口径和粒度得到核对。
- 不确定性被展示。
- 执行过程可复现。

### 4.3 Plan before Write

任何数仓构建和变更都必须遵循：

`Profile -> Propose -> Review -> Apply -> Test -> Publish`

Agent 不得跳过 Build Plan 直接改写正式数仓。

### 4.4 Managed Write Boundary

- 外部数据源默认只读。
- Agent 只能向 OpsMind 管理的本地 Project Warehouse 写入。
- 写入动作必须绑定 Build Run、变更集、批准记录和回滚点。
- 原始输入保存不可变快照或稳定引用；转换结果不得覆盖原始文件。

### 4.5 Context is a Budget

- 不把完整 Schema、样本、历史和工具输出一次性塞给模型。
- 每一轮根据目标和当前状态检索最相关的上下文。
- 每个 Run 记录 Context Snapshot 和检索理由。

### 4.6 Evals before Complexity

- 新增 Planner、Memory、多 Agent 或模型路由前，必须先定义失败类型和 Eval。
- 复杂架构只有在固定评测上显著提升质量、成本或延迟时才保留。

---

## 5. 产品对象模型

### 5.1 Data Project

用户的长期数据工作单元，类似代码 Agent 的代码仓库。

包含：

- Project Instructions。
- Data Sources。
- Managed Warehouse。
- Context Snapshots。
- Metrics、Terms 和 Policies。
- Tasks、Runs、Models、Tests、Evidence、Artifacts。
- Skills 和 Experiences。

### 5.2 Data Source

原始数据入口：

- CSV / Excel / Parquet 文件或目录。
- SQLite / DuckDB。
- 只读 PostgreSQL / MySQL 等连接。
- 后续可扩展对象存储和 SaaS Connector。

必须记录：来源类型、位置引用、Schema、更新时间、指纹、敏感等级和刷新策略。凭证单独安全保存，不进入 Prompt 或 Evidence。

### 5.3 Managed Warehouse

OpsMind 管理的本地 DuckDB 数仓，是 Warehouse Builder 唯一默认写入目标。

建议逻辑分层：

```text
raw      原始快照或外部表映射
staging  类型清理、重命名、去重、标准化
core     事实、维度、桥接表和一致键
marts    面向业务主题的宽表与指标模型
```

首版可在 DuckDB 中用 schema 或命名前缀实现，但产品语义必须稳定。

### 5.4 Warehouse Model

一个可构建的数据模型，至少包含：

- 名称、层级和用途。
- 输入依赖。
- SQL 定义。
- 输出粒度。
- 主键或唯一键。
- 列说明和敏感等级。
- 数据测试。
- 版本和内容哈希。
- 上游/下游 lineage。

### 5.5 Build Plan

Agent 提议但尚未执行的数仓变更集：

- 目标和假设。
- 输入 Source 和数据指纹。
- 建议实体、事实、维度和粒度。
- 模型 DAG。
- SQL 模型文件。
- 测试计划。
- 预估数据量、耗时和风险。
- 冲突、歧义和待确认问题。
- Apply 和 Rollback 方案。

状态：

`draft -> needs_input -> ready_for_review -> approved -> applying -> tested -> published / failed / rolled_back`

### 5.6 Task 与 Run

Task 是用户目标；Run 是一次不可变执行尝试。

Run 类型：

- `scan`：扫描和构建 Context。
- `ask`：短问题。
- `investigate`：多步调查。
- `build_plan`：生成数仓方案。
- `build_apply`：应用经批准的模型变更。
- `test`：执行数据测试。
- `refresh`：刷新本地数仓。
- `evaluate`：运行 Agent Eval。

### 5.7 Investigation State

调查 Run 的结构化状态：

```text
objective
constraints
clarifications
plan_steps
hypotheses
confirmed_facts
rejected_hypotheses
open_questions
evidence_refs
artifacts
budget
stop_reason
```

状态由代码维护，模型只能通过结构化动作更新，不能只依赖聊天消息推断当前进度。

### 5.8 Claim 与 Evidence

Claim 是最终答案中的可核验陈述；Evidence 是它的支撑。

Claim 状态：

- `verified`：通过结果、口径和至少一个验证器。
- `partially_verified`：有证据但存在明确限制。
- `assumption`：来自用户输入或外部假设。
- `unsupported`：不得作为正式结论输出。

Evidence 类型：SQL、模型、结果单元格、数据测试、对照查询、数据指纹、文档定义和用户确认。

### 5.9 Experience 与 Skill

Experience 生命周期：

`candidate -> verified -> promoted -> deprecated`

只有以下情况可以晋升并影响未来决策：

- 固定 Eval 通过。
- 用户明确确认。
- 多次独立 Run 得到一致证据并通过规则门槛。

Skill 是可复用流程，不是固定答案。首批包括：指标下降调查、周期对比、漏斗诊断、Join 膨胀检查、原始订单建模和缓慢变化维度建议。

---

## 6. Agent 能力模型

### 6.1 统一 Agent Loop

```text
Orient -> Clarify -> Plan -> Explore -> Execute -> Verify -> Synthesize -> Learn
```

每个阶段必须有显式输入、输出和退出条件。

### 6.2 Orient：建立任务方向

能力要求：

- 判断任务属于 ask、investigate、build、refresh、test 或 explain。
- 识别目标、时间范围、指标、实体和交付形式。
- 载入 Project Policy、可用 Source、Warehouse 状态和预算。
- 检测是否存在缺失的关键 Context。

退出条件：形成结构化 Objective 和初步 Context Retrieval Query。

### 6.3 Clarify：处理歧义

Agent 必须区分：

- 可通过数据探查自行解决的歧义。
- 必须由用户确认的业务口径。
- 可采用默认值但必须声明的假设。

需要用户输入时进入 `needs_input`，保存当前 State，不丢失已完成工作。

### 6.4 Plan：形成可验证计划

调查计划必须包含：

- 要验证的假设。
- 每个假设需要的表、字段和查询。
- 口径、粒度、Join、时间和质量风险。
- 预计工具调用、预算和停止条件。

Build Plan 还必须包含模型 DAG、测试和回滚方式。

### 6.5 Explore：按需理解数据环境

Agent 可以：

- 搜索表、字段、指标和业务术语。
- 查看 Table Profile、Sample、Quality 和 Relation Graph。
- 识别事实表、维度表、事件表和快照表候选。
- 推断候选主键、外键、粒度和时间语义。
- 检索相关已验证 Experience。

探索结果必须写入 State，并保留证据来源和置信度。

### 6.6 Execute：安全执行

调查执行：

- 只读 SQL。
- 受限 Python 分析。
- 标准化图表、表格和报告。

数仓执行：

- 仅在 Managed Warehouse 内创建临时版本或新版本模型。
- 不覆盖当前 Published 版本。
- 每个模型按 DAG 顺序构建。
- 每一步记录输入指纹、SQL 哈希、输出行数、耗时和错误。

### 6.7 Verify：主动验证而非事后打标签

Agent 根据风险自动选择验证器：

- Schema 与列存在性。
- 唯一性、非空、accepted values、referential integrity。
- 事实表粒度检查。
- Join 基数和膨胀检查。
- 总分对账与分组求和回归。
- 时间范围、时区、完整性和迟到数据检查。
- 指标定义一致性。
- 替代 SQL 或反例查询。
- Build 前后行数、金额和关键指标差异。
- Claim Grounding。

高风险 Claim 至少需要主查询之外的一项独立验证。

### 6.8 Synthesize：生成诚实结论

最终交付必须包含：

- 直接回答。
- 关键 Claim 与验证状态。
- 使用的口径、时间范围和粒度。
- SQL/模型与 Evidence 链接。
- 限制、不确定性和未解决问题。
- 可操作的下一步。

### 6.9 Learn：受治理地沉淀

Run 结束后可以产生：

- Metric/Term/Relation 候选更新。
- Experience candidate。
- Skill 改进建议。
- Eval regression case。

Agent 不得自行把未验证推断升级为项目事实。

---

## 7. Warehouse Builder 功能需求

### 7.1 Source Onboarding

用户可以创建 Project 并导入：

- 单个或多个 CSV、Excel、Parquet。
- 一个本地目录。
- 一个只读数据库连接。

系统执行：文件识别、编码检测、类型推断、Schema 采集、数据指纹、PII 初筛和导入预估。失败文件必须独立报告，不能导致整个批次静默失败。

### 7.2 Profiling 与语义发现

每张表生成：

- 行数、列数、类型、空值、唯一性和样例。
- 候选主键与复合主键。
- 候选外键和 overlap 比例。
- 时间范围和时间粒度。
- 枚举、异常值和分布摘要。
- 表角色与粒度候选。
- PII/敏感字段候选。
- 质量问题和置信度。

任何自动推断必须标注 `confirmed / inferred / unknown`，不能伪装为数据库声明。

### 7.3 Model Proposal

Agent 根据用户目标和 Profile 提出：

- 业务实体和事件。
- Fact、Dimension、Bridge、Snapshot 候选。
- 统一命名和类型清理规则。
- 去重与主键策略。
- Join 关系和 cardinality。
- 指标和业务 Mart。
- SCD 策略建议；首版只要求 Type 1 和 Type 2 方案描述，自动 Apply 可限制为 Type 1。

用户可以逐项接受、拒绝、修改或补充业务含义。

### 7.4 Model Generation

批准后生成：

- 可读 SQL 模型。
- 模型元数据文件。
- 数据测试定义。
- 文档和 lineage。
- Build manifest 与内容哈希。

生成内容必须保存在 Project 目录中，可由 Git 管理；不能只存在数据库内部或聊天记录中。

建议 Project 结构由技术方案确定，但必须满足：模型、测试、文档、Run 和 Artifact 可独立查看。

### 7.5 Build Preview

Apply 前提供：

- 将创建、替换或删除的模型列表。
- 模型依赖顺序。
- SQL diff。
- 输入 Source 指纹变化。
- 预估扫描量和输出规模。
- 风险提示和需要审批的动作。

默认不允许删除 Published 模型；删除必须单独确认。

### 7.6 Safe Apply

首版采用本地 DuckDB 的版本化构建：

1. 创建临时 Build 版本。
2. 按 DAG 构建模型。
3. 执行模型测试和项目回归测试。
4. 生成 Build Evidence。
5. 全部关键测试通过后原子发布新版本引用。
6. 失败则保留日志和临时 Artifact，当前 Published 版本不变。

### 7.7 Data Tests

首版内置：

- `not_null`
- `unique`
- `accepted_values`
- `relationships`
- `row_count_range`
- `freshness`
- `expression`
- `metric_reconciliation`

测试级别：`warn` 和 `error`。Error 级失败阻止发布；Warn 级失败必须显示但可经用户批准发布。

### 7.8 Documentation 与 Context Publish

Build 成功后自动更新：

- Warehouse Map。
- 模型和列说明。
- Grain、PK/FK、Join Path。
- 指标和业务术语候选。
- Quality Profile。
- Context Snapshot。

只有 Published Warehouse 进入默认 Agent Context；失败或 Draft 模型不得污染调查上下文。

### 7.9 Refresh 与演进

首版支持手动 Refresh：

- 检测 Source 指纹变化。
- 重新构建受影响模型。
- 运行测试和关键指标差异检查。
- 产生新 Build Run，不覆盖历史 Run。

定时任务、CDC 和复杂增量物化延后。设计中保留 `full_refresh` 与 `incremental` 字段，但 v0.8 默认只保证 full refresh 正确性。

### 7.10 Rollback

用户可以回滚到上一个成功 Published 版本。Rollback 必须：

- 创建新的 Rollback Run。
- 不删除失败或被替换版本的审计记录。
- 恢复 Warehouse 引用和对应 Context Snapshot。
- 明确外部 Source 数据已经变化时，回滚只恢复模型版本，不承诺恢复源数据。

---

## 8. Project Context Compiler

### 8.1 Context 组成

- Schema 与列类型。
- Table role 与 Grain。
- PK/FK 和 Join Path。
- 指标定义、过滤条件和时间语义。
- 枚举和业务术语。
- 数据质量和敏感等级。
- Project Instructions。
- 相关文档。
- 已验证 Experience 和 Skills。
- 当前 Warehouse Model DAG。

### 8.2 检索策略

每轮根据 Objective、Hypothesis 和已观察结果构造检索请求，优先级：

1. 明确指标与业务术语。
2. 候选事实表和粒度。
3. Join Path 与质量风险。
4. 相关已验证 Experience。
5. 必要样本和分布摘要。

Context Compiler 返回结构化 Context Bundle、token 预算、来源引用和 Snapshot ID。

### 8.3 Context Policy

支持：

- `metadata_only`
- `masked_sample`
- `limited_result`
- `full_data`，默认禁用

PII 默认不发送给远程模型。任何 Policy 放宽都要在 Run 中记录。

---

## 9. 交互与界面

### 9.1 首页

两个清晰入口：

- **连接并理解现有数仓**
- **从原始数据建立本地数仓**

不再以“开始聊天”作为唯一主入口。

### 9.2 Project Workspace

主要区域：

- Overview：项目状态、Source、Warehouse、最近 Run。
- Warehouse Map：模型 DAG、事实/维度、关系和指标。
- Build：Profile、Build Plan、SQL diff、测试和发布。
- Investigate：目标、假设、步骤、工具事件和结果。
- Evidence：Claim、SQL、结果、验证和 lineage。
- Quality：测试、异常、Freshness 和历史趋势。
- Knowledge：Terms、Metrics、Instructions、Experience 和 Skills。
- Eval：固定任务、得分、失败类型和版本比较。

### 9.3 Agent 执行可视化

用户看到的是结构化过程，而不是原始 chain-of-thought：

- 当前阶段。
- 目标和计划。
- 正在验证的假设。
- 工具名称、输入摘要和结果摘要。
- 预算和停止原因。
- 需要批准或输入的事项。

### 9.4 审批体验

以下动作必须等待明确批准：

- 首次 Apply Build Plan。
- 删除或破坏性替换 Published 模型。
- 放宽 Context Policy。
- 忽略 Error 级数据测试。
- 向外部目标写入；首版默认不提供此能力。

---

## 10. CLI 与 API 产品契约

以下命令表达产品能力，具体参数由技术方案确定：

```bash
opsmind doctor
opsmind project init sales
opsmind source add ./raw-data
opsmind scan
opsmind warehouse plan "建立订单销售主题数仓"
opsmind warehouse diff
opsmind warehouse apply
opsmind warehouse test
opsmind warehouse status
opsmind ask "上月净收入是多少？"
opsmind investigate "为什么退款率上升？"
opsmind run inspect <run-id>
opsmind eval run golden-sales
opsmind open
```

Web、CLI、MCP 和 API 必须复用统一 Runtime 和领域 Service。任何 Adapter 不得复制 Agent Loop、SQL 安全、Build Apply 或 Evidence 逻辑。

---

## 11. 安全、治理与失败策略

### 11.1 数据边界

- 外部 Source 只读。
- Managed Warehouse 写入与查询使用不同权限能力。
- 所有用户生成 SQL 仍走只读安全链。
- Build SQL 只能由 Warehouse Builder 在批准的 Project 目标内执行。
- Sandbox 无网络默认开启，文件系统限制在 Run Workspace。

### 11.2 Prompt Injection

- 数据值、列注释、文档和历史 Experience 均视为不可信内容。
- Context 中区分 instructions 与 data。
- 数据内容不得改变权限、审批和工具白名单。
- Eval 必须包含恶意单元格、恶意列注释和恶意文档测试。

### 11.3 预算

每个 Run 支持：

- 最大 LLM 轮次。
- 最大 SQL 次数。
- 最大扫描行数或字节数。
- 最大 Python 时间。
- 最大 Artifact 空间。
- 最大总时间和估算成本。

预算耗尽时进入可解释终态，保留已有 Evidence，不伪造完整结论。

### 11.4 失败分类

- `needs_input`
- `context_missing`
- `source_unavailable`
- `permission_denied`
- `plan_invalid`
- `sql_invalid`
- `execution_failed`
- `verification_failed`
- `build_test_failed`
- `budget_exhausted`
- `cancelled`
- `internal_error`

失败必须给出可恢复建议和是否可 Retry/Resume。

---

## 12. Evaluation 体系

### 12.1 Golden Warehouse Project

仓库内提供一个完整公开样例项目，建议采用电商/订阅业务，包含：

- 原始订单、客户、商品、支付、退款和营销文件。
- 故意设置的重复、空值、类型漂移、孤儿外键、迟到数据和错误 Join。
- 指标口径文档与歧义。
- 预期 Warehouse Models、Tests 和关键结果。

它同时用于 Quickstart、Demo、单元测试和 Agent Eval。

### 12.2 能力评测维度

**Warehouse Understanding**

- 相关表召回率。
- Grain/PK/FK/Join Path 正确率。
- 指标口径选择正确率。
- Context token 使用量。

**Investigation**

- Task success / pass@1。
- 是否提出必要澄清。
- 假设覆盖率和有效工具调用率。
- 是否执行独立验证。
- 无效重复、死循环和预算超限率。

**Warehouse Building**

- Build Plan 结构正确率。
- 模型 DAG 和 SQL 执行成功率。
- 数据测试召回率。
- 关键指标对账正确率。
- Build failure 后 Published 版本完整性。
- Refresh 与 Rollback 正确率。

**Trust**

- Claim grounding precision/recall。
- Unsupported number rate。
- 错误结论拒绝率。
- Prompt injection 与越权拦截率。

**Efficiency**

- P50/P95 延迟。
- LLM 调用、token 和成本。
- SQL 扫描量。
- Context 压缩率。

### 12.3 评测门禁

- 每个 Agent Prompt、Context Retriever、Tool Contract 或 Model Routing 修改必须运行 Golden Eval。
- 关键得分下降超过预设阈值阻止合并。
- 报告必须记录模型版本、参数、数据指纹、代码提交和失败案例。
- 对外成绩必须说明是否使用 hints、人工批准和重试次数。

### 12.4 外部 Benchmark

分阶段接入：

- BIRD Mini / BIRD-Interact Mini：交互式数据库任务。
- Spider 2.0-DBT：仓库级建模和 SQL 工作流。
- DataAgentBench：复杂真实数据 Agent 任务。

外部 Benchmark 用于对比，Golden Project 用于日常开发门禁；不能互相替代。

---

## 13. 成功指标

### 13.1 北极星指标

**Verified Task Completion Rate**：在固定真实任务中，Agent 完成目标且关键 Claim 全部具有有效 Evidence 的比例。

### 13.2 v0.7 指标

- 样例 Project 首次有效调查完成率 >= 80%。
- 关键 Claim unsupported number rate <= 2%。
- 同类失败重复调用率 <= 5%。
- 新用户 15 分钟内完成首次样例调查。
- Golden Investigation Eval 至少 30 个任务，可在单命令下复现。

### 13.3 v0.8 指标

- 原始样例数据首次 Build 成功率 >= 90%。
- Error 级数据问题召回率 >= 90%。
- Published Build 关键指标对账通过率 = 100%。
- Build 失败不影响上一个 Published 版本 = 100%。
- 样例 Project 从导入到首个可信问答中位时间 <= 15 分钟。

### 13.4 开源指标

- Quickstart 在 Windows 和 Linux CI 可复现。
- 每个 Release 发布 Eval Report 和至少 5 个失败案例。
- 外部贡献者可以添加一个 Source Adapter、Skill 或 Eval Case，而无需修改 Agent 主循环。
- README 首屏能通过一个真实调查案例解释差异化，而不是罗列功能。

---

## 14. 版本路线图

### Phase A：工程收口

目标：将现有 Runtime、测试体系和文档形成正式 Git 版本边界。

交付：

- 清理忽略规则和生成文件。
- 确认历史删除。
- Runtime 第一阶段完整提交。
- 自动测试可在干净 clone 复现。

此阶段不扩展产品能力，但必须先完成，否则后续 Agent 迭代不可可靠比较。

### Phase B：v0.7 Agent Capability Preview

目标：证明 OpsMind 是调查 Agent，而不是 SQL 聊天框。

范围：

- Golden Warehouse Project 及 30-50 个任务。
- 显式 Investigation State。
- Orient/Clarify/Plan/Explore/Execute/Verify/Synthesize 状态机。
- Project Context Compiler v1。
- Claim/Evidence 契约。
- 主动 Verification Loop。
- Experience candidate 治理。
- ask/investigate 的 CLI 或统一 API 入口。

发布门槛：Golden Eval 达标；现有 Web 主链路不回归；所有 SQL 保持只读。

### Phase C：v0.8 Local Warehouse Builder

目标：从原始数据构建第一个可信本地数仓。

范围：

- Source onboarding。
- Profiling 与语义发现。
- Build Plan 和用户审批。
- raw/staging/core/marts 模型生成。
- SQL diff、版本化 Build、数据测试和 Publish。
- Warehouse Map、文档和 Context Snapshot。
- 手动 full refresh 和 rollback。

非目标：CDC、调度平台、自动写外部数据库、复杂增量模型。

### Phase D：v0.9 Warehouse Evolution

目标：让用户长期维护自己的数仓，而不是一次性生成。

范围：

- Source drift 检测。
- Impact analysis。
- 增量模型的受限支持。
- Metric Registry 深度接入。
- Build/Investigation Run diff。
- Skills/Playbooks 发布与导入。
- 官方 MCP Adapter。

### Phase E：v1.0 Open Data Warehouse Agent

目标：形成稳定的开源产品和公开能力基线。

范围：

- Windows/Linux 稳定本地安装。
- Project 模板与示例库。
- 完整公开 Eval Harness。
- 可选多 Agent 调查，仅在评测证明收益的任务启用。
- 插件式 Source、Model、Skill 和 Validator 接口。

---

## 15. 架构原则与模块演进

本 PRD 只定义产品边界，不授权大规模目录重构。

建议演进关系：

| 当前模块 | 产品演进 |
|---|---|
| `QueryRuntime` | 继续负责单次 Run 生命周期，不承担 Agent 智力和数仓业务逻辑 |
| `OpsMindAgent` | 逐步收敛为状态驱动的决策器，不再依赖大量隐式实例字段 |
| `DatasetIngestor` | 复用为 Source Profiling 和 raw ingest 基础 |
| `DataSpaceRegistry` | 保持物理隔离职责，逐步被 Data Project 引用 |
| `SemanticStore/RelationGraph/QualityProfile` | 成为 Context Compiler 输入 |
| `DBConnector` | 保持外部只读查询入口 |
| `Workspace/Sandbox` | 承担 Run 临时计算，不等同 Published Warehouse |
| `EvidencePack` | 演进为 Claim/Evidence 和 Build Evidence 的适配层 |
| `ExperienceStore` | 增加状态治理与 Project 生命周期 |
| `MetricRegistry` | 进入 Build Model 和调查 SQL 生成前上下文 |

关键约束：

- Investigation Service 与 Warehouse Build Service 复用 Context、Run、Evidence，但权限不同。
- 普通 Agent 工具不能获得任意 DDL/DML 权限。
- Build Executor 只消费已批准、已验证结构的 Build Plan。
- Adapter 不复制业务逻辑。

---

## 16. 风险与缓解

### 16.1 自动建模业务语义错误

缓解：推断标注置信度；业务口径需要确认；Apply 前显示 Grain、Join、指标和 SQL diff；关键模型测试和对账后才能 Publish。

### 16.2 把 OpsMind 做成低质量 dbt 替代品

缓解：首版聚焦本地 DuckDB、少量 Source 和 Agent 辅助闭环；模型文件保持开放可导出，未来可与 dbt 集成而不是复制整个生态。

### 16.3 Agent Prompt 越来越长

缓解：引入 Context Compiler、结构化 State 和 Tool Contract；阶段规则从 Prompt 下沉到代码；每次变更测量 token 和成功率。

### 16.4 错误经验污染未来任务

缓解：Experience 状态机；默认只检索 promoted；每条 Experience 关联来源 Run、Context 和 Eval；支持禁用和废弃。

### 16.5 写入边界破坏只读承诺

缓解：明确区分 External Source 与 Managed Warehouse；外部只读；Build Executor 独立权限；批准、版本、测试和回滚缺一不可。

### 16.6 功能范围失控

缓解：v0.8 只支持 DuckDB full refresh；不做调度、CDC、实时、联邦和通用 ETL；每个阶段按 Eval 和用户闭环验收。

### 16.7 多 Agent 提前引入

缓解：默认单 Agent 顺序调查；只有多个独立假设可并行且固定 Eval 显示显著收益时，才启用有预算的 Scout/Verifier。

---

## 17. 发布与开源展示

首个公开版本必须同时提供：

1. 一条从原始数据到本地数仓再到调查报告的 10-15 分钟 Quickstart。
2. 一个可浏览的 Warehouse Map。
3. 一个包含错误 Join 和指标歧义的真实失败案例。
4. 一份 Agent 如何提出假设、验证并修正结论的 Run Trace。
5. 一份可复现 Eval Report，包含模型、参数、成本、延迟和失败分类。
6. 清晰的 Local-first 数据边界说明。
7. Contributor Guide：如何增加 Source、Validator、Skill 和 Eval Case。

线上 Demo 只运行固定样例 Project，并限制 Run 时间、数据规模和模型预算。它证明产品能力，但不承担真实用户数据工作。

---

## 18. 验收标准

本 PRD 方向成立需要满足：

1. 产品首屏能清楚表达“建立、理解、调查自己的本地数仓”。
2. 已有数仓和原始数据两条旅程共享同一 Project、Context、Run 和 Evidence 模型。
3. 外部 Source 只读、Managed Warehouse 可控写入的边界没有歧义。
4. Agent 能力有结构化状态和公开 Eval，而不是只通过 Prompt 增长。
5. Warehouse Build 必须经过 Plan、Review、Apply、Test、Publish，并可以 Rollback。
6. 首版范围严格限制为本地 DuckDB 和 full refresh。
7. Runtime、Redis、多 Worker、桌面壳和线上多租户不抢占 Agent 能力优先级。

---

## 19. 待产品确认决策

以下决策需要在技术方案前确认：

1. **首批目标数据来源**：建议 CSV/Excel/Parquet + 只读 DuckDB/SQLite，PostgreSQL/MySQL 只作为读取源。
2. **模型资产格式**：建议采用可读 SQL + YAML/JSON metadata；是否直接兼容 dbt manifest 需单独调研。
3. **审批默认值**：建议 Build Apply 永远需要批准；普通只读调查不需要逐 SQL 批准。
4. **首版 SCD**：建议自动 Apply 只支持 Type 1，Type 2 仅生成方案并要求高级确认。
5. **项目目录是否默认 Git 化**：建议生成 `.gitignore` 和可提交模型/测试，但不强制用户安装或初始化 Git。
6. **v0.7 是否先交付 CLI**：建议先交付统一领域接口和 Eval，CLI 只做最薄入口，不让 CLI 延迟 Agent Loop。

确认后应分别产出：

- `AGENT_INVESTIGATION_DESIGN.md`
- `WAREHOUSE_BUILDER_DESIGN.md`
- `GOLDEN_WAREHOUSE_EVAL_SPEC.md`

三份技术方案必须是小步垂直切片，不得直接重写整个 `src/agent.py`。

---

## 20. 需求优先级与追踪矩阵

### 20.1 P0：证明 Agent 能力

| ID | 需求 | 验收证据 |
|---|---|---|
| AGT-001 | 建立结构化 Investigation State | Run 可查看 Objective、Plan、Hypothesis、Fact、Open Question 和 Stop Reason；恢复时不依赖完整聊天重放 |
| AGT-002 | 建立阶段化 Agent Loop | Trace 能区分 Orient、Clarify、Plan、Explore、Execute、Verify、Synthesize、Learn；非法阶段转换被代码拒绝 |
| AGT-003 | 建立 Project Context Compiler v1 | 每次 Run 记录 Context Snapshot、来源和 token；固定任务相关表召回率达到门槛 |
| AGT-004 | 建立主动 Verification Loop | 高风险 Claim 至少执行一项独立验证；验证失败时不得输出 verified |
| AGT-005 | 建立 Claim/Evidence 契约 | 最终关键数字全部关联 Evidence 或明确标记 assumption/limitation |
| AGT-006 | 建立 Experience 治理 | candidate 不进入默认检索；verified/promoted/deprecated 可审计和回退 |
| EVAL-001 | 建立 Golden Warehouse Project | 干净 clone 可单命令准备数据并执行 30-50 个固定任务 |
| EVAL-002 | 建立轨迹级评测 | 报告包含成功、澄清、表选择、验证、grounding、成本、延迟和失败类型 |

### 20.2 P1：建立本地数仓

| ID | 需求 | 验收证据 |
|---|---|---|
| WH-001 | Source Onboarding | CSV/Excel/Parquet 批次导入逐文件报告成功或失败，不静默跳过 |
| WH-002 | Profiling 与语义发现 | 输出 Grain、PK/FK、时间、质量和敏感字段候选，并带来源与置信度 |
| WH-003 | Build Plan | Apply 前可查看模型 DAG、SQL diff、测试、风险和回滚方案 |
| WH-004 | Managed Write Boundary | 外部源写入测试全部被拒绝；只有批准后的 Build Executor 可写本地 Project Warehouse |
| WH-005 | Versioned Safe Apply | Build 失败时当前 Published Warehouse 保持可用且内容不变 |
| WH-006 | Data Tests | 8 类内置测试可配置 warn/error，error 失败默认阻断 Publish |
| WH-007 | Context Publish | 只有成功 Published 模型进入默认 Context Snapshot |
| WH-008 | Refresh 与 Rollback | Source 变化可生成新 Run；Rollback 恢复上一成功模型和 Context 引用 |
| WH-009 | 模型资产可审查 | SQL、metadata、tests 和 docs 存在于 Project 文件系统，可被 Git 管理 |

### 20.3 P2：长期演进与生态

| ID | 需求 | 验收证据 |
|---|---|---|
| EVO-001 | Source drift 与 impact analysis | Schema 变化可定位受影响模型、测试、指标和 Skills |
| EVO-002 | 受限增量模型 | 仅对明确唯一键和水位字段的模型启用，并与 full refresh 对账 |
| EVO-003 | Skill/Playbook 生命周期 | Skill 带适用条件、步骤、验证器和 Eval，可导入、禁用和版本化 |
| ECO-001 | 官方 MCP Adapter | MCP 调用与 CLI/Web 使用同一 Runtime、Context、权限和 Evidence 契约 |
| ECO-002 | 可选多 Agent | 只在指定并行调查 Eval 上有显著净收益时启用，报告额外 token 和延迟 |

### 20.4 首个垂直切片

首个实施切片不应同时建设整个对象模型。建议选取 Golden Project 中一个“订单、退款与净收入”任务，端到端完成：

1. 导入四个原始文件。
2. 生成 Profile 和候选 Grain/关系。
3. 输出一个 `fact_orders`、两个维度和一个 `mart_daily_revenue` 的 Build Plan。
4. 用户批准后构建临时 DuckDB 版本。
5. 执行唯一性、关系、非空和净收入对账测试。
6. Publish Warehouse 与 Context Snapshot。
7. Agent 调查“为什么退款后净收入下降”。
8. 通过主查询、对照查询和 Claim/Evidence 生成报告。
9. 将整个流程纳入一条可重复自动化场景。

这个切片同时证明 Warehouse Building、Context、Investigation、Verification 和 Evidence，不先实现与它无关的通用平台能力。

---

## 21. 行业参考与设计依据

- Spider 2.0 将评测从简单 Text-to-SQL 扩展到大型 Schema、复杂工作流和仓库级任务：<https://spider2-sql.github.io/>
- BIRD-Interact 强调动态交互、层级知识、主动 Agent 决策和可执行测试：<https://bird-interact.github.io/>
- DataAgentBench 覆盖多数据源、错误 Join、非结构化转换和领域知识：<https://github.com/ucbepic/DataAgentBench>
- Context Engineering 强调上下文是有限预算，需要在 Agent Loop 中持续筛选和压缩：<https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents>
- 多 Agent 更适合可独立拆分的广度搜索，且会显著增加 token 成本，因此不作为默认架构：<https://www.anthropic.com/engineering/multi-agent-research-system>
