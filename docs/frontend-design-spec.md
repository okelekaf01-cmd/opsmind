# 用图说（yongtu-ai）前端设计完整规范文档

> 本文档目标：仅通过阅读本文，即可完整复现本项目的前端设计方案。
> 生成时间：2026-03-20

---

## 一、整体架构设计

### 1.1 前端技术栈

| 分类 | 技术选型 | 版本 | 说明 |
|---|---|---|---|
| 框架 | Next.js | 15.1.6 | App Router 架构，SSR + API Routes 一体化 |
| UI 层 | React | 19.0.0 | 最新 React 版本，concurrent 特性 |
| 语言 | TypeScript | 5.7.3 | 严格模式，路径别名 `@/*` |
| 样式 | Tailwind CSS | 4.0.3 | Utility-first，PostCSS 后处理 |
| 主题 | next-themes | 0.4.4 | Dark/Light 模式，class 切换策略 |
| 字体 | next/font/google | - | Inter（正文）+ Red Hat Display（标题） |
| 视频渲染 | Remotion | 4.0.436 | 客户端预览 + 服务端渲染输出 |
| 3D/WebGL | @react-three/fiber + Three.js | 9.5.0 / 0.183.2 | 视频特效层 |
| AI 集成 | @google/genai | 1.29.0 | 双供应商：Gemini API + Vertex AI |
| 内容 | MDX（next-mdx-remote） | - | 博客系统，支持 JSX 嵌入 |
| 滚动动画 | AOS | 3.0.0-beta.6 | 营销页滚动动效 |
| 轮播 | Swiper | 8.4.7 | 营销页 Testimonials 等轮播 |
| 日期 | date-fns | 4.1.0 | 日期格式化 |
| 代码高亮 | Shiki | 4.0.1 | MDX 文档代码块 |
| 本地数据库 | SQLite（sqlite3） | - | 配额/积分/使用统计 |
| HTTP 客户端 | undici | 7.16.0 | 服务端 fetch 增强 |
| 构建加速 | Turbopack（可选） | - | `next dev --turbopack` 启动 |
| 发布管理 | semantic-release | - | 自动版本号和 Changelog |

**整体定位：** 这是一个 **全栈一体化项目**，前端 UI 与后端 API 共存于同一个 Next.js 应用中。前端采用 React 19 + Next.js App Router，后端通过 `app/api/` 目录的 Route Handler 实现，数据层使用本地文件系统（JSON 文件）和 SQLite。

---

### 1.2 项目目录结构

