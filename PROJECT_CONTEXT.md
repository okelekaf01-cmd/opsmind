# OpsMind Project Context

> 用途：保存当前、可验证、对后续 Agent 有长期价值的项目事实。  
> last_verified：2026-10-10（第一版单源分析工作台：临时 SQLite/DuckDB、真实 Runtime/API、前端构建及合成数据浏览器旅程；无生产或模型探针）
> 维护规则：以当前代码、测试和真实探针为准；事实变化时更新原条目，不追加相互冲突的旧结论。

## 1. 产品与主线

### CURRENT

- OpsMind 当前主应用是 `FastAPI + Next.js + DuckDB + 独立 Docker Sandbox`。
- 生产查询入口是 `src/runtime/` 中的进程级 `QueryRuntime`；`OpsMindCore.process_query()` 仅保留同步兼容入口。
- 查询路径包括 CHAT、RAG、SCHEMA、MIXED 和 Agent/ReAct。
- DataSpace 是数据文件与知识资产的物理隔离边界。
- Knowledge Base 由 semantic、relation、quality 三层组成。
- 所有数据库 SQL 入口应复用 `src/services/db_engine.py` 的只读安全链。
- `sandbox/main.py` 是由主应用通过 HTTP 调用的独立 FastAPI 服务。
- Session 删除采用 `is_active` 软删除；公开读取、更新和再次删除均把已删除 Session 视为不存在，用户间 Session 访问返回 404。
- Evidence 列表和详情按当前用户过滤；`/chat/stream`、`/chat/stop` 在注册或操作运行态前校验 Session 所有权；Context cache 不能绕过带 `user_id` 的所有权检查。

证据：`src/api/main.py`、`src/main_workflow.py`、`src/agent.py`、`src/api/routers/chat.py`、`src/api/routers/evidence.py`、`src/services/context_manager.py`、`src/services/evidence_pack.py`、`src/services/dataspace.py`、`src/services/knowledge_base/`、`src/services/db_engine.py`、`src/utils/database.py`、`tests/automated/api/test_auth_session_flow.py`、`tests/automated/api/test_authorization_boundaries.py`、`tests/automated/integration/test_context_authorization.py`、`sandbox/main.py`。

### TARGET

- 产品方向为可独立承担数据分析任务的 Local-first 工作台，内置 Agent、支持关键节点人工审核，并向外部 Agent 开放同一套基础能力。公司特定口径和流程通过配置或扩展表达；通用指标/方法契约和统一审核闭环仍为 TARGET，当前固定收入模板是参考切片。last_verified：2026-10-10（用户明确的产品边界）；证据：`PRODUCT_STRATEGY.md`。漂移触发器：产品定位、扩展方式或公开工具契约变化。
- 持续看板与可信分析工作台的完整目标包含自动业务上下文、更多指标/方法、Published Warehouse 与定时监控 A4。2026-10-10 用户明确要求实现第一版；单 Primary Source 上的固定收入 A1～A3 已形成可操作闭环，具体 CURRENT 与限制见下文。多源 M0～M4 和真实模型评测 M5 仍为后续范围。证据：`ANALYTICS_WORKSPACE_DESIGN.md`、`PRODUCT_STRATEGY.md`；last_verified：2026-10-10。漂移触发器：产品优先级或指标/看板/调查合同改变。
- 目标产品单元是 `Data Project + Task + Run + Evidence + Artifact`。
- 2026-09-17 用户确认采用 Project-first 数据交互；Phase 1/2 代码已写入：Data Project 拥有一个主数据源，外部数据库与 DataSpace 均可绑定，DataSpace 可被多个 Project 引用，Session 与 Task 引用 Project；Legacy/Harness Runtime 共用 Project source resolver，旧 Session 接口保留兼容。前端侧栏采用 GPT/Codex 风格的“项目 → 会话”一级分组，侧栏 `+` 与项目页均可打开完整创建弹窗，在创建时直接验证并绑定外部数据库或 DataSpace；进入项目详情或项目会话后，顶部新建对话与桌面快捷键均在当前项目内创建 Session，项目行提供快捷新建及打开、重命名、本机置顶、归档菜单。2026-09-17 桌面生产构建、TypeScript 检查、Next.js 路由生成及本地 API/页面 HTTP 探针通过；完整交互仍待用户手测。详细模型、兼容迁移和回滚见 `DATA_PROJECT_DESIGN.md`。
- 2026-09-26 用户确认下一阶段目标：Data Project 从当前一个主数据源演进为多个只读 `Sources` 与一个 `Managed Warehouse`。首个切片使用一个只读 MySQL 和多个 Excel/CSV，经 Profile、Plan/Diff、Approval、Stage、Test/Reconcile 后发布到本地 DuckDB；发布后刷新 Project Context 并由 Agent 调查。外部来源默认不执行 DDL/DML，构建失败保留上一发布版本。该能力尚未实现，目标合同见 `MANAGED_WAREHOUSE_BUILDER_DESIGN.md`。
- 受管构建的运行状态、计划和测试应显示在 Data Project 内；普通客户端不恢复独立 Task Center。
- Web、CLI、MCP 和其他 Adapter 必须复用统一 Agent Runtime。

