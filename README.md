# OpsMind

本文档更新时间：2026-05-26。

本 README 以当前代码为准。仓库历史 PRD / 设计稿已归档至 `docs/archive/`，活跃方案在 `docs/planning/`。

## 项目定位

OpsMind 是一个面向企业数据的智能分析工作台。架构上由四个工程支柱组成：

1. **自研 ReAct Agent**（`src/agent.py`）——OpenAI tool calling 直接搓的循环，~14 个工具 + 三层硬性防死循环
2. **自研 Docker 沙箱**（`sandbox/` 独立服务）——AST 白名单 + 容器隔离 + declare 模式（让 LLM 只写计算逻辑，渲染走标准化路径）
3. **DataSpace + 数仓知识层**（`src/services/dataspace.py` + `src/services/knowledge_base/`）——CSV → DuckDB → 三库一体（语义/关系/质量）自动构建
4. **SQL 安全三件套**（`src/services/db_engine.py`）——RequestGuard + SQLValidator + SQLRepairer，引擎层强制只读

## 技术栈

- 前端：Next.js 16 + React 19 + ECharts 6 + Tailwind 4
- 后端：FastAPI + SQLite（会话）+ DuckDB（数据空间）+ Chroma（向量库）
- LLM：DeepSeek（OpenAI 兼容 API）
- 沙箱：独立 FastAPI 服务，Docker 容器隔离执行用户 Python

## 一级架构

### 后端入口

- `src/api/main.py` —— FastAPI 应用，版本 0.6.0
- `src/main_workflow.py` —— `OpsMindCore.process_query()` 是主流程入口
- `src/router.py` —— 二维路由：`primary {CHAT/RAG/DATA/SCHEMA}` × `domain {FINANCE/GROWTH/HR/GOVT}` × `logic` 十种 LogicPattern
- `src/agent.py` —— ReAct 主循环（两套工具集：文件模式 `TOOLS` / 数据库模式 `TOOLS_DB`）

### 工作流

`OpsMindCore.process_query()` 处理用户请求的大致顺序：

1. 保存用户消息到会话
2. `router.classify_query()` 识别 `primary` + `domain` + `logic`
3. 如果是 `CHAT`，走轻量 `ChatAssistantEngine`
4. 如果是 `RAG`，走 `ChromaKBEngine` 检索企业知识库
5. 如果是 `SCHEMA`（询问当前数据空间元信息），模板化渲染答案（不走 LLM 自由发挥）
6. 否则交给 `OpsMindAgent`——按 session 模式选择 `TOOLS`（文件）或 `TOOLS_DB`（数据库），自主调用知识库/数据分析/沙箱/数据库工具
7. 结果以 SSE 推送给前端，并落库保存消息、图表、表格、工具轨迹、证据包等 metadata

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

## 测试

```bash
pytest tests/api/test_api.py -q
pytest tests/test_main_workflow_mixed.py -q
pytest tests/test_db_engine.py -q
pytest tests/test_kb_ingestor.py -q
pytest tests/test_router_*.py -q
```

前端 E2E：

```bash
pytest tests/e2e/test_e2e.py -v --base-url http://localhost:3000 --browser chromium
```

NL2SQL 评测：

```bash
python tests/benchmarks/quick_eval.py
# 报告：data/dataspaces/bird/eval_report.md
```

注意：E2E 需要前后端服务先启动；部分 E2E 会触发真实 LLM 调用。

## 关键文件索引

后端：
- `src/api/main.py` —— FastAPI 入口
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
- `frontend/app/data-sources/page.tsx` —— 数据源管理
- `frontend/app/knowledge/page.tsx` —— 知识库管理
- `frontend/app/settings/page.tsx` —— 设置

## 相关说明

- `PROJECT_STRUCTURE.md` —— 完整目录结构与模块职责
- `frontend/README.md` —— 前端实现现状
- `docs/archive/` —— 历史 PRD 与方案稿
- `docs/planning/` —— 当前活跃方案
- `data/dataspaces/bird/eval_report.md` —— NL2SQL 评测报告
