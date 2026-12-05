# OpsMind Data Project 设计

状态：`CURRENT SINGLE-SOURCE / LOCAL VALIDATION WITH LIMITS`

last_verified：2026-10-10（代码静态核对；同日上一轮合成数据项目/会话与分析旅程验证）

原始决策：2026-09-17；多源目标确认：2026-09-26
适用范围：本地桌面端、Web、Query Runtime、Agent Task

> 本文记录当前“单主数据源”实现。2026-09-26 已确认的多源目标是“多个只读来源 + 一个受管数仓”，详见 `MANAGED_WAREHOUSE_BUILDER_DESIGN.md`。当前迭代见 [HANDOFF](HANDOFF.md)。

> 当前每项目一个 Primary Source；固定收入分析、项目绑定与会话解析已有本地验证，不能据此标记所有连接器、删除冲突和产品旅程已验收。下面记录当前代码合同与历史实施要求；多源数仓仍为 TARGET。完整状态见 [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md)。

> 2026-10-24 已实现演进：[分析师与 AI 协作工作台](ANALYST_WORKSPACE_DESIGN.md) Q1/Q2 将查询、结果、图表和通用看板作为项目资产，允许分析师编辑只读 SQL 和展示配置。新增 workspace API、SQLite v2 与受管快照，不改变一个 Primary Source 的项目模型。下文“不增加 SQL 编辑器”仅描述原单源切片；当前事实以协作方案第 12 节为准。

## 1. 决策

OpsMind 将 **Data Project（数据项目）** 作为用户进入分析工作的一级对象。

- 数据项目拥有一个主数据源。
- 主数据源可以是外部数据库，也可以是 OpsMind DataSpace。
- 一个 DataSpace 可以被多个数据项目引用。
- 会话、任务、运行和证据属于数据项目，只保存 `project_id`，不再各自拥有数据库连接。
- 人在数据项目中浏览 Schema、关系、样例和历史；查询、分析和写报告仍由 Agent 执行。
- 第一阶段每个数据项目仅允许一个主数据源，不实现多源联邦查询。

上述约束仍是当前代码事实。下一阶段不会直接把多个数据库拼成联邦查询，而是允许项目登记多个只读 Source，并将所需数据汇入一个受管 DuckDB Warehouse；发布后的 Warehouse 再成为 Agent 调查的默认查询目标。

对应关系：

| Code Agent | OpsMind |
|---|---|
| Repository | Data Project |
| Working tree / directory | Primary Source |
| Thread | Session |
| Task / run | Agent Task / Run |
| Tool permission | Read-only data capability |

## 2. 当前问题

当前实现以 Session 作为数据源容器：

- `sessions.db_config` 保存外部数据库配置。
- `sessions.metadata.dataspace_id` 保存 DataSpace ID。
- `POST /sessions/{id}/attach-dataspace` 把 DataSpace 的 DuckDB 路径复制成 Session 的 `db_config`。
- `/sessions/{id}/db-connection` 与 `/db-schema` 从 Session 读取连接。
- 前端必须先创建或选择对话，再到“工具”面板挂载数据库。

这使长期数据资产依附于短期会话，也导致多个会话重复连接、切换入口隐蔽、DataSpace 与外部数据库形成两套交互。

## 3. 产品模型

### 3.1 Data Project

数据项目保存：

- 名称与说明。
- 所有者。
- 主数据源类型及引用。
- 项目级业务说明、语义知识和只读策略的扩展位置。
- 最近活动时间。

数据项目不保存聊天消息；Session 继续保存消息和会话级临时状态。

### 3.2 Primary Source

第一阶段支持两类互斥来源：

1. `database`
   - MySQL、PostgreSQL、SQLite 或 DuckDB。
   - 连接配置归数据项目所有。
   - API 只返回脱敏信息。
   - 所有 SQL 继续经过现有只读安全链。
2. `dataspace`
   - 引用 `DataSpace.id`。
   - 不复制 DuckDB 文件。
   - 运行时从 DataSpace Registry 解析实际 DuckDB 路径。