```
yongtu-ai/
├── app/                          # Next.js App Router 核心目录
│   ├── api/                      # 后端 API Route Handlers（全栈 BFF 层）
│   │   ├── auth/                 # 认证接口：login / register / logout / me
│   │   ├── studio/               # 视频编辑工作室 API
│   │   │   ├── projects/         # 项目 CRUD
│   │   │   ├── agent/            # AI Agent 流式接口（SSE）
│   │   │   └── render/           # 视频渲染触发与状态
│   │   ├── generate-video/       # 视频生成（AI 驱动）
│   │   ├── download-video/       # 视频流式下载
│   │   ├── auto-video-jobs/      # 后台自动视频生成任务队列
│   │   ├── acquisition/          # 内容采集（爬虫/搜索/提取）
│   │   ├── marketplace/          # 市场交易接口
│   │   ├── templates/            # 模板库接口
│   │   ├── scenario-plans/       # AI 场景规划接口
│   │   ├── content-items/        # 内容素材管理
│   │   ├── text-assist/          # AI 文本辅助
│   │   ├── usage/                # 用量与配额查询
│   │   └── test-config/          # 开发调试：配置检查
│   │
│   ├── dashboard/                # 已登录用户工作台（受保护路由）
│   │   ├── layout.tsx            # Dashboard 布局（含侧边栏/顶栏）
│   │   ├── page.tsx              # 工作台首页
│   │   ├── studio/               # 视频编辑器页面
│   │   ├── create/               # 创建入口（text-to-video 等）
│   │   ├── templates/            # 模板库页面
│   │   ├── marketplace/          # 市场页面
│   │   └── settings/             # 用户设置
│   │
│   ├── auth/                     # 认证页面（公开路由）
│   │   ├── login/                # 登录页
│   │   └── register/             # 注册页（实际重定向到 login）
│   │
│   ├── blog/                     # MDX 博客系统（公开）
│   ├── about/                    # 关于页（营销）
│   ├── contact/                  # 联系页（营销）
│   ├── testimonials/             # 用户推荐页（营销）
│   ├── motion-preview/           # 动效预览开发工具页
│   │
│   ├── css/                      # 全局样式
│   │   ├── style.css             # 主样式入口（引入 Tailwind + 自定义变量）
│   │   └── additional-styles/    # 补充样式
│   │       ├── theme.css         # CSS 颜色变量主题
│   │       ├── utility-patterns.css  # 工具类样式
│   │       ├── range-slider.css  # 滑块组件样式
│   │       └── toggle-switch.css # 开关组件样式
│   │
│   ├── layout.tsx                # 根布局（字体注入、全局 CSS）
│   ├── layout-shell.tsx          # 布局 Shell（ThemeProvider 包裹层）
│   ├── theme-provider.tsx        # next-themes 配置
│   └── page.tsx                  # 首页（营销落地页）
│
├── components/                   # React 组件库
│   ├── ui/                       # 原子/通用 UI 组件
│   │   ├── header.tsx            # 网站顶部导航
│   │   ├── footer.tsx            # 网站底部
│   │   ├── logo.tsx              # Logo 组件
│   │   ├── theme-toggle.tsx      # 主题切换按钮
│   │   └── mobile-menu.tsx       # 移动端菜单
│   │
│   ├── dashboard/                # 工作台业务组件
│   │   ├── dashboard-shell.tsx   # 工作台容器布局
│   │   ├── dashboard-header.tsx  # 工作台顶部栏
│   │   ├── dashboard-sidebar.tsx # 侧边栏导航
│   │   ├── quick-create-card.tsx # 快速创建卡片
│   │   ├── stats-overview.tsx    # 统计概览组件
│   │   ├── recent-videos.tsx     # 最近项目列表
│   │   └── studio/               # 视频编辑器专属组件
│   │       ├── studio-header.tsx         # 编辑器顶部工具栏
│   │       ├── keyframe-list.tsx         # 关键帧列表
│   │       ├── keyframe-card.tsx         # 单帧卡片
│   │       ├── ai-panel.tsx              # AI 辅助对话面板
│   │       ├── preview-player.tsx        # Remotion 预览播放器
│   │       ├── layer-panel.tsx           # 图层控制面板
│   │       ├── element-inspector.tsx     # 图层属性检查器
│   │       ├── animation-picker.tsx      # 动效选择器
│   │       ├── media-picker.tsx          # 媒体素材选择器
│   │       ├── motion-brush-canvas.tsx   # 运动笔刷画布（Motion Brush）
│   │       ├── render-panel.tsx          # 渲染输出控制面板
│   │       ├── scene-kit-panel.tsx       # 场景套件面板
│   │       └── timeline/                 # 时间线组件群
│   │           ├── timeline-track.tsx        # 轨道容器
│   │           ├── timeline-caption-clip.tsx # 字幕片段
│   │           └── timeline-transition-chip.tsx # 过渡效果芯片
│   │
│   ├── mdx/                      # MDX 内容专用渲染组件
│   └── utils/                    # 工具类组件（ErrorBoundary 等）
│
├── lib/                          # 业务逻辑、工具函数、服务层（96 个文件）
│   ├── ai-provider.ts            # AI 供应商抽象（Gemini / Vertex AI）
│   ├── feature-flags.ts          # 功能开关系统
│   ├── auth/                     # 认证系统（JWT + 文件存储）
│   │   ├── constants.ts          # 认证常量（Cookie 名等）
│   │   ├── store.ts              # 用户数据持久化（JSON 文件）
│   │   ├── request.ts            # 服务端读取当前用户
│   │   ├── token.ts              # JWT 签发与验证（Node.js 环境）
│   │   ├── token-edge.ts         # JWT 验证（Edge Runtime 兼容）
│   │   ├── password.ts           # 密码 bcrypt 加密
│   │   └── role.ts               # 角色管理
│   ├── db/                       # SQLite 数据库层
│   │   └── sqlite.ts             # 连接管理 + Schema 初始化 + WAL 模式
│   ├── studio/                   # 视频编辑核心业务逻辑
│   │   ├── types.ts              # 全量类型定义（核心数据模型）
│   │   ├── store.ts              # 项目持久化（JSON 文件 CRUD）
│   │   ├── ai-agent.ts           # AI Agent 多轮对话 + 流式响应
│   │   └── video-generator.ts    # Remotion 视频渲染逻辑
│   ├── remotion/                 # Remotion 集成层
│   │   ├── compositions/         # 视频合成组件（React 组件树）
│   │   └── motion/               # 动效模块（背景/文字/叠层动效库）
│   ├── auto-video/               # 自动视频生成任务逻辑
│   ├── acquisition-provider/     # 内容采集供应商接口
│   ├── content-items/            # 内容素材管理
│   ├── marketplace/              # 市场逻辑
│   ├── templates/                # 模板版本管理
│   ├── motion/                   # 动效工具
│   └── api/                      # API 工具函数（response helpers 等）
│
├── public/                       # 静态资源（图片、图标等）
├── scripts/                      # 开发/维护脚本
│   └── auth-cli.ts               # 用户管理 CLI（创建账号等）
├── docs/                         # 项目文档
├── .data/                        # 运行时数据目录（不入 git）
│   ├── auth/users.json           # 用户数据
│   ├── studio-projects/          # 视频项目（每个项目一个 JSON 文件）
│   └── yongtu.sqlite             # SQLite 数据库文件
│
├── package.json                  # 依赖与脚本
├── tsconfig.json                 # TypeScript 配置
├── next.config.js                # Next.js 配置
├── tailwind.config.js            # Tailwind 配置
├── postcss.config.js             # PostCSS 配置
├── middleware.ts                 # 路由级权限中间件
└── .env.local                    # 本地环境变量（不入 git）
```

---

### 1.3 模块划分与页面组织方式

项目按 **功能域** 横向划分为四大模块：

| 模块 | 路径 | 性质 |
|---|---|---|
| 营销站 | `/`, `/about`, `/blog`, `/testimonials`, `/contact` | 公开，SEO 重要 |
| 认证系统 | `/auth/login`, `/auth/register` | 公开，已登录跳转 |
| 工作台（核心产品） | `/dashboard/*` | 受保护，需登录 |
| 开发工具 | `/motion-preview` | 内部开发用 |

