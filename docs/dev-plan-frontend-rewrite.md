# OpsMind 前端重构总开发计划

> **版本**：v1.2
> **日期**：2026-03-21
> **项目负责人**：项目总管
> **文档状态**：进行中（P0 已完成，P1 待启动）

---

## 目录

1. [项目背景与目标](#1-项目背景与目标)
2. [团队组成与职责](#2-团队组成与职责)
3. [技术架构设计](#3-技术架构设计)
4. [API 接口规范（后端）](#4-api-接口规范后端)
5. [前端模块设计](#5-前端模块设计)
6. [开发阶段与任务分解](#6-开发阶段与任务分解)
7. [分支管理规范](#7-分支管理规范)
8. [代码 Review 标准](#8-代码-review-标准)
9. [验收标准](#9-验收标准)
10. [风险与应对](#10-风险与应对)

---

## 1. 项目背景与目标

### 1.1 现状

OpsMind 当前使用 **Python + Streamlit** 作为前端，存在以下瓶颈：

- UI 高度受限，无法实现流式输出、动态图表、自定义交互
- 样式定制成本极高，Streamlit 组件无法脱离框架约束
- 前后端强耦合，UI 变更影响业务逻辑，测试困难
- 无法支持多用户并发会话的扩展需求

### 1.2 目标

| 目标 | 描述 |
|---|---|
| 前后端分离 | Python 业务逻辑层不动，外层加 FastAPI 接口层 |
| 现代化前端 | 使用 Next.js 15 + React 19 重写 UI |
| 流式交互 | 基于 SSE 实现 Agent ReAct 过程的实时展示 |
| 设计一致性 | 统一视觉语言，深色主题，品牌紫色系 |

### 1.3 核心原则

> **Python 后端业务代码零改动。**
> `agent.py`、`data_engine.py`、`chroma_engine.py`、`router.py` 等现有文件不得修改。
> 重构范围仅限：新增 FastAPI 适配层 + 全新 Next.js 前端。

---

## 2. 团队组成与职责

### 2.1 角色分工

```
项目总管（PM + Tech Lead）
├── 后端工程师 A    → FastAPI 适配层开发
├── 前端工程师 B    → Next.js 框架搭建、核心交互
├── 前端工程师 C    → 图表组件、UI 细节、动效
└── 测试工程师 D    → 接口测试、E2E 测试、验收
```

### 2.2 职责详述

#### 项目总管
- 维护本文档，版本迭代
- 发起并主持每阶段的 PR Review
- 负责主分支合并决策（`main` 分支唯一合并人）
- 跟踪各角色进度，协调阻塞

#### 后端工程师 A
- 完全负责 `src/api/` 目录下所有代码
- 交付物：可独立运行的 FastAPI 服务，所有接口通过 curl 测试
- 输出接口文档（OpenAPI 自动生成即可）
- **禁止**修改 `src/` 下已有的任何 Python 文件

#### 前端工程师 B（主）
- 负责 Next.js 项目初始化、设计系统、路由架构
- 负责会话管理、文件上传、SSE 消息流核心逻辑
- 负责 `useSSE` hook、API client 封装

#### 前端工程师 C（辅）
- 负责 `ChartViewer`、`TableViewer`、`ToolCallCard` 组件
- 负责 CSS 动效、响应式适配、Loading/Error 状态
- 负责 Sidebar 侧边栏交互

#### 测试工程师 D
- P0 阶段：编写 FastAPI 接口的自动化测试脚本（pytest）
- P2 阶段起：编写前端 E2E 测试（Playwright）
- 每个 PR 合并前执行完整测试并出具报告

---

## 3. 技术架构设计

### 3.1 整体架构

```
┌─────────────────────────────────────────────────────────┐
│                      浏览器                              │
│  ┌─────────┐  ┌──────────────────┐  ┌──────────────┐   │
│  │ Sidebar │  │    ChatPanel     │  │ ChartViewer  │   │
│  │ 会话管理 │  │  流式消息 + 工具卡 │  │ Plotly HTML  │   │
│  └─────────┘  └──────────────────┘  └──────────────┘   │
│           Next.js 15 (App Router, TypeScript)           │
└──────────────────────┬──────────────────────────────────┘
                       │ HTTPS + SSE
┌──────────────────────▼──────────────────────────────────┐
│                   FastAPI (新增层)                        │
│   src/api/main.py   src/api/routers/   src/api/schemas  │
│  ┌────────────────────────────────────────────────────┐  │
│  │              OpsMindCore（完全不动）                 │  │
│  │  router.py  →  agent.py  →  data_engine.py         │  │
│  │  main_workflow.py    chroma_engine.py               │  │
│  └────────────────────────────────────────────────────┘  │
│              SQLite  +  ChromaDB  +  charts/             │
└─────────────────────────────────────────────────────────┘
```

### 3.2 技术选型

| 层次 | 技术 | 版本 | 说明 |
|---|---|---|---|
| 前端框架 | Next.js | 15.x | App Router，SSR |
| 前端语言 | TypeScript | 5.x | 严格模式 |
| UI 样式 | Tailwind CSS | 4.x | + shadcn/ui 组件 |
| 图表渲染 | iframe | — | 直接嵌入后端生成的 Plotly HTML |
| 流式通信 | SSE (EventSource) | — | 自定义 useSSE hook |
| 后端接口 | FastAPI | 0.115.x | ASGI，async |
| 后端运行时 | Uvicorn | — | 配合 asyncio |
| 进程管理 | Supervisor / PM2 | — | 生产环境 |

### 3.3 部署结构

```
nginx (80/443)
├── /          → Next.js (3000)
└── /api/*     → FastAPI (8000)
```

开发阶段：Next.js 通过 `next.config.ts` 的 `rewrites` 代理 `/api/*` 到 FastAPI，无需 nginx。

---

## 4. API 接口规范（后端）

> **责任人：后端工程师 A**
> **交付形式**：代码 + OpenAPI 文档（`/docs`）+ curl 测试脚本

### 4.1 目录结构

```
src/api/
├── __init__.py
├── main.py             # FastAPI app 创建、CORS、路由注册
├── schemas.py          # 所有 Pydantic 数据模型
├── deps.py             # 依赖注入（OpsMindCore 单例）
└── routers/
    ├── sessions.py     # 会话 CRUD
    ├── chat.py         # 对话（含 SSE）
    └── files.py        # 文件上传 & 图表静态资源
```

### 4.2 接口列表

#### 健康检查

```
GET /api/health
Response: { "status": "ok", "version": "0.6.0" }
```

#### 会话管理

```
GET    /api/sessions
Response: { "sessions": [ { "id": str, "name": str, "created_at": str, "has_file": bool } ] }

POST   /api/sessions
Body:    { "name": str }          # 可选，默认"新对话"
Response: { "session_id": str, "name": str }

DELETE /api/sessions/{session_id}
Response: { "success": true }

PATCH  /api/sessions/{session_id}
Body:    { "name": str }          # 重命名会话
Response: { "success": true }

GET    /api/sessions/{session_id}/messages
Response: { "messages": Message[] }   # 会话切换时拉历史，禁止依赖内存缓存
```

#### 文件上传

```
POST /api/files/upload
Content-Type: multipart/form-data
Body: file=<Excel/CSV>, session_id=<str>
Response:
{
  "success": true,
  "filename": str,
  "rows": int,
  "columns": int,
  "preview": [ {...}, {...} ]     # 前5行
}
```

#### 流式对话（核心接口）

```
POST /api/chat/stream
Content-Type: application/json
Body:
{
  "session_id": str,
  "query": str
}

Response: text/event-stream
```

SSE 事件规范（前后端共同遵守）：

**事件顺序**：`status → intent → token×N → charts（可选）→ tables（可选）→ done`

```
# 状态提示
event: status
data: {"message": "正在识别意图..."}

# 意图识别结果
event: intent
data: {"primary": "DATA", "logic": "TREND", "domain": "FINANCE"}

# 流式文字 token（模拟流式：answer 按 20 字符/包切割推送）
event: token
data: {"content": "根据数据分析，"}

# 生成的图表（完整 ChartItem 对象，前端直接映射类型）
event: charts
data: {
  "files": [
    {"filename": "chart_xxx_bar.png",  "url": "/api/charts/chart_xxx_bar.png",  "type": "png",  "chart_type": "bar"},
    {"filename": "chart_xxx_line.html","url": "/api/charts/chart_xxx_line.html","type": "html", "chart_type": "line"}
  ]
}

# 生成的表格（完整 TableItem 对象，保存为 HTML 文件后返回 URL）
event: tables
data: {
  "files": [
    {"filename": "table_xxx.html", "url": "/api/charts/table_xxx.html", "table_type": "groupby"}
  ]
}

# 完成
event: done
data: {"session_id": "abc123"}

# 错误
event: error
data: {"message": "文件未上传，请先上传数据文件"}
```

> **注意**：`tool` 事件（ReAct 工具调用中间状态）本期不实现，列为 P3 需求。
> 不改 `agent.py` 无法获取工具调用中间事件，`ToolCallCard` 本期做降级处理（见 5.4 节）。

#### 图表/表格静态资源

```
GET /api/charts/{filename}
Response: text/html（Plotly HTML 图表或表格 HTML）| image/png（静态图）
```

> 图表和表格 HTML 文件均存放于 `data/exports/charts/`，共用此接口。已实现路径穿越防护。

### 4.3 关键实现要点（给 A 的技术备注）

**OpsMindCore 单例**：`deps.py` 中用模块级变量持有单例，避免每次请求重建。

```python
# deps.py
from src.main_workflow import OpsMindCore
_core: OpsMindCore | None = None

def get_core() -> OpsMindCore:
    global _core
    if _core is None:
        _core = OpsMindCore()
    return _core
```

**SSE 异步包装**：`process_query` 是同步阻塞函数，必须用 `asyncio.to_thread` 避免阻塞事件循环。

```python
# chat.py 核心结构
async def stream_chat(body: ChatRequest):
    async def event_generator():
        queue = asyncio.Queue()

        def status_callback(msg: str):
            queue.put_nowait({"event": "status", "data": {"message": msg}})

        async def run_in_thread():
            result = await asyncio.to_thread(
                core.process_query,
                query=body.query,
                session_id=body.session_id,
                status_callback=status_callback
            )
            queue.put_nowait(None)  # 结束信号

        asyncio.create_task(run_in_thread())

        while True:
            item = await queue.get()
            if item is None:
                break
            yield f"event: {item['event']}\ndata: {json.dumps(item['data'])}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")
```

> **注意**：`main_workflow.py` 需配合增加 `status_callback` 参数支持，**这是唯一允许的后端改动**，且只是加参数、不改逻辑。

---

## 5. 前端模块设计

> **责任人：前端工程师 B（架构）+ C（组件）**

### 5.1 目录结构

```
frontend/
├── app/
│   ├── layout.tsx              # 全局：字体加载、ThemeProvider
│   ├── page.tsx                # redirect → /chat
│   └── chat/
│       ├── layout.tsx          # 三栏布局壳（Sidebar + 主区域）
│       └── page.tsx            # 聊天主页面
│
├── components/
│   ├── sidebar/
│   │   ├── Sidebar.tsx         # 左侧栏容器（C 负责交互动效）
│   │   ├── NewChatButton.tsx   # 新建对话按钮
│   │   ├── SessionItem.tsx     # 单条会话数据逻辑（B 负责内部）
│   │   └── FileUploadZone.tsx  # 拖拽上传区域（C 负责）
│   │
│   ├── chat/
│   │   ├── ChatPanel.tsx       # 消息列表容器（滚动区）
│   │   ├── MessageBubble.tsx   # 单条消息渲染（user/assistant/error）
│   │   ├── StreamingMessage.tsx # 流式打字动画（收 token 事件）
│   │   ├── ToolCallCard.tsx    # 工具调用卡片（本期降级，见 5.4 节）
│   │   ├── IntentBadge.tsx     # 意图标签（DATA·TREND·FINANCE）
│   │   └── MessageInput.tsx    # 底部输入框（含停止按钮）
│   │
│   ├── ui/
│   │   └── ErrorBanner.tsx     # 断线错误提示组件（C 负责，B import 使用）
│   │
│   └── visualization/
│       ├── ChartViewer.tsx     # iframe 嵌入图表（sandbox="allow-scripts"）
│       └── TableViewer.tsx     # iframe 嵌入表格 HTML（与 ChartViewer 一致）
│
├── lib/
│   ├── api.ts                  # 封装所有 fetch 调用
│   └── useSSE.ts               # SSE 流订阅 hook
│
├── types/
│   └── index.ts                # 全局类型定义
│
└── styles/
    └── globals.css             # 设计 Token
```

### 5.2 设计 Token

```css
/* styles/globals.css */
:root {
  --brand:        #8B53FF;
  --brand-hover:  #7A44EE;
  --brand-light:  rgba(139, 83, 255, 0.12);
  --bg:           #0F0F13;
  --surface:      #1A1A24;
  --surface-high: #222230;
  --border:       #2A2A3A;
  --text:         #E8E8F0;
  --text-muted:   #8888AA;
  --success:      #34D399;
  --error:        #F87171;
  --warning:      #FBBF24;
  --radius:       8px;
  --radius-lg:    12px;
}
```

字体加载（`layout.tsx`）：`Inter`（正文）+ `Red Hat Display`（标题），均从 Google Fonts 引入。

### 5.3 核心 Hook 设计

#### `useSSE`（B 负责）

```typescript
// lib/useSSE.ts
// SSE 事件类型（与后端 schemas.py 严格对齐）
export type SSEMessage =
  | { event: 'status';  data: { message: string } }
  | { event: 'intent';  data: { primary: string; logic?: string; domain?: string } }
  | { event: 'token';   data: { content: string } }
  | { event: 'charts';  data: { files: ChartItem[] } }
  | { event: 'tables';  data: { files: TableItem[] } }
  | { event: 'done';    data: { session_id: string } }
  | { event: 'error';   data: { message: string } }
// tool 事件本期不实现（P3 需求，等 agent.py 重构后接入）

interface UseSSEOptions {
  onMessage: (msg: SSEMessage) => void
  onDone: () => void
  onError: (err: string) => void
}

export function useSSE() {
  // 使用 @microsoft/fetch-event-source 处理粘包和重连
  // npm install @microsoft/fetch-event-source
  const send = async (sessionId: string, query: string, opts: UseSSEOptions, signal: AbortSignal) => {
    await fetchEventSource('/api/chat/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId, query }),
      signal,
      onmessage(ev) {
        const msg = { event: ev.event, data: JSON.parse(ev.data) } as SSEMessage
        if (msg.event === 'done') opts.onDone()
        else if (msg.event === 'error') opts.onError(msg.data.message)
        else opts.onMessage(msg)
      },
      onerror(err) {
        opts.onError('连接中断')
        throw err  // 阻止自动重连
      }
    })
  }
  // 停止：abortController.abort()，前端断连即可，后端无需 cancel 接口
  return { send }
}
```

#### 状态管理（B 负责）

使用 React Context + useReducer，**不引入 Redux/Zustand**（项目规模不需要）：

```typescript
// 全局状态结构
interface ChatState {
  sessions:       Session[]
  activeSessionId: string | null
  messages:       Record<string, Message[]>   // sessionId → messages
  isStreaming:    boolean
  uploadedFile:   FileInfo | null
}
```

### 5.4 关键组件说明

#### `ToolCallCard`（C 负责）

**本期降级方案**（tool 事件 P3 再接入）：

- `intent` 事件到达时显示静态状态栏：
  ```
  🔍 正在分析数据...
  ```
- `done` 事件后替换为完成态：
  ```
  ✓ 分析完成（DATA · TREND）
  ```
- 组件骨架保留，数据接口预留，等 P3 接入真实 tool 事件

**完整工具名映射**（共 3 个，本期不会增加）：

```typescript
const TOOL_META = {
  query_knowledge_base: { label: "查询知识库",   icon: "📚" },
  get_data_info:        { label: "读取数据结构", icon: "🔍" },
  analyze_data:         { label: "分析数据",     icon: "📊" },
}
```

**P3 完整折叠设计**（备用，暂不实现）：
- 展开显示每步工具调用状态
- done 后：成功全部折叠，失败保持展开
- 折叠摘要格式：`✓ 读取数据结构  ✓ 查询知识库  ✗ 分析数据（列名不匹配）`

#### `ChartViewer`（C 负责）

```tsx
// 用 iframe 嵌入，避免 Plotly JS 冲突
// 注意：只用 allow-scripts，不加 allow-same-origin（安全决策，不得修改）
<iframe
  src={`/api/charts/${chart.url}`}
  className="w-full rounded-lg border border-border"
  style={{ height: '420px' }}   // P1/P2 固定高度，P3 改为 aspect-ratio: 16/9
  sandbox="allow-scripts"
/>
```

**全屏实现**：CSS position:fixed 方案，不重载 iframe，不用 Fullscreen API：

```tsx
<div className={isFullscreen ? "fixed inset-0 z-50 bg-background p-4" : "relative h-[420px]"}>
  <iframe ref={iframeRef} sandbox="allow-scripts" src={chart.url} className="w-full h-full" />
  <button onClick={() => setFullscreen(f => !f)}>⛶</button>
</div>
```

#### `TableViewer`（C 负责）

**使用 iframe，不使用 `dangerouslySetInnerHTML`**（安全决策，表格已保存为 HTML 文件）：

```tsx
<iframe
  src={table.url}
  className="w-full rounded-lg border border-border"
  style={{ height: '420px' }}
  sandbox="allow-scripts"
/>
```

#### `IntentBadge`（C 负责）

```
[ DATA · TREND · FINANCE ]   ← 每条 assistant 消息附带
```

---

## 6. 开发阶段与任务分解

### 6.1 里程碑概览

```
Week 1          Week 2          Week 3
P0──────┬───────P1──────┬───────P2──────┬──────P3─────P4──
        │               │               │
       [接口联调]        [核心交互]      [图表&打磨]  [验收]
```

### 6.2 P0 — FastAPI 适配层（Week 1 前半，约 3 天）

**责任人：后端工程师 A**

| 任务 | 文件 | 优先级 |
|---|---|---|
| FastAPI app 初始化，CORS 配置 | `src/api/main.py` | P0 |
| Pydantic 数据模型定义 | `src/api/schemas.py` | P0 |
| OpsMindCore 单例依赖注入 | `src/api/deps.py` | P0 |
| 会话 CRUD 接口 | `src/api/routers/sessions.py` | P0 |
| 文件上传接口 | `src/api/routers/files.py` | P0 |
| 图表静态资源接口 | `src/api/routers/files.py` | P0 |
| **SSE 流式对话接口** | `src/api/routers/chat.py` | P0 ⭐ |
| `main_workflow.py` 加 `status_callback` 参数 | `src/main_workflow.py` | P0 |
| curl 测试脚本 | `tests/api/test_curl.sh` | P0 |
| 启动脚本 | `run_api.sh` / `run_api.bat` | P0 |

**交付标准**：所有接口 curl 可调通，SSE 接口在 terminal 能看到逐行事件输出。

---

### 6.3 P1 — Next.js 骨架（Week 1 后半，约 2 天）

**责任人：前端工程师 B**

| 任务 | 文件 | 说明 |
|---|---|---|
| 初始化 Next.js 项目 | `frontend/` | `create-next-app`，选 TS + Tailwind + App Router |
| 配置设计 Token | `globals.css` | 上文 CSS 变量 |
| 配置字体 | `layout.tsx` | Inter + Red Hat Display |
| 安装 shadcn/ui | — | `npx shadcn@latest init` |
| 配置 API 代理 | `next.config.ts` | `/api/*` → `localhost:8000` |
| 三栏布局 | `app/chat/layout.tsx` | Sidebar 固定左 + 主区域自适应 |
| 路由结构 | `app/page.tsx` + `app/chat/page.tsx` | redirect + 主页 |
| 全局状态 Context | `lib/context.tsx` | ChatState + Reducer |

**⚠ P1 Exit Gate（B 进入 P2 的门槛）**：
- `types/index.ts` 全部类型定义冻结提交（Message、ChartItem、TableItem、Session 等）
- `context/AppContext.tsx` AppState 结构 + AppAction 枚举 + dispatch 签名冻结
- 以上两个文件未合并前，C 的 FileUploadZone（P2）不能进入正式开发

**交付标准**：`npm run dev` 能看到布局骨架，无报错，类型文件通过 TypeScript 严格编译。

**✅ P1 已完成（2026-03-21）** — TypeScript 零错误，Exit Gate 通过，B 进入 P2。

### P2 完成情况

**✅ P2 已完成（2026-03-21，commit 2b9d389，11 文件，960 行）**

待解锁：C 交付 `ErrorBanner.tsx`（`{ onRetry: () => void }`）后，B 做最终联调验证。

**⚠ 联调阻塞（已修复，45c2f27）**：Windows hnswlib/numpy native 库加载顺序冲突导致 OpsMindCore 初始化 segfault。修复：`api/main.py` 顶部预热 chromadb collection 确保 hnswlib 优先初始化。B 可继续联调。

**✅ P2 联调全部通过（2026-03-22）** — 7/7 接口验证通过，SSE 事件序列完整，会话切换历史消息正常。进入 P3。

**✅ P3 正式关闭（2026-03-22）** — B 完成 MessageBubble 嵌入（704ff85），C 交付全部 5 个组件（ErrorBanner/ChartViewer/TableViewer/IntentBadge/FileUploadZone，commits: 8d5f0d4, 1a8f582, 4e6550f），tsc 零错误，StreamingMessage 断线处理完整闭环。进入 P4。

**P4 进度（2026-03-22）**
- B ✅ 自测通过（完整 SSE 流程 status→intent→token×16→done）
- C ✅ 342d99e — Framer Motion 动效（消息淡入/Sidebar 滑动/Empty State）+ 4 断点响应式 + Loading Skeleton
- D ⏳ pytest / Playwright / Lighthouse 待交付

---

### 6.4 P2 — 核心交互（Week 2，约 4 天）

**责任人：B（主）+ C（FileUpload）**

| 任务 | 责任人 | 文件 |
|---|---|---|
| API client 封装 | B | `lib/api.ts` |
| `useSSE` hook 实现 | B | `lib/useSSE.ts` |
| 会话列表渲染 + 新建/删除 | B | `SessionItem.tsx` |
| 消息发送 + SSE 接收完整流程 | B | `ChatPanel.tsx` + `MessageBubble.tsx` |
| 流式打字效果 | B | `StreamingMessage.tsx` |
| 工具调用卡片（降级态） | C | `ToolCallCard.tsx` |
| `ErrorBanner` 组件 | C | `components/ui/ErrorBanner.tsx` ⚠ B 的前置依赖 |
| 文件拖拽上传区域 | C | `FileUploadZone.tsx` |
| 意图标签 | C | `IntentBadge.tsx` |
| 底部输入框（发送/停止） | B | `MessageInput.tsx` |

**交付标准**：完整对话流程可跑通，能看到 SSE 逐步渲染，工具调用有动画。

---

### 6.5 P3 — 图表与数据展示（Week 3 前半，约 2 天）

**责任人：前端工程师 C**

| 任务 | 文件 | 说明 |
|---|---|---|
| `ChartViewer` iframe 嵌入 | `visualization/ChartViewer.tsx` | sandbox="allow-scripts" |
| `TableViewer` iframe 嵌入 | `visualization/TableViewer.tsx` | 同上，不用 dangerouslySetInnerHTML |
| 图表 Loading 占位 | `ChartViewer.tsx` | Skeleton 占位 |
| 图表全屏展开 | `ChartViewer.tsx` | CSS position:fixed，不重载 iframe |
| 消息气泡中的图表/表格嵌入 | `MessageBubble.tsx` | — |
| 响应式适配 | 全局 | ≥1280px 完整，1024-1279px 侧边栏折叠，768-1023px 侧边栏抽屉，<768px 显示桌面提示 |
| tool 事件接入（ToolCallCard 完整版） | `ToolCallCard.tsx` | **等 agent.py 重构后实现，本期预留接口** |

---

### 6.6 P4 — 打磨与测试（Week 3 后半，约 2 天）

**责任人：C（动效）+ D（测试）**

| 任务 | 责任人 |
|---|---|
| 页面过渡动效（Framer Motion） | C | AOS 不引入，应用内动效全部用 Framer Motion |
| 响应式适配（≥1280px 桌面主设计） | C |
| 全局错误边界（ErrorBoundary） | B |
| Empty State / Loading Skeleton | C |
| FastAPI 接口 pytest 覆盖 | D |
| Playwright E2E：上传→提问→看图完整流程 | D |
| 性能检查（Lighthouse） | D |

---

## 7. 分支管理规范

```
main                ← 生产分支，只有 PM 可合并
├── develop         ← 集成分支，各功能 PR 合并到这里
│   ├── feature/api-backend        (A)
│   ├── feature/nextjs-skeleton    (B)
│   ├── feature/chat-streaming     (B)
│   ├── feature/file-upload        (C)
│   ├── feature/chart-viewer       (C)
│   └── feature/e2e-tests          (D)
```

**规则：**

1. 每个任务建独立 feature 分支，从 `develop` 切出
2. feature 完成后向 `develop` 发 PR，需至少 1 人 Review 通过
3. `develop` → `main` 的合并由 PM 在每阶段结束时执行
4. `main` 分支启用保护：禁止直接 push，必须通过 PR

**提交信息格式（Conventional Commits）：**

```
feat(api): add SSE streaming endpoint for chat
fix(frontend): correct tool call card collapse animation
chore: add .env.example for frontend
docs: update API interface spec
```

---

## 8. 代码 Review 标准

### PM 在 Review 时重点检查

**后端（A 的 PR）：**
- [ ] FastAPI 路由是否有正确的错误处理（`HTTPException`）
- [ ] SSE generator 是否处理了 client 断开连接的情况
- [ ] `asyncio.to_thread` 使用是否正确，是否有死锁风险
- [ ] 是否修改了禁止改动的 Python 业务文件（一票否决）
- [ ] Pydantic 模型字段是否与前端 SSE 事件格式完全对应

**前端（B/C 的 PR）：**
- [ ] TypeScript 是否有 `any` 类型（不允许）
- [ ] SSE 断线策略：`onerror` 是否 throw 阻止自动重连，是否显示 ErrorBanner
- [ ] 停止按钮是否通过 AbortController 断开（不能依赖 cancel 接口）
- [ ] 用户操作是否有防重复提交（发送中禁止再发）
- [ ] `iframe sandbox` 是否只有 `allow-scripts`，禁止 `allow-same-origin`
- [ ] `dangerouslySetInnerHTML` 是否完全消除（图表和表格均改 iframe）
- [ ] 是否有 `key` prop 缺失的列表渲染
- [ ] Message 类型是否与 `types/index.ts` 定稿版本完全一致

**测试（D 的 PR）：**
- [ ] 测试是否覆盖了正常流程 + 至少 2 个错误场景
- [ ] E2E 测试是否有足够的等待策略（避免时序问题）

---

## 9. 验收标准

### 功能验收

| 功能 | 验收条件 |
|---|---|
| 新建会话 | 点击后立即出现新会话，URL 切换 |
| 文件上传 | 拖拽或点击上传 Excel/CSV，显示文件名和行列数 |
| 发送消息 | 输入回车/点击发送，消息立即出现在列表 |
| 流式输出 | assistant 消息逐字出现，有打字光标 |
| 工具调用可视化 | ReAct 调用工具时显示进度卡片 |
| 图表展示 | 分析完成后图表嵌入消息，可全屏 |
| 意图标签 | 每条 assistant 消息显示 DATA/RAG 和逻辑维度 |
| 会话切换 | 切换后恢复历史消息 |
| 删除会话 | 确认后删除，列表更新 |
| 错误提示 | 后端报错时前端显示红色提示，不崩溃 |

### 非功能验收

| 指标 | 目标值 |
|---|---|
| 首屏加载（FCP） | ≤ 2s（localhost） |
| SSE 首个事件延迟 | ≤ 300ms（发送后到第一个 status 事件） |
| Lighthouse Performance | ≥ 80 |
| TypeScript 编译 | 零错误，零 `any` |
| pytest 通过率 | 100% |

---

## 10. 风险与应对

| 风险 | 概率 | 影响 | 应对 |
|---|---|---|---|
| SSE 在 Windows 开发环境有兼容问题 | 中 | 高 | 早期用 curl 验证，前端用 `fetch` 而非原生 `EventSource` |
| `asyncio.to_thread` 包装同步函数导致性能瓶颈 | 中 | 中 | P0 阶段压测，必要时引入线程池 |
| Streamlit 版本并行维护增加工作量 | 高 | 低 | P0 完成后停止 Streamlit 新功能开发，仅 bug fix |
| 前端 iframe 跨域问题 | 低 | 中 | 图表接口同域返回，不存在跨域 |
| agent.py ReAct 过程没有 callback 机制 | 已知 | 高 | 在 main_workflow.py 层注入 callback，A 负责方案设计 |

---

## 附录 A：环境变量说明

```bash
# 后端（.env，现有不变）
DEEPSEEK_API_KEY=...
DEEPSEEK_API_BASE=...
EMBEDDING_API_KEY=...
EMBEDDING_API_BASE=...
CHROMA_PERSIST_PATH=./data/chroma_db

# 前端（frontend/.env.local，新增）
NEXT_PUBLIC_API_BASE=http://localhost:8000   # 开发环境
```

## 附录 B：启动命令

```bash
# 启动 FastAPI 后端（开发）
cd opsmind
uvicorn src.api.main:app --reload --port 8000

# 启动 Next.js 前端（开发）
cd opsmind/frontend
npm run dev   # 默认 3000 端口，自动代理 /api/* → 8000

# 生产环境（Docker Compose，待 P4 阶段补充）
docker compose up
```

---

---

## 附录 C：前端类型定义（types/index.ts 定稿）

> 此版本为最终定稿，任何修改须经 PM 审批。

```typescript
export type MessageRole = "user" | "assistant" | "info" | "error";
export type IntentType  = "RAG" | "DATA" | "MIXED";

export interface ChartItem {
  filename:   string;       // e.g. "chart_20260321_bar.html"
  url:        string;       // /api/charts/{filename}
  type:       "html" | "png";
  chart_type: string;       // e.g. "bar", "scatter", "line"
}

export interface TableItem {
  filename:   string;
  url:        string;       // /api/charts/{filename}
  table_type: string;       // e.g. "groupby", "pivot", "correlation"
}

export interface Message {
  id:          string;
  session_id:  string;
  role:        MessageRole;
  content:     string;
  timestamp:   string;
  intent?:     IntentType;
  charts?:     ChartItem[];
  tables?:     TableItem[];
  isStreaming?: boolean;     // 流式进行中，持久化时去除
  error?:      boolean;      // 断线/失败态
  metadata?:   Record<string, unknown>;
}

export interface Session {
  session_id: string;
  title:      string;
  created_at: string;
  updated_at: string;
  file_path?: string;
  is_active:  boolean;
}

export interface FileInfo {
  name:    string;
  rows:    number;
  columns: number;
  preview: Record<string, unknown>[];
}
```

---

## 附录 D：变更日志

| 版本 | 日期 | 变更内容 |
|---|---|---|
| v1.0 | 2026-03-21 | 初稿发布 |
| v1.1 | 2026-03-21 | P0 完成：补充接口层实现说明，修正 SSE 事件格式，新增历史消息接口 |
| v1.2 | 2026-03-21 | 团队 QA 澄清：修正 charts/tables SSE 格式为完整对象，TableViewer 改 iframe，sandbox 去除 allow-same-origin，tool 事件降级为 P3，确认 Framer Motion 替代 AOS，新增 ErrorBanner 归属、响应式断点、类型定稿（附录 C） |
| v1.3 | 2026-03-21 | P1 完成：Next.js 骨架交付，TypeScript 零错误，Exit Gate 通过，B 进入 P2 |
| v1.4 | 2026-03-21 | 修复上传接口路径：/api/upload → /api/files/upload（files.py 装饰器，9a861c1）；图表接口 /api/charts/{filename} 不变 |

---

*本文档由项目总管维护。各阶段完成后在对应章节标注完成日期和实际偏差。*
