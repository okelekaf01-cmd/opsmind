# OpsMind 受管数仓构建器设计

状态：`TARGET / PRODUCT DECISION CONFIRMED`

决策日期：2026-09-26

适用范围：Data Project、DataSpace、Agent Harness、桌面端、Web、Query Runtime

实现状态：TARGET，尚未形成完整用户流程。last_verified：2026-10-10（静态核对）。当前已有单 Primary Source 的固定收入工作台；通用分析合同和审核边界可先用合成数据推进，多源建仓与真实公司接入不是它们的前置条件。不得据此宣称 Builder 产品已经可用。

## 1. 决策摘要

保留的多源数据底座目标是：让用户把已有数据库与 Excel/CSV 等文件放进同一个 Data Project，由 Agent 提出可审查的数仓扩展方案，并通过受管流程构建、测试、发布和回滚本地数仓。

产品模型从当前的“一个项目绑定一个主数据源”演进为：

```text
Data Project
├─ Sources
│  ├─ 一个或多个只读数据库
│  ├─ 一个或多个 DataSpace
│  └─ Excel / CSV 等文件批次
├─ Managed Warehouse
│  └─ 一个受 OpsMind 控制的发布目标，首版为本地 DuckDB
├─ Project Context
├─ Sessions / Investigations
└─ Evidence / Artifacts / Build Receipts
```

首个实现切片限定为：

```text
一个只读 MySQL（或已有数仓） + 多个 Excel/CSV
    -> Profile
    -> Plan / Diff
    -> 用户确认
    -> DuckDB staging
    -> 数据测试与对账
    -> 发布为 Managed Warehouse
    -> 刷新 Project Context
    -> Agent 调查
```

这不是跨库联邦查询。多个来源先进入一个受管数仓，Agent 后续只对已发布版本执行可信调查。

## 2. 产品定位

OpsMind 是面向个人分析师、数据工程师和小型数据团队的本地优先 Data Warehouse Agent。它降低的是“理解数据、提出模型、完成建仓与验证”的门槛，不隐藏业务口径，也不把生产数据库交给模型自由写入。

两类用户使用同一产品入口：

- 会连接数据库的用户：把现有 MySQL/PostgreSQL/SQLite/DuckDB 作为只读来源。
- 主要使用表格的用户：直接上传 Excel/CSV，由 OpsMind 建立或扩展本地受管数仓。

用户负责业务含义和发布确认；Agent 负责结构探查、映射建议、SQL/模型草案、数据测试、影响分析、执行记录和失败恢复。

## 3. 当前事实与目标边界

### 3.1 CURRENT

- Data Project 当前只保存一个主数据源，可绑定外部数据库或 DataSpace。
- 外部数据库查询复用只读 SQL 安全链。
- DataSpace 已支持 CSV 导入 DuckDB，并构建语义、关系和质量知识。
- `WarehouseBuildGraph` 已有 Profile、Architect、Approval、Stage、Test、Publish、Recovery 和 Rollback 的内部 Python Service 能力。
- 当前调用方仍需提供 `ModelSpec` 和 `TestSpec`；系统没有稳定的自动数仓设计产品。
- Warehouse Build 尚无完整桌面/Web 用户入口，计划、审批、操作回执和重启恢复尚未形成端到端产品合同。
- 普通客户端不展示 Task Center；构建进度应进入 Data Project，而不是恢复独立任务中心。

### 3.2 TARGET

- 一个 Data Project 可以引用多个只读 Source，但只能有一个当前 Managed Warehouse。
- 来源与发布目标在权限和存储上明确分离。
- Agent 先生成可见的 Build Plan 和 Schema Diff，再等待用户确认。
- 所有写入只发生在 OpsMind 管理的 staging/warehouse 路径。
- 测试与对账通过后才能发布；失败时上一版本继续可用。
- 发布成功后，Warehouse 版本、Manifest 和 Project Context 使用同一版本引用。
- 每次构建都产生可追溯的 Plan、Approval、Run、Test Report、Publish Receipt 和 Rollback Point。

## 4. 领域对象

### 4.1 Source

只读输入。首版支持：

- 一个 MySQL 数据库连接；
- 多个 Excel/CSV 文件批次；
- 已有 DataSpace 作为文件导入后的稳定引用。

