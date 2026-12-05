# OpsMind 分析师与 AI 协作工作台设计

状态：`CURRENT / Q1 + Q2 IMPLEMENTED / LOCAL ACCEPTANCE`

日期：2026-10-24 · 版本：0.2

产品方向依据：用户要求完成本次架构变动，已授权第 10 节 Q1 范围，并明确选择“按该范围继续实现看板”，批准第 11 节 Q2。Q1/Q2 已实现，当前实现与验收边界见第 12 节。本文不代表真实模型质量、外部数据库、生产部署或安装器已验收。

## 1. 目标与首个切片

分析师通过自然语言或直接编辑推进工作，AI 负责发现结构、生成候选 SQL、解释和建议。双方操作同一组项目资产，工作成果可以离开聊天继续编辑与复用。AI 不要求每次都走完查询、出图和长篇分析。

首个切片 Q1 的完整旅程：

> 在已有单源项目中提问 → AI 生成查询草稿 → 分析师确认关键口径或编辑 SQL → 执行并查看结果 → AI 推荐图表 → 人工调整 → 保存查询和图表 → 离开原会话后重新打开。

Q1 包含查询和单图编辑闭环，不以完整看板编辑器、Managed Warehouse 或定时监控为前置。先验证 SQLite/DuckDB 合成项目；MySQL/PostgreSQL 必须另有实际连接器验收，不能从本地通过推断支持完整。

首版约束：单 Primary Source；单条只读 SELECT/WITH；日期、数值和枚举值参数；表格、折线图和柱状图；手动运行和保存。保留复杂自定义 SQL，不承诺任意 SQL 可反向还原成可视化查询表单。

## 2. 改造前的架构基线与复用依据

| 状态 | 已核对的实现 | 改造含义 |
|---|---|---|
| CURRENT | `src/runtime/factory.py` 装配进程级 QueryRuntime、Legacy/Harness 和 AnalyticsQueryExecutor | 新动作进入同一个 Runtime，保留授权、Session lease、取消、超时和事件 |
| CURRENT | `src/services/db_engine.py` 的 DBConnector 提供共享只读 SQL 校验和有界取数；`src/agent_harness/tools.py` 的 ReadSqlTool 委托它执行 | 人工 SQL 与 Agent SQL 不能各自建立执行器；现有校验不证明 SQL 业务语义正确 |
| CURRENT | `src/agent.py::_handle_db_execute_sql` 组合执行、RepairOrchestrator、ResultSanityChecker、导出和会话挂载 | 提取可复用的查询工作流；避免新服务复制这段业务逻辑或调用整个聊天流程 |
| CURRENT | `src/services/declare_renderer.py` 有声明式参数校验；InteractiveChartGenerator 已能渲染图表 | 复用配置与渲染内核，替换对会话临时文件的依赖 |
| CURRENT | AnalyticsStore 保存定义 revision、确认、运行和方法；成功后切换 latest_successful | 复用版本/发布原则；现有 definition 是 RevenueDefinition，不是通用图表列表 |
| CURRENT | DBQueryExportCard 显示 SQL、预览、修复和证据；ChartViewer 展示图表产物 | 可复用展示组件，编辑和项目级保存需要新增接线 |
| CURRENT GAP | SQL 结果通过当前会话挂载文件、`_last_db_query_export` 等隐式状态传递 | 新图表使用明确 result_id，不再猜测“最近一次查询” |
| CURRENT GAP | ModelInvestigationPlanner 要求 claim_key/claim_value 和交叉验证 SQL | 保留调查合同；通用多列取数使用独立查询规划能力，共用底层安全边界 |

实现证据：上述文件及 `src/services/analytics_workspace.py`、`analytics_store.py`、`revenue_analysis.py`、`frontend/components/database/AnalyticsWorkspace.tsx`。本表记录实施前基线：新 workspace 路径已通过 result_id 解除会话临时文件依赖，并新增通用查询提案；Legacy 原路径继续兼容。当前接线与测试见第 12 节。

## 3. 逻辑边界与方案取舍

采用“按对象组织的应用服务 + 同一 Runtime 执行动作”。首版服务隐藏查询修订、执行、结果发布的复杂性，图表服务隐藏数据绑定和渲染复杂性；HTTP、内置 AI 工具和评测仅做适配。

```text
项目界面 / 内置 Agent / 隔离评测
                ↓
查询工作流服务（草稿提案、版本、执行记录）
                ↓
已有 QueryRuntime（授权、取消、超时、唯一终态）
                ↓
查询执行能力 → ToolGateway → DBConnector → 当前项目只读来源
                ↓
持久化结果快照 → 图表定义与渲染 → Q2 看板组合
```