证据：`PRODUCT_STRATEGY.md`。该文件描述目标，不代表所有能力已经实现。

## 2. Runtime 状态

### 分析工作台 CURRENT CODE / TARGET 边界

- CURRENT CODE（静态核对，2026-10-09）：`src/services/metric_registry.py` 与 `src/api/routers/metrics.py` 保存文字公式、枚举和规则；`enrich_schema_context()` 有实现，但本轮 `src/` 搜索未找到分析主链调用。`ContextualInvestigationPlanner` 接收显式 metrics 输入；不能据此认定正式口径已自动用于查询。`Hypothesis` 当前仅有编号和陈述；双 SQL 数值核验不证明口径或因果正确。
- CURRENT（2026-10-10）：数据项目 `/database/{projectId}` 默认进入“指标与看板”。用户从真实结构映射订单/退款、状态、日期、金额与可选单一维度，保存并显式确认 RevenueDefinition revision；手动刷新比较等长、不重叠的期间，执行质量检查、分组/独立汇总及贡献对账，保存不可变快照。调查继承指定快照，方法重跑重新取数及判定；活动/投放原因无证据时为 inconclusive。SQLite/DuckDB 合成链路与浏览器操作已验证，不依赖模型。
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

- 下一阶段将进程内 Run 升级为可持久化的 Task/Run/Artifact journal，再实现 inspect、resume、rerun 和多进程 lease。
- MCP 当前仅完成 Runtime Adapter 统一，协议仍是手写 JSON-RPC；官方 MCP SDK、stdio/Streamable HTTP 和 Project/Run resources 尚未实施。
- 具体实现、兼容边界和后续退出条件见 `QUERY_RUNTIME_DESIGN.md`。

漂移触发器：`src/api/deps.py`、`src/api/routers/chat.py`、`src/main_workflow.py` 或 `src/agent.py` 的运行状态所有权发生变化后重新验证。