每个功能域在 `app/` 下有独立的 `layout.tsx`，实现布局隔离：
- 营销站使用 `components/ui/header.tsx` + `components/ui/footer.tsx`
- 工作台使用 `components/dashboard/dashboard-shell.tsx`（侧边栏 + 顶栏布局）

---

### 1.4 路由设计与权限控制逻辑

**路由权限由 `middleware.ts` 统一拦截，运行在 Edge Runtime。**

```
请求 → middleware.ts
  ├── 读取 Cookie（AUTH_COOKIE_NAME）
  ├── 验证 JWT（verifyAuthTokenEdge，Edge 兼容）
  │
  ├── [已登录 + 访问 /auth/*] → 重定向 /dashboard/create/text-to-video
  │
  ├── [访问公开路由] → 直接放行
  │
  ├── [访问受保护页面 /dashboard/* + 未登录] → 重定向 /auth/login?next={pathname}
  │
  └── [访问受保护 API + 未登录] → 返回 401 JSON
```

**受保护页面：**
```
/dashboard/:path*
```

**受保护 API：**
```
/api/auto-video-jobs/:path*
/api/usage/:path*
/api/generate-video/:path*
/api/download-video/:path*
/api/text-assist/:path*
/api/test-config/:path*
```

注意：`/api/studio/` 系列接口在中间件层**不保护**，由各 Route Handler 内部调用 `getCurrentUser()` 鉴权。

---

## 二、核心设计思想

### 2.1 设计原则

1. **全栈一体化：** 前后端共用同一个 Next.js 项目，API Routes 即 BFF 层，避免跨仓库协作成本。
2. **文件即数据库：** 用户数据和项目数据以 JSON 文件形式存储在 `.data/` 目录，无需部署关系型数据库，适合独立部署场景。
3. **最小侵入原则（源自 CLAUDE.md）：** 代码改动遵循最小变更原则，禁止无关重构，每次改动都需要可验证、可回退。
4. **功能开关优先：** 新功能通过 `lib/feature-flags.ts` 开关控制，环境变量驱动，不影响已有逻辑。
5. **AI 成本可控：** 每次 AI 调用都追踪 token 成本，按日配额限流，防止超支。
6. **向后兼容数据模型：** 关键帧支持新架构（`layers` 数组）和旧架构（扁平字段）并存，通过条件渲染平滑过渡。

---

### 2.2 状态管理方案及数据流转逻辑

**本项目没有使用 Redux/Zustand/Jotai 等客户端全局状态库。** 状态管理依赖以下几层：

```
[服务端数据] ←→ [Next.js Route Handler] ←→ [React Server Components / Client Components]
                                                        ↓
                                               [组件本地 useState/useReducer]
                                                        ↓
                                               [表单提交 / fetch 调用 API]
                                                        ↓
                                               [服务端写入 .data/ 文件系统]
```

**数据流向（以视频编辑器为例）：**

1. 页面加载：服务端 `GET /api/studio/projects/:id` → 返回 JSON → 客户端组件持有 `project` state
2. 用户编辑帧：前端修改本地 state（乐观更新）→ 防抖后 `PATCH /api/studio/projects/:id`
3. AI 生成内容：前端发起 `POST /api/studio/agent` → SSE 流式返回 `AgentEvent` → 前端实时更新对应帧的 state
4. 最终渲染：前端触发 `POST /api/studio/render` → 服务端调用 Remotion → 返回视频 URL

---

### 2.3 组件设计规范

**两层组件划分：**

| 层级 | 目录 | 特征 |
|---|---|---|
| 原子/通用 UI 组件 | `components/ui/` | 无业务逻辑，纯展示，可跨页面复用 |
| 业务组件 | `components/dashboard/` | 有业务语义，知道 API 结构，与具体功能域绑定 |

**组件文件命名：** 全部 kebab-case（如 `keyframe-card.tsx`），与 Next.js App Router 约定一致。

**Server vs Client 组件策略：**
- 页面级组件（`page.tsx`, `layout.tsx`）默认为 Server Component
- 含交互逻辑的组件（如 `ai-panel.tsx`, `keyframe-card.tsx`）顶部添加 `'use client'`
- 服务端组件负责数据获取，客户端组件负责交互状态

---

### 2.4 通用模式

**API 调用模式（客户端）：**
```typescript
// 标准客户端 fetch 调用
const res = await fetch('/api/studio/projects', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(payload),
})
if (!res.ok) throw new Error(await res.text())
const data = await res.json()
```

**SSE 流式接收模式（AI Agent）：**
```typescript
const res = await fetch('/api/studio/agent', { method: 'POST', body: ... })
const reader = res.body!.getReader()
const decoder = new TextDecoder()
while (true) {
  const { done, value } = await reader.read()
  if (done) break
  const lines = decoder.decode(value).split('\n')
  for (const line of lines) {
    if (!line.startsWith('data: ')) continue
    const event: AgentEvent = JSON.parse(line.slice(6))
    // 处理各类事件：text_chunk / image_done / usage / done ...
  }
}
```

**服务端 Route Handler 模式：**
```typescript
// app/api/studio/projects/route.ts
export async function GET(req: NextRequest) {
  const user = await getCurrentUser(req) // 内部鉴权
  if (!user) return NextResponse.json({ error: '未登录' }, { status: 401 })
  const projects = await listProjects(user.id)
  return NextResponse.json(projects)
}
```

---

## 三、UI 与交互设计

### 3.1 设计系统