一个 DataSpace 可以被多个项目引用。删除 DataSpace 前必须检查项目引用；仍被引用时返回 `409`。

### 3.3 Session

- 新 Session 必须由数据项目创建，默认继承 `project_id`。
- 切换数据项目意味着切换到该项目的会话，不能修改当前会话的数据源。
- 历史无项目 Session 继续可读，UI 标记为“旧会话/临时会话”。
- Session 的文件上传、消息和临时预处理状态保持不变。

## 4. 用户流程

### 4.1 新建数据项目

1. 用户进入“数据项目”。
2. 点击侧栏“项目”标题旁的 `+`，或项目页“添加项目”。
3. 填写名称与可选说明。
4. 选择来源：
   - 在同一创建弹窗内填写并验证外部数据库连接；或
   - 绑定已有 DataSpace。
5. 数据源验证成功后才完成创建并进入项目详情；失败时不保留空项目。

### 4.2 从 DataSpace 创建或绑定项目

DataSpace 构建完成后的主按钮改为“绑定到数据项目”：

- 选择已有项目并替换/绑定其主数据源；或
- 新建数据项目并自动绑定当前 DataSpace。

不再创建一个 Session 后把 DataSpace 复制进 Session。

### 4.3 从项目开始工作

项目详情提供：

- 数据概览。
- 数据源。
- 表与关系。
- 历史会话。
- “开始调查”主按钮。

“开始调查”在项目内创建新 Session，然后进入聊天。聊天顶部固定展示：

```text
零售经营 MySQL
MySQL · 127.0.0.1:3307 · opsmind_demo · 6 张表 · 只读
```

点击项目名打开项目切换器。项目切换器创建或恢复目标项目中的会话。

侧栏遵循项目优先语义：进入项目详情或选中项目会话后，顶部“新建对话”和桌面快捷键均在当前项目内创建 Session。项目行悬停提供直接新建对话和项目菜单；菜单支持打开、重命名、本机置顶偏好和归档。历史无项目 Session 仅显示在“临时对话”兼容分组。

## 5. 持久化模型

应用主 SQLite 新增：

```sql
CREATE TABLE data_projects (
    project_id            TEXT PRIMARY KEY,
    owner_user_id         TEXT NOT NULL,
    name                  TEXT NOT NULL,
    description           TEXT NOT NULL DEFAULT '',
    source_kind           TEXT,
    dataspace_id          TEXT,
    db_config_encrypted   TEXT,
    table_count           INTEGER,
    created_at            TEXT NOT NULL,
    updated_at            TEXT NOT NULL,
    is_active             INTEGER NOT NULL DEFAULT 1,
    CHECK (source_kind IS NULL OR source_kind IN ('database', 'dataspace'))
);

CREATE UNIQUE INDEX uq_data_projects_owner_name
    ON data_projects(owner_user_id, name)
    WHERE is_active = 1;

ALTER TABLE sessions ADD COLUMN project_id TEXT;
CREATE INDEX idx_sessions_project_updated
    ON sessions(project_id, updated_at DESC);
```

约束由 Service 再次校验：

- `database`：`db_config_encrypted` 必须存在，`dataspace_id` 必须为空。
- `dataspace`：`dataspace_id` 必须存在，`db_config_encrypted` 必须为空。
- 无来源项目允许短暂存在，用于“先建项目，后选数据源”。
- DataSpace Registry 位于独立 SQLite，不能声明跨库外键。

数据库密码不得从旧 Session 明文复制到新表。新项目配置使用现有 Fernet 工具加密为完整 JSON；密钥只存在环境配置，不进入响应、日志或项目文档。

## 6. 服务边界

新增 `src/services/data_project.py`，作为所有 Adapter 的唯一解析入口：

```text
create / update / archive project
bind_database(project, config)
bind_dataspace(project, dataspace_id)
resolve_owned_project(project_id, user_id)
resolve_effective_source(project, user_id)
bind_session(session_id, project_id, user_id)
resolve_session_context(session_id, user_id)
```

`resolve_effective_source` 返回运行时临时结构：

```json
{
  "project_id": "...",
  "source_kind": "database|dataspace",
  "dataspace_id": "...|null",
  "db_config": { "dialect": "..." }
}
```

