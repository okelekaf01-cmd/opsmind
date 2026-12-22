# OpsMind

> 🌐 **在线体验**：[opsmind.site](https://opsmind.site) · 📐 **架构说明**：[ARCHITECTURE.md](ARCHITECTURE.md) · 📄 **开源协议**：[MIT](LICENSE)

OpsMind 是一个 **Local-first 数据分析工作台**。用户在数据项目里提出问题，与 AI 一起编写和审阅 SQL，保存带版本的结果、图表和看板，并在需要时复查证据或重新运行。

**Agent 核心编排由 OpsMind 自研。** 普通聊天的 Agent 路径使用**自研 ReAct 循环与手写 Tool Calling 编排**。它通过 OpenAI 兼容 API 调用模型，自行解析 `tool_calls`、检查和调度工具、拦截重复调用，并把执行结果送回模型。项目协作使用结构化动作计划，显式调查使用自研 Harness，两者与普通聊天共享 `QueryRuntime` 的授权、取消、超时和事件机制。 [查看架构图与框架选型评估](ARCHITECTURE.md)

当前版本为 **v0.7.0 本地预览**。交付记录和下一项验收见 [开发交接](HANDOFF.md)。

本 README 以当前代码为准。全部活跃文档与历史入口见 [文档导航](DOCUMENTATION.md)；已被取代的方案见 [历史索引](docs/archive/README.md)。

## 聊天协作分析

进入数据项目，直接描述目标。AI 起草查询并按需运行，结果以带来源、参数和口径状态的工作卡片呈现；只查询时不自动绘图。点击“查看与编辑”修改同一份共享草稿，再让 AI 继续。改变展示可复用结果，改变 SQL 或参数需重新取数。

图表可继续组合为待审阅看板，审阅后保存；整批刷新从“数据与工具 → 协作看板”运行。原查询与图表、收入模板与显式调查入口保留。当前新路径支持 SQLite/DuckDB；模型沿用现有 PLAN 配置，本地替身验收不代表真实模型能力。协议、预算和回滚见 [聊天协作设计](CHAT_COLLABORATION_DESIGN.md)。

## 项目定位

OpsMind 是可独立承担数据分析任务的 Local-first 工作台，内置 Agent，也向外部 Agent 复用同一套基础能力。公司的具体口径、流程和审核策略通过配置或扩展表达。当前固定收入切片支持人确认口径；通用指标/方法与统一审核闭环仍为目标。

当前能力包括 Data Project、查询/图表协作工作区、通用协作看板、固定收入分析工作台与 Electron 宿主，以及以下执行基础：

1. **自研 ReAct 循环与 Tool Calling**在 [`src/agent.py`](src/agent.py#L1218) 中实现，支持文件分析和数据库分析两套工具集。
2. **自研 Docker 沙箱**（`sandbox/` 独立服务）——AST 白名单 + 容器隔离 + declare 模式（让 LLM 只写计算逻辑，渲染走标准化路径）
3. **DataSpace + 数仓知识层**（`src/services/dataspace.py` + `src/services/knowledge_base/`）——CSV → DuckDB → 三库一体（语义/关系/质量）自动构建
4. **SQL 安全三件套**（`src/services/db_engine.py`）——RequestGuard + SQLValidator + SQLRepairer，引擎层强制只读
5. **统一 Query Runtime**（`src/runtime/`）——Web、MCP、飞书和评测共用授权、Session lease、取消、超时、事件与每 Run 隔离
6. **Graph-based Agent Harness**（`src/agent_harness/`）——显式状态、Capability Tool Gateway、证据验证、本地持久化、数仓构建和受控 Specialist Worker

当前每个 Data Project 绑定一个外部数据库或 DataSpace。多源与受管 DuckDB 是后续路线，当前代码只提供部分底层构件。详见 [受管数仓构建器设计](MANAGED_WAREHOUSE_BUILDER_DESIGN.md)。

## 查询、图表与协作看板

数据项目默认进入“协作分析”。从“数据与工具 → 查询与图表”可单独工作：审阅 AI 起草的 SQL 或直接编辑只读 SQL，填写日期、数字或枚举参数后运行。查询版本和结果独立保存，需要时再出图。

图表建议基于已保存结果给出。支持表格、柱状图和折线图，可修改标题、字段、颜色与小数位。改图复用原结果，不自动查库或调用模型。结果预览上限为 1000 行；截断预览不能用于正式图表，请先在 SQL 中聚合或缩小范围。

进入“协作看板”，添加最多 8 张已保存图表，调整顺序、单双列和整行布局，或采用布局建议。每个查询参数都要明确映射到公共参数。保存设计不刷新数据；手动刷新固定查询/图表版本，相同查询版本和参数只执行一次，全部成功后才发布新批次。失败、取消或超时保留上一批完整结果。版本/参数/发布在批次内一致，各卡片仍有各自的实际取数时间。

查询、图表和看板属于项目，关闭原聊天后仍可打开。当前执行快照路径仅启用经过本地验证的 SQLite/DuckDB；MySQL/PostgreSQL 会明确拒绝该新路径，既有连接和聊天入口保持独立。AI 起草需要配置现有 PLAN 模型；未配置时明确失败，不使用模拟结果兜底。图表与布局建议为确定性规则，不调用模型。真实模型生成质量尚未验收。

状态位于应用数据库同目录的 `analyst_workspace.db`（v2）及 `analyst_workspace/` 产物目录，仅支持单 Runtime 进程。v1 首次升级前自动保留 SQLite backup；正式升级/备份仍须停止新动作、等待 worker 退出，并一致备份应用库、analytics 库、workspace 库及受管产物。结果单份上限 2MB，受管产物总量 200MB；满额拒绝新写入，首版没有自动清理。实现、验收和保留数据的回滚见 [协作工作台设计](ANALYST_WORKSPACE_DESIGN.md)。

## 指标与看板：固定收入分析

打开数据项目详情，进入“指标与看板”页签：

1. 新建收入看板，从真实订单/退款表选择键、日期、金额、状态和可选下钻维度，保存草稿。
2. 核对退款按发生期或原订单期归属、币种、日期时区与金额范围，显式确认口径版本。
3. 选择等长、不重叠的比较期间，声明数据完整截至日期，然后手动刷新。
4. 查看净收入、已支付金额、退款金额和维度贡献；展开口径、质量检查、SQL 与聚合证据。
5. 点击“调查这次变化”，检验订单/退款假设；保存方法后可换期间重跑。重跑重新取数与判定，保留原结果和确认版本。

未确认口径、质量失败、源/结构漂移、取消、超时或证据保存失败均不会发布成功结果。新口径生成新 revision，旧快照继续可查；空期间显示“暂无数据”，零基线不生成变化率。

首版为固定收入模板，直接使用只读 ToolGateway 与 QueryRuntime，无需模型调用。金额字段的税费/运费/折扣范围由用户确认；不自动换算币种或时区。SQLite/DuckDB 使用合成数据完成离线验收；MySQL/PostgreSQL 真实连接尚未联调，日期字段须为原生 DATE/TIMESTAMP。完整截至来自用户声明，活动/投放等原因缺少证据时标为“证据不足”。定时监控、自由公式、自动业务建模与多源数仓仍是后续范围。

分析状态保存在应用数据库同目录的 `analytics_workspace.db`，不迁移旧 Metric Registry。备份/恢复需同时保留应用数据库（Session/Evidence）和分析数据库，在停止运行后做一致性副本；不支持多 Runtime 进程共享该分析存储。实施与回滚见 [分析工作台设计](ANALYTICS_WORKSPACE_DESIGN.md)。

## 技术栈

- 前端：Next.js 16 + React 19 + ECharts 6 + Tailwind 4
- 后端：FastAPI + SQLite（会话）+ DuckDB（数据空间）+ Chroma（向量库）
- LLM：DeepSeek（OpenAI 兼容 API）
- 沙箱：独立 FastAPI 服务，Docker 容器隔离执行用户 Python

## 一级架构

### 后端入口

- `src/api/main.py` —— FastAPI 应用，版本由 OpenAPI 和 `/api/health` 返回
- `src/runtime/` —— 生产查询入口；每次查询创建独立 QueryRun/Core scope
- `src/main_workflow.py` —— Legacy 业务编排与 `process_query()` 同步兼容入口
- `src/router.py` —— 二维路由：`primary {CHAT/RAG/DATA/SCHEMA}` × `domain {FINANCE/GROWTH/HR/GOVT}` × `logic` 十种 LogicPattern
- `src/agent.py` —— ReAct 主循环（两套工具集：文件模式 `TOOLS` / 数据库模式 `TOOLS_DB`）

### 工作流

同一 QueryRuntime 按请求处理项目对话协作、专业查询与图表、固定收入分析或普通聊天。显式 investigate 使用严格调查策略。Web 默认 legacy，桌面启动显式启用 harness。

下列步骤描述普通 Legacy 查询，不能用于推断所有请求都靠模型临时规划：

1. 校验 Principal 与 Session owner，取得同 Session 独占 lease
2. 创建带 `run_id`、取消 token、事件缓冲和 Artifact namespace 的独立执行 scope
3. 保存用户消息，调用 `router.classify_query()` 识别 `primary` + `domain` + `logic`
4. `CHAT` 走 ChatAssistantEngine，`RAG` 走 ChromaKBEngine，`SCHEMA` 模板化渲染，其余交给 OpsMindAgent
5. 先保存真实 assistant message，再绑定 Evidence；取消/超时后禁止迟到写入
6. Runtime 发布唯一终态并在 worker 退出后释放 lease；Web 只负责 SSE 投影

默认 Legacy Runtime 是单进程内执行内核，不支持跨进程恢复或多 Uvicorn worker 共享 registry。Harness Preview 提供本地 SQLite checkpoint/resume，但仍不提供分布式 lease。MCP `analyze_data` 仍使用固定本地服务身份，尚不支持按 API key 映射多用户 Principal。

### Agent Harness Preview

Web 工厂默认 `legacy`，桌面 supervisor 显式设置 `harness`。需要在 Web/本地验证结构化模型调查时可启用：

```powershell
$env:OPSMIND_AGENT_RUNTIME = "harness"
# 可选；默认写到应用数据库同目录的 harness_runs.db
$env:OPSMIND_HARNESS_RUN_STORE = "D:\path\to\harness_runs.db"
```

应用工厂中的 Harness 接管内部 `QueryRequest(mode="investigate")`，从已授权数据库读取有界结构元数据，调用结构化 Model Planner，经只读 SQL 和交叉核验生成结果。它复用现有模型配置；普通非调查请求仍委托 Legacy。显式调查缺少数据源或未启用 Harness 时按严格策略拒绝，不伪装成普通聊天成功。显式调查中的模型/核验失败返回失败，不把未经核验的结果转为成功。

模型和工具调用在执行前预扣预算；模型方案校验失败、SQL 失败或核验不通过最多触发两次重规划，并受总调用预算约束。默认最多描述 8 张表，模型上下文不读取行样本。关系、质量和业务口径目前只接收调用方明确传入的会话元数据，尚未自动装配整个知识库。两条 SQL 的文本不同与结果一致不能证明业务口径正确，真实模型效果尚待评测。

当前 `ChatRequest` 已暴露 `auto`、`ask`、`investigate` 模式，前端可进入显式调查链路。设置上述环境变量只会切换符合条件的调查执行器，不代表所有问题都已由 Harness 支持。直接构造未注入模型的 `InvestigationQueryExecutor` 仍保留订单/退款确定性 Planner 兼容。

Warehouse Build 提供内部 Service 契约；`source_profile_from_ingest_report()` 可将现有 CSV 导入报告核对本地 DuckDB 后转为 SourceProfile。公开 HTTP/CLI 入口及 Warehouse 计划/审批的重启恢复仍待补齐；Worker 默认关闭。实现边界与后续项见 [本地升级方案](HARNESS_LOCAL_UPGRADE_DESIGN.md)。

Web Harness 回退：删除 `OPSMIND_AGENT_RUNTIME`（或设为 `legacy`）并重启；显式调查将不能使用 Harness。桌面 supervisor 会设置自己的运行模式，不能靠删除外部环境变量回退。该切换不删除持久状态；无需 Redis。

### Agent 工具集

**文件模式（`TOOLS`）**：
- `query_knowledge_base` —— 企业知识库 RAG
- `get_data_info` —— 读数据文件 schema/sample
- `plan_analysis` / `execute_analysis` —— 两步规划-执行图表/表格/洞察
- `lookup_chart_params` —— 查图表参数规范
- `inspect_data` —— workspace 文件探查（schema + role_hint + sample/deep）
- `run_python` —— 沙箱内 pandas 计算（禁绘图）
- `declare_chart` / `declare_table` —— host 端标准化渲染（不进沙箱）
- `run_code` —— 沙箱内自由 Python 分析（兼容路径）
- `finalize_analysis` —— 结束本轮分析并出最终回答
- `export_to_excel` / `push_to_feishu` —— 导出和推送
- `search_product_docs` —— 产品操作手册查询

**数据库模式（`TOOLS_DB`）**：
- `db_list_tables` / `db_describe_table` / `db_sample_table` / `db_execute_sql`
- `kb_search_tables` / `kb_find_join_paths` / `kb_get_quality_issues` —— 数仓知识层三件套
- `plan_analysis` / `execute_analysis` —— 基于 SQL 结果做可视化
- `TOOLS_DB_DEEP` 模式额外允许 `run_code`

### 防死循环（agent.py）

- **指纹拦截**：`(tool_name, sorted_args)` 重复调用直接注入错误，跳过执行
- **status 修正**：`{"success": false}` 也算失败，审计日志准确
- **超限压缩**：迭代上限前把历史 tool messages 压缩成 `[成功]/[失败]` 摘要再交 LLM 收尾
- 兜底：`max_iterations` 硬上限 + system prompt 软约束

## DataSpace + 数仓知识层

DataSpace 是物理隔离边界，一个 DataSpace 绑定一个 DuckDB 文件。多个 Session 可共享同一个 DataSpace。

存储布局（`data/dataspaces/`）：
- `_registry.sqlite3` —— 元数据
- `{space_id}.duckdb` —— DuckDB 数据库文件
- `{space_id}.import_report.json` —— `DatasetIngestor` 输出的剖析报告
- `{space_id}.kb.sqlite3` —— SemanticStore + QualityProfile + ExperienceStore 共用的 SQLite
- `{space_id}.kb_chroma/` —— 语义向量索引
- `{space_id}.relation_graph.json` —— 关系图（PK/FK/cardinality）

构建链路（`src/services/knowledge_base/builder.py`）：

1. `DatasetIngestor` 扫描 CSV → DuckDB `read_csv_auto` 建表 → 列 profile → PK / FK 候选 → `IngestReport`
2. 并行构建三库：
   - `SemanticStore`：业务含义/grain/business_key/enum（LLM 唯一参与点，无 LLM 时降级为 profile-only）
   - `RelationGraph`：JoinEdge + cardinality 推断 + BFS/贪心路径搜索 + hub 风险标注
   - `QualityProfile`：null/unique/type/time 质量画像
3. `ExperienceStore` 沉淀 agent 跑过的有效模式

## SQL 安全三件套

- `RequestGuard`：自然语言层正则匹配 BLOCK / REVIEW patterns
- `SQLValidator`：AST 级校验（sqlparse），单语句 + SELECT/WITH only + 风险评分
- `SQLRepairer`：错误反思修复（LLM 优先 + difflib 兜底）
- `DBConnector`：执行层强制 read-only（MySQL `SET SESSION TRANSACTION READ ONLY` / SQLite `PRAGMA query_only` / DuckDB），自动注入 LIMIT，30s 超时

## 沙箱（`sandbox/`）

独立 FastAPI 服务，与主应用 HTTP 通信。三种 Provider：

- `local_docker` —— 本地 Docker（生产用）
- `volcengine` —— 火山引擎云沙箱（远程部署用）
- `mock` —— 单元测试用

安全约束：`network_mode=none`、`mem_limit=512m`、`pids_limit=64`、只读 rootfs、tmpfs /tmp、超时强制 kill。AST 白名单校验拦截 `eval/exec/subprocess/socket` 等。

declare 模式：禁止用户代码直接 `fig.write_html()`，必须用 `declare_chart(df, chart_type=...)` / `declare_table(df, table_type=...)`，渲染走 host 端 `InteractiveChartGenerator` / `declare_renderer.py`。

## API 概览

主要路由前缀 `/api`：

- 认证：`/auth/*`
- 会话与消息：`/sessions/*`
- 流式聊天：`POST /chat/stream`
- 文件：`/files/*`、`/sessions/{id}/file*`
- 知识库：`/kb/*`
- DataSpace：`/dataspaces/*`（创建/上传/ingest/build_kb/graph）
- 数据库连接：`/sessions/{id}/db-connection*`
- 指标登记：`/metrics/*`
- 证据包：`/sessions/{id}/evidence-packs`、`/evidence-packs/{id}`
- 报告：`/reports/*`（在 status / settings 内部）
- 飞书机器人：`POST /feishu/bot/event`
- MCP：`/mcp`（GET/POST）
- 设置/状态：`/settings/*`、`/status`、`/health`

## 运行

### 后端

```bash
pip install -r requirements.txt
python -m uvicorn src.api.main:app --reload --host 127.0.0.1 --port 8000
# 或
./run_api.sh
```

- API: http://127.0.0.1:8000
- Docs: http://127.0.0.1:8000/docs

上面的手动命令只监听本机；现有 `run_api.sh` 仍监听 `0.0.0.0:8000`，与手动命令不同。本次没有修改脚本。Windows 优先激活已有 `opmind` 环境；批处理中的个人解释器路径不属于可移植安装方式。

### 前端

```bash
cd frontend
pnpm install        # 使用仓库跟踪的 pnpm lockfile
pnpm dev
```

- Frontend: http://localhost:3000

浏览器默认同源 `/api`，Next 的服务端代理 `OPSMIND_API_ORIGIN` 默认指向 `http://localhost:8000`。`NEXT_PUBLIC_API_BASE` 仅用于需要浏览器直连时。

### 桌面开发入口

在 Python、前端与 Electron 依赖已准备好的开发机，从仓库根目录执行：

```powershell
node desktop/build-frontend.cjs
.\run_desktop.bat
```

桌面输出 `.next-desktop`，本地 API/UI 使用 8001/3001；安装器和无需本机开发环境的分发尚未交付。详见 [桌面方案](OPSMIND_DESKTOP_PRD.md)。

### 沙箱

```bash
cd sandbox
docker compose up -d
```

### 遗留 Streamlit 入口

`src/main.py` / `run.sh` / `run.bat` 仍在仓库中，属于兼容路径，**不是当前主入口**。

## 关键环境变量

| 变量 | 用途 |
|---|---|
| `DEEPSEEK_API_KEY` / `DEEPSEEK_API_BASE` | LLM 调用 |
| `EMBEDDING_API_KEY` / `EMBEDDING_API_BASE` | 向量嵌入（默认沿用 DeepSeek） |
| `DB_ENCRYPTION_KEY` | MySQL 连接密码 Fernet 加密 |
| `CHROMA_PERSIST_PATH` | Chroma 本地持久化路径（默认 `./data/chroma_db`） |
| `WORKSPACE_QUOTA_MB` | 沙箱 workspace 配额（默认 200MB） |
| `SANDBOX_SESSIONS_PATH` | session workspace 根目录 |
| `HOST_JOBS_PATH` | 沙箱 host 端任务目录（沙箱 .env 设置） |
| `ALLOWED_ORIGINS` | CORS 白名单 |
| `APP_ENV` | `development` / `production` |
| `LOG_LEVEL` | 日志级别 |
| `OPSMIND_AGENT_RUNTIME` | `legacy`（默认）或 `harness` Capability Preview |
| `OPSMIND_HARNESS_RUN_STORE` | 可选的本地 SQLite RunStore 路径 |

## 测试

```bash
python -m pip install -r requirements-test.txt
python scripts/test.py doctor --profile fast
python scripts/test.py golden --runner fake
python scripts/test.py fast
python scripts/test.py coverage
```

通过脚本启动隔离 API，并执行登录、Session 创建、读取和清理的真实 HTTP 旅程：

```bash
python scripts/test.py scenario tests/automated/scenarios/local_session_lifecycle.json --start-server
```

默认测试只收集 `tests/automated/`，阻止外部网络并使用 `.test-results/` 隔离临时目录。2026-10-10 最近基线为 fast/coverage 各 276 passed、全仓库 statement + branch 综合覆盖率 34.3%；Golden Fake 10 项，桌面 Node 测试 10 passed，桌面前端生产构建通过。本次文档清理未重跑业务测试。真实模型、远程数据库、E2E 和 benchmark 必须显式触发：

```bash
python scripts/test.py external --allow-external
```

测试分层、fixture、HTTP 场景格式和报告位置见 [`TESTING.md`](TESTING.md)。

## 关键文件索引

后端：
- `src/api/main.py` —— FastAPI 入口
- `src/runtime/` —— Query Runtime contract、client、factory、授权与 legacy adapter
- `src/agent_harness/` —— Stage 0-7 Harness、Graph、Tool、Verification、持久化、Warehouse 与 Worker
- `src/main_workflow.py` —— `OpsMindCore`
- `src/router.py` —— 二维路由
- `src/agent.py` —— ReAct Agent
- `src/services/data_engine.py` —— 数据分析主引擎
- `src/services/dataset_ingestor.py` —— CSV → DuckDB + PK/FK 推断
- `src/services/dataspace.py` —— DataSpace 隔离边界
- `src/services/knowledge_base/builder.py` —— 三库一体构建入口
- `src/services/knowledge_base/semantic_store.py` —— 业务语义层
- `src/services/knowledge_base/relation_graph.py` —— 关系图
- `src/services/knowledge_base/quality_profile.py` —— 质量画像
- `src/services/db_engine.py` —— SQL 三件套 + DBConnector
- `src/services/chroma_engine.py` —— 知识库 RAG
- `src/services/sandbox_runner.py` —— 沙箱调度
- `src/services/declare_renderer.py` —— host 端图表/表格渲染
- `src/services/workspace_manager.py` —— session workspace 管理
- `src/services/interactive_charts.py` —— Plotly 图表生成（39 种）

沙箱：
- `sandbox/main.py` —— `/execute` 接口
- `sandbox/sandbox_runner.py` —— 容器编排 + declare preamble 注入
- `sandbox/code_validator.py` —— AST 白名单校验

前端：
- `frontend/app/chat/page.tsx` —— 核心聊天页
- `frontend/app/database/page.tsx` —— 数据项目列表与创建入口；项目可绑定外部数据库或 DataSpace
- `frontend/app/database/[projectId]/page.tsx` —— 默认协作分析，专业工具提供查询、图表、看板、数据结构与有限样例
- `frontend/app/dataspaces/page.tsx` —— 数据空间管理
- `frontend/app/knowledge/page.tsx` —— 知识库管理
- `frontend/app/settings/page.tsx` —— 设置

## 相关说明

- `PROJECT_STRUCTURE.md` —— 当前主要模块职责与路由
- `PROJECT_CONTEXT.md` —— 当前实现、验证边界与活跃文档
- `PRODUCT_STRATEGY.md` —— 产品定位与路线
- `DATA_PROJECT_DESIGN.md` —— 当前单主数据源 Data Project 实现
- `MANAGED_WAREHOUSE_BUILDER_DESIGN.md` —— 多个只读来源与受管数仓的目标合同
- `OPSMIND_NEXT_PHASE_PRD.md` —— 下一阶段需求、里程碑与验收
- `HANDOFF.md` —— 新会话接手快照
- `frontend/README.md` —— 前端实现现状
- `docs/archive/` —— 历史 PRD 与方案稿
- [DOCUMENTATION.md](DOCUMENTATION.md) —— 当前文档导航、能力边界与历史入口

本机 `data/` 下的评测输出不属于仓库共享能力证明；评测合同见 [Golden Eval](GOLDEN_EVAL_DESIGN.md)。