**字体：**
- 正文：`Inter`，CSS 变量 `--font-inter`，body 类 `font-inter`
- 标题：`Red Hat Display`，CSS 变量 `--font-red-hat-display`
- 全局 `antialiased`（抗锯齿），`tracking-tight`（字间距收紧）

**颜色体系（CSS 变量 + Tailwind）：**

| 用途 | 颜色 | 备注 |
|---|---|---|
| 主品牌色 | `#8B53FF`（紫色） | 按钮、强调、CTA |
| 主灰色系 | Gray 50–900 | 文字、边框、背景 |
| 辅助色 | Indigo、Teal | 辅助信息 |
| 强调色 | Purple、Pink | 渐变装饰 |
| 浅色背景 | `bg-white` | `dark:bg-gray-900` |
| 浅色文字 | `text-gray-900` | `dark:text-gray-100` |

**深色模式：**
- 使用 `next-themes`，策略为 `class`（在 `<html>` 上切换 `dark` 类）
- 所有颜色使用 Tailwind `dark:` 变体响应
- 默认主题：`light`

**间距体系：** 遵循 Tailwind 默认 4px 基础单位（`p-4` = 16px，`gap-6` = 24px）

**阴影与圆角：** Tailwind 默认体系，卡片通常 `rounded-xl shadow-md`

---

### 3.2 页面布局模式

**营销页布局（首页/关于/博客）：**
```
┌─────────────────────────────────────────┐
│  Header（固定顶栏，Logo + 导航 + 主题切换）│
├─────────────────────────────────────────┤
│  Hero Section（大图 + CTA 按钮）          │
│  Features Section                       │
│  Testimonials（Swiper 轮播）             │
│  CTA Section                            │
├─────────────────────────────────────────┤
│  Footer                                  │
└─────────────────────────────────────────┘
```

**工作台布局（Dashboard）：**
```
┌──────────┬──────────────────────────────┐
│          │  Dashboard Header（顶栏）     │
│ Sidebar  ├──────────────────────────────┤
│ 侧边栏   │                              │
│          │  Page Content（主内容区）    │
│          │                              │
└──────────┴──────────────────────────────┘
```

**视频编辑器布局（Studio）：**
```
┌─────────────────────────────────────────┐
│  Studio Header（项目名 + 操作按钮）       │
├──────────┬──────────────┬───────────────┤
│ 关键帧   │              │  AI Panel     │
│ 列表     │  预览区域     │  或            │
│（左侧栏）│  Remotion     │  Layer Panel  │
│          │  Player       │（右侧栏）     │
├──────────┴──────────────┴───────────────┤
│  Timeline（时间线轨道，底部）             │
└─────────────────────────────────────────┘
```

---

### 3.3 交互逻辑

**加载状态：**
- AI 生成中：在 `keyframe.generating` 字段中标记 `{ title: true, text: true, image: true }`
- 生成中的卡片显示 Spinner + 禁用操作按钮
- AI Panel 显示流式文字（token 逐字出现效果）

**错误处理：**
- API 错误：`if (!res.ok) throw new Error(...)` → 通过 React `useState` 展示错误 Banner
- 视频生成失败：`videoStatus: 'failed'` + `videoError: VideoGenerationError` 结构化错误，包含 `stage`（失败阶段）、`code`、`message`
- 配额超限：返回 429 状态码，前端展示配额升级提示

**反馈机制：**
- 成功操作：状态更新后 UI 即时反映（乐观更新）
- AI 生成进度：SSE 实时推送 `text_chunk`、`image_start`、`image_done` 等事件
- 成本透明：`usage` 事件返回 `costUsd`，UI 可展示本次操作消耗

**营销页滚动动效（AOS）：**
```typescript
// layout-shell.tsx 或页面级
import AOS from 'aos'
useEffect(() => {
  AOS.init({ once: true, disable: 'phone' })
}, [])
// 元素上使用 data-aos="fade-up" 等属性
```

---

### 3.4 响应式方案

- **营销页：** 全响应式，使用 Tailwind 断点 `sm:` / `md:` / `lg:`，移动端使用 `mobile-menu.tsx` 汉堡菜单
- **工作台/编辑器：** 以桌面为主，移动端适配有限（视频编辑器为复杂桌面工具）
- AOS 动画在手机端禁用（`disable: 'phone'`）

---

## 四、关键功能实现方式

### 4.1 视频编辑器（Studio）

**实现思路：**
以"关键帧（Keyframe）"为核心数据单元，每个关键帧对应视频中的一个场景，包含图片/视频素材、字幕文案、过渡效果、动效配置、图层数组。

**核心数据结构（伪代码）：**
```typescript
// lib/studio/types.ts
interface StudioProject {
  id, title, description
  keyframes: StudioKeyframe[]    // 帧数组
  transitions: StudioTransitionEffect[]  // 帧间过渡
  tracks: StudioTimelineTrack[]  // 时间线轨道
  aspectRatio: '16:9' | '9:16' | '1:1'
  style: 'cinematic' | 'minimal' | 'energetic' | 'documentary'
  sceneKits: SceneKits           // 开场/结尾套件
  status: 'draft' | 'rendering' | 'completed' | 'failed'
  totalCostUsd: number           // 累计 AI 成本
}

interface StudioKeyframe {
  id, order
  title: string          // 方向定位（内部备注，不展示）
  text: string           // 字幕文案（展示在视频中）
  imagePrompt: string    // 图片生成英文 Prompt
  imageSrc: string       // base64 或 /api/ 路径
  videoSrc: string       // 视频 URL（Remotion OffthreadVideo）
  videoStatus: 'generating' | 'done' | 'failed'
  videoError: VideoGenerationError
  durationSeconds: number  // 默认 4 秒
  transition: 'fade' | 'slide-left' | 'slide-up' | 'zoom' | 'none'
  motionEffects: { background, textEffect, overlay[] }
  layers?: StudioLayer[]  // 新架构：图层数组
  generating: { title, text, image, video }  // UI 状态
}
```

