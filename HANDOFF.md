# OpsMind 对话交接

> 快照日期：2026-10-10（固定收入单源第一版；旧运行证据保留原日期）
>
> 用途：新会话开始时快速恢复当前产品与工程上下文。
>
> 事实优先级：当前代码与测试 > `PROJECT_CONTEXT.md` > 本文。发现漂移时先验证。

## 1. 新会话第一步

1. 阅读 `AGENTS.md`；它是项目级执行规则和授权边界的唯一来源。
2. 执行 `git status --short --branch`，保护已有修改。
3. 阅读 `PROJECT_CONTEXT.md`、本文件和 `ANALYTICS_WORKSPACE_DESIGN.md`；多来源任务再读 `MANAGED_WAREHOUSE_BUILDER_DESIGN.md`。
4. 本轮若进入实现，先核对相关代码与 `DATA_PROJECT_DESIGN.md`；不要从旧 PRD 猜测接口。
5. Windows 后端继续使用现有 Conda 环境 `opmind`；不要创建替代 venv。

禁止使用会覆盖现有修改的 reset、clean 或 checkout 操作。新会话以实际 Git 状态确认未提交内容，逐项保留。

## 2. 用户刚确认的产品决策

OpsMind 的定位是 **Local-first、Project-first、Evidence-first 的 Data Warehouse Agent**。

2026-10-10 澄清产品形态：可独立承担分析任务的工作台，内置 Agent、关键节点人工审核，并允许外部 Agent 委托任务或调用基础能力。公司具体口径/流程留给配置与扩展；固定收入模板用于检验基础能力，通用指标/方法和统一审核仍为 TARGET。现阶段使用不同合成数据模型验证通用合同，无需先接入真实公司环境。

2026-10-09 用户确认“持续看板与可信分析工作台”方向：建立项目业务上下文 -> 确认指标口径 -> 保存/刷新看板 -> 从变化发起调查 -> 查看证据与限制 -> 保存并重跑分析方法。首个闭环选择收入看板，先基于已有单 Primary Source，手动刷新和主动调查；定时监控、告警与无人值守调查后置。

用户希望降低数据库和数仓使用门槛：会连接数据库的人可以接入已有 MySQL；主要使用 Excel 的人可以直接上传文件。Agent 帮助理解现有数据、设计数仓、生成映射与测试并执行受管构建，用户确认业务口径和发布。

目标 Data Project：

```text
Data Project
├─ Sources[]               # 只读数据库、DataSpace、Excel/CSV
├─ Managed Warehouse       # 每项目一个，首版本地 DuckDB
├─ Project Context
├─ Metrics / Dashboards / Analysis Playbooks
├─ Sessions / Investigations
└─ Evidence / Artifacts / Build Receipts
```

关键边界：

- 多来源不等于实时跨库联邦查询；来源先汇入受管 Warehouse。
- 外部数据库默认只读，不执行 DDL/DML。
- Agent 必须先展示 Plan、Schema Diff、映射、测试、影响和回滚说明。
- 用户批准具体 revision/digest 后才允许写 staging 和发布。
- 测试失败保留上一 Published 版本。
- 构建运行显示在 Data Project 内，不恢复普通客户端 Task Center。
- 正式指标必须有用户确认的口径和版本；模型提案/检索不成为计算真值。
- 看板定义与每次刷新结果分别保存；失败保留旧值，调查继承卡片的版本和比较窗口。
- 数学贡献、关联解释与因果结论区分；缺少原因证据时明确 inconclusive。
- 真实模型评测推迟到后续 M5；每个工程切片仍立即补离线行为验证。

分析产品合同见 `ANALYTICS_WORKSPACE_DESIGN.md`。多源数仓合同继续见 `MANAGED_WAREHOUSE_BUILDER_DESIGN.md`，Published Warehouse 后续接入同一指标/看板/调查流程。

## 3. 当前实现事实

### 产品与桌面端

- 本地桌面工作台已成为主要产品入口；桌面端复用现有 Next.js Web UI 和 FastAPI Runtime。
- 左侧采用 GPT/Codex 风格的“项目 -> 会话”结构。
- 当前项目内的新建对话会归属该项目；项目行有快捷新建与菜单。
- 普通客户端已移除任务中心页面和入口，后端 Agent Task 能力保留。

### Data Project

- 当前代码仍是一个 Data Project 绑定一个 Primary Source。
- Primary Source 可以是外部数据库或 DataSpace。
- Session 和 Agent Task 可以引用 `project_id`，Runtime 通过统一 Project source resolver 取得连接。
- 旧 Session 连接接口仍保留兼容。
- 这套单源结构是 `CURRENT`，不是下一阶段最终模型。

