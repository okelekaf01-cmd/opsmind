# OpsMind

本文档更新时间：2026-10-10。

本 README 以当前代码为准。仓库历史 PRD / 设计稿已归档至 `docs/archive/`，活跃方案在 `docs/planning/`。

## 项目定位

OpsMind 是一个面向企业数据的 Local-first Data Warehouse Code Agent。架构上由六个工程支柱组成：

1. **自研 ReAct Agent**（`src/agent.py`）——OpenAI tool calling 直接搓的循环，~14 个工具 + 三层硬性防死循环
2. **自研 Docker 沙箱**（`sandbox/` 独立服务）——AST 白名单 + 容器隔离 + declare 模式（让 LLM 只写计算逻辑，渲染走标准化路径）
3. **DataSpace + 数仓知识层**（`src/services/dataspace.py` + `src/services/knowledge_base/`）——CSV → DuckDB → 三库一体（语义/关系/质量）自动构建
4. **SQL 安全三件套**（`src/services/db_engine.py`）——RequestGuard + SQLValidator + SQLRepairer，引擎层强制只读
5. **统一 Query Runtime**（`src/runtime/`）——Web、MCP、飞书和评测共用授权、Session lease、取消、超时、事件与每 Run 隔离
6. **Graph-based Agent Harness**（`src/agent_harness/`）——显式状态、Capability Tool Gateway、证据验证、本地持久化、数仓构建和受控 Specialist Worker

当前 Data Project 已支持绑定一个外部数据库或 DataSpace。已确认的下一阶段目标是让一个项目拥有多个只读来源与一个受管数仓：用户连接 MySQL、上传 Excel/CSV，Agent 提出 raw/core/mart 计划与 Schema Diff，经确认、测试后发布到本地 DuckDB。该能力尚未形成完整产品流程，详见 [受管数仓构建器设计](MANAGED_WAREHOUSE_BUILDER_DESIGN.md)。

## 指标与看板：第一版

打开数据项目详情，进入默认的“指标与看板”页签：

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

- `src/api/main.py` —— FastAPI 应用，版本 0.6.0
- `src/runtime/` —— 生产查询入口；每次查询创建独立 QueryRun/Core scope
- `src/main_workflow.py` —— Legacy 业务编排与 `process_query()` 同步兼容入口
- `src/router.py` —— 二维路由：`primary {CHAT/RAG/DATA/SCHEMA}` × `domain {FINANCE/GROWTH/HR/GOVT}` × `logic` 十种 LogicPattern
- `src/agent.py` —— ReAct 主循环（两套工具集：文件模式 `TOOLS` / 数据库模式 `TOOLS_DB`）

### 工作流

`QueryRuntime` 处理用户请求的大致顺序：

1. 校验 Principal 与 Session owner，取得同 Session 独占 lease
2. 创建带 `run_id`、取消 token、事件缓冲和 Artifact namespace 的独立执行 scope
3. 保存用户消息，调用 `router.classify_query()` 识别 `primary` + `domain` + `logic`
4. `CHAT` 走 ChatAssistantEngine，`RAG` 走 ChromaKBEngine，`SCHEMA` 模板化渲染，其余交给 OpsMindAgent
5. 先保存真实 assistant message，再绑定 Evidence；取消/超时后禁止迟到写入
6. Runtime 发布唯一终态并在 worker 退出后释放 lease；Web 只负责 SSE 投影

默认 Legacy Runtime 是单进程内执行内核，不支持跨进程恢复或多 Uvicorn worker 共享 registry。Harness Preview 提供本地 SQLite checkpoint/resume，但仍不提供分布式 lease。MCP `analyze_data` 仍使用固定本地服务身份，尚不支持按 API key 映射多用户 Principal。

### Agent Harness Preview

默认行为不变，仍走 Legacy。仅在本地能力验证时显式启用：