**图层系统（新架构）：**
```typescript
interface StudioLayer {
  id, name, type, order, visible, locked
  x, y, width, height  // 相对画布百分比 0–100
  rotation, opacity
  content: LayerContent  // 联合类型（background/image/video/text/shape/overlay/dataviz/effect）
  animation: ElementAnimation  // 三段式动画（in/hold/out）
  startFrame, endFrame  // 在关键帧内的时序
}
```

**涉及组件：**
- `keyframe-list.tsx` → 渲染帧列表，支持拖拽排序
- `keyframe-card.tsx` → 单帧编辑（图片/文案/动效）
- `layer-panel.tsx` → 图层控制（仅新架构帧）
- `element-inspector.tsx` → 选中图层的属性编辑器
- `preview-player.tsx` → Remotion Player 实时预览

**数据流：**
```
用户编辑 keyframe-card
  → 前端 state 更新（乐观）
  → debounce PATCH /api/studio/projects/:id
  → 服务端写入 .data/studio-projects/{id}.json
  → 用户点预览 → Remotion Player 读 props 重渲染
```

---

### 4.2 AI Agent 系统

**实现思路：**
AI Agent 维护多轮对话历史（`ChatMessage[]`），用户每次触发生成都携带当前对话历史，服务端拼接 System Prompt（含项目上下文）后调用 Gemini API，以 SSE 流式返回生成进度。

**关键代码结构：**
```typescript
// 前端触发 AI 生成
async function runAgent(frameIndex: number, operation: 'all' | 'text' | 'image') {
  const response = await fetch('/api/studio/agent', {
    method: 'POST',
    body: JSON.stringify({
      projectId,
      keyframes: project.keyframes,
      targetFrameIndex: frameIndex,
      operation,
      history: chatHistory,  // 前端维护
    })
  })
  // SSE 解析
  const reader = response.body.getReader()
  for await (const event of parseSSE(reader)) {
    switch (event.type) {
      case 'text_chunk':  // 实时更新文案
        updateFrame(event.frameIndex, { text: accumulatedText })
        break
      case 'image_done':  // 更新图片
        updateFrame(event.frameIndex, { imageSrc: event.imageSrc })
        break
      case 'usage':  // 更新成本显示
        setTotalCost(event.totalCostUsd)
        break
      case 'assistant_message':  // 追加到对话历史
        setChatHistory(prev => [...prev, event.message])
        break
    }
  }
}
```

**Server Side（lib/studio/ai-agent.ts）：**
```typescript
// System Prompt 构造
const systemPrompt = `
你是视频创作 AI，当前项目：${projectTitle}
视频风格：${style}，宽高比：${aspectRatio}
当前有 ${keyframes.length} 个关键帧...
[各帧当前内容列表]
`
// 调用 Gemini 多模态生成
const result = await aiClient.models.generateContentStream({
  model: 'gemini-2.0-flash-exp',
  contents: [...history, { role: 'user', parts: [{ text: userPrompt }] }],
  systemInstruction: systemPrompt,
})
// SSE 推流
for await (const chunk of result) {
  yield `data: ${JSON.stringify({ type: 'text_chunk', text: chunk.text })}\n\n`
}
```

---

### 4.3 视频渲染（Remotion）

**实现思路：**
Remotion 将 React 组件树渲染为 MP4 视频。客户端使用 `@remotion/player` 提供实时预览，服务端使用 `@remotion/renderer` + `@remotion/bundler` 导出最终视频文件。

**输入数据格式：**
```typescript
interface StudioVideoProps {
  title: string
  keyframes: StudioKeyframe[]
  transitions?: StudioTransitionEffect[]
  aspectRatio: AspectRatio
  style: VideoStyle
  sceneKits?: SceneKits
}
```

**渲染流程：**
```
前端点击"导出视频"
  → POST /api/studio/render/start { projectId }
  → 服务端加载项目数据
  → 服务端调用 Remotion bundler 构建
  → 服务端调用 renderMedia({ composition: 'StudioVideo', inputProps })
  → 写入 .data/ 目录
  → 前端轮询 GET /api/studio/render/status → 获得视频 URL
  → 前端展示下载链接
```

**组合（Composition）结构：**
```
lib/remotion/compositions/
  StudioVideo.tsx     ← 主合成（遍历关键帧）
  KeyframeScene.tsx   ← 旧架构场景（扁平字段）
  LayerScene.tsx      ← 新架构场景（layers 数组）
  TransitionWrapper.tsx ← 帧间过渡动画包装层
```

---

### 4.4 认证系统

**实现思路：**
纯自研认证，不依赖 NextAuth 等第三方库。JWT 存储在 httpOnly Cookie，用户数据持久化为本地 JSON 文件。

```typescript
// 登录流程
POST /api/auth/login
  → 读取 .data/auth/users.json，查找匹配邮箱
  → bcrypt.compare(password, user.passwordHash)
  → 签发 JWT → Set-Cookie: auth_token=<token>; HttpOnly

// 鉴权流程（中间件）
middleware.ts
  → Cookie.get('auth_token')
  → verifyAuthTokenEdge(token)  // Edge Runtime 兼容的 JWT 验证
  → payload.userId 注入请求上下文

// 服务端 Route Handler 鉴权
lib/auth/request.ts → getCurrentUser(request)
  → 读 Cookie → 验 JWT → 查 users.json → 返回 User 对象
```