### Agent Runtime 与 Harness

- 生产查询入口是 `src/runtime/` 的 `QueryRuntime`；默认 executor 仍是 Legacy。
- `OPSMIND_AGENT_RUNTIME=harness` 可选择性启用 Harness investigation executor。
- Harness 已具备显式 State、ToolGateway、Context、Verifier、SQLite RunStore、WarehouseBuildGraph 和受控 Worker。
- `WarehouseBuildGraph` 内部支持 Profile、Architect、Approval、Stage、Test、Publish、Recovery 和 Rollback。
- `warehouse_onboarding` 可从 CSV 导入后的本地 DuckDB 生成 SourceProfile。
- 调用方仍需提供 `ModelSpec`/`TestSpec`；没有稳定的自动数仓设计产品。
- Warehouse Builder 还没有完整的公开 API、Data Project UI、持久审批/回执和重启恢复闭环。

### 分析工作台的 CURRENT / TARGET

- 当前 Metric Registry 有文字公式与 CRUD；未形成项目级版本化计算契约。本轮 `src/` 搜索未找到 `enrich_schema_context()` 的分析主链调用。
- Contextual Planner 可接收显式 metrics；Hypothesis 目前只有编号与陈述。双 SQL 一致不证明业务口径正确。
- CURRENT FIRST SLICE：2026-10-10 用户明确要求第一版；项目默认“指标与看板”已支持真实字段映射、版本草稿/确认、手动刷新、质量/等长期间门禁、金额与单一维度贡献对账、假设判定、Evidence、方法保存和新期间重跑。
- `AnalyticsWorkspace`/`AnalyticsStore` 为统一 Service/唯一 writer；`AnalyticsQueryExecutor` 复用 QueryRuntime，并委托旧 Legacy/Harness。`analytics_workspace.db` 位于应用数据库同目录，独立 SQLite v1；重启遗留运行标为 interrupted。旧应用 Schema/Metric Registry/SSE 未迁移。
- 首版为固定收入方法，不依赖模型。SQLite/DuckDB 合成数据及实际浏览器旅程已验证；币种、金额范围、业务日期时区和完整截至由用户声明。MySQL/PostgreSQL 真实联调、自动业务上下文/自由指标、多源和 A4 监控仍未交付。
- 保存查询与聚合证据，不能重建变化后的外部数据库；单 Runtime 进程边界不变。备份/恢复应停止运行并同步保留应用数据库的 Session/Evidence 与分析状态。

### 安全

- 所有数据库 SQL 必须复用 `src/services/db_engine.py` 的只读安全链。
- 凭证不得进入 Prompt、聊天、Evidence、Artifact、日志或文档。
- Managed Warehouse 的写入范围必须限制在项目受管 workspace。

## 4. 下一步唯一建议

先用用户选定的真实订单/退款来源完成 **第一版映射与业务口径验收**，再决定扩展指标或来源。当前固定收入闭环已可操作，无需重复实施第一版。

产品目标和第一版具体实施合同均记录在 `ANALYTICS_WORKSPACE_DESIGN.md`。本次第一版实施授权不扩展到依赖、部署、真实业务库写入、生产发布或模型费用。接下来的真实数据验收至少确认：

1. 来源实际粒度、唯一键、支付/退款状态及日期字段。
2. 金额含税、运费、折扣和多币种的真实业务范围。
3. 跨月退款按发生期或原订单期归属，以及真实完整截至依据。
4. 单一互斥维度的贡献对账和独立财务基准。
5. 来源变化、失败、备份/恢复及重复打开时的真实使用体验。
6. 扩展模板/自动画像/监控前重新给出相应合同与验证，不放开任意公式。

当前第一版纵向切片为：

```text
现有单源 Data Project
  -> 确认少量收入指标
  -> 保存看板 + 手动刷新
  -> 质量/可比期间门禁
  -> 金额变化与互斥维度贡献
  -> 假设判定 + Evidence + 限制
  -> 保存 Playbook + 参数化重跑
```

既有 M0～M4 保留为多源 Warehouse 路线：Profile -> Plan/Diff -> Approval -> Stage/Test -> Publish -> Context -> 同一分析流程 -> Refresh/Rollback。A4 才设计定时监控，M5 才做独立真实模型评测；不加入 CDC、SCD、远程 Warehouse 写入、多数据库联邦或无人值守发布。

## 5. 推荐实现边界

- A1～A3 复用当前 Project resolver、QueryRuntime、ToolGateway、只读链和 Evidence；不复制看板专属 SQL/权限逻辑。
- 结构化指标版本为计算真值，Chroma 辅助检索；业务确认不授予外部来源写权限。
- 首版通过表单映射和显式确认固定收入模板，程序执行确定性检查；模型自动提案与更多模板仍是后续范围，不放开任意公式执行。
- 旧聊天与 ask 兼容，定义/刷新/调查版本分别保存，刷新失败不覆盖成功结果。

