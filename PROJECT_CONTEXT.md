# OpsMind Project Context

> 用途：保存当前、可验证、对后续 Agent 有长期价值的项目事实。  
> 当前基线为 v0.7.0 本地预览。各条目保留其验证日期，当前里程碑见 [HANDOFF](HANDOFF.md)。
> 维护规则：以当前代码、测试和真实探针为准；事实变化时更新原条目，不追加相互冲突的旧结论。

## 1. 产品与主线

### CURRENT

- CURRENT（2026-12-04）：FastAPI、Web 和 Electron 的本地版本元数据统一为 `0.7.0`。`/api/health` 与 OpenAPI 使用 FastAPI 的同一版本值。证据：`src/api/main.py`、`frontend/package.json`、`desktop/package.json`、`desktop/package-lock.json`。
- CURRENT（last_verified：2026-11-03）：项目以对话表达目标，AI 读取授权结构、填写查询/图表/看板草稿；卡片和专业编辑器按需展开，人工修改同步后进入下一轮。可选 `ChatRequest.collaboration` 与 `workspace_ref` 已接线流式/历史；普通及显式调查仍委托已有路径。看板审阅保存后从专业入口显式整批刷新。证据：`CHAT_COLLABORATION_DESIGN.md` 第 9 节、`chat_collaboration.py`、`ProjectCollaboration.tsx`、协作集成/HTTP/浏览器测试。漂移触发器：草稿、消息、Planner、Runtime 或项目入口改变。
- CURRENT（last_verified：2026-11-03）：项目默认“协作分析”；从折叠的“数据与工具”进入原“查询与图表”，支持自然语言 SQL 提案/澄清、接受前审阅、人工 SQL/口径/参数编辑、保存版本、独立结果快照、确定性图表建议及表格/柱/折线编辑。“协作看板”支持最多 8 张固定版本图表、排序、单双列/跨列布局、显式公共参数映射及整批手动刷新。相同查询版本和参数去重执行，全部成功才发布，失败保留旧批次；各 SQL 并非一个数据库事务快照。原固定收入页签仍保留。证据：`ANALYST_WORKSPACE_DESIGN.md` 第 12 节、`src/services/analyst_workspace.py`、`dashboard_workspace.py`、`frontend/components/database/AnalystWorkspace.tsx`、`DashboardWorkspace.tsx`；漂移触发器：资产/参数/批次合同或项目入口改变。
- OpsMind 当前主应用是 `FastAPI + Next.js + DuckDB + 独立 Docker Sandbox`。
- CURRENT（last_verified：2026-10-21，TypeScript、Web 生产构建、7 项 Node 离线测试与 1440/768/390px 浏览器检查）：`/landing` 首屏展示复用正式 `AnalyticsWorkspace` 与 `Sidebar` 的真实产品界面。工作区注入完整的页面内合成数据 client，所有操作都不回退至真实 API；侧栏为 inert 只读预览，跳过数据加载、会话恢复和偏好写入。展示视角聚焦看板、口径、证据与重跑，保留正式组件的控件与样式；示例时间固定按 Asia/Shanghai 显示，避免静态页面在不同时区水合不一致。仅提供 9/10 月各两个 14 天期间的预置快照，未支持的自定义口径/日期显式报错且保留旧结果；刷新页面重置，不查询业务数据、不调用模型。工作台入口沿用现有登录/首页路由，metadata 与 FAQ 保留单源、手动刷新、模型传输和安装包未发布边界。真实后台/登录 E2E 未重跑。证据：`frontend/app/landing/page.tsx`、`layout.tsx`、`frontend/components/landing/AnalysisPreview.tsx`、`AnalysisPreview.module.css`、`analysis-preview-data.ts`、`analysis-preview-data.test.cjs`、`frontend/components/database/AnalyticsWorkspace.tsx`、`frontend/components/sidebar/Sidebar.tsx`；漂移触发器：产品组件、数据 client、展示交互或分发入口改变。
- 生产查询入口是 `src/runtime/` 中的进程级 `QueryRuntime`；`OpsMindCore.process_query()` 仅保留同步兼容入口。
- 查询路径包括 CHAT、RAG、SCHEMA、MIXED 和 Agent/ReAct。
- DataSpace 是数据文件与知识资产的物理隔离边界。
- Data Project 已是一级对象：一个项目拥有一个 Primary Source（外部数据库或 DataSpace），Session/Task 引用项目；Legacy 与 Harness 共用来源解析。项目 → 会话侧栏及完整创建弹窗已有实现。详细兼容、来源验证与回滚见 `DATA_PROJECT_DESIGN.md`。last_verified：2026-10-10（代码静态核对，合成数据项目/会话路径上一轮验证）；证据：`src/services/data_project.py`、`src/api/routers/data_projects.py`、`frontend/components/sidebar/Sidebar.tsx`、项目路由。漂移触发器：来源模型、Resolver 或项目 UI 变化。
- Knowledge Base 由 semantic、relation、quality 三层组成。
- 所有数据库 SQL 入口应复用 `src/services/db_engine.py` 的只读安全链。
- `sandbox/main.py` 是由主应用通过 HTTP 调用的独立 FastAPI 服务。
- Session 删除采用 `is_active` 软删除；公开读取、更新和再次删除均把已删除 Session 视为不存在，用户间 Session 访问返回 404。
- Evidence 列表和详情按当前用户过滤；`/chat/stream`、`/chat/stop` 在注册或操作运行态前校验 Session 所有权；Context cache 不能绕过带 `user_id` 的所有权检查。