核心依赖类型：版本、检查与映射为进程内逻辑；SQLite/DuckDB/结果文件可本地替代；模型为可注入外部边界。真实模型替换网络调用，测试仍执行真实查询、保存和授权链。

比较的方案：

| 方案 | 优点 | 代价 | 结论 |
|---|---|---|---|
| 在现有聊天中增加“不出图”开关 | 改动小，能短期省渲染 | 查询和结果仍绑定聊天临时状态，人工编辑与复用缺位 | 仅作为兼容优化，不能完成本次目标 |
| 按对象分离、以服务推进修订和运行 | 人与 AI 共用行为；可先完成一条垂直链路 | 必须新增资产存储和项目级接口 | 推荐 |
| 首先建设通用 DAG/Notebook/双向查询 Builder | 扩展空间大 | 新编辑模型、依赖调度和迁移面过大，重复已有 Runtime/Task 能力 | 后续有实际需要再扩展 |

本文给出逻辑合同，不冻结所有类名或文件拆分；不得为了目录整齐先搬动整个 Agent。

## 4. 资产与版本合同

| 对象 | Q1 最小内容 | 不变量 |
|---|---|---|
| QueryDefinition / QueryRevision | project_id、query_id、revision、名称、问题、SQL 模板、参数声明、口径摘要/假设、确认信息、来源身份与结构指纹、作者 | 保存生成不可变版本；口径摘要有来源和确认状态，模型解释不自动成为业务真值 |
| QueryProposal | proposal_id、base_revision、新 SQL/参数/摘要、修改理由、模型来源与用量 | 不直接覆盖查询；接受时以 expected_revision 检查冲突，过期提案可查看但不可直接套用 |
| QueryExecution | execution_id、query revision、参数值、request_key、runtime/session 引用、来源指纹、尝试记录、状态、预算与耗时 | 一次运行冻结输入；修复 SQL 记录为尝试，不偷偷改查询定义 |
| ResultSnapshot | result_id、execution_id、字段/类型、行数、完整性判定、数据引用/哈希、实际执行 SQL、检查记录和完成时间 | 发布后内容不可变；对外使用 ID，物理路径由服务解析 |
| ChartDefinition / ChartRevision | chart_id、revision、query revision、result_id、类型、字段映射、标题/格式、结果字段指纹、作者 | Q1 固定绑定一个结果；修改展示配置不隐式查库 |
| DashboardDefinition | 图表版本、布局、参数映射 | Q2 已实施；现有收入看板保持自己的合同与历史 |

对象 ID 不能代替授权；每次读取、运行、渲染和下载均校验项目 owner 及引用对象所属项目。Session 只是交互/执行上下文，查询和图表属于 Project；删除原聊天不删除资产。数据源换绑后原结果保留历史标签，刷新必须重新解析来源和结构，不能沿用旧连接凭证；来源身份不一致时先拒绝运行，重新核对映射并保存新查询 revision，不能将旧 SQL 自动应用到新来源。

`QueryResult` 已在 Runtime 和数据库层使用，新持久结果采用 ResultSnapshot 命名，避免混淆运行响应与结果资产。

### 4.1 修订、运行与展示独立

- 编辑器有本地未保存草稿。运行前保存一个明确 revision；保存失败或冲突时不执行旧草稿冒充新内容。
- SQL、参数声明、统计口径或来源变化产生新查询 revision；参数值变化只产生新 Execution，不改模板。
- 人工改 SQL 后，先前 AI 摘要标记“需核对”；新摘要可以辅助理解，但没有确认前不能显示为已确认口径。
- 同一查询首版只允许一个活动 Execution，以存储事务检查；不同查询可受应用总预算约束并发。仅靠 Session single-flight 不足以保护不同 Session 同时刷新同一查询。
- 按项目、查询、revision、参数指纹保存各自成功结果；旧版本或旧参数的迟到成功不覆盖当前展示。读取时显示实际 result_id，不用全局 latest 隐式串联。
- 图表定义修改产生新 revision；渲染失败保留原成功图及失败原因，不能把旧图标记为新版本成功。

## 5. SQL 协作流程

### 5.1 默认路径

分析师看到问题、口径摘要、参数、结果表和图表建议。SQL、关联关系、执行记录可展开；懂 SQL 的用户可以直接修改，不懂 SQL 的用户也能纠正业务意思。

