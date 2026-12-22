# OpsMind 代码与文档结构

状态：`CURRENT` · last_verified：2026-10-10（路径与职责静态核对）

完整入口见 [文档导航](DOCUMENTATION.md)，系统图与分析时序见 [架构与框架选型](ARCHITECTURE.md)。多源受管数仓、通用方法编排和监控的产品流程属于 TARGET。

## 应用边界

| 目录/文件 | 当前职责 |
|---|---|
| `src/api/main.py`、`src/api/routers/` | FastAPI 生命周期、鉴权和 Web/MCP/飞书 Adapter |
| `src/runtime/` | QueryRuntime、Session 授权/lease、取消/超时、事件和执行器装配 |
| `src/runtime/analytics_executor.py` | 在同一 Runtime 中承接确认口径的刷新/调查/重跑 |
| `src/main_workflow.py`、`src/router.py`、`src/agent.py` | Legacy 编排、分类与 ReAct；保留同步兼容入口 |
| `src/agent_harness/` | Graph、Model/Context Planner、只读工具、Verifier、checkpoint、内部 Warehouse 和 Worker 契约 |
| `src/agent_tasks/`、`src/api/task_runtime.py` | 持久 Task/Step DAG、调度、审核和副作用账本；普通客户端无 Task Center |
| `src/services/data_project.py` | 项目来源解析和 Project-first 兼容边界 |
| `src/services/analytics_workspace.py`、`analytics_store.py`、`revenue_analysis.py` | 固定收入工作台、独立分析状态库与确定性计算 |
| `src/services/db_engine.py` | 数据库连接及共享只读 SQL 安全链 |
| `src/services/dataspace.py`、`dataset_ingestor.py`、`knowledge_base/` | CSV/DataSpace、DuckDB 入库及 semantic/relation/quality 知识资产 |
| `src/services/evidence_pack.py`、`context_manager.py` | Evidence 和会话上下文 |
| `src/services/system_docs_kb.py`、`src/knowledge/product_docs/` | AI 操作手册及独立检索集合 |
| `frontend/app/`、`frontend/components/`、`frontend/lib/` | Next.js 页面、工作台组件与 API/SSE Adapter |
| `desktop/`、`run_desktop.bat` | Electron 宿主、受管本地服务与启动诊断 |
| `sandbox/` | 由主应用经 HTTP 调用的独立 Python 执行服务 |
| `tests/automated/`、`scripts/test.py` | 离线自动化门禁和统一测试入口 |

## 前端路由

| 路由 | 职责 |
|---|---|
| `/` | 按登录态与默认首页设置跳转 |
| `/database` | 数据项目列表、创建与来源绑定 |
| `/database/[projectId]` | 默认协作分析，专业编辑器、看板、数据结构与项目调查按需进入 |
| `/chat` | 项目/兼容会话、SSE、工具轨迹与产物 |
| `/dataspaces`、`/dataspaces/[id]` | 数据空间创建、CSV/ZIP 上传和入库进度 |
| `/knowledge` | 文档知识库 |
| `/settings` | 用户与管理员设置 |
| `/login`、`/verify-email`、`/landing` | 登录、邮件验证和介绍页 |

`/tasks` 和旧 `/data-sources` 不是当前页面。文件实际位置为 `frontend/app/<路由>/page.tsx`。

## 状态与生成物

应用 SQLite 保存用户、项目、会话和 Evidence；DataSpace 使用各自 DuckDB/知识资产；Harness、Task 与分析状态另有本地存储。它们不是一个具备跨库原子提交的数据库，恢复边界见 PROJECT_CONTEXT。

`data/`、`.test-results/`、`.test-artifacts/`、前端 `.next`/`.next-desktop` 和 `node_modules/` 是本地数据或生成物，不能当成源码和可分发能力。历史 `tests/` 不由默认门禁收集。

## 文档

根目录保留当前事实、产品方向、活跃技术合同和测试说明。旧 Harness 阶段方案及早期计划/博客集中在 `docs/archive/`；其中部分本机材料未进入 Git。规则只维护在 AGENTS.md，CLAUDE.md 负责指向它。