证据：`src/api/main.py`、`src/main_workflow.py`、`src/agent.py`、`src/api/routers/chat.py`、`src/api/routers/evidence.py`、`src/services/context_manager.py`、`src/services/evidence_pack.py`、`src/services/dataspace.py`、`src/services/knowledge_base/`、`src/services/db_engine.py`、`src/utils/database.py`、`tests/automated/api/test_auth_session_flow.py`、`tests/automated/api/test_authorization_boundaries.py`、`tests/automated/integration/test_context_authorization.py`、`sandbox/main.py`。

### TARGET

- TARGET：更多图形、复杂可视化 Query Builder、自动业务建模、真实模型/公开 benchmark adapter 和定时刷新仍待后续。Q1/Q2 的项目级查询/结果/图表/看板资产链已实现；不能据本地 Fake Model 验收宣称模型 SQL 质量或公开评测成绩。证据：`ANALYST_WORKSPACE_DESIGN.md`；last_verified：2026-10-24；漂移触发器：规划器、模型评测或 Adapter 接线改变。
- 产品方向为可独立承担数据分析任务的 Local-first 工作台，内置 Agent、支持关键节点人工审核，并向外部 Agent 开放同一套基础能力。公司特定口径和流程通过配置或扩展表达；通用指标/方法契约和统一审核闭环仍为 TARGET，当前固定收入模板是参考切片。last_verified：2026-10-10（用户明确的产品边界）；证据：`PRODUCT_STRATEGY.md`。漂移触发器：产品定位、扩展方式或公开工具契约变化。
- 持续看板与可信分析工作台的完整目标包含自动业务上下文、更多指标/方法、Published Warehouse 与定时监控 A4。2026-10-10 用户明确要求实现第一版；单 Primary Source 上的固定收入 A1～A3 已形成可操作闭环，具体 CURRENT 与限制见下文。多源 M0～M4 和真实模型评测 M5 仍为后续范围。证据：`ANALYTICS_WORKSPACE_DESIGN.md`、`PRODUCT_STRATEGY.md`；last_verified：2026-10-10。漂移触发器：产品优先级或指标/看板/调查合同改变。
- 目标产品单元是 `Data Project + Task + Run + Evidence + Artifact`。
- 2026-09-26 确认的多源目标是多个只读 `Sources` 与一个 `Managed Warehouse`。首个切片使用一个只读 MySQL 和多个 Excel/CSV，经 Profile、Plan/Diff、Approval、Stage、Test/Reconcile 后发布到本地 DuckDB；发布后刷新 Project Context 并由 Agent 调查。外部来源默认不执行 DDL/DML，构建失败保留上一发布版本。完整产品流程尚待实现，目标合同见 `MANAGED_WAREHOUSE_BUILDER_DESIGN.md`。
- 受管构建的运行状态、计划和测试应显示在 Data Project 内；普通客户端不恢复独立 Task Center。
- Web、CLI、MCP 和其他 Adapter 必须复用统一 Agent Runtime。

证据：`PRODUCT_STRATEGY.md`。该文件描述目标，不代表所有能力已经实现。

## 2. Runtime 状态

### 协作查询与通用看板 CURRENT

- CURRENT（last_verified：2026-10-24）：`WorkspaceQueryExecutor` 在现有 Analytics/Harness/Legacy Executor 外识别有类型的 query/proposal/chart/dashboard 操作，共用 QueryRuntime 的授权、取消、超时与唯一终态。workspace 成功或澄清需 PublicationReceipt；发布失败、缺失回执或异常将成功降级为失败，不能升级取消/超时。旧 finalizer 返回 None 的行为保持兼容。证据：`src/runtime/query_runtime.py`、`workspace_executor.py`、`factory.py` 及 finalizer 合同测试；漂移触发器：Runtime 终态/委托/发布合同变化。
- CURRENT：查询执行经 ToolGateway → ReadSqlTool → DBConnector.execute_snapshot，值参数原生绑定，SELECT/WITH 校验、重复列检查、游标 cap+1 判定完整性，SQL 30 秒、工作流最多 90 秒。最多 8 张表的结构上下文、12 次工具调用、2 次 SQL 尝试；提案最多 1 次模型请求。AI 来源允许有界词法修复，人工 SQL 不自动改写。仅 SQLite/DuckDB 启用快照执行；MySQL/PostgreSQL 在新路径 fail closed。所有 DBConnector DuckDB 连接统一 read_only 与禁用外部文件访问，避免旧/新连接配置冲突。证据：`db_engine.py`、`agent_harness/tools.py`、`analyst_workspace.py` 及源共存/边界测试；漂移触发器：方言、驱动、预算、参数或取数策略变化。
- CURRENT：独立 `analyst_workspace.db` v3 保存查询/图表/看板修订、提案、操作、结果元数据，以及会话状态/共享草稿/协作轮次；受管 `analyst_workspace/` 保存原子落盘和哈希校验的 JSON/HTML。v1/v2 升级前自动 SQLite backup，迁移只增表/索引。结果单份 2MB、产物总量 200MB，无自动删除/GC；重启将遗留活动操作标 interrupted，禁止自动重放。只支持单 Runtime 进程，备份需暂停新运行、等待 worker，保留应用库、analytics 库、新库与受管文件一致副本。物理路径/凭证不回传。证据：`analyst_store.py`、迁移与文件失败/取消测试；漂移触发器：格式、迁移、存储或恢复变化。
- CURRENT 验证：fast 与 coverage 各 373 passed，综合覆盖率 39.0%；真实临时 SQLite/DuckDB、只替换模型网络边界；浏览器旅程覆盖迟到提案保留编辑、参数、改图、看板映射/排序/刷新/保存重开，1440/768/390px、无页面错误。无真实模型、外部数据库、生产部署、安装器或公开 benchmark 成绩；完整性表示这条 SQL 输出已取完，口径确认和入仓完整性另计。证据：`tests/automated/integration/test_analyst_workspace.py`、`test_dashboard_workspace.py`、`tests/automated/api/test_analyst_workspace_http.py`、`tests/automated/e2e/analyst_workspace_browser.cjs`、`.test-results/`；last_verified：2026-10-24；漂移触发器：上述合同/控件/来源与验证入口改变。