1. 根据当前项目授权结构、业务说明和已确认定义生成查询提案。缺少关键时间归属、分母或去重规则时返回结构化澄清；表/字段搜索和方言修正由 AI 自主完成。
2. 探索可以带未确认假设试跑，但界面持续显示“探索结果”；保存查询不等于发布正式指标。正式指标和持久业务口径需单独确认。
3. 首次 AI 草稿可以在清晰意图下自动做有界预览；覆盖已有人工内容前展示差异并由用户接受。没有正在编辑的草稿、且用户明确要求修改时可以保存新版本，仍保留旧版。
4. 执行经过来源解析、只读校验、参数绑定、查询预算和结果检查，展示实际执行 SQL、错误/修复记录、结果范围和限制。
5. 分析师可以继续提问、改参数或编辑 SQL；每个动作都指定当前对象及 base_revision，不能靠整个聊天记录猜测修改目标。

### 5.2 两类编辑能力

| 类型 | 支持 | 不承诺 |
|---|---|---|
| 参数化查询 | 日期边界、数字和枚举值的声明与表单；AI 根据结构生成 SQL 模板 | 参数不能代表表名/列名、SQL 片段或排序表达式 |
| 自定义 SQL | 展开、编辑、校验、执行、解释和差异审阅 | 任意 SQL 与可视化 Builder 双向同步 |

参数采用 SQLAlchemy/驱动原生绑定，并补充 DBConnector 的向后兼容参数入口；禁止字符串拼接或替换引号。参数声明与实际绑定集合一致，拒绝缺失/额外参数；日期边界、单位和枚举校验由结构化合同负责。首版不新增 SQL 解析器依赖。

修复分两种策略：AI 草稿可在预设预算内修复后试跑，保存 before/after/reason；人工 SQL 默认只提出修复差异，接受后再执行。即使执行失败，也不能擅自删除业务筛选、改分母或切换时间口径来获得成功。运行修复后的版本需要显式保存才能成为后续刷新模板。

首版默认预算提案：单条 SQL 30 秒，单次工作流 90 秒，最多 3 次模型调用、2 次 SQL 执行尝试（含首次）、12 次工具调用，初次最多展开 8 张相关表。元数据读取和修复/检查的附加查询均计入总工具预算；SDK 隐藏重试关闭。预算是应用策略，模型和浏览器不能提高上限；特殊方言的实际超时机制须分别验收。

### 5.3 结果完整性是发布前条件

Legacy `DBConnector.execute_sql` 自动添加 LIMIT，再取 `effective_limit + 1` 行。若 SQL 已先被限制到 effective_limit，`truncated=False` 不能证明原查询完整。新 workspace 不把这个标记当完整性依据。

已在同一 DBConnector/ReadSqlTool 边界增加 workspace 使用的 `execute_snapshot` 有界取数策略：

- 保存 submitted_sql、executed_sql、参数声明/受控值记录、row_cap 和取数判定依据。
- 采用多取一行的探测策略；不得正则删除用户 LIMIT，也不得把最外层 LIMIT 注入与子查询 LIMIT 混淆。可采用不注入限制、游标有界读取并及时关闭的方式，但方言侧超时和资源上限必须有效，否则该方言先拒绝该策略。
- 无法判定时返回 unknown；超过行数或字节上限时返回 capped。执行成功、空结果、完整性、质量检查和语义确认分别记录。
- complete 只表示这条 SQL 的输出被完整取得，不证明源数据已完整入仓；用户写的 Top N 仍是 Top N，不可据此称全量业务数据。
- capped/unknown 可以作为带明显提示的预览保存；不升级为供正式图表与全量统计使用的成功结果。引导将聚合放入 SQL，或缩小范围后重新执行。
- 重复列名、数值/日期序列化和空值必须明确处理，不能在字典或 JSON 转换时无声丢列、改精度。无法安全保存则失败，不发布损坏结果。

现有 SQL 校验与只读连接策略继续复用；不能把基于 sqlparse/关键字的校验描述成完整语义安全证明。来源应使用受限只读凭证，连接的只读/超时设置失败不得被新路径当作成功保护。

## 6. 图表与看板的独立行为

Q1 推荐只读取指定完整 ResultSnapshot 的字段类型、唯一粒度和时间顺序，返回最多 3 个候选及理由；不查询来源、不生成结论长文、不自动画一组图。实现采用 workspace 内确定性规则，未实例化带隐式模型配置的旧 ChartRecommender；折线候选要求有序日期维度。更多模型增强推荐仍为 TARGET。

| 用户动作 | Q1 行为 |
|---|---|
| 改标题、颜色、数字格式、兼容的图表类型 | 使用同一 result_id 重绘，数据库和模型调用数均不增加 |
| 在结果现有字段中选择坐标轴/分组 | 校验字段类型、唯一粒度和图表合同；不满足则给出查询修改提案 |
| 从周改月、修改去重、分母、业务过滤条件 | 生成查询提案，接受后重新运行；不在截断预览上二次统计 |
| 刷新数据 | 用固定查询 revision 和新参数产生新结果；校验兼容后显式绑定到新图表 revision |
| 新结果字段不兼容 | 标记 needs_rebind，展示旧图及其时间；不静默换字段或混用新旧数据 |

