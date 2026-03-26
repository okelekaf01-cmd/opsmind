# OpsMind 项目结构

本文档更新时间：2026-03-25。

本文件只描述当前代码结构和职责分工，不复述历史方案。当前项目主线是 `FastAPI + Next.js`，`Streamlit` 入口仍在仓库中，但属于遗留/兼容路径。

## 总览

```text
opsmind/
├── README.md
├── PROJECT_STRUCTURE.md
├── requirements.txt
├── requirements-dev.txt
├── run_api.sh
├── run.sh
├── run_api.bat
├── run.bat
├── run_frontend.bat
├── src/
├── frontend/
├── tests/
├── data/
└── docs/
```

## 根目录

- `README.md`
  - 当前项目总说明
- `PROJECT_STRUCTURE.md`
  - 当前结构与模块职责
- `requirements.txt`
  - 后端运行依赖
- `requirements-dev.txt`
  - 开发与测试依赖
- `run_api.sh` / `run_api.bat`
  - FastAPI 主入口启动脚本
- `run.sh` / `run.bat`
  - 遗留 Streamlit 启动脚本
- `run_frontend.bat`
  - Next.js 前端启动脚本
- `resume_project_description.md`
  - 简历素材，不属于运行文档

## 后端目录 `src/`

```text
src/
├── api/
├── services/
├── ui/
├── utils/
├── agent.py
├── config.py
├── main.py
├── main_workflow.py
└── router.py
```

### `src/api/`

FastAPI 适配层。

- `main.py`
  - FastAPI 应用入口
  - 注册 CORS、全局异常处理、各类路由
- `deps.py`
  - `OpsMindCore` 依赖注入
- `schemas.py`
  - API 请求/响应模型
- `routers/sessions.py`
  - 会话、消息、文件解绑、预处理修复、表格配置
- `routers/auth.py`
  - 登录、当前用户、资料修改、密码修改
- `routers/chat.py`
  - SSE 流式对话接口
- `routers/files.py`
  - 数据文件上传、文件信息恢复、图表静态资源访问
- `routers/knowledge.py`
  - 企业知识库文档上传、列表筛选、元数据更新、分块查看、删除
- `routers/reports.py`
  - 报告预览、Markdown/PDF 导出、HTML 渲染
- `routers/db_connections.py`
  - 会话级数据库连接配置与测试
- `routers/settings.py`
  - 工作台设置、管理设置，以及图表路径兼容接口
- `routers/status.py`
  - 返回工作流状态、当前意图、消息数、文件状态

### `src/services/`

核心业务能力层。

- `__init__.py`
  - 懒加载导出，避免无关场景提前加载重型依赖
- `context_manager.py`
  - 多会话上下文管理
  - 文件绑定、消息写入、摘要压缩、自动命名
- `chat_engine.py`
  - 纯聊天场景的轻量对话引擎
- `chroma_engine.py`
  - 当前主知识库实现
  - 基于 Chroma 的本地 RAG
- `kb_ingestor.py`
  - 知识库文档分块与入库
- `data_engine.py`
  - 数据分析主引擎
  - 数据读取、预处理、规划、执行、图表与表格输出
- `data_preprocessor.py`
  - 结构诊断、清洗、预处理建议
- `chart_recommender.py`
  - 图表与表格推荐逻辑
- `interactive_charts.py`
  - 图表生成器
- `db_engine.py`
  - 会话级数据库直连
  - schema 获取、只读 SQL 执行、结果导出

### `src/`

- `main_workflow.py`
  - 项目中枢
  - `OpsMindCore.process_query()` 是主流程入口
- `router.py`
  - 一级意图识别与能力信号推断
  - 支持 `CHAT / RAG / DATA`，以及 mixed 能力提示
- `agent.py`
  - ReAct Agent
  - 当前工具包括知识库查询、数据分析规划/执行、数据库 schema、SQL 查询
- `config.py`
  - 环境变量与日志配置
- `main.py`
  - 遗留 Streamlit 入口
- `ui/`
  - 旧 UI 组件残留，当前主线基本不依赖这里

## 前端目录 `frontend/`

```text
frontend/
├── app/
├── components/
├── lib/
├── types/
├── package.json
├── next.config.ts
└── README.md
```

### `frontend/app/`

- `layout.tsx`
  - 根布局、主题初始化、全局 Provider