### 聊天协作 C1～C3 CURRENT

- CURRENT（last_verified：2026-11-03）：`CollaborationQueryExecutor` 在同一父 Run 内复用查询/渲染内核；90 秒、6 个动作、3 次 SQL、24 次工具、初始最多 8 张表。模型只产生有界动作，业务确认仅来自绑定 revision 的鉴权审阅；人工 SQL 不自动修复，参数/SQL 改变后不能复用不匹配结果绘图。固定结果上的标题/颜色/图表类型修改不重新查库。
- CURRENT：AI worker 只 staging，finalizer 经 PublicationReceipt 发布；同一 workspace 事务提交资产/操作/快照/草稿/轮次，并检查人工草稿与资产 head。共享草稿 CAS 与同 request_key 内容哈希共同防冲突/重放。应用消息库单独幂等投影；失败保留权威 turn，GET conversation 或同键重试只补消息。重开不会重查历史来源；无跨库原子事务或自动 GC。
- CURRENT 验证：SQLite/DuckDB 集成与 HTTP/SSE、7 步零模型 scenario、Web/Electron 真实 preload 隔离窗口完整旅程通过，覆盖人工改参、下一轮读取、迟到计划/双窗口冲突、查询不出图、改图保色、看板审阅/保存/重开及 1440/768/390px。桌面 Node 10 项与 Web/桌面前端构建另行检查。fast 与 coverage 各 401 passed，综合覆盖率 40.0%；Web/桌面前端构建、桌面 Node 10 项、前端 Node 7 项及原专业工作台浏览器回归通过。真实模型质量、外部数据库、完整 Supervisor 专用端口启动、安装器与生产未验收。证据：`tests/automated/integration/test_chat_collaboration.py`、`api/test_chat_collaboration_http.py`、`scenarios/chat_shared_draft.json`、`e2e/chat_collaboration_browser.cjs`；漂移触发器：协议、存储、发布/恢复或 UI 旅程改变。

### 分析工作台 CURRENT CODE / TARGET 边界

- CURRENT CODE（静态核对，2026-10-09）：`src/services/metric_registry.py` 与 `src/api/routers/metrics.py` 保存文字公式、枚举和规则；`enrich_schema_context()` 有实现，但本轮 `src/` 搜索未找到分析主链调用。`ContextualInvestigationPlanner` 接收显式 metrics 输入；不能据此认定正式口径已自动用于查询。`Hypothesis` 当前仅有编号和陈述；双 SQL 数值核验不证明口径或因果正确。
- CURRENT（功能 last_verified：2026-10-10）：从项目详情的“数据与工具 → 指标与看板”进入固定收入分析。用户从真实结构映射订单/退款、状态、日期、金额与可选单一维度，保存并显式确认 RevenueDefinition revision；手动刷新比较等长、不重叠的期间，执行质量检查、分组/独立汇总及贡献对账，保存不可变快照。调查继承指定快照，方法重跑重新取数及判定；活动/投放原因无证据时为 inconclusive。SQLite/DuckDB 合成链路与浏览器操作已验证，不依赖模型。
- CURRENT：`AnalyticsWorkspace` 为应用 Service；项目 owner、对象所属项目与 Session 在执行/读取/发布前校验；`AnalyticsQueryExecutor` 委托普通 Legacy/Harness 请求。SQL 通过 ToolGateway → ReadSqlTool → DBConnector 只读安全链；已有 Chat/SSE、Metric Registry 和 Harness Hypothesis 类型未改写。
- CURRENT：应用数据库同目录的 `analytics_workspace.db` 为独立 SQLite v1，AnalyticsStore 是唯一 writer。确认定义不可变；成功发布在事务中切换 latest_successful，失败/取消/超时不替换上次结果；初始化把遗留 pending/running/finalizing 标记 interrupted，不自动重放。应用 Session/Evidence 与分析库之间没有跨库事务，证据保存失败阻止发布。仅支持单 Runtime 进程；备份/恢复需停止新运行并同时保留两个数据库的一致副本。
- CURRENT 限制：固定收入模板，金额范围、同币种和来源日期时区由用户确认，完整截至由用户声明；不自动转换币种/时区或证明入仓延迟。SQLite 动态类型脏金额、SQLite/DuckDB 无效日期会拒绝发布。MySQL/PostgreSQL SQL 模板尚未真实联调，映射日期须为原生 DATE/TIMESTAMP。保存查询与聚合快照，不能重建变化后的外部源。
- TARGET：自由指标/方法编排、模型口径提案、自动质量/完整性画像、A4 监控及 Published Warehouse 集成。首次切片不会把旧 Chroma 指标自动升级为确认定义。
- 证据：`src/services/analytics_workspace.py`、`analytics_store.py`、`revenue_analysis.py`、`src/runtime/analytics_executor.py`、`src/api/routers/analytics.py`、`frontend/components/database/AnalyticsWorkspace.tsx`、`tests/automated/integration/test_analytics_workspace.py`；last_verified：2026-10-10。漂移触发器：存储版本、收入模板/方法、来源身份、Router、Runtime wrapper 或发布/恢复行为变化。
- 证据：`src/agent_harness/local_planner.py`、`src/agent_harness/protocol.py`、`src/agent_harness/model_planner.py`；验证命令：搜索 `metric_registry|lookup_metric|enrich_schema_context` 与读取上述契约。漂移触发器：指标 API、Context provider、Planner/Verifier 或持久看板接线改变后重新验证。