首版柱/折线只接受已整理到目标粒度的数据；避免 renderer 隐式改变业务聚合。平均值、比率、去重计数不在前端随意求和。空数据展示空态，不将无数据填成零。

从 declare_renderer 提取“已授权数据 → 参数校验 → 图形生成”的共用核心，原 session/data_file 入口保留兼容 Adapter；新入口通过 result_id 加载项目资产，不伪造 Session workspace 或接收客户端物理路径。

Q2 已实现通用看板：添加/移除/排序已保存图表，保存布局，显式映射公共参数。一次刷新冻结看板与所有图表/查询版本；整批成功才发布，分卡失败信息可查，保留上次完整批次。批次一致性指版本、参数与发布一致，并非多条 SQL 的数据库事务快照；卡片显示各自实际取数时间。既有固定收入看板继续使用 RevenueDefinition。

## 7. 服务、Runtime 与 API 目标合同

### 7.1 服务入口

建议按对象暴露有类型的操作，不建任意字符串 command 总线：

```text
QueryWorkspace.propose(principal, project_id, objective, base_revision?)
QueryWorkspace.save(principal, project_id, draft, expected_revision?)
QueryWorkspace.start(runtime, principal, query_revision, parameters, request_key)

ChartWorkspace.recommend(principal, result_id, objective)
ChartWorkspace.save(principal, chart_draft, expected_revision?)
ChartWorkspace.render(runtime, principal, chart_revision, request_key)
```

读取、历史和取消为同一领域服务的配套操作。人工和 Agent 使用相同参数校验、授权与冲突检查；评测复用 start 路径。较长的提案/执行/渲染都进入已有 Runtime，操作字段与执行记录绑定，不直接在 HTTP handler 调用模型或来源 SQL。

拟给 QueryRequest 追加默认 None 的有类型 workspace 操作引用，保留既有 analysis、mode 及 Legacy 调用行为。新 Executor 在外层识别该操作，原 Analytics/Harness/Legacy 未匹配时照常委托。HTTP 只传对象/版本/参数；操作身份、Runtime 引用与来源配置由服务端决定。

### 7.2 持久发布与运行终态

目前 `QueryRuntime._finalize()` 为 sidecar hook，异常只记录且不改变原 QueryResult。新增路径不能因此出现“Runtime succeeded、结果保存失败”却对用户/评测报告成功。

拟增加向后兼容的可选终结回执：原 finalize 返回 None 时行为不变；workspace finalizer 在权威执行终态确定后保存结果，并返回有限的成功发布信息或失败信息，由 Runtime 在唯一终态发布前合入。回执只能补充发布引用或将成功降级为失败，不能把 cancelled/timed_out/failed 升级为成功；workspace finalizer 抛异常或缺少必需发布回执时也应失败，不能沿用吞异常行为。新增范围必须包含外围 Executor 对回执的透传和合同测试。

执行记录状态采用 queued → running → finalizing → succeeded/failed/cancelled/timed_out；启动恢复将未终结记录标记 interrupted，不自动重放。澄清属于提案流程的 waiting_input；查询执行不以随意提问掩盖执行失败。完整性作为独立状态保存。

结果文件先写入 workspace 管理目录，验证后以不变名称原子落盘，再在一次 store 事务内提交快照、执行终态和匹配版本/参数的成功引用。取消/超时迟到不能提交。文件存在而事务未提交时留下不可公开的 orphan，不据此补发成功；首版无自动删除。新读取接口和评测均以已提交执行记录为准。

### 7.3 HTTP 范围

已新增前缀 `/api/data-projects/{project_id}/workspace`；均经项目所有权检查。

| 资源 | 目标动作 |
|---|---|
| `/queries`、`/queries/{id}` | 列表、创建、读取、按 expected_revision 保存新版本 |
| `/query-proposals`、`/query-proposals/{id}/apply` | 启动提案/澄清与接受修改；显式 base_revision；生成动作也可在现有查询上发起 |
| `/queries/{id}/executions` | 指定 revision、参数、request_key 启动；读取历史 |
| `/executions/{id}`、`/executions/{id}/cancel` | 读取状态/受控错误、取消；request_key 重试返回原执行，相同 key 不同输入返回冲突 |
| `/results/{id}`、`/results/{id}/rows` | 读取元数据和有界分页；不暴露路径，权限不能由 result_id 推导 |
| `/chart-recommendations` | 指定 result_id 获取候选；不必生成图表 |
| `/charts`、`/charts/{id}`、`/charts/{id}/render` | 保存/读取 revision，显式渲染；受控图表资源读取沿用项目授权 |
| `/dashboards`、`/dashboards/{id}`、`/dashboards/{id}/refresh`、`/dashboards/{id}/batch` | 保存/读取固定版本组合，启动刷新，读取上次完整成功批次 |
| `/dashboard-layout`、`/executions/{id}/cards/{card_id}` | 确定性布局建议、读取已成功发布的批次卡片 |