---

### 4.5 功能开关（Feature Flags）

```typescript
// lib/feature-flags.ts
export const featureFlags = {
  studioScenarioMode: process.env.STUDIO_SCENARIO_MODE === 'true',
  templateLibraryV1: process.env.TEMPLATE_LIBRARY_V1 === 'true',
  marketplaceV1: process.env.MARKETPLACE_V1 === 'true',
  acquisitionProvidersV1: process.env.ACQUISITION_PROVIDERS_V1 === 'true',
}

// 使用方式
if (featureFlags.marketplaceV1) {
  // 渲染市场功能
}
```

---

## 五、接口与数据管理

### 5.1 API 调用方式（封装策略）

本项目**没有独立的 API Client 封装层**，各页面组件直接调用原生 `fetch` 到 `/api/*` 路径。

服务端 Route Handler 统一结构：
```typescript
// 标准成功响应
return NextResponse.json(data)

// 标准错误响应
return NextResponse.json({ error: '错误信息' }, { status: 400 })

// 鉴权检查
const user = await getCurrentUser(req)
if (!user) return NextResponse.json({ error: '未登录' }, { status: 401 })
```

Route Handler 工具函数位于 `lib/api/`，包含 response helper、request 解析等通用逻辑。

---

### 5.2 数据存储与更新机制

**三层存储：**

| 层 | 用途 | 路径 | 说明 |
|---|---|---|---|
| JSON 文件 | 用户数据 | `.data/auth/users.json` | 数组，全量读写 |
| JSON 文件 | 视频项目 | `.data/studio-projects/{id}.json` | 每个项目独立文件 |
| SQLite | 配额/成本/积分 | `.data/yongtu.sqlite` | WAL 模式，结构化查询 |

**项目数据更新策略：**
- 前端乐观更新本地 state → 防抖（通常 500ms）后发起 `PATCH` 请求
- 服务端直接覆写对应 JSON 文件（`JSON.stringify(project, null, 2)`）
- 无并发冲突控制（单用户假设）

**SQLite 表结构：**
```sql
-- 使用统计事件
CREATE TABLE usage_events (id, userId, operation, model, inputTokens, outputTokens, costUsd, createdAt)
-- 每日聚合
CREATE TABLE user_usage_daily (userId, date, totalCostUsd, eventCount)
-- 日配额
CREATE TABLE user_quota_daily (userId, date, limitUsd, usedUsd)
-- 场景运行记录
CREATE TABLE scenario_runs (id, userId, scenarioType, status, projectId, createdAt)
```

---

### 5.3 错误处理与重试策略

- **客户端：** 无自动重试。错误通过 `try/catch` 捕获，展示 Toast 或内联错误信息。
- **AI 生成失败：** `videoError: VideoGenerationError` 结构化错误，含 `stage`（`prompt/veo_generate/download/startup/network/unknown`），用户可手动重试。
- **配额超限：** 返回 429，前端提示"今日配额已用完"。
- **SSE 断开：** 前端 `reader.read()` 返回 `done: true` 或抛出错误，标记生成状态为 `failed`。

---

### 5.4 权限与鉴权处理

**两层鉴权：**

1. **中间件层（Edge）：** 拦截受保护路由，JWT 验证失败直接重定向或返回 401
2. **Route Handler 层（Node.js）：** 每个需要鉴权的接口调用 `getCurrentUser(req)`，失败返回 401

**数据隔离：** 项目查询时过滤 `userId === currentUser.id`，确保用户只能访问自己的数据。

**AI 成本配额：** 每次 AI 调用前检查当日剩余配额（`quota_events` 表），超限返回 429。

---

## 六、工程化与规范

### 6.1 构建工具与配置

**Next.js 配置（next.config.js）：**
```javascript
const config = {
  pageExtensions: ['js', 'jsx', 'mdx', 'ts', 'tsx'],
  output: 'standalone',  // Docker 独立模式
  serverExternalPackages: [
    '@remotion/bundler',
    '@remotion/renderer',
    '@rspack/*',
  ],
  webpack: (config) => {
    // Remotion 依赖要求 react/react-dom 指向根 node_modules
    config.resolve.alias = {
      remotion: require.resolve('remotion'),
      react: path.resolve('./node_modules/react'),
      'react-dom': path.resolve('./node_modules/react-dom'),
    }
    return config
  }
}
```

**TypeScript 配置（tsconfig.json）：**
```json
{
  "compilerOptions": {
    "target": "ES5",
    "module": "ESNext",
    "strict": true,
    "paths": { "@/*": ["./*"] },
    "moduleResolution": "bundler"
  }
}
```

**Tailwind 配置（tailwind.config.js）：**
```javascript
module.exports = {
  content: ['./pages/**/*', './components/**/*', './app/**/*'],
  darkMode: 'class',
  plugins: [
    require('@tailwindcss/forms'),
    require('@tailwindcss/typography'),
  ]
}
```

**PostCSS（postcss.config.js）：** 仅 `@tailwindcss/postcss`（Tailwind v4 方式）

---

### 6.2 代码规范

**Lint：** Next.js 内置 ESLint（`next lint`），配置 `next/core-web-vitals` 规则集

