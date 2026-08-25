# OpsMind Project Context

> 用途：保存当前、可验证、对后续 Agent 有长期价值的项目事实。  
> last_verified：2026-08-19  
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

- 产品方向是 Local-first Data Warehouse Code Agent，而不是通用 BI 或通用聊天机器人。
- 目标产品单元是 `Data Project + Task + Run + Evidence + Artifact`。
- Web、CLI、MCP 和其他 Adapter 必须复用统一 Agent Runtime。

证据：`PRODUCT_STRATEGY.md`。该文件描述目标，不代表所有能力已经实现。

## 2. Runtime 状态

### CURRENT

- `src/runtime/factory.py` 为一个应用 Core 创建唯一进程级 `QueryRuntime`；Web、MCP、飞书和 BIRD/quick/SQL-only 评测 Adapter 复用该入口，AST 门禁禁止重新直调 `process_query()`。
- Runtime 在注册 Run 前校验 Principal 与 Session owner；同一 Session single-flight，不同 Session 使用独立 Core、ContextManager、Agent 和 DataEngine scope 真并发。
- `/chat/stream` 和 `/chat/stop` 不再拥有活动 Run registry；取消或超时后，worker 真正退出前 Session lease 不释放，迟到 success 不覆盖 cancelled/timed-out 终态。
- Runtime 事件有严格递增序号、唯一终态和默认 256 条有界缓冲；SSE keepalive 与 legacy 事件名仍属于 Web Adapter。
- Core、Agent 和 DataEngine 已迁移的 Artifact 每个 Run 使用 `run_id` 命名；Matplotlib 仅串行静态渲染临界区，避免不同 Session 同秒覆盖文件或共享渲染状态。尚未纳入统一 Artifact registry 的 Provider 产物不能据此视为已完整隔离。
- 消息仍由 Legacy Core 单点写入，Runtime 不双写。Agent 只返回 Evidence draft；Core 先保存真实 assistant message，再用其自增 ID 在同一项目数据库事务中写 Evidence + event。取消/超时 token 已置位时禁止迟到写 assistant/Evidence。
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
- Stage 3 的 `InvestigationGraph` 已跑通 `Orient -> Clarify/Plan -> Explore -> Execute/Repair -> Verify -> Synthesize`，当前确定性垂直切片只支持 Golden 订单/退款净收入域；不支持的 `investigate` 请求安全回退 Legacy。关键数字由两条独立 SQL 交叉验证，三月澄清支持订单日期、退款处理日期和月末截止三种口径。
- Stage 4 的 `ContextCompiler` 生成有界 Context 与可审计 Manifest，大结果使用 Artifact 引用；`SQLiteRunStore` 持久化 State、Event、Checkpoint、Interrupt/Resume、审批和副作用回执，并在恢复时校验版本 Manifest。它是本地单机存储，不依赖 Redis，也不提供分布式协调。
- Stage 5 的 `VerifierRegistry` 和有界验证循环将证据缺失、SQL 结果形状、独立证据和模型评估预算映射为 PASS、限制、补证据、REPLAN、等待或拒绝；无独立证据的关键数字不能进入 verified 输出。
- Stage 6 的 `WarehouseBuildGraph` 支持本地 DuckDB Source Profile、Architect、Approval、Stage、Test、Publish、Recovery 和 Rollback；审批绑定 Plan revision，测试失败阻止发布，产物可生成只读 Investigation 数据库配置。当前能力通过 Python Service 暴露，尚未增加公开 HTTP/CLI 产品入口。
- Stage 7 的 Specialist Worker 具备角色级权限、预算、并发上限、冲突合并、取消和顺序 fallback；默认禁用，只有匹配 Golden 证据的角色才可激活，尚未用真实模型 benchmark 证明生产收益。
- `src/runtime/factory.py` 默认仍构造 Legacy executor。设置 `OPSMIND_AGENT_RUNTIME=harness` 后才包装 `InvestigationQueryExecutor`；RunStore 默认位于应用数据库同目录的 `harness_runs.db`，可用 `OPSMIND_HARNESS_RUN_STORE` 覆盖。回滚方式是移除该变量并重启，不改变 Legacy 数据路径。

证据：`src/agent_harness/`、`src/runtime/factory.py`、`tests/automated/integration/test_investigation_graph.py`、`tests/automated/unit/agent_harness/`、`tests/automated/contracts/test_investigation_runtime_executor_contract.py`；2026-08-18 新增 Harness 定向 43/43、Golden Fake Eval 10/10、fast/coverage 187/187（最终复验见测试现状），`src/agent_harness` statement + branch 综合覆盖率 72.1%。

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
- 仓库跟踪 `frontend/pnpm-lock.yaml`，但 `run_frontend.bat` 仍执行 `npm run dev`，存在包管理器漂移。
- `run_api.bat` 包含个人机器上的绝对 Python 路径，不是可移植入口；知识文件只记录风险，不复制个人路径。
- `deploy.sh` 是现有远程服务器脚本，会配置 Docker、systemd、Nginx 和可选 SSL；它不是目标 Local-first 安装器。

证据：`src/api/main.py`、`src/api/routers/health.py`、`run_api.sh`、`run_api.bat`、`run_all.bat`、`run.bat`、`run_frontend.bat`、`frontend/pnpm-lock.yaml`、`deploy.sh`、Conda 解释器探针。

### TARGET

- 一个推荐的本地安装与启动入口。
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
- 前端 `package.json` 没有 test、lint 或 typecheck script。
- Stage 0 已有固定合成数据、10 项 Golden Investigation、Fake runner、grader 和版本化报告；真实 Legacy runner 采用 fail-closed external opt-in，尚未产生真实模型基线。BIRD、quick 和 sql-only 脚本仍不等于完整公开 Agent benchmark。
- 当前平台自测只证明测试基础设施可用；产品业务链路覆盖仍需从历史资产逐批迁移，不能据此声称高覆盖。

证据：`pytest.ini`、`.coveragerc`、`requirements-test.txt`、`scripts/test.py`、`scripts/testing/`、`tests/automated/`、`TESTING.md`、`.github/workflows/backend-tests.yml`、`python scripts/test.py fast/coverage/scenario` 本地验证。

### TARGET

- 测试体系、目录分层、marker、覆盖率门槛和 CI 路线见 `TESTING_STRATEGY.md`。
- 下一步把 Golden 能力集从 10 项扩到至少 30 项，补真实模型对照、Spider 2.0/BIRD 子集和 CHAT/RAG/SCHEMA/MIXED/ReAct characterization matrix；继续优先关键失败路径，而不是只追求全仓库行覆盖率。

漂移触发器：`.gitignore`、测试依赖、pytest 配置、CI、前端 scripts 或测试目录变化。

## 5. 活跃文档

- `HANDOFF.md`：2026-08-19 对话交接快照；新对话先读，但事实冲突时仍以代码、测试和本文件为准。
- `PRODUCT_STRATEGY.md`：产品方向与目标架构。
- `QUERY_RUNTIME_DESIGN.md`：Query Runtime 技术设计。
- `AGENT_HARNESS_ARCHITECTURE_EVOLUTION.md`：Harness 总体架构与 Stage 0-7 路线。
- `AGENT_HARNESS_STAGE1_CLOSURE_DESIGN.md`：Stage 1 Runtime/Journal/LegacyReact 收尾契约。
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