创建返回 201，长任务启动返回 202，revision/输入指纹冲突返回 409，合同错误返回 422，跨项目/不存在返回 404。Q1 轮询上述执行状态，不新增 SSE 事件名或修改 MCP 协议；旧接口保持原含义。

## 8. 持久化、恢复与兼容

已在应用数据库同目录新增 `analyst_workspace.db`（Q1/Q2 原为 v2；C1～C3 已增量升级 v3）与受管 `analyst_workspace/` 产物目录。使用已有 SQLite 和数据处理依赖，不增加外部服务、端口或包。v1 升级前通过 SQLite backup 生成同目录 `*.v1-<id>.backup`，v2 只增看板表和索引，不重写 Q1 资产。人工备份仍需包含应用库、分析库及受管文件，不能仅依赖自动数据库副本。

| 表 | 关键字段与约束 |
|---|---|
| queries | id、project_id、owner_id、revision、created_at；服务检查项目归属 |
| query_revisions | query_id + revision 主键、定义 JSON/schema_version、作者、created_at；不可覆盖 |
| query_proposals | id、project_id、query_id/base_revision（新建可空）、内容/状态、已应用查询；接受与保存事务化，运行身份通过 workspace_operations 关联 |
| workspace_operations | query/proposal/chart/dashboard 共用运行表；对象/revision、冻结输入/指纹、request_key、状态、Runtime/Session 绑定、输出/错误；幂等键与活动对象唯一约束 |
| result_snapshots | id、execution_id 唯一、字段/范围/检查 JSON、受管 artifact 引用、哈希、schema_version；发布后不可变 |
| charts | id、project_id、owner_id、revision；渲染引用从成功 operation 读取 |
| chart_revisions | chart_id + revision 主键、query revision/result_id、声明式 spec/schema_version、作者；不可覆盖 |
| dashboards / dashboard_revisions | 项目归属、head revision、图表版本列表、单双列/跨列布局、显式参数映射；修订不可覆盖 |
| dashboard_result_snapshots | 同一批次的多个结果元数据，与整批 operation 在同一事务内提交；Q1 结果表保留原格式 |

外键约束、索引与 JSON schema_version 随实现一起验收；旧程序不读取此库。首版结果文件沿用现有可用数据格式，日期/时区/Decimal/null 的持久往返需测试，不能仅验证 DataFrame 可显示。

应用库仍负责 Project/Session/原 Evidence，新库是这些协作对象的唯一 writer，不复制来源密码。跨库不承诺原子事务；Q1 结果元数据/SQL/质量检查可在新库一起提交，EvidencePack 引用可选。未产生调查验收就不标 verified；若动作明确要求 EvidencePack，则写入失败必须使该动作失败。

首版只支持单 Runtime 进程，与现有分析存储边界一致。应用总容量和单次结果字节上限受控；达到上限应拒绝新保存并保留旧资产，不静默清理有引用的数据。文件缺失/哈希异常显示结果不可用，不自动重查来源冒充历史快照。

备份需停止接收新动作、等待或取消活动 worker 后，保留应用数据库、新 workspace 库与受管产物的一致副本；已有 analytics 库依原合同一起保留。恢复不自动重放中断动作。Q1 不实现删除资产、TTL 或后台 GC；这类能力后续单独定义引用检查与删除边界。

## 9. 分期与验收

| 阶段 | 用户可见交付 | 退出条件 |
|---|---|---|
| Q0 本文 | 可审阅的协作、SQL、对象、接口、存储、回滚合同 | 静态事实和文档引用一致；明确 Q1 Level 2 范围 |
| Q1a 查询闭环 | 提案/澄清、人工编辑、执行、预览、保存与重开 | 来源/版本/完整性/发布/授权合同通过；SQL-only 正常终结 |
| Q1b 单图闭环 | AI 推荐、人工改图、保存、重开 | 复用结果不查库；字段兼容、失败保留旧图；完成第 1 节完整旅程 |
| Q2 看板组合 | 多图组合、布局、参数映射、手动刷新 | 已按第 11 节单独授权实施；批次发布与多图去重已有自动化 |
| Q3 增强 | 更多图形、复杂筛选、调查与评测扩展 | 根据 Q1/Q2 真实使用反馈决定，不预设全面重构 |