**格式化：** 项目中未发现显式 Prettier 配置，依赖编辑器默认或 IDE 插件

**命名约定：**
- 文件名：`kebab-case`（如 `keyframe-card.tsx`）
- 组件名：`PascalCase`（如 `KeyframeCard`）
- 函数/变量：`camelCase`
- 类型/接口：`PascalCase`（如 `StudioProject`）
- 常量：`SCREAMING_SNAKE_CASE`（如 `AUTH_COOKIE_NAME`）
- 路径别名：`@/` 指向项目根目录

**导入顺序约定（观察到的模式）：**
```typescript
import { NextRequest, NextResponse } from 'next/server'  // 框架
import { getCurrentUser } from '@/lib/auth/request'       // 内部 lib
import type { StudioProject } from '@/lib/studio/types'   // 类型
```

---

### 6.3 Git 规范

项目使用 `semantic-release` 自动化版本管理，意味着 commit 消息应遵循 **Conventional Commits** 规范：
```
feat: 新功能
fix: 缺陷修复
docs: 文档更新
refactor: 代码重构
chore: 构建/工具变更
```

`.sisyphus/plans/` 目录存放实施计划文档（Markdown），每个功能/需求有独立计划文件。

---

### 6.4 环境配置

**开发环境：**
```bash
cp .env.example .env.local
# 填写必要变量后
npm run dev           # 普通模式（Webpack）
npm run dev:turbo     # Turbopack 加速模式
```

**生产环境（Docker Standalone）：**
```bash
npm run build         # 输出 .next/standalone/
# 配合 Dockerfile 构建镜像
APP_URL=https://your-domain.com PORT=3003 node .next/standalone/server.js
```

**关键环境变量（完整列表）：**
```bash
# AI 供应商（必选其一）
AI_PROVIDER=gemini                    # 或 vertex
GEMINI_API_KEY=                       # Gemini Developer API Key
VERTEX_PROJECT_ID=                    # Google Cloud 项目 ID
VERTEX_LOCATION=us-central1           # 可选，默认 us-central1
GOOGLE_APPLICATION_CREDENTIALS=      # Vertex AI 服务账号 JSON 路径

# 应用配置
PORT=3003
APP_URL=https://your-domain.com
RENDER_BASE_URL=http://127.0.0.1:3003  # 视频渲染内部调用地址
RENDER_STREAM_SECRET=                  # 视频流令牌签名密钥

# 功能开关（均可不填，默认按代码中 fallback 判断）
STUDIO_SCENARIO_MODE=true
TEMPLATE_LIBRARY_V1=true
MARKETPLACE_V1=true
ACQUISITION_PROVIDERS_V1=true
```

**数据目录初始化（首次运行）：**
```bash
mkdir -p .data/auth .data/studio-projects
# users.json 在首次注册时自动创建
# SQLite 在首次请求时自动初始化（schema 在 lib/db/sqlite.ts 中定义）
```

---

## 七、可复现指南

### 7.1 从 0 到运行项目的步骤

```bash
# 1. 克隆仓库
git clone <repo-url>
cd yongtu-ai

# 2. 安装依赖（需 Node.js 18+）
npm install

# 3. 配置环境变量
cp .env.example .env.local
# 编辑 .env.local，至少配置：
#   AI_PROVIDER=gemini
#   GEMINI_API_KEY=<your-key>
#   APP_URL=http://localhost:3003
#   RENDER_BASE_URL=http://localhost:3003
#   RENDER_STREAM_SECRET=<any-random-string>
#   PORT=3003

# 4. 创建数据目录
mkdir -p .data/auth .data/studio-projects

# 5. 创建管理员账号（可选，也可通过注册页创建）
npm run auth create-user --email admin@example.com --password yourpassword

# 6. 启动开发服务器
npm run dev
# 或使用 Turbopack 加速
npm run dev:turbo

# 7. 访问
open http://localhost:3000
```

---

### 7.2 如何搭建同等架构

**核心架构要素（按重要性排序）：**

1. **Next.js App Router 项目初始化：**
```bash
npx create-next-app@latest --typescript --tailwind --app
```

2. **全栈 API Routes 模式：** 所有后端逻辑写在 `app/api/` 的 Route Handlers 中，无需独立后端服务

3. **文件系统数据库：** 用 `fs.promises.readFile/writeFile` 读写 `.data/` 目录下的 JSON 文件（替代传统数据库）

4. **JWT 认证：** 使用 `jose` 库签发/验证 JWT，存入 httpOnly Cookie

5. **Remotion 集成：** 安装 `remotion`, `@remotion/player`, `@remotion/renderer`, `@remotion/bundler`，需配置 webpack 别名

6. **双主题支持：** 安装 `next-themes`，在根 layout 包裹 `ThemeProvider`

7. **SQLite 统计层：** 安装 `sqlite` + `sqlite3`，在首次访问时自动建表

---

### 7.3 关键设计决策的复现方法

**决策 1：文件系统替代数据库**
```typescript
// lib/studio/store.ts 核心模式
const DATA_DIR = path.join(process.cwd(), '.data/studio-projects')

async function getProject(id: string): Promise<StudioProject | null> {
  const file = path.join(DATA_DIR, `${id}.json`)
  try {
    const raw = await fs.readFile(file, 'utf-8')
    return JSON.parse(raw)
  } catch { return null }
}

async function saveProject(project: StudioProject): Promise<void> {
  const file = path.join(DATA_DIR, `${project.id}.json`)
  await fs.writeFile(file, JSON.stringify(project, null, 2))
}
```