### CURRENT

- `src/runtime/factory.py` 为一个应用 Core 创建唯一进程级 `QueryRuntime`；Web、MCP、飞书和 BIRD/quick/SQL-only 评测 Adapter 复用该入口，AST 门禁禁止重新直调 `process_query()`。
- Runtime 在注册 Run 前校验 Principal 与 Session owner；同一 Session single-flight，不同 Session 使用独立 Core、ContextManager、Agent 和 DataEngine scope 真并发。
- `/chat/stream` 和 `/chat/stop` 不再拥有活动 Run registry；取消或超时后，worker 真正退出前 Session lease 不释放，迟到 success 不覆盖 cancelled/timed-out 终态。
- Runtime 事件有严格递增序号、唯一终态和默认 256 条有界缓冲；SSE keepalive 与 legacy 事件名仍属于 Web Adapter。
- Core、Agent 和 DataEngine 已迁移的 Artifact 每个 Run 使用 `run_id` 命名；Matplotlib 仅串行静态渲染临界区，避免不同 Session 同秒覆盖文件或共享渲染状态。尚未纳入统一 Artifact registry 的 Provider 产物不能据此视为已完整隔离。
- 普通 Legacy 消息仍由 Core 单点写入，Runtime 不双写。Agent 只返回 Evidence draft；Core 先保存真实 assistant message，再用其自增 ID 在同一项目数据库事务中写 Evidence + event。分析工作台路径由 AnalyticsWorkspace 在 authoritative success 后单点写实际消息、Evidence 与分析状态，失败不发布成功快照。取消/超时禁止迟到写入。
- `OpsMindCore.process_query()` 的位置参数、callback 和 legacy result 字典继续兼容尚未迁出的直接 Python 调用。
- 默认 Legacy registry、事件和 `run_id` 仍只在单进程内有效；Harness opt-in 已有本地 SQLite RunStore、checkpoint 和 resume，但仍没有跨进程 lease 或多 Uvicorn worker 协调。外部 Provider 取消仍是协作式。
- MCP `analyze_data` 当前使用固定服务 Principal `mcp_client`，只适合可信本地边界；API key 尚未映射到独立用户身份，不能据此宣称 MCP 多租户隔离。

### TARGET

- 统一 QueryRuntime/Product Run 的持久 journal、Artifact registry 与多进程 lease 仍未完成。已有 Harness checkpoint/resume 和独立 Agent Mode Task/Step DAG、rerun，不能将这两层写成不存在，也不能据此宣称统一跨进程恢复已经完成。
- MCP 当前仅完成 Runtime Adapter 统一，协议仍是手写 JSON-RPC；官方 MCP SDK、stdio/Streamable HTTP 和 Project/Run resources 尚未实施。
- 具体实现、兼容边界和后续退出条件见 `QUERY_RUNTIME_DESIGN.md`。

漂移触发器：`src/api/deps.py`、`src/api/routers/chat.py`、`src/main_workflow.py` 或 `src/agent.py` 的运行状态所有权发生变化后重新验证。

### Agent Harness CURRENT

- CURRENT（2026-10-13）：`claim_graph.py` 提供运行期不可变事实/假设/结论依赖内核：自身证据与独立 verdict、条件假设、传递失效、证据指纹变化、版本修订和报告投影。Harness VerificationReport 发布叶子 Claim 时已使用此内核；前提恢复不会自动恢复下游旧结论。当前不持久化图，不新增 Claim/SSE/API 字段，不自动监测源变更；通用模型依赖提案、方法验收、跨会话重验和审核 UI 仍为 TARGET。证据：`src/agent_harness/claim_graph.py`、`verification.py`、`tests/automated/unit/agent_harness/test_claim_graph.py`；漂移触发器：Claim 合同、verdict、证据/版本或持久化接线改变。
- CURRENT（2026-10-13）：后台 Task 所有权读取已修复；Planner/Verifier/Step 结果提交在写事务内校验 token/到期时间，过期且尚未重新认领也不能提交。HTTP 自定义 steps/plan 不能覆盖服务器确认的用户/会话身份。FastAPI Task 调度器使用 QueryRuntimeTaskVerifier，实际读取 owner/session 匹配且 verified 的 Evidence Pack；报告引用必须来自已验收调查。现有 Step 结构检查执行，未知检查进入 WAITING_INPUT。输出字段和引用存在不证明因果；默认独立 DeterministicVerifier 仍仅做结构验收。证据：`src/agent_tasks/store.py`、`src/api/task_runtime.py`、`src/api/routers/tasks.py`、`src/api/main.py`、`tests/automated/integration/test_agent_task_runtime.py`；漂移触发器：租约、状态机、验收器、EvidencePack 语义或 Worker 注册改变。存储 Schema/API/SSE、依赖和部署未变化。