Q1a/Q1b 是同一个最小产品切片，代码提交可分批，但只有查询页或只读图表卡不能宣布 Q1 完成。

| 验收 ID | 可观察行为 | 验证边界 |
|---|---|---|
| COL-001 | 人工与 Agent 以相同查询 revision/参数经同一 Runtime 得到相同结果；无图模式正常成功 | 临时 SQLite/DuckDB + 注入 Fake Model + Runtime |
| COL-002 | 提案基于旧 revision 时接受失败；AI 不覆盖用户未保存编辑；人工 SQL 修复需接受 | 服务/API + 前端状态 |
| COL-003 | 原生参数绑定拒绝缺失、额外、非法类型和标识符参数；DDL/DML 被共享边界阻断 | 真实 SQL + API |
| COL-004 | 取数边界覆盖少于/等于/超过上限、用户 LIMIT、子查询 LIMIT、空结果及 unknown；预览不成为全量分析 | 数据库/工具合同 |
| COL-005 | 保存/序列化失败使新操作及 Runtime 失败；旧结果保留，取消/超时迟到不发布 | Runtime + 临时文件系统 |
| COL-006 | 同查询双启动和重试幂等正确；不同参数/旧 revision 迟到不覆盖新展示 | 两连接事务 + Runtime |
| COL-007 | 图表类型/标题/格式改变不查来源、不调模型；改变粒度或业务过滤生成查询提案 | 真实 renderer + 记录边界调用 |
| COL-008 | 新结果字段不兼容阻止绑定；空值/重复列名/数值精度处理不失真 | 查询与图表合同 |
| COL-009 | 关闭原 Session 后仍能打开项目查询/图表；其他项目不能读结果文件或图表资源 | API + 浏览器 |
| COL-010 | 重启显示 interrupted，文件缺失明确失败，旧收入看板与聊天接口兼容 | Service/Runtime 回归 |
| COL-011 | 无模型配置明确失败，不回退 Fake；真实 runner 不接触 reference SQL/答案 | 模型边界合同 |
| COL-012 | 自然语言 → SQL 修改 → 结果 → 推荐图 → 人改图 → 保存 → 重开完整可操作 | 合成数据浏览器旅程 |

自动化沿用 `scripts/test.py`、`tests/automated/`，使用现有 Conda 环境。优先从应用服务、HTTP 和 Runtime 公开边界验证，Fake 只替换模型/外部依赖，不逐层 mock；旧收入域测试保留。实施后运行定向合同与 fast，前端独立 TypeScript/构建及合成浏览器旅程；真实外部库和模型结果单独记录。

公开评测放在相同 QueryWorkspace 路径下：先小规模 SQL-only 验证正常完成、评分和成本，再接完整分析。分析题保留多步查询/计算/验证；图表只在题目要求时执行。当前“首个 SQL 完成后 cancel”的脚本不能充当完整 Agent 分数。Fake 通过率、公开子集和官方完整成绩分别标注，不因产品拆分重新命名旧分数。

## 10. Q1 实施影响、风险与回滚

本轮用户已授权并实施以下 Q1 Level 2 工程范围：

- 新增上述 workspace 存储与产物目录，增加项目级 HTTP API；不迁移旧收入定义、聊天消息或数据源内容。
- 新增 workspace Runtime 操作引用/Executor 与可选终结回执；原调用默认值与公开 SSE/MCP 事件合同保留。
- 为现有 DBConnector/ReadSqlTool 增加原生值绑定和可证明的有界取数策略；小步复用 SQL 修复与检查，原 Legacy 默认行为继续回归验证。
- 为已有 renderer 提取可共享内核，新增项目内查询/图表编辑入口；第一版用已有控件/文本编辑能力，不新增编辑器依赖或更改构建配置。
- 新增上述自动化与合成浏览器验收；不连接生产数据库、不真实模型跑费、不打包/部署、不改鉴权策略或 AGENTS.md。真实模型小批量验证另列固定题目、模型和费用上限。

主要风险：SQL 业务含义在修改中漂移、截断被误当完整、保存失败仍报成功、用户修改被迟到提案覆盖、图表绑定错误/精度损失、跨库与文件恢复不一致。分别由 revision/确认、完整性证据、终结回执、冲突检查、图表合同和受管发布/备份约束验收；不能仅以 SQL 执行成功证明分析正确。

