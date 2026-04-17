# OpsMind

本文档更新时间：2026-04-15。

本 README 只以当前代码为准。仓库里仍保留了不少历史方案、旧设计稿和已过期说明，阅读项目时请优先看这里，以及 `PROJECT_STRUCTURE.md`。

## 项目定位

OpsMind 是一个面向企业运营场景的智能工作台，当前主线已经收敛为：

- 前端：Next.js 工作台前端（聊天、数据源、知识库、设置、登录）
- 后端：FastAPI API 层
- 编排中枢：`OpsMindCore`
- 推理方式：意图识别 + 显式 mixed 编排 + ReAct Agent
- 知识库：Chroma 本地向量库
- 数据分析：Pandas + Plotly + Matplotlib
- 代码沙箱：自研隔离执行环境，支持 Python 分析代码安全运行
- 会话持久化：SQLite
- 数据库接入：`db_engine.py` 服务层已完成，API 路由在 `archive/pre-v1.0-cuts` 分支待合并

## 当前状态

当前代码已经形成一条可工作的主链路：

- 会话管理
- SSE 流式聊天
- 数据文件上传与预处理建议
- 企业知识库文档上传、检索、删除
- 混合问答与数据分析
- 自研代码沙箱（Docker 隔离，Python 安全执行，run_code 工具）
- 图表、表格、结构化回答块回显

同时也要明确几件事：

- 当前主线是 `FastAPI + Next.js`
- `src/main.py` 和 `run.sh` 对应的 Streamlit 入口仍在，但更像遗留/兼容入口
- 基础登录与导航结构已经接入，但权限细化、企业知识库管理深化、部署标准化都还没有完成
- 数据库直连的 API 路由（`db_connections.py`）在 `archive/pre-v1.0-cuts` 分支，服务层 `db_engine.py` 已在 main，待合并打通

## 主线架构

### 前端

- 根路由 `/` 会先校验登录态，再根据 `default_home` 跳转到 `/login`、`/chat`、`/data-sources`、`/knowledge` 或 `/settings`
- 当前已经具备统一侧边导航和多页面壳层，聊天工作台仍然是核心使用场景
- 已实现会话列表、流式消息、上传数据、知识库管理、工具与状态面板、设置页、报告导出

### 后端

- API 入口：`src/api/main.py`
- 核心编排：`src/main_workflow.py`
- 意图路由：`src/router.py`
- Agent：`src/agent.py`（工具：知识库查询、数据分析规划/执行、沙箱代码运行）
- 代码沙箱服务：`sandbox/`，独立进程，通过 HTTP 与主应用通信
- 服务层按需懒加载，避免在纯聊天或纯知识库场景提前初始化重型分析依赖

### 工作流

用户请求进入 `OpsMindCore.process_query()` 后，当前会按以下思路处理：

1. 保存用户消息到会话
2. 识别意图与能力信号
3. 如果是纯聊天，直接进入轻量聊天引擎
4. 如果是纯知识问答，直接进入 Chroma 知识库
5. 如果是明显混合问题，走显式 mixed 编排
6. 其余复杂场景交给 ReAct Agent，自主调用知识库、数据分析、数据库工具
7. 将结果以 SSE 推送给前端，并落库保存消息、图表、表格、工具轨迹等 metadata

## 已实现能力

### 会话与聊天

- 多会话创建、切换、重命名、删除
- 会话消息持久化
- SSE 流式事件输出
- 工具调用状态、Agent 轨迹、结构化回答块展示
- 对话清空与导出
- 首条消息自动生成会话标题

### 数据分析

- 支持 `.xlsx`、`.xls`、`.csv`
- 文件绑定到当前会话
- 上传后返回预览数据
- 宽表检测与前端 `melt` 配置确认
- 预处理建议、确认、回滚
- 图表与表格输出
- 分析结果可回写为结构化消息 metadata

### 企业知识库

- 当前主实现是 Chroma，本地持久化向量库
- 支持 `.txt`、`.md`、`.pdf`、`.docx`
- 文档上传后会分块入库
- 同名文档上传会替换旧 chunks
- 支持文档列表、搜索、删除
- 混合问题里可以把知识库规则摘要注入数据分析流程

### 代码沙箱

- 自研隔离执行环境，独立部署为沙箱服务（`sandbox/`）
- 通过 Docker 容器运行用户 Python 代码，网络隔离、只读文件系统
- 预注入 `df`（当前数据 DataFrame）、`OUTPUT_DIR`、`declare_chart()`、`declare_table()`、`save_plotly()` 等工具
- 沙箱输出通过共享挂载卷交还主应用
- 支持三种 Provider：`local_docker`（本地 Docker）、`volcengine`（火山引擎云沙箱）、`mock`（测试用）
- Agent 通过 `run_code` 工具调用沙箱，支持自定义计算、衍生指标、同比环比等标准分析流程覆盖不了的场景

### 数据库接入（服务层已完成，API 路由待合并）

- `src/services/db_engine.py` 已完整实现：会话级连接缓存、只读 SQL 校验、schema 获取、结果导出
- 支持 `MySQL`（密码 Fernet 加密）与 `SQLite`（路径白名单限制）
- 只允许单条 `SELECT`，自动注入 LIMIT 防止大查询
- 查询结果自动导出为 xlsx，挂回当前会话供后续分析
- API 路由与前端面板在 `archive/pre-v1.0-cuts` 分支，待合并

## API 概览

当前主要 API 路由如下：