- 2026-08-18 已实现架构路线 Stage 0-7 的本地 Capability Preview。Stage 0 的 10 项版本化 Golden Fake Eval 可零模型成本重复执行；真实 Legacy 模型 baseline 仍需显式 external opt-in，本轮未运行。
- Stage 1 保留不可变 `AgentRunState`、类型化 Action/Observation/Claim、合法转换、预算、取消、`WAITING_INPUT` 和有序 Event；`InMemoryRunJournal` 仍用于短生命周期 sidecar 与测试。
- Stage 2 的 `ToolGateway` 统一执行 ToolSpec、CapabilityGrant、策略、取消、幂等、输出上限和失败分类；catalog/read SQL 复用 `DBConnector` 只读安全链，Agent Graph 不直接执行数据库工具。
- Stage 3 的 `InvestigationGraph` 已接入结构化 Model Planner、调用前预算预扣、取消和最多两次重规划；模型计划、SQL 或核验失败进入受限修正或失败。应用工厂的 Harness 显式调查使用模型规划，直接构造未注入模型的 executor 保留订单/退款确定性 Planner。数据库概览、库表总结等元数据问题使用确定性只读计划，并以两条独立目录计数 SQL 通过同一核验链，避免模型结构化计划失败。最终数字只由 SQL 结果渲染；两条规范化文本不同且结果一致的 SQL 是工程核验，不是业务口径正确性的证明。last_verified：2026-09-17。
- `ContextualInvestigationPlanner` 通过获授权 ToolGateway 默认最多描述 8 张表；`CatalogTool` 的 metadata-only 路径不会执行样本查询。`ProjectContextAssembler` 对 Schema、显式传入的关系/质量/指标/业务说明做允许列表投影、限额和来源指纹，交给 `ContextCompiler`。当前尚未自动读取整个 Knowledge Base；自由文本只拦截明显凭证/路径模式，不是通用 PII 脱敏器。last_verified：2026-09-09。
- Stage 4 的 `ContextCompiler` 生成有界 Context 与可审计 Manifest，大结果使用 Artifact 引用；`SQLiteRunStore` 持久化 State、Event、Checkpoint、Interrupt/Resume、审批和副作用回执，并在恢复时校验版本 Manifest。它是本地单机存储，不依赖 Redis，也不提供分布式协调。
- Stage 5 的 `VerifierRegistry` 和有界验证循环将证据缺失、SQL 结果形状、独立证据和模型评估预算映射为 PASS、限制、补证据、REPLAN、等待或拒绝；无独立证据的关键数字不能进入 verified 输出。
- Stage 6 的 `WarehouseBuildGraph` 支持本地 DuckDB Source Profile、Architect、Approval、Stage、Test、Publish、Recovery 和 Rollback；审批绑定 Plan revision，测试失败阻止发布，产物可生成只读 Investigation 数据库配置。当前能力通过 Python Service 暴露，尚未增加公开 HTTP/CLI 产品入口。
- `warehouse_onboarding.source_profile_from_ingest_report()` 将现有 DatasetIngestor 报告与本地 DuckDB 结构/行数核对，生成流式文件指纹和有界 SourceProfile，排除 CSV 路径和样本值。调用方仍需提供 ModelSpec/TestSpec；计划/审批/操作状态的重启恢复未在本轮实现，不能把已发布产物恢复等同于整个构建流程恢复。last_verified：2026-09-09。
- Stage 7 的 Specialist Worker 具备角色级权限、预算、并发上限、冲突合并、取消和顺序 fallback；默认禁用，只有匹配 Golden 证据的角色才可激活，尚未用真实模型 benchmark 证明生产收益。
- `src/runtime/factory.py` 总是装配严格 `InvestigationQueryExecutor` 并在外围包装 `AnalyticsQueryExecutor`。Web 默认 `legacy`：普通查询委托 Legacy，显式调查因 Harness 未启用而拒绝；`harness` 启用模型规划和 SQLiteRunStore，默认路径为应用数据库同目录 `harness_runs.db`，可由 `OPSMIND_HARNESS_RUN_STORE` 覆盖。桌面 supervisor 显式设置 harness。Web 可移除变量或设 legacy 后重启回退，桌面不能仅靠删除外部变量回退；状态数据保留。last_verified：2026-10-10；证据：factory、runtime_executor 与 supervisor。漂移触发器：装配顺序、strict 策略、运行模式或桌面启动参数变化。
- 应用工厂注入的模型适配器复用现有 PLAN 角色和模型配置，关闭 SDK 隐藏重试；实际网络调用仍是同步、协作式取消。`ChatRequest` 已暴露 `auto`、`ask`、`investigate` 模式，前端可进入显式调查链路。State/Event/SQLite Schema 和公开 SSE 未变。last_verified：2026-09-17。

证据：`src/agent_harness/`、`src/runtime/factory.py`、`tests/automated/integration/test_investigation_graph.py`、`tests/automated/unit/agent_harness/`、`tests/automated/contracts/test_investigation_runtime_executor_contract.py`；2026-08-18 新增 Harness 定向 43/43、Golden Fake Eval 10/10、fast/coverage 187/187（最终复验见测试现状），`src/agent_harness` statement + branch 综合覆盖率 72.1%。