该结构只在进程内存在。API、Legacy Core、Query Runtime 和 Agent Task 必须共用该服务，不能各自在 Router 内拼连接。

## 7. API 合约

### 7.1 项目

```text
POST   /api/data-projects
GET    /api/data-projects
GET    /api/data-projects/{project_id}
PATCH  /api/data-projects/{project_id}
DELETE /api/data-projects/{project_id}
```

删除为软删除。存在活动 Session 时默认返回 `409`，不级联删除聊天、DataSpace 或数据库。

### 7.2 数据源

```text
PUT    /api/data-projects/{project_id}/database-connection
POST   /api/data-projects/{project_id}/bind-dataspace
GET    /api/data-projects/{project_id}/connection
DELETE /api/data-projects/{project_id}/source
GET    /api/data-projects/{project_id}/db-schema
```

外部连接写入前先执行真实连接测试。绑定 DataSpace 前验证 owner、构建状态和数据库文件。切换来源时先验证新来源，成功持久化后再失效旧 Connector cache。

### 7.3 会话

```text
POST /api/data-projects/{project_id}/sessions
GET  /api/data-projects/{project_id}/sessions
PUT  /api/sessions/{session_id}/project
GET  /api/sessions/{session_id}/project
```

Session 列表响应增加可空 `project_id` 与项目摘要。

## 8. 兼容与迁移

第一阶段采用追加迁移，不删除旧字段和旧接口：

1. 新增 `data_projects` 与 `sessions.project_id`。
2. 新 UI 只调用 Project API。
3. Resolver 优先使用 `project_id`。
4. 没有 `project_id` 时继续读取旧 `db_config` 与 `metadata.dataspace_id`。
5. 旧 Session 显式迁入时，事务内创建 Project、加密连接配置并写入 `project_id`。

旧接口暂时作为兼容 Adapter：

- Session 级保存数据库连接：创建兼容项目并绑定 Session。
- Session 级绑定 DataSpace：创建/复用兼容项目并绑定 Session。
- Session 级获取连接或 Schema：通过项目 Resolver 读取。
- Session 级删除连接：只解除会话与项目关系，不删除共享项目。

确认迁移覆盖并经过至少一个发布周期后，另行授权删除旧字段与旧入口。

## 9. 前端信息架构

左侧导航：

```text
聊天工作台
任务中心
数据项目
数据空间
知识库
系统设置
```

`/database` 在迁移期继续保留 URL，页面语义改为数据项目列表；项目详情使用 `/database/{projectId}`。

聊天“工具”面板移除数据库连接与 DataSpace 挂载。连接入口位于：

- 数据项目的新建流程；
- 项目详情的数据源页；
- 聊天顶部“未选择数据项目”的空态按钮。

DataSpace 详情页的完成按钮改为“绑定到数据项目”。

## 10. 权限与安全

- 项目、Session 和 DataSpace 每次解析均校验 `owner_user_id`。
- 越权访问统一返回 `404`，避免暴露资源存在性。
- API 响应不返回密码、加密文本、物理 DataSpace 路径或密钥。
- SQL 入口继续复用 `DBConnector`、SQL Validator、Request Guard 和只读 Tool Gateway。
- CURRENT 协作工作台已增加人工只读 SQL 编辑，复用统一 Runtime 与 SQL 安全边界；未开放写库按钮或数据库管理能力。新快照路径已验证 SQLite/DuckDB，外部 MySQL/PostgreSQL 尚未启用。具体合同见 `ANALYST_WORKSPACE_DESIGN.md`。
- DataSpace 删除、项目换源、项目归档均不得隐式删除物理数据。

## 11. 实施阶段

### Phase 1：Project Core

- 已写入追加 Schema。
- 已写入 DataProject Service 与加密持久化。
- 已写入 Project CRUD、数据库/DataSpace 绑定、Schema API。
- 已写入 Session project reference、Legacy/Harness Runtime Resolver 和 Task project reference。
- 已保留旧接口兼容。

### Phase 2：Project-first UI