- 认证：`POST /api/auth/login`、`POST /api/auth/logout`、`GET /api/auth/me`、`PATCH /api/auth/me`、`POST /api/auth/change-password`
- 会话：`GET/POST /api/sessions`、`PATCH/DELETE /api/sessions/{session_id}`、`GET /api/sessions/{session_id}/messages`、`DELETE /api/sessions/{session_id}/messages`
- 聊天与文件：`POST /api/chat/stream`、`POST /api/files/upload`、`GET /api/files/{session_id}/info`、`DELETE /api/sessions/{session_id}/file`
- 预处理：`PATCH /api/sessions/{session_id}/table-config`、`PATCH /api/sessions/{session_id}/preprocess`
- 知识库：兼容旧接口 `POST /api/kb/upload`，以及 `GET/POST /api/kb/documents`、`PATCH /api/kb/documents/{doc_id}`、`GET /api/kb/documents/{doc_id}/chunks`、`DELETE /api/kb/documents/{identifier}`、`GET /api/kb/categories`
- 数据库连接：`POST/GET/DELETE /api/sessions/{session_id}/db-connection`、`POST /api/sessions/{session_id}/db-connection/test`
- 报告导出：`POST /api/reports/export`、`POST /api/reports/render`
- 设置与状态：`GET/PATCH /api/settings/workbench`、`GET/PATCH /api/settings/admin`、`PATCH /api/settings/charts-path`、`GET /api/status`、`GET /api/health`

## 运行方式

### 1. 后端

安装依赖：

```bash
pip install -r requirements.txt
```

启动 FastAPI：

```bash
uvicorn src.api.main:app --reload --host 0.0.0.0 --port 8000
```

也可以直接使用脚本：

```bash
./run_api.sh
```

后端默认地址：

- API: [http://127.0.0.1:8000](http://127.0.0.1:8000)
- Docs: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

### 2. 前端

```bash
cd frontend
npm install
npm run dev
```

默认地址：

- Frontend: [http://localhost:3000](http://localhost:3000)

如需指定后端地址：

```bash
NEXT_PUBLIC_API_BASE=http://127.0.0.1:8000
```

### 3. 遗留 Streamlit 入口

项目里仍保留：

- `src/main.py`
- `run.sh`
- `run.bat`

它们可以用于兼容性调试，但不应再视为项目当前主入口。

## 关键环境变量

至少需要关注这些变量：

- `DEEPSEEK_API_KEY`
- `DEEPSEEK_API_BASE`
- `DB_ENCRYPTION_KEY`
- `CHROMA_PERSIST_PATH`
- `EMBEDDING_API_KEY`
- `EMBEDDING_API_BASE`
- `LOG_LEVEL`

说明：

- 没有 `DEEPSEEK_API_KEY` 时，聊天、路由、知识库问答和分析链路都无法完整运行
- 没有 `DB_ENCRYPTION_KEY` 时，无法保存 MySQL 连接密码
- `CHROMA_PERSIST_PATH` 默认使用 `./data/chroma_db`

## 测试与验证

仓库里已经有比较完整的测试体系，重点集中在后端 API、工作流编排、数据库直连和知识库入库。

常见测试入口：

```bash
pytest tests/api/test_api.py -q
pytest tests/test_main_workflow_mixed.py -q
pytest tests/test_main_workflow_kb_docs.py -q
pytest tests/test_db_engine.py -q
pytest tests/test_kb_ingestor.py -q
```

前端端到端测试使用 Playwright：

```bash
pytest tests/e2e/test_e2e.py -v --base-url http://localhost:3000 --browser chromium
```

注意：

- E2E 依赖前后端服务先启动
- E2E 场景里有一部分会触发真实 LLM，执行成本较高
- 当前前端没有单独的 `lint`、`test`、`typecheck` 脚本

## 当前缺口

当前最明显的未完成部分是：

- 数据库接入 API 路由与前端面板（在 `archive/pre-v1.0-cuts`，待合并）
- 登录系统和鉴权基础设施
- 正式菜单与多页面产品导航
- 更完整的企业知识库管理能力
- 部署标准化资产，例如 Docker Compose、CI/CD、反向代理配置

## 接下来的真实优先级

结合当前代码现状，下一阶段建议严格按这个顺序推进：

1. 从 archive 分支合并数据库接入 API 路由，打通完整链路
2. 完善登录系统
3. 设置正式菜单与导航结构
4. 完善企业知识库模块
5. 最后处理部署

这也是当前文档采用的统一口径。部署不是现阶段主任务，过早补部署文档只会再次过期。

## 关键文件

- `src/api/main.py`
- `src/main_workflow.py`
- `src/router.py`
- `src/agent.py`
- `src/services/sandbox_runner.py`
- `src/services/sandbox_provider_local_docker.py`
- `src/services/db_engine.py`
- `src/services/chroma_engine.py`
- `src/services/kb_ingestor.py`
- `src/services/data_engine.py`
- `src/services/context_manager.py`
- `src/utils/database.py`
- `sandbox/sandbox_runner.py`（沙箱服务主逻辑）
- `sandbox/service.Dockerfile`（沙箱服务镜像）
- `sandbox/sandbox.Dockerfile`（代码执行容器镜像）
- `frontend/app/chat/page.tsx`
- `frontend/components/sidebar/Sidebar.tsx`
- `frontend/components/chat/WorkspaceToolbar.tsx`
- `frontend/components/chat/MessageInput.tsx`
- `tests/api/test_api.py`
- `tests/test_main_workflow_mixed.py`
- `tests/test_db_engine.py`

## 相关说明

- `PROJECT_STRUCTURE.md` 记录当前目录结构与模块职责
- `frontend/README.md` 记录前端工作台现状
- `docs/` 目录下保留了很多历史方案、设计稿和博客式记录，它们不应再被当作当前实现说明