**决策 2：SSE 流式 AI 响应**
```typescript
// app/api/studio/agent/route.ts
export async function POST(req: NextRequest) {
  const stream = new ReadableStream({
    async start(controller) {
      const send = (event: AgentEvent) => {
        controller.enqueue(`data: ${JSON.stringify(event)}\n\n`)
      }
      try {
        // ... 调用 AI，逐步 send() ...
        send({ type: 'done' })
      } catch (e) {
        send({ type: 'error', message: String(e) })
      } finally {
        controller.close()
      }
    }
  })
  return new Response(stream, {
    headers: {
      'Content-Type': 'text/event-stream',
      'Cache-Control': 'no-cache',
      'Connection': 'keep-alive',
    }
  })
}
```

**决策 3：中间件 Edge JWT 验证**
```typescript
// lib/auth/token-edge.ts（使用 jose，兼容 Edge Runtime）
import { jwtVerify, SignJWT } from 'jose'
const secret = new TextEncoder().encode(process.env.JWT_SECRET)
export const verifyAuthTokenEdge = (token: string) =>
  jwtVerify(token, secret).then(({ payload }) => payload)
```

**决策 4：Remotion webpack 别名（避免多 React 实例）**
```javascript
// next.config.js
webpack: (config) => {
  config.resolve.alias['react'] = path.resolve('./node_modules/react')
  config.resolve.alias['react-dom'] = path.resolve('./node_modules/react-dom')
  return config
}
```

---

### 7.4 易踩坑点总结

| 坑点 | 现象 | 解决方案 |
|---|---|---|
| Remotion 多 React 实例 | 预览黑屏 / Hook 报错 | next.config.js 中强制 react/react-dom 别名指向同一份 |
| Remotion 服务端渲染 | Next.js 构建报错 | `serverExternalPackages` 排除 bundler/renderer |
| SQLite WAL 模式 | 并发写入损坏 | 初始化时 `PRAGMA journal_mode=WAL` |
| Edge Runtime 不兼容 | middleware 报错 | JWT 验证使用 `jose`（纯 JS），不使用 Node.js crypto |
| base64 图片大小 | JSON 文件过大 | imageSrc 超大时应改为写入文件，返回 `/api/studio/images/:id` 路径 |
| AI 成本爆炸 | 无限生成 | 每次调用前检查 `user_quota_daily`，超限返回 429 |
| `.data/` 权限 | 部署后无法写入 | 确保 `.data/` 目录存在且 Node.js 进程有写权限 |
| 暗色模式闪烁 | 首次加载白闪 | `<html suppressHydrationWarning>` + next-themes 处理 |
| SSE 连接断开 | 生成中途中断 | 前端 catch reader 错误，标记 `videoStatus: 'failed'` |

---

## 八、总结

### 8.1 本项目前端设计的优势

1. **全栈一体化，部署简单：** Next.js 独立模式输出，一个 Docker 镜像包含全部逻辑，无需分离前后端服务
2. **文件系统存储，零配置数据库：** 开发/小规模场景无需 PostgreSQL/MongoDB，启动成本极低
3. **AI 成本精细管控：** 双供应商、日配额、每次调用成本追踪，防止 AI 成本失控
4. **类型安全贯穿全栈：** TypeScript 严格模式，`StudioProject`、`AgentEvent` 等类型在前后端共享
5. **渐进式数据模型：** 新旧架构并存（`layers` vs 扁平字段），平滑过渡，不破坏已有数据
6. **SSE 流式体验：** AI 生成内容逐字出现，用户感知等待时间大幅降低

---

### 8.2 可改进点

1. **缺乏客户端 API 封装层：** 建议抽出 `lib/api-client.ts`，统一 fetch 调用、错误处理、重试逻辑
2. **无全局状态管理：** 随着功能增长，跨组件状态（如当前项目、用户信息）应引入轻量状态库（如 Zustand 或 React Context）
3. **文件系统并发安全：** 多用户场景下 JSON 文件读写存在竞争，需引入文件锁或迁移到真实数据库
4. **无客户端缓存：** 每次页面切换重新请求数据，可引入 SWR 或 React Query 实现缓存和重验证
5. **视频编辑器无撤销/重做：** 复杂编辑场景缺乏历史记录，建议引入 `immer` + 命令模式
6. **缺乏 E2E 测试：** 仅有 `e2e:guardrails` 脚本，核心流程（登录→编辑→导出）建议补充 Playwright 测试

---

### 8.3 可复用的通用模式

以下模式可直接移植到其他项目：

1. **文件系统 CRUD 模式：** `lib/studio/store.ts` 的读/写/列表/删除模式，适用于任何需要轻量持久化的场景
2. **SSE 流式响应模式：** `ReadableStream` + `controller.enqueue()` 的 SSE 实现，适用于任何 AI 生成场景
3. **Edge JWT 中间件模式：** `middleware.ts` + `token-edge.ts` 组合，适用于任何需要 Cookie 认证的 Next.js 项目
4. **功能开关模式：** `lib/feature-flags.ts` 的环境变量驱动开关，适用于灰度发布场景
5. **AI 成本配额模式：** `quota_events` 表 + 调用前检查的模式，适用于任何 AI 成本控制场景
6. **三段式图层动画模型：** `ElementAnimation { in, hold, out }` 的动画描述格式，适用于任何时间线编辑场景