工程回滚方式：按 Q1 独立提交撤销入口/Router/Executor 接线，先停止新 workspace 动作并等待 worker 退出；保留新库与受管文件，旧版本忽略新数据，不执行 DROP、删除或降级迁移。DBConnector 快照策略为可选路径，DuckDB 共享只读配置需整体处理以避免混用冲突；renderer 保留旧 Adapter。回滚后验证原聊天、只读查询和收入看板。若结果已写入，不能用恢复一份旧应用库的方式静默丢掉其他现有业务修改。

文档回滚只撤销本轮新增设计与链接/目标说明，不用整文件 checkout 覆盖既有修改。后续实现发现与本文不符时，更新同一合同并报告差异，不把 TARGET 改成 CURRENT，直到对应验收真实通过。

## 11. Q2 已确认的实施范围

Q2 已获用户明确授权并实施：在项目内添加通用看板，选择最多 8 个已保存图表，人工添加、移除、排序并选择单列或双列布局；提供无需模型调用的布局建议。看板保存不可变 revision，固定引用图表与查询版本，不追随各对象的最新版本。公共参数以名称显式映射至每张卡片的查询参数，校验类型和枚举允许值，不自动猜测日期口径。

一次手动刷新冻结看板版本、全部图表/查询版本、参数值与来源指纹；相同查询版本和参数仅执行一次。所有取数和渲染复用 Q1 服务与 QueryRuntime，受整批 90 秒预算、取消和只读授权约束。成功批次作为整体发布；任一卡失败均保留上次完整成功批次，展示本次失败，禁止混用新旧卡片。刷新不改写原查询、图表或看板 revision。缺失字段显示需要重新绑定；旧卡片继续标注原查询时间。

影响：向独立 workspace 库添加看板定义/修订和批次结果表，存储版本从 1 升至 2，迁移只增表、不删除或重写 Q1 数据；增加看板保存、读取、刷新及已发布卡片读取接口；在项目工作区添加看板编辑入口。不更改原收入看板、鉴权、公开 SSE/MCP、依赖、部署或业务来源。

验收：多图保存重开、参数映射、同查询去重、版本冻结、失败保留旧批次、取消/超时不得迟到发布、跨项目资源隔离，以及实际浏览器排序/布局/刷新旅程。风险主要在批次一致性、查询重复与引用漂移，通过冻结输入、事务发布和真实本地数据库合同测试控制。回滚时停止并等待 workspace 动作结束，撤销 Q2 接线，保留新增表和产物；保留接受 v1/v2 的存储兼容 Reader，Q1 路径忽略看板表，禁止 DROP 或删除历史资产。实施前为 workspace 库及受管产物保留一致副本。

## 12. 当前实现、验收与剩余边界

`CURRENT` · last_verified：2026-10-24。Q1 与 Q2 均已按本轮授权实施，以下为代码与运行证据；上文目标合同中的增强行为未据此自动成为当前能力。

| 边界 | 当前实现与证据 |
|---|---|
| 查询、提案、结果 | `analyst_contracts.py`、`analyst_store.py`、`analyst_workspace.py`；结果与 Session 文件解耦，revision 冲突不覆盖人工内容，模型只在提案阶段调用 |
| 执行与发布 | `workspace_executor.py`、QueryRuntime 的 PublicationReceipt；存储回执失败将成功降级，取消/超时不能迟到发布 |
| 原生只读 SQL | DBConnector.execute_snapshot + ReadSqlTool；SQLite/DuckDB 真实合成来源，游标 cap+1，不改写用户/子查询 LIMIT；重复字段拒绝、Decimal/大整数精确持久化 |
| 图表 | 共用 declare_renderer.chart_figure；HTML 内嵌 Plotly 与 CSP，可离线打开；改型/标题/颜色/格式不查询来源、不调用模型；空结果不造零 |
| 通用看板 | `dashboard_workspace.py`；最多 8 卡、固定引用、显式参数映射、单双列/跨列、确定性布局建议、相同取数去重、整批事务发布及历史成功保留 |
| 项目 UI/API（2026-10-24） | 当时默认查询与图表，并新增协作看板。现由第 14 节的协作分析接续。`routers/workspace.py` 为薄 Adapter；结果/卡片资源均检查项目所有权，不返回物理路径 |

验证命令：现有 Conda 环境中运行 `python scripts/test.py fast` 与 `coverage`，各 **373 passed**，statement + branch 综合覆盖率 **39.0%**。本机通用 pytest 临时目录权限不匹配，实际命令额外指定独立 `--basetemp=.test-results/<run>`；未改测试配置。定向运行 query/dashboard integration 与 HTTP 测试；TypeScript 无增量检查及 Next 生产构建通过，现有 TypeScript 5.0.2 低于 Next 推荐版本的提示保留，未升级依赖。