本轮证据（2026-09-09）：`test_adaptive_investigation.py` 验证真实 QueryRuntime/Graph/SQLite/DuckDB 与模型边界替身；`test_catalog_metadata_only.py` 观察实际 SQL，验证结构读取不查询样本；`test_warehouse_onboarding.py` 验证 CSV 导入到受管 staging。完整 fast 237 passed；最后两项非有限数/重复 claim 回归加入后，完整 coverage 239 passed；Harness statement + branch 综合覆盖率 73.3%。未调用真实模型、外部服务或运行 Benchmark。

漂移触发器：`OPSMIND_AGENT_RUNTIME` 默认值、Planner 支持域、State/RunStore Schema、Tool Capability、Warehouse 发布边界、Worker 激活策略或公开 Adapter 发生变化后重新验证。

## 3. 部署与入口

### CURRENT

- Windows 项目运行环境是 Conda 环境 `opmind`，当前验证为 Python 3.10.19；现有启动脚本均调用该环境解释器。测试和依赖诊断必须优先复用该环境，不另建 venv。
- FastAPI 应用入口：`src.api.main:app`。
- 后端开发脚本监听 `0.0.0.0:8000`；本地优先场景不应据此推断默认对外安全。
- 主健康检查：`GET /api/health`。
- Grounding 指标：`GET /api/health/grounding`。
- Sanity Coverage 指标：`GET /api/health/sanity-coverage`。
- Next.js 开发前端通常运行在 `localhost:3000`。
- CURRENT CODE：`desktop/main.js` 的 Electron 宿主通过 `desktop/lib/supervisor.js` 管理本地 FastAPI 与 Next.js 服务，复用同一工作台；监听 127.0.0.1 的 8001/3001，启动前检查端口/构建并等待健康检查，退出时清理自己启动的进程。桌面启动显式启用 Harness；浏览器宿主禁用 Node integration 并启用 context isolation/sandbox。安装包分发和真实桌面启动不属于本次静态核对的验收。last_verified：2026-10-10；证据：上述文件、`desktop/lib/security.js`、`desktop/test/supervisor.test.js`。漂移触发器：桌面进程管理、端口、IPC、启动参数或打包方式变化。
- `/database` 是项目列表/创建入口。`/database/{projectId}` 默认“协作分析”，从“数据与工具”进入“查询与图表”“协作看板”和“指标与看板”。协作资产 API 为 `/api/data-projects/{project_id}/workspace`，固定收入 API 为 `/api/data-projects/{project_id}/analytics`。last_verified：2026-12-04（代码静态核对）；证据：项目页、workspace 和 analytics Router。漂移触发器：项目入口或 Router 改变。
- DatabaseExplorer 使用项目级 connection/schema 接口展示表、字段、主键和有限样例，不提供 SQL 写入口；调查草稿进入该项目会话并使用 investigate。last_verified：2026-10-10（代码静态核对，合成项目/分析浏览器旅程见测试现状）；证据：DatabaseExplorer、frontend/lib/api.ts、data_projects Router。漂移触发器：Schema API 或调查接线变化。外部真实库完整旅程未验收。
- 前端字体变量使用 Windows/系统字体栈，不再在生产构建期间下载 Google Fonts；这保证桌面端离线构建不受字体网络请求影响。
- 仓库跟踪 `frontend/pnpm-lock.yaml`，但 `run_frontend.bat` 仍执行 `npm run dev`，存在包管理器漂移。
- `run_api.bat` 包含个人机器上的绝对 Python 路径，不是可移植入口；知识文件只记录风险，不复制个人路径。
- `deploy.sh` 是现有远程服务器脚本，会配置 Docker、systemd、Nginx 和可选 SSL；它不是目标 Local-first 安装器。
- CURRENT（last_verified：2026-10-21）：线上 `/landing` 以独立 Next.js 静态导出发布，Nginx 精确匹配该路由并使用独立 `/__opsmind_landing/<release>/_next/static/` 资源路径。产物位于 `/opt/opsmind-landing/releases/<release>`，`current` 指向当前版本；原应用前端、API、环境配置与数据库未随本次落地页发布更新，线上工作台仍是既有版本，不能视为本地当前功能已全量上线。Nginx 站点引入 `/etc/nginx/snippets/opsmind-landing.conf`，页面响应为 `text/html`、`Cache-Control: no-store` 并带 `X-OpsMind-Landing-Release`；根首页的客户端跳转也已验证可进入新版。发布只平滑 reload Nginx，不重启前后端。证据：线上 HTTP/资源 SHA-256 检查、浏览器调查/SQL/重跑、进程 PID 与启动时间核对、服务端 `backups/<release>/release-manifest.json`；漂移触发器：站点配置、资源路径、应用版本、静态导出或登录入口变化。
- CURRENT 发布约定（last_verified：2026-10-21）：落地页发布前保留原 Nginx 配置与产物清单；备份及受哈希保护的回滚脚本保存在 `/opt/opsmind-landing/backups/<release>/`。回滚恢复原站点配置并执行 `nginx -t` 与平滑 reload，使 `/landing` 回到既有 Next.js 上游。检查新配置是否生效应在有界重试内验证 release 响应头与 HTML 哈希，不能仅凭重载后的首个 HTTP 200 判断；旧 worker 的过渡期响应仍可能是旧页面。验证包括独立静态导出、7 项离线演示测试、浏览器交互及资源加载、登录/健康接口；真实数据与完整登录 E2E 不属于这次验收。证据：服务端 `activate.sh`、`rollback.sh`、Nginx 备份、`SHA256SUMS` 与 HTTP/浏览器探针；漂移触发器：发布或回滚流程变化。