### Agent Harness CURRENT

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
- `src/runtime/factory.py` 默认仍构造 Legacy executor。设置 `OPSMIND_AGENT_RUNTIME=harness` 后才包装 `InvestigationQueryExecutor`；RunStore 默认位于应用数据库同目录的 `harness_runs.db`，可用 `OPSMIND_HARNESS_RUN_STORE` 覆盖。回滚方式是移除该变量并重启，不改变 Legacy 数据路径。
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
- 项目分析入口：`/database/{projectId}` 的“指标与看板”；API：`/api/data-projects/{project_id}/analytics`。分析状态位于应用数据库同目录的 `analytics_workspace.db`，备份应同时包含应用数据库的 Session/Evidence。无新增端口或部署方式。last_verified：2026-10-10；证据：Router、Runtime factory、AnalyticsStore 和浏览器旅程。
- 数据库工作台入口为 `/database`。它复用会话级 `db-connection` 与 `db-schema` 只读接口，展示表、字段、主键和有限样例；页面不提供 SQL 编辑或写操作。用户选择表和调查目标后，前端把调查草稿交给聊天页并切换到 `investigate` 模式，仍由 Agent 通过现有只读安全链执行查询。2026-09-15 已通过前端 `tsc --noEmit` 和 `npm run build`；真实数据库联调与浏览器视觉验收尚未执行。
- 前端字体变量使用 Windows/系统字体栈，不再在生产构建期间下载 Google Fonts；这保证桌面端离线构建不受字体网络请求影响。
- 仓库跟踪 `frontend/pnpm-lock.yaml`，但 `run_frontend.bat` 仍执行 `npm run dev`，存在包管理器漂移。
- `run_api.bat` 包含个人机器上的绝对 Python 路径，不是可移植入口；知识文件只记录风险，不复制个人路径。
- `deploy.sh` 是现有远程服务器脚本，会配置 Docker、systemd、Nginx 和可选 SSL；它不是目标 Local-first 安装器。

证据：`src/api/main.py`、`src/api/routers/health.py`、`frontend/app/layout.tsx`、`frontend/app/globals.css`、`frontend/app/database/page.tsx`、`frontend/components/database/DatabaseExplorer.tsx`、`frontend/components/chat/MessageInput.tsx`、`run_api.sh`、`run_api.bat`、`run_all.bat`、`run.bat`、`run_frontend.bat`、`frontend/pnpm-lock.yaml`、`deploy.sh`、前端生产构建、Conda 解释器探针。

### TARGET

- 一个推荐的本地安装与启动入口。
- 桌面安装包与可移植运行时分发仍待交付；Electron 宿主与本地进程管理已有代码，CURRENT CODE 见上文，产品方案见 `OPSMIND_DESKTOP_PRD.md`。
- Runtime、Web 和 Sandbox 的本地部署边界明确。
- 默认仅监听本地地址；对外暴露必须显式配置鉴权、代理和安全策略。

漂移触发器：端口、健康路径、启动命令、Compose、systemd、Nginx、数据目录、备份恢复或环境变量变化。

## 4. 测试现状

### CURRENT