合成浏览器旅程位于 `tests/automated/e2e/analyst_workspace_browser.cjs`，配套 `analyst_browser_host.py` 使用独立测试目录和模型网络边界替身。已验证真实登录、提案到达期间的新 SQL/参数编辑不被覆盖、原生参数运行、单图改型与保存、多图映射/排序/布局、两次参数刷新及重新打开；1440/768/390px 无页面横向溢出、页面错误 0。记录一次直接查询、三次单图渲染、两次看板刷新；服务测试另外断言每批同查询只取数一次。浏览器脚本为显式手动验收，不属于默认 fast/CI 自动启动服务。

实际约束与原设计的差异：

- 提案当前最多一次 PLAN 模型请求，使用最多 8 张相关表的元数据与问题/旧 SQL，不读取数据样本，不自动消费 MetricRegistry 或整个业务知识库。澄清需补充问题后重新提案；不保证自动解决任意多表 SQL。没有真实模型配置时失败；真实模型质量、费用与公开 benchmark adapter 尚未验收。
- 图表与布局为确定性建议，未调用旧推荐器的隐式 LLM 增强；更多图形、自由公式、双向可视化 SQL Builder、全局 Agent 资产工具与定时刷新仍为 TARGET。保存查询不是发布正式指标，计算成功不证明业务语义或因果正确。
- 首版新执行链仅开放 SQLite/DuckDB；MySQL/PostgreSQL 需要资源/超时与真实连接器验收后再开放。所有 DuckDB DBConnector 统一 read_only 与禁用外部文件访问，以避免 Legacy 和新工作台同时连接时配置冲突；这是共享连接策略变更，已加入来源共存测试及原链回归。
- 每条 SQL 30 秒、工作流 90 秒；元数据最多 8 张表，每个查询边界 12 次工具调用、2 次 SQL 尝试。一个看板最多 8 卡，共享整批 90 秒，不承诺多条 SQL 的同一事务时间点。批次显示参数与每卡实际取数时间。
- 结果上限 1000 行、单份 JSON 2MB、产物总量 200MB。超限/文件缺失/哈希失败明确报错；文件落盘而事务未提交产生不可公开 orphan，首版无删除或后台 GC。Decimal/大整数的表格与快照保留精度，绘图坐标可作浮点近似。
- 仍为单 Runtime 进程；应用库与 workspace 库没有跨库事务。升级部署前一致备份应用库、analytics 库、workspace 库及受管文件；v1 自动数据库 backup 不替代完整备份。Q2 回滚应撤销 UI/API/执行接线，**保留接受 v1/v2 的存储兼容代码和新增表**；不要将旧 v1-only Reader 直接指向 v2，也不要为了降级覆盖后续产生的 Q1 数据。回滚到整个 Q1/Q2 之前的版本则完全卸载 workspace 接线并保留新库/文件。

本轮未更改依赖、构建/测试配置、鉴权策略、SSE/MCP 事件、部署方式或 AGENTS.md，未连接生产来源或部署。漂移触发器：查询/参数/字段/批次、存储版本、方言/驱动、Runtime 发布合同、模型边界或相关 UI 变化后重新验证。

## 13. 2026-10-24 设计接续提案（已实施）

2026-10-26 用户确认以“AI 主动推进、分析师随时介入”为产品交互方向：初始页面从业务目标开始，AI 发现结构并填写大部分字段，人审阅关键口径和证据，需要时展开专业工具。聊天与编辑器必须操作同一份草稿/资产，人工修改后 AI 从新状态继续。看板只是可能成果之一，不要求每个问题完成整个出图链。

具体 C1～C3 旅程、共享草稿、父 Runtime、协议/存储影响、验收和待确认 Level 2 范围见 [聊天协作设计](CHAT_COLLABORATION_DESIGN.md)。Q1/Q2 当前实现不等于该聊天融合已经完成，已有 373 项离线结果只代表第 12 节的验证边界。

## 14. 聊天协作接续（2026-11-03）

项目默认入口现为对话；原专业查询/图表/看板能力从折叠“数据与工具”保留。C1～C3 的共享草稿、父 Runtime、workspace_ref、按需编辑与恢复已接线，不改变本方案 Q1/Q2 的独立接口及整批刷新合同。新存储为 v3，v1/v2 升级前自动 SQLite backup，原资产/结果不重写。当前验收和剩余边界以 `CHAT_COLLABORATION_DESIGN.md` 第 9 节与 PROJECT_CONTEXT 为准，前文 373 项是 10-24 的历史验收。