- 已写入数据项目列表、创建与详情。
- 已写入创建项目时直接连接数据库或选择 DataSpace，不再要求先创建空项目再配置。
- 已写入从项目创建会话。
- 已写入项目历史会话列表与既有会话回到聊天的入口。
- 已写入 GPT/Codex 风格的侧栏项目一级分组、项目下会话、添加项目入口，以及聊天顶部 Project Context Bar。
- 已写入当前项目感知的新建对话、项目行快捷新建、项目菜单与项目内会话操作。
- 已移除工具面板中的主连接入口。

历史验证（2026-09-17）：桌面生产构建、TypeScript、路由生成及本地 API/页面探针通过。2026-10-10 合成数据项目/会话与固定收入浏览器旅程已验证；真实外部库创建/绑定及完整 Project-first 交互仍未全面验收。不能把历史待测句理解为当前完全没有浏览器验证。

### Phase 3：迁移与收口

- 提供历史 Session 显式迁入项目。
- 已写入 DataSpace 删除引用保护；待后续验证引用冲突响应。
- 统计旧入口使用情况。
- 单独决策是否删除遗留字段和接口。

## 12. 验收标准

- 用户可在无 Session 的情况下创建数据项目并绑定 MySQL。
- 用户可把已构建的 DataSpace 绑定到新项目或已有项目。
- 同一 DataSpace 可被两个项目引用且不复制 DuckDB。
- 用户可从项目创建多个会话；会话均返回同一 `project_id`。
- 切换项目不会改变旧会话的数据源。
- 项目 Schema 浏览和 Agent 调查使用同一有效 Source Resolver。
- 外部数据库凭证不会出现在 API、日志或前端状态。
- 越权项目、DataSpace 和 Session 访问返回 `404`。
- 现有只读 SQL 安全链保持生效。
- 历史无项目 Session 仍可打开并使用原连接。

## 13. 影响、风险与回滚

影响范围：应用 SQLite Schema、公共 API、Session 返回结构、数据库工作台、DataSpace 完成流程、聊天顶部上下文、Legacy 与 Harness 的 Session 解析。

主要风险：

- 新旧连接来源产生漂移。
- DataSpace Registry 与主数据库跨库写入无法原子提交。
- Fernet 密钥遗失导致外部数据库配置无法解密。
- 删除或换源误伤共享项目与历史会话。
- 只改 Web Adapter 而遗漏 Harness Runtime，导致 Agent 无法取得连接。

控制方式：

- 由单一 Resolver 解析有效来源。
- 追加迁移，不删除旧列。
- 新来源先验证再写入。
- 删除采用软删除和引用保护。
- Legacy、Harness 与 API 使用同一 Contract 验证。

回滚：

1. 关闭 Project-first 前端入口并恢复旧聊天工具面板。
2. Runtime Resolver 回退到 Session `db_config` / `metadata.dataspace_id`。
3. 停止注册 Data Project Router。
4. 保留新增表和 `sessions.project_id`，不执行破坏性逆向迁移。
5. 旧 Session 字段在迁移期不清除，因此旧版本仍可读取。

## 14. 下一阶段演进边界

2026-09-26 产品决策将 Data Project 的目标结构升级为：

```text
Data Project
├─ Sources[]              # 外部数据库、DataSpace、Excel/CSV，默认只读
├─ Managed Warehouse      # 一个受管发布目标，首版为本地 DuckDB
├─ Sessions / Runs
├─ Project Context
└─ Evidence / Artifacts
```

当前 `source_kind`、`dataspace_id` 和 `db_config_encrypted` 不能直接扩展成最终实现。后续编码前需要单独完成持久化模型、公共 API、Resolver 兼容、迁移和回滚设计；这些变更涉及 Schema 和 API，按 `AGENTS.md` 属于 Level 2。

首个纵向切片为“一个只读 MySQL + 多个 Excel/CSV -> Plan/Diff -> Approval -> 受管 DuckDB raw/core/mart -> Test/Reconcile -> Publish -> Context refresh”。外部来源继续只读，构建运行进入 Data Project 页面，不恢复普通客户端的独立任务中心。