- 本地 `tests/` 下约有 70 个历史 Python 文件；它们尚未完成逐个审计和迁移，不属于默认门禁。
- `tests/automated/` 是可信自动化测试区；`pytest.ini` 通过 `testpaths` 和 `--confcutdir` 隔离历史测试与旧 conftest。
- `requirements-test.txt` 是后端测试依赖入口，支持 pytest 8-9、pytest-cov、pytest-asyncio、pytest-timeout 和 httpx。
- `scripts/test.py` 是统一入口，提供 doctor、fast、分层 profile、coverage 和声明式 HTTP scenario。
- 统一入口将 pytest/tempfile/cache 指向 `.test-results/`，不依赖个人 Windows 系统临时目录权限。
- 自动测试默认将 Chroma、指标库和 Sandbox 路径指向 `.test-results/` 下的会话隔离目录，清空模型密钥并阻断非 loopback 网络。
- `tests/automated/scenarios/health.json` 和 `local_session_lifecycle.json` 可连接本地服务或由脚本启动隔离 API，输出 JUnit 报告。
- `.github/workflows/backend-tests.yml` 在 Python 3.10 上运行 doctor 和 coverage，并上传 `.test-results/`。
- 2026-07-15 平台骨架基线：fast 10/10；隔离 API health 1/1、Session lifecycle 6/6；综合覆盖率 1.6%，其中 `src/` 为 0%。
- 2026-07-15 P0.4 首个业务基线：真实 FastAPI -> OpsMindCore -> 临时 SQLite 的认证与 Session API 测试 3/3，fast 13/13，Session lifecycle 场景 6/6；总覆盖率 13.7%，行覆盖率 17.1%，分支覆盖率 3.4%。
- 2026-07-15 P0.4 授权边界基线：Evidence owner、chat stream/stop owner 和 Context cache owner 测试完成；API 5/5、integration 1/1、fast 16/16；总覆盖率 14.3%，行覆盖率 17.6%，分支覆盖率 4.2%。默认测试继续阻断外部网络，不调用真实模型。
- 2026-07-15 Query Runtime 第一阶段基线：fast/coverage 48/48；整体行覆盖率 21.29%、分支覆盖率 7.31%；`src/runtime` 行覆盖率 90.24%、分支覆盖率 68.48%。覆盖 Runtime contract、授权、同 Session lease、跨 Session barrier、取消/超时、SSE、MCP/飞书 Adapter、真实 assistant-to-Evidence ID、迟到写阻断、Artifact namespace 和 scope cleanup。
- 2026-08-15 Agent Harness Stage 1 收尾基线：fast/coverage 134/134；综合 statement + branch 覆盖率 20.7%，`src/runtime` 90.5%，`src/agent_harness` 88.9%。覆盖 Runtime prepare/finalize、取消与 timeout 线性化、迟到 worker 事件门禁、bounded Journal、LegacyReactNode 和 sidecar 对账。
- 2026-08-18 Agent Harness Stage 0-7 Capability Preview 基线：Golden Fake Eval 10/10；新增 Graph/Context/SQLite/Verification/Warehouse/Worker/Runtime Adapter 定向测试 43/43；fast/coverage 187/187；全仓库 statement + branch 综合覆盖率 30.0%，`src/agent_harness` 72.1%，`query_runtime.py` 94.3%。默认测试继续阻断外部网络并清空模型密钥。
- 2026-09-09 本地 Harness 升级：完整 fast 237 passed；最终代码的完整 coverage 239 passed，0 failed/skipped。全仓库 statement + branch 综合覆盖率 32.7%，`src/agent_harness` 73.3%。模型规划、SQL/核验失败重规划、低步骤预算、零模型预算、取消、重复 claim 与非有限结果均有离线回归；外部模型能力仍未评测。
- 2026-10-10 分析第一版：分析验收用例 42 项（新分析集成 32 + 既有/更新 Runtime 工厂合同 10）；最终完整 fast 276 passed，coverage 276 passed，0 failed/skipped。全仓库 statement + branch 综合覆盖率 34.3%，不是模型或生产能力评测。前端独立 TypeScript 检查及生产构建通过；构建仍提示既有 TypeScript 5.0.2 低于推荐 5.1，未升级依赖。合成数据浏览器完成字段映射/确认、刷新、调查、保存方法、新窗口重跑、从项目再次打开与窗口恢复，浏览器无 error/warn；未重打桌面包、部署或联调真实业务来源。证据：上述定向测试、`.test-results/` 报告、前端构建与浏览器截图；last_verified：2026-10-10。
- 前端 `package.json` 没有 test、lint 或 typecheck script。
- Stage 0 已有固定合成数据、10 项 Golden Investigation、Fake runner、grader 和版本化报告；真实 Legacy runner 采用 fail-closed external opt-in，尚未产生真实模型基线。BIRD、quick 和 sql-only 脚本仍不等于完整公开 Agent benchmark。
- 当前平台自测只证明测试基础设施可用；产品业务链路覆盖仍需从历史资产逐批迁移，不能据此声称高覆盖。

证据：`pytest.ini`、`.coveragerc`、`requirements-test.txt`、`scripts/test.py`、`scripts/testing/`、`tests/automated/`、`TESTING.md`、`.github/workflows/backend-tests.yml`、`python scripts/test.py fast/coverage/scenario` 本地验证。

### TARGET