Source 记录连接或文件引用、类型、拥有者、结构指纹、最近 Profile 时间和可用状态。凭证继续加密保存，不能进入聊天、Prompt、Evidence 或日志。

### 4.2 Managed Warehouse

Data Project 唯一的受管发布目标。首版使用本地 DuckDB，保存：

- 当前 Published 版本；
- 上一可回滚版本；
- staging 工作区；
- 模型、字段和来源映射；
- 发布 Manifest；
- Context revision；
- 构建与测试回执。

外部数据库即使本身是数仓，也默认仍是 Source。首版不向外部数据库执行 DDL/DML。

### 4.3 Build Plan

Agent 生成、用户审查的版本化计划，至少包含：

- 来源版本和结构指纹；
- 目标表、层级与 grain；
- 主键、候选键和表关系；
- 字段映射、类型转换与冲突处理；
- 增量或全量策略；
- SQL 或受限转换定义；
- 数据测试和业务对账；
- 新增、修改、保留和潜在破坏性变化；
- 预计写入范围、资源预算和回滚方式。

计划、来源或目标范围变化后，旧批准立即失效。

### 4.4 Build Run

一次实际执行。状态建议为：

```text
DRAFT -> PROFILING -> PLANNED -> WAITING_APPROVAL
      -> STAGING -> TESTING -> READY_TO_PUBLISH
      -> PUBLISHING -> PUBLISHED
```

任何阶段可进入 `FAILED`、`CANCELLED` 或 `ROLLED_BACK`。进程重启后必须通过持久化回执判断真实状态，不能仅依赖内存枚举。

## 5. 数仓建模策略

首版采用 `raw / core / mart` 三层，避免强迫所有用户理解或使用 ODS/DWD/DWS/ADS 命名：

- `raw`：保留来源结构、批次、加载时间和来源标识，尽量少做业务变换。
- `core`：统一类型、主键、维度、事实粒度和关系，承载可复用业务实体。
- `mart`：围绕分析主题生成宽表、聚合或指标友好模型。

Agent 可以建议星型模型、维度和事实表，但必须明确依据。以下内容必须要求用户确认：

- 指标定义；
- 时间归属；
- 去重规则；
- 主键合并策略；
- 多来源字段语义冲突；
- 会改变历史解释的维度处理。

首版默认手动 full refresh。增量、CDC、SCD2 和调度在真实需求与评测证明后再增加。

## 6. 用户流程

### 6.1 新建或扩展数仓

1. 用户进入 Data Project 的“数据”页面。
2. 添加只读数据库，或上传 Excel/CSV。
3. OpsMind 展示每个来源的结构、行数、质量问题、候选键和关系。
4. 用户选择“让 Agent 设计数仓”或“扩展当前数仓”。
5. Agent 生成 Plan 与 Diff；歧义进入澄清。
6. 用户审查表、字段、关系、测试、影响和回滚说明。
7. 用户批准具体 revision/digest。
8. 系统在 staging 构建并运行测试。
9. 全部 error 级测试通过后，用户发布或按已批准范围自动完成发布。
10. 发布成功后刷新 Context，用户可立即发起调查。

### 6.2 失败与恢复

- Profile 失败：保留其他来源结果，不创建不完整模型。
- 构建失败：保留日志和 staging，不改变 Published。
- 测试失败：展示失败字段、样本统计和建议修复，不允许发布。
- 发布中断：启动时对账 warehouse、manifest 和 context；三者一致前新版本不可查询。
- 回滚：恢复上一组一致的 warehouse、manifest 和 context 引用。

## 7. 数据测试最低集合

首版每个计划至少覆盖：

- 行数和加载完整性；
- 主键或候选键唯一性；
- 必填字段非空；
- 类型与值域检查；
- 关系完整性；
- Join 膨胀检查；
- 来源到目标的关键金额/数量对账；
- 发布版本与 Context revision 一致性。

Agent 可以建议测试，但不得自行把警告解释为通过。error 级失败必须阻止发布。

## 8. 权限与安全