```powershell
$env:OPSMIND_AGENT_RUNTIME = "harness"
# 可选；默认写到应用数据库同目录的 harness_runs.db
$env:OPSMIND_HARNESS_RUN_STORE = "D:\path\to\harness_runs.db"
```

应用工厂中的 Harness 接管内部 `QueryRequest(mode="investigate")`，从已授权数据库读取有界结构元数据，调用结构化 Model Planner，经只读 SQL 和交叉核验生成结果。它复用现有模型配置；其他 mode 和缺少数据源的会话继续使用 Legacy。显式调查中的模型/核验失败返回失败，不把未经核验的结果转为成功。

模型和工具调用在执行前预扣预算；模型方案校验失败、SQL 失败或核验不通过最多触发两次重规划，并受总调用预算约束。默认最多描述 8 张表，模型上下文不读取行样本。关系、质量和业务口径目前只接收调用方明确传入的会话元数据，尚未自动装配整个知识库。两条 SQL 的文本不同与结果一致不能证明业务口径正确，真实模型效果尚待评测。

当前 `ChatRequest` 已暴露 `auto`、`ask`、`investigate` 模式，前端可进入显式调查链路。设置上述环境变量只会切换符合条件的调查执行器，不代表所有问题都已由 Harness 支持。直接构造未注入模型的 `InvestigationQueryExecutor` 仍保留订单/退款确定性 Planner 兼容。

Warehouse Build 提供内部 Service 契约；`source_profile_from_ingest_report()` 可将现有 CSV 导入报告核对本地 DuckDB 后转为 SourceProfile。公开 HTTP/CLI 入口及 Warehouse 计划/审批的重启恢复仍待补齐；Worker 默认关闭。实现边界与后续项见 [本地升级方案](HARNESS_LOCAL_UPGRADE_DESIGN.md)。

回滚：删除 `OPSMIND_AGENT_RUNTIME`（或设为 `legacy`）并重启进程。无需 Redis，不修改 Legacy 会话数据库。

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
uvicorn src.api.main:app --reload --host 0.0.0.0 --port 8000
# 或
./run_api.sh
```

- API: http://127.0.0.1:8000
- Docs: http://127.0.0.1:8000/docs

### 前端

```bash
cd frontend
pnpm install        # 项目已迁到 pnpm（见 pnpm-workspace.yaml）
pnpm dev
```

- Frontend: http://localhost:3000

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

默认测试只收集 `tests/automated/`，阻止外部网络并使用 `.test-results/` 隔离临时目录。2026-08-18 本地基线为 Golden 10/10、fast/coverage 187/187、全仓库综合覆盖率 30.0%。真实模型、远程数据库、E2E 和 benchmark 必须显式触发：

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
- `frontend/app/database/[projectId]/page.tsx` —— 项目数据源、Schema、有限样例和 Agent 调查入口
- `frontend/app/data-sources/page.tsx` —— 数据源管理
- `frontend/app/knowledge/page.tsx` —— 知识库管理
- `frontend/app/settings/page.tsx` —— 设置

## 相关说明

- `PROJECT_STRUCTURE.md` —— 完整目录结构与模块职责
- `PROJECT_CONTEXT.md` —— 当前实现、验证边界与活跃文档
- `PRODUCT_STRATEGY.md` —— 产品定位与路线
- `DATA_PROJECT_DESIGN.md` —— 当前单主数据源 Data Project 实现
- `MANAGED_WAREHOUSE_BUILDER_DESIGN.md` —— 多个只读来源与受管数仓的下一阶段目标合同
- `OPSMIND_NEXT_PHASE_PRD.md` —— 下一阶段需求、里程碑与验收
- `HANDOFF.md` —— 新会话接手快照
- `frontend/README.md` —— 前端实现现状
- `docs/archive/` —— 历史 PRD 与方案稿
- `docs/planning/` —— 当前活跃方案
- `data/dataspaces/bird/eval_report.md` —— NL2SQL 评测报告