证据：`src/api/main.py`、`src/api/routers/health.py`、`frontend/app/layout.tsx`、`frontend/app/globals.css`、`frontend/app/database/page.tsx`、`frontend/components/database/DatabaseExplorer.tsx`、`frontend/components/chat/MessageInput.tsx`、`run_api.sh`、`run_api.bat`、`run_all.bat`、`run.bat`、`run_frontend.bat`、`frontend/pnpm-lock.yaml`、`deploy.sh`、前端生产构建、Conda 解释器探针。

### TARGET

- 一个推荐的本地安装与启动入口。
- 桌面安装包与可移植运行时分发仍待交付；Electron 宿主与本地进程管理已有代码，CURRENT CODE 见上文，产品方案见 `OPSMIND_DESKTOP_PRD.md`。
- Runtime、Web 和 Sandbox 的本地部署边界明确。
- 默认仅监听本地地址；对外暴露必须显式配置鉴权、代理和安全策略。

漂移触发器：端口、健康路径、启动命令、Compose、systemd、Nginx、数据目录、备份恢复或环境变量变化。

## 4. 测试现状

### CURRENT

- CURRENT（last_verified：2026-12-29）：`scripts/test.py fast` 403 项通过，2 项 external 未选中。Golden fake 10/10。合成服务在本地 Web 完成渠道汇总、基于结果绘图及调整最低金额后重查。`tests/automated/integration/test_collaboration_eval.py` 提供 SQLite/DuckDB 双库单题对照，真实 PLAN 成绩尚无。证据与命令见 [复验记录](docs/EVALUATION.md)。模型、样例或运行器变化后重验。

- 2026-12-04 v0.7.0 收口复验：后端 fast 401 项通过，桌面 Node 10 项、落地页 Node 7 项通过，TypeScript 及 Web/桌面前端构建通过。Windows 快测使用独立 `--basetemp` 绕过旧临时目录权限问题，见 `TESTING.md`，后端报告见 `.test-results/junit-fast.xml`。本轮覆盖率及浏览器旅程沿用原验证日期。
- 本地 `tests/` 下约有 70 个历史 Python 文件；它们尚未完成逐个审计和迁移，不属于默认门禁。
- `tests/automated/` 是可信自动化测试区；`pytest.ini` 通过 `testpaths` 和 `--confcutdir` 隔离历史测试与旧 conftest。
- `requirements-test.txt` 是后端测试依赖入口，支持 pytest 8-9、pytest-cov、pytest-asyncio、pytest-timeout 和 httpx。
- `scripts/test.py` 是统一入口，提供 doctor、fast、分层 profile、coverage 和声明式 HTTP scenario。
- 统一入口将 pytest/tempfile/cache 指向 `.test-results/`，不依赖个人 Windows 系统临时目录权限。
- 自动测试默认将 Chroma、指标库和 Sandbox 路径指向 `.test-results/` 下的会话隔离目录，清空模型密钥并阻断非 loopback 网络。
- `tests/automated/scenarios/health.json` 和 `local_session_lifecycle.json` 可连接本地服务或由脚本启动隔离 API，输出 JUnit 报告。
- `.github/workflows/backend-tests.yml` 在 Python 3.10 上运行 doctor 和 coverage，并上传 `.test-results/`。
- 2026-10-10 分析第一版：分析验收用例 42 项（新分析集成 32 + 既有/更新 Runtime 工厂合同 10）；最终完整 fast 276 passed，coverage 276 passed，0 failed/skipped。全仓库 statement + branch 综合覆盖率 34.3%，不是模型或生产能力评测。前端独立 TypeScript 检查及生产构建通过；构建仍提示既有 TypeScript 5.0.2 低于推荐 5.1，未升级依赖。合成数据浏览器完成字段映射/确认、刷新、调查、保存方法、新窗口重跑、从项目再次打开与窗口恢复，浏览器无 error/warn；未重打桌面包、部署或联调真实业务来源。证据：上述定向测试、`.test-results/` 报告、前端构建与浏览器截图；last_verified：2026-10-10。
- CURRENT（last_verified：2026-10-13）：本轮新增 Task/DAG 集成 27 项、Claim 依赖单元 14 项；最终完整 fast 与 coverage 各 317 passed，0 failed/errors/skipped。全仓库 statement + branch 综合覆盖率 36.5%。直接覆盖任务创建/所有权、自定义计划身份保护、依赖就绪、双连接竞争认领、过期/失效租约、取消、重试、恢复、证据读取及 HTTP 到调查/报告/验收的离线旅程；Claim 覆盖不确定性、传递失效、旧证据拒绝与独立重验。使用合成 SQLite 和模型边界替身，未验证真实模型、浏览器、外部来源、生产部署或跨会话 Claim 持久化。证据：`tests/automated/integration/test_agent_task_runtime.py`、`tests/automated/unit/agent_harness/test_claim_graph.py`、`scripts/test.py fast/coverage`、`.test-results/junit-fast.xml`、`.test-results/coverage.xml`；漂移触发器：Task/Claim/证据合同或测试入口改变。
- 前端 `package.json` 没有 test、lint 或 typecheck script。
- Stage 0 已有固定合成数据、10 项 Golden Investigation、Fake runner、grader 和版本化报告；真实 Legacy runner 采用 fail-closed external opt-in，尚未产生真实模型基线。BIRD、quick 和 sql-only 脚本仍不等于完整公开 Agent benchmark。
- 当前门禁覆盖 Runtime、授权和固定收入等产品切片，但不等于完整业务覆盖、真实模型质量、生产或安装器验收。历史测试文件仍需逐批审计迁移。