- `page.tsx`
  - 根路由，负责登录态校验与默认首页跳转
- `login/page.tsx`
  - 邮箱密码登录页
- `chat/layout.tsx`
  - 聊天工作台整体布局
  - 负责响应式侧边栏和移动端提示
- `chat/page.tsx`
  - 核心聊天页面
  - 串联状态栏、工作区面板、聊天区、输入区
- `data-sources/page.tsx`
  - 数据文件与数据库连接管理页
- `knowledge/page.tsx`
  - 知识库文档管理页
- `settings/page.tsx`
  - 个人设置、工作台设置、管理设置

### `frontend/components/`

- `sidebar/Sidebar.tsx`
  - 统一侧边导航与会话列表
- `sidebar/DBConnectionPanel.tsx`
  - 会话级数据库连接配置 UI
- `sidebar/KnowledgeUploadZone.tsx`
  - 保留的知识库管理原型组件，当前主路径已迁到独立知识库页面
- `chat/WorkspaceToolbar.tsx`
  - 报告导出按钮，以及工具/状态工作区面板
- `chat/ChatPanel.tsx`
  - 消息列表与流式消息渲染
- `chat/MessageInput.tsx`
  - 当前主数据上传入口
  - 发送、停止、近期文件、知识库快捷入口
- `chat/StreamingMessage.tsx`
  - SSE 过程中的状态渲染
- `chat/MessageBubble.tsx`
  - 单条消息展示
- `sidebar/FileUploadZone.tsx`
  - 旧的数据文件上传组件，仓库中仍保留
- `sidebar/SidebarFileSection.tsx`
  - 过渡组件，当前主路径未直接使用

### `frontend/lib/`

- `api.ts`
  - 非流式接口封装
- `useSSE.ts`
  - SSE 流式通信
- `context.tsx`
  - 全局状态管理
- `responseBlocks.ts`
  - 结构化响应块解析
- `useTheme.ts` / `useBreakpoint.ts`
  - 主题与断点逻辑

### `frontend/types/`

- `index.ts`
  - 前端状态、消息、文件、图表、数据库连接等类型定义

## 数据目录 `data/`

```text
data/
├── kb_docs/
├── exports/
├── uploads/
├── opsmind.db
└── test_opsmind.db
```

- `kb_docs/`
  - 本地知识库源文档目录
- `exports/charts/`
  - 图表与表格 HTML/PNG 输出目录
- `exports/db_queries/`
  - 数据库查询导出结果
- `uploads/`
  - 会话上传的数据文件
- `opsmind.db`
  - 运行期 SQLite，会话与消息持久化
- `test_opsmind.db`
  - 测试用 SQLite

## 测试目录 `tests/`

```text
tests/
├── api/
├── e2e/
├── fixtures/
└── test_*.py
```

- `api/test_api.py`
  - FastAPI 路由契约测试
- `api/test_session_runtime_lazy_init.py`
  - 运行时懒初始化相关测试
- `e2e/test_e2e.py`
  - Playwright 端到端测试
- `test_main_workflow_*.py`
  - 工作流编排测试
- `test_db_engine.py`
  - 数据库只读查询与导出测试
- `test_kb_ingestor.py`
  - 知识库入库测试
- `test_router_chat.py` / `test_router_mixed.py`
  - 路由与能力信号测试
- `test_preprocessing_advisor.py`
  - 预处理建议与确认测试

## 文档目录 `docs/`

- 当前 `docs/` 目录中混合了历史方案、设计稿、博客记录和阶段性计划
- 这些文件对理解演进过程有帮助，但不应直接视为当前实现说明
- 当前最应该信任的文档是：
  - `README.md`
  - `PROJECT_STRUCTURE.md`
  - `frontend/README.md`

## 当前主线与遗留部分

### 当前主线

- FastAPI API 层
- Next.js 聊天工作台
- `OpsMindCore`
- ReAct Agent
- Chroma 本地知识库
- 会话级数据库直连

### 遗留或兼容路径

- `src/main.py` 的 Streamlit 界面
- `run.sh` / `run.bat`
- 一些未完全清理的前端过渡组件

## 现阶段最重要的后续方向

根据当前代码完成度，项目下一阶段应按以下顺序推进：

1. 完善数据库接入
2. 编写登录系统
3. 设置正式菜单与导航结构
4. 完善企业知识库模块
5. 最后处理部署