- Source 默认只读，连接测试和 Profile 也使用最小权限。
- 所有来源 SQL 复用现有 `DBConnector` 与 SQL 安全链。
- 受管写入限定在项目 warehouse workspace，拒绝任意路径、ATTACH、COPY 和未批准扩权。
- 凭证不得进入模型上下文、Artifact、日志或导出包。
- Build Approval 绑定 owner、project、plan revision、source fingerprint、target 和 action scope。
- 普通调查无需逐条审批；只有受管写入、权限扩大或发布需要相应确认。

## 9. 首个垂直切片验收

使用一个只读 MySQL 样例库和订单、退款、客户 Excel/CSV：

1. Data Project 能同时保存数据库 Source 和文件 Source。
2. Profile 能展示来源结构、批次和质量摘要，不泄露凭证。
3. Agent 生成 raw/core/mart Plan、Schema Diff、映射、测试和回滚说明。
4. 修改来源或计划后旧批准失效。
5. staging 构建只写受管 DuckDB。
6. 唯一性、非空、关系、行数和金额对账可阻断错误发布。
7. 发布后 Warehouse、Manifest 与 Context 版本一致。
8. Agent 能在 Published Warehouse 上完成一次带 SQL 和 Evidence 的调查。
9. 新文件批次可以 full refresh 生成新版本；失败不影响旧版本。
10. 重启后能读取 Run 与回执，并可回滚到上一版本。

## 10. 分阶段实现建议

### Phase A：技术合同

- 设计 `Source[] + ManagedWarehouse` 持久化模型与兼容迁移。
- 定义 Source Resolver、Build Application Service、状态机和 API。
- 定义文件批次、版本指纹、批准摘要、发布回执和恢复真值。
- 给出旧单主数据源项目的兼容与回滚方案。

此阶段涉及持久化 Schema、公共 API 和迁移，属于 Level 2；编码前需要提交具体方案、风险和回滚并获得授权。

### Phase B：最小后端纵向切片

- 一个只读 MySQL + Excel/CSV Source。
- Profile、Plan/Diff、Approval、Stage、Test、Publish、Rollback。
- 复用 `WarehouseBuildGraph`，不在 Router 复制业务逻辑。
- 使用持久 Store 保存计划、批准和回执。

### Phase C：Data Project UI

- 在项目详情增加“来源”和“受管数仓”。
- 展示 Plan、Diff、测试、发布状态和恢复操作。
- 构建运行显示在项目内；不恢复普通用户 Task Center。

### Phase D：Agent 与 Context 闭环

- Published Warehouse 成为项目调查默认数据源。
- 发布后刷新 Context Snapshot。
- 调查结果绑定 warehouse revision 和 source lineage。

### Phase E：能力扩展与评测

- 支持 PostgreSQL、更多 Excel 情形和 Parquet。
- 根据评测决定增量、SCD 和远程 Warehouse Target。
- 增加真实模型建模评测与人工设计对照。

## 11. 明确延后

- 向已连接的生产数据库直接写入；
- 多引擎联邦查询；
- 实时 CDC 和无人值守调度；
- 远程 MySQL/PostgreSQL/ClickHouse/Snowflake 发布目标；
- 自动决定复杂业务口径；
- 无人工确认的破坏性模型演进；
- 企业级血缘平台、RBAC、审批流和团队治理。

## 12. 回滚与兼容原则

- 旧 Data Project 的单主数据源字段在迁移期保留，由 Resolver 映射为首个 Source。
- 新功能使用 feature flag 或新 Application Service 接入；Legacy 查询保持可用。
- 未创建 Managed Warehouse 的项目继续直接只读查询原主数据源。
- 禁止就地改写 Published 文件；发布使用版本化路径与指针切换。
- 任何迁移都必须可恢复到旧 Resolver 和上一数据库备份。

## 13. 文档真值

- 当前实现事实：`PROJECT_CONTEXT.md`、代码和测试。
- 产品定位：`PRODUCT_STRATEGY.md`。
- 当前单主数据源实现：`DATA_PROJECT_DESIGN.md`。
- 本设计：多来源与受管数仓的目标合同。
- 下一阶段需求与里程碑：`OPSMIND_NEXT_PHASE_PRD.md`。

若这些文档与代码冲突，以代码和已验证测试判断 `CURRENT`；本文件只定义已确认的 `TARGET`。