证据：`pytest.ini`、`.coveragerc`、`requirements-test.txt`、`scripts/test.py`、`scripts/testing/`、`tests/automated/`、`TESTING.md`、`.github/workflows/backend-tests.yml`、`python scripts/test.py fast/coverage/scenario` 本地验证。

### TARGET

- 测试体系、目录分层、marker、覆盖率门槛和 CI 路线见 `TESTING_STRATEGY.md`。
- Golden 能力集扩至至少 30 项、Spider 2.0/BIRD 子集和 CHAT/RAG/SCHEMA/MIXED/ReAct characterization matrix 都属于后续评测路线。当前真实模型验收的最小范围见 HANDOFF。

漂移触发器：`.gitignore`、测试依赖、pytest 配置、CI、前端 scripts 或测试目录变化。

## 5. 活跃文档

- `ANALYST_WORKSPACE_DESIGN.md`：2026-10-24 协作工作台 Q1/Q2 已实现，含查询/结果/图表/看板、SQL 人机协作、持久发布及本地验收/回滚；真实模型与外部来源质量未验收。
- `CLAIM_DEPENDENCY_DESIGN.md`：2026-10-13 任务可靠性、证据验收与内部结论依赖切片，以及跨会话持久化/审核/UI 的 TARGET 边界。

- `HANDOFF.md`：v0.7.0 本地预览与下一步真实模型验收；新对话先读，运行证据以代码、测试和本文件为准。
- `PRODUCT_STRATEGY.md`：产品方向与目标架构。
- `ANALYTICS_WORKSPACE_DESIGN.md`：持续分析目标、A0～A4、AW-001～AW-010，以及 2026-10-10 固定收入第一版的具体存储/API/Runtime/回滚合同；区分当前切片与更广泛 TARGET。
- `QUERY_RUNTIME_DESIGN.md`：Query Runtime 技术设计。
- `AGENT_HARNESS_ARCHITECTURE_EVOLUTION.md`：Harness 总体架构与 Stage 0-7 路线。
- `HARNESS_LOCAL_UPGRADE_DESIGN.md`：本地 Model/Context/Graph 升级实现、验收与后续 Warehouse API/持久化目标。
- `OPSMIND_AGENT_MODE_DESIGN.md`：复杂任务 Agent Mode 的 TARGET 架构、可靠执行契约和分阶段验收。Phase A/B/C 后端代码已于 2026-09-13 写入 `src/agent_tasks/`、`src/api/routers/tasks.py` 与 `src/api/task_runtime.py`。当前代码包含独立版本化 SQLite Task Store、可恢复 Planner/Verifier/Step lease、持久 Step DAG、依赖门控、WorkerRegistry、总并发与角色并发、共享预算预扣、QueryRuntime 调查 Worker、确定性报告 Worker、产物冲突门禁、有界重规划与 rerun，以及 Phase B 的 Verifier、Approval、Side-effect Ledger 和人工对账；SQLite Schema 支持 v1 到 v2、v2 到 v3 的追加迁移。2026-09-19 用户决定普通客户端暂不展示任务中心，侧栏入口、`/tasks` 页面及对应前端 API 封装已移除，后端任务能力与数据保留。设置 `OPSMIND_AGENT_MODE=disabled` 可停止初始化调度器，既有 Chat/Legacy 路径不依赖该数据库。
- `DATA_PROJECT_DESIGN.md`：Data Project 作为一级工作对象的当前单源代码合同（本地切片已验证，外部来源与完整产品验收有明确限制），覆盖外部数据库/DataSpace 绑定、Session 引用、Project-first UI、兼容迁移、安全和回滚。
- `MANAGED_WAREHOUSE_BUILDER_DESIGN.md`：多源路线的目标合同，定义受管 DuckDB、建模、审批、测试、发布、回滚与实施阶段。
- `OPSMIND_NEXT_PHASE_PRD.md`：下一阶段需求、里程碑与验收；固定收入 A1～A3 已实现；通用合同与审核仍为 TARGET，M0～M4 保留 Warehouse 路线，OpsMindBench 与真实模型评测在 M5 后置。
- `docs/opsmind-agent-architecture.html` 与 `docs/opsmind-agent-mode-target.html`：本机历史架构/目标图，未同步最新工作台，不作为当前全系统事实。
- `TESTING_STRATEGY.md`：自动化测试体系设计。
- `PROJECT_CONTEXT.md`：当前项目事实。
- `README.md`：当前公开说明，但遇到冲突必须以代码和本文件的已验证事实为准。

完整入口见 `DOCUMENTATION.md`。`docs/archive/` 和博客只用于理解历史，不作为当前实现依据；归档索引标注哪些旧材料只在本机保留。

## 6. 更新模板

新增或更新事实时使用以下最小结构：

```text
状态：CURRENT | TARGET | LEGACY | UNKNOWN
事实：一句可验证陈述
last_verified：YYYY-MM-DD
证据：代码路径、测试或验证命令
漂移触发器：哪些变化后必须重验
```

不得记录密钥、真实连接串、个人路径、真实业务数据、临时分支和未经验证的推测。