以下是后续 Warehouse 路线的既有边界：

- Application Service 组织 Profile、Plan、Approval、Apply 和恢复；Router 只做 Adapter。
- 复用 `WarehouseBuildGraph`，补持久化接线和真实来源，不复制第二套构建状态机。
- Source 数据库使用只读 Connector；文件通过 DataSpace/批次形成稳定引用。
- 首版数仓层级采用 `raw/core/mart`。
- 首版刷新使用手动 full refresh。
- Published Warehouse 成为项目调查默认源；发布后生成对应 Context revision。
- 旧项目未建立 Managed Warehouse 时继续使用原 Primary Source 只读查询。

## 6. 验收底线

A1～A3：按 `ANALYTICS_WORKSPACE_DESIGN.md` 的 AW-001～AW-010 验收。确认口径、再次打开看板、查询透明、失败保留旧值、调查继承版本、可比性/质量门禁、贡献对账、证据不足、历史保留与重跑均应可观察；不将单个 Graph 用例当成用户闭环通过。

后续 Warehouse：

- 项目能同时保存一个只读 MySQL、多个 Excel/CSV 与一个 Managed Warehouse。
- Profile 不泄露凭证或无界样本。
- Plan 可见 grain、键、关系、映射、Diff、SQL、测试和回滚。
- 来源或计划改变后旧批准失效。
- 所有写入只进入受管 DuckDB workspace。
- error 级测试失败不能发布，且上一版本继续可用。
- Warehouse、Manifest 与 Context revision 发布一致。
- 重启后能对账 Run/Receipt，未知状态不能盲目重试写操作。
- 发布版本能完成一次带 SQL 与 Evidence 的 Agent 调查。

## 7. 测试和验证现状

2026-10-10 第一版已运行真实临时 SQLite/DuckDB、Runtime/ToolGateway/FastAPI 定向验收，覆盖未确认口径、跨月退款、空期间/零基线、重复退款、脏金额/坏日期、口径/结构变更、证据失败、取消/超时迟到结果、恢复与跨项目访问。实际浏览器完成建板、确认、刷新、调查、保存方法、新窗口重跑与重新打开。完整 fast/coverage 与前端构建结果以 `PROJECT_CONTEXT.md` 最新条目为准；未进行真实模型、生产或 MySQL/PostgreSQL 联调。

最近已记录的基线在 `PROJECT_CONTEXT.md`，包括：

- 2026-09-09 后端 fast 237 passed；coverage 239 passed。
- 2026-09-17 Data Project/桌面生产构建、TypeScript、路由生成及本地 API/页面探针通过。
- 完整真实数据库交互和多来源 Builder 尚未验证。

这些是历史已记录证据，新会话开始实现前应按实际改动范围重新运行对应检查。

## 8. 工作树提醒

- `main` 当前有大量已修改、删除和未跟踪文件，并且本地提交状态可能领先远端。
- 不要假设 dirty 文件来自当前任务，也不要批量格式化或清理。
- 产品与知识文件同步包括：
  - `ANALYTICS_WORKSPACE_DESIGN.md`（新增）
  - `PRODUCT_STRATEGY.md`
  - `OPSMIND_NEXT_PHASE_PRD.md`
  - `PROJECT_CONTEXT.md`
  - `HANDOFF.md`
- 本轮未提交 Git commit、修改 `AGENTS.md` 或部署。新增独立分析存储/API 与前端入口；旧 Schema 不迁移，既有不相关修改保留。

## 9. 活跃文档阅读顺序

1. `AGENTS.md`：规则、授权等级、测试与完成标准。
2. `PROJECT_CONTEXT.md`：CURRENT 实现与验证边界。
3. `HANDOFF.md`：当前交接与下一步唯一建议。
4. `ANALYTICS_WORKSPACE_DESIGN.md`：当前第一版合同、完整 TARGET 与后续验收。
5. `PRODUCT_STRATEGY.md`、`OPSMIND_NEXT_PHASE_PRD.md`：产品优先级、阶段与需求。
6. `DATA_PROJECT_DESIGN.md`：当前单主数据源实现。
7. `MANAGED_WAREHOUSE_BUILDER_DESIGN.md`：后续多源 Builder TARGET。
8. `QUERY_RUNTIME_DESIGN.md`、`HARNESS_LOCAL_UPGRADE_DESIGN.md`：Runtime/Harness 细节。

`docs/archive/` 只用于历史背景，不作为当前事实源。