- 测试体系、目录分层、marker、覆盖率门槛和 CI 路线见 `TESTING_STRATEGY.md`。
- 下一步把 Golden 能力集从 10 项扩到至少 30 项，补真实模型对照、Spider 2.0/BIRD 子集和 CHAT/RAG/SCHEMA/MIXED/ReAct characterization matrix；继续优先关键失败路径，而不是只追求全仓库行覆盖率。

漂移触发器：`.gitignore`、测试依赖、pytest 配置、CI、前端 scripts 或测试目录变化。

## 5. 活跃文档

- `HANDOFF.md`：2026-10-10 单源分析第一版与交接快照；新对话先读，但事实冲突时仍以代码、测试和本文件为准，旧运行证据保留原日期。
- `PRODUCT_STRATEGY.md`：产品方向与目标架构。
- `ANALYTICS_WORKSPACE_DESIGN.md`：持续分析目标、A0～A4、AW-001～AW-010，以及 2026-10-10 固定收入第一版的具体存储/API/Runtime/回滚合同；区分当前切片与更广泛 TARGET。
- `QUERY_RUNTIME_DESIGN.md`：Query Runtime 技术设计。
- `AGENT_HARNESS_ARCHITECTURE_EVOLUTION.md`：Harness 总体架构与 Stage 0-7 路线。
- `AGENT_HARNESS_STAGE1_CLOSURE_DESIGN.md`：Stage 1 Runtime/Journal/LegacyReact 收尾契约。
- `HARNESS_LOCAL_UPGRADE_DESIGN.md`：本地 Model/Context/Graph 升级实现、验收与待授权的 API/持久化范围。
- `OPSMIND_AGENT_MODE_DESIGN.md`：复杂任务 Agent Mode 的 TARGET 架构、可靠执行契约和分阶段验收。Phase A/B/C 后端代码已于 2026-09-13 写入 `src/agent_tasks/`、`src/api/routers/tasks.py` 与 `src/api/task_runtime.py`。当前代码包含独立版本化 SQLite Task Store、可恢复 Planner/Verifier/Step lease、持久 Step DAG、依赖门控、WorkerRegistry、总并发与角色并发、共享预算预扣、QueryRuntime 调查 Worker、确定性报告 Worker、产物冲突门禁、有界重规划与 rerun，以及 Phase B 的 Verifier、Approval、Side-effect Ledger 和人工对账；SQLite Schema 支持 v1 到 v2、v2 到 v3 的追加迁移。2026-09-19 用户决定普通客户端暂不展示任务中心，侧栏入口、`/tasks` 页面及对应前端 API 封装已移除，后端任务能力与数据保留。设置 `OPSMIND_AGENT_MODE=disabled` 可停止初始化调度器，既有 Chat/Legacy 路径不依赖该数据库。
- `DATA_PROJECT_DESIGN.md`：Data Project 作为一级工作对象的当前代码设计（`CURRENT CODE / UNVERIFIED`），覆盖外部数据库/DataSpace 绑定、Session 引用、Project-first UI、兼容迁移、安全和回滚。
- `MANAGED_WAREHOUSE_BUILDER_DESIGN.md`：已确认的下一阶段目标合同，定义多个只读来源、一个受管 DuckDB、建模/审批/测试/发布/回滚与分阶段实现。
- `OPSMIND_NEXT_PHASE_PRD.md`：下一阶段需求、里程碑与验收；近期主线为 A0～A3 单源分析闭环，M0～M4 保留 Warehouse 路线，OpsMindBench 与真实模型评测在 M5 后置。
- `docs/opsmind-agent-architecture.html`：当前 Agent 主链交互图；`docs/opsmind-agent-mode-target.html`：下一阶段可靠任务架构交互图。
- `TESTING_STRATEGY.md`：自动化测试体系设计。
- `PROJECT_CONTEXT.md`：当前项目事实。
- `README.md`：当前公开说明，但遇到冲突必须以代码和本文件的已验证事实为准。

`docs/archive/` 和博客只用于理解历史，不作为当前实现依据。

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
