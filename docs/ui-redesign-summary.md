# OpsMind UI 重构全记录

> 完成时间：2026-03-22
> 涉及分支：`feature/e2e-tests`
> 核心目标：将 OpsMind 前端从"功能可用"升级为"顶级 SaaS 质感"，对标 Claude / Gemini / Linear 设计语言

---

## 目录

1. [Bug 修复：文件上传 500 错误](#1-bug-修复文件上传-500-错误)
2. [后端：宽表结构检测与 Melt 配置接口](#2-后端宽表结构检测与-melt-配置接口)
3. [前端：文件上传 UI 重构（列角色配置面板）](#3-前端文件上传-ui-重构列角色配置面板)
4. [全局设计 Token 体系](#4-全局设计-token-体系)
5. [暗色模式重构](#5-暗色模式重构)
6. [浅色模式 + 双主题切换](#6-浅色模式--双主题切换)
7. [消息区排版升级](#7-消息区排版升级)
8. [零依赖 Markdown 渲染器](#8-零依赖-markdown-渲染器)
9. [侧边栏重构](#9-侧边栏重构)
10. [状态栏重构](#10-状态栏重构)
11. [输入框重构](#11-输入框重构)
12. [组件细节清单](#12-组件细节清单)
13. [可复用的设计原则与技术模式](#13-可复用的设计原则与技术模式)

---

## 1. Bug 修复：文件上传 500 错误

### 问题现象
用户上传含年份列（2009、2010 …）的 CSV 时，后端返回 500，无任何有用报错信息。

### 根因定位过程
1. 在 `src/api/main.py` 加全局异常处理器，把完整 traceback 返回给前端：
   ```python
   @app.exception_handler(Exception)
   async def global_exception_handler(request: Request, exc: Exception):
       detail = f"{type(exc).__name__}: {exc}\n{_traceback.format_exc()}"
       return JSONResponse(status_code=500, content={"detail": detail})
   ```
2. 前端收到报错：`ValidationError: 50 validation errors for UploadResponse preview.0.2009.[key] Input should be a valid string`

### 根因
pandas 读取年份列（`2009, 2010 …`）时列名为 **整型**，`df.to_dict(orient='records')` 生成 `{2009: val}` 格式的字典（整数键），而 Pydantic 的 `Dict[str, Any]` 只接受字符串键，引发 ValidationError。

### 修复方案（`src/api/routers/files.py`）
```python
preview_df = df.head(5).fillna("")
# 关键修复：强制列名转字符串，避免整数键导致 Pydantic 报错
preview_df.columns = preview_df.columns.astype(str)
preview = preview_df.to_dict(orient="records")
```

### 教训
- 任何涉及 `DataFrame.to_dict()` 且结果要经过 Pydantic 序列化的地方，**必须提前 `.astype(str)` 转换列名**
- 全局异常处理器在开发期间非常有价值，可以大幅缩短 500 报错的排查时间；生产环境应关闭 traceback 暴露

---

## 2. 后端：宽表结构检测与 Melt 配置接口

### 新增 Pydantic Schema（`src/api/schemas.py`）

```python
class StructureInfo(BaseModel):
    needs_attention:  bool
    format:           str          # 'wide_year' | 'wide_date' | 'normal'
    year_cols:        List[str]
    text_cols:        List[str]
    nan_cols:         List[str]
    unnamed_cols:     List[str]
    inferred_names:   Dict[str, str]
    suggested_config: Optional[Dict[str, Any]]

class TableConfigRequest(BaseModel):
    config: Optional[Dict[str, Any]]
```

### 新增接口（`src/api/routers/sessions.py`）

```python
@router.patch("/sessions/{session_id}/table-config")
def set_table_config(session_id: str, body: TableConfigRequest, ...):
    """将用户确认的宽表转换配置存入 session.metadata"""
    meta = session.get("metadata") or {}
    meta["table_config"] = body.config
    core.context_manager.db.update_session(session_id, metadata=meta)
    return {"success": True, "config": body.config}
```

### 上传接口增强（`src/api/routers/files.py`）

上传成功后额外调用 `DataPreprocessor().detect_structure(df)` 并将 `StructureInfo` 附在响应里：

```python
preprocessor = DataPreprocessor()
raw = preprocessor.detect_structure(df)
structure = StructureInfo(
    needs_attention=raw["needs_attention"],
    year_cols=[str(c) for c in raw.get("year_cols", [])],
    ...
)
return UploadResponse(..., structure=structure)
```

**注意**：`year_cols` 等列表必须用 `str(c)` 转换，理由同第 1 节。

### 工作流集成（`src/main_workflow.py`）

每次 `run()` 调用前，从 session metadata 读取 `table_config` 并注入 `data_engine`：

```python
session_meta = self.context_manager.db.get_session(session_id)
table_config  = (session_meta or {}).get("metadata") or {}
self.data_engine.set_table_config(table_config.get("table_config"))
```

---

## 3. 前端：文件上传 UI 重构（列角色配置面板）

### 设计思路
上传宽表后，后端返回结构检测结果 → 前端弹出配置面板 → 用户为每列分配角色 → 实时预览转换结果 → 点击"应用"写入后端。

### 核心：前端 Melt 函数（无需后端）

```typescript
function meltPreview(
  data: Record<string, unknown>[],
  idVars: string[],
  valueVars: string[],
  varName: string,
  valueName: string,
): Record<string, unknown>[] {
  const result: Record<string, unknown>[] = []
  for (const row of data) {
    for (const vv of valueVars) {
      const newRow: Record<string, unknown> = {}
      for (const iv of idVars) newRow[iv] = row[iv]
      newRow[varName]   = vv
      newRow[valueName] = row[vv]
      result.push(newRow)
    }
  }
  return result
}
```

### 列角色系统

```typescript
type ColRole = 'dim' | 'metric' | 'exclude'

// 每次点击循环切换
function nextRole(r: ColRole): ColRole {
  return r === 'dim' ? 'metric' : r === 'metric' ? 'exclude' : 'dim'
}
```

- **维度（dim）**：作为 `id_vars`，保留不变
- **指标（metric）**：作为 `value_vars`，被 melt 展开
- **排除（exclude）**：`drop_cols`，忽略该列

### 交互流程

1. 上传 → `uploadFile()` → 响应带 `structure`
2. `structure.needs_attention === true` → 渲染 `StructureConfigPanel`
3. 用户点击列名 → 切换角色 → `meltPreview()` 实时刷新预览表格
4. 点击"应用转换" → `setTableConfig(sessionId, config)` → `PATCH /api/sessions/{id}/table-config`
5. 点击"保持原格式" → `setTableConfig(sessionId, null)`
6. 配置面板折叠为"✓ 已配置"，可再次展开调整

### 关键 TypeScript 类型（`types/index.ts`）

```typescript
export interface StructureInfo {
  needs_attention:  boolean
  format:           'wide_year' | 'wide_date' | 'normal'
  year_cols:        string[]
  text_cols:        string[]
  nan_cols:         string[]
  unnamed_cols:     string[]
  inferred_names:   Record<string, string>
  suggested_config: TableMeltConfig | null
}

export interface TableMeltConfig {
  action:       'melt'
  id_vars:      string[]
  value_vars:   string[]
  var_name:     string
  value_name:   string
  drop_cols:    string[]
}
```

---

## 4. 全局设计 Token 体系

### 设计哲学
**用 CSS 自定义属性（Custom Properties）作为单一数据源**，所有组件消费 `var(--token)`，不硬编码颜色值。主题切换只需覆盖变量，无需改任何组件代码。

### Token 分类

```css
/* 背景层级（从深到浅的 Zinc 调色板） */
--bg            /* 主内容区背景 */
--surface       /* 侧边栏、面板背景 */
--surface-high  /* 卡片、悬停态 */
--border        /* 边框 */

/* 文字层级（4 级，避免只有黑白两极） */
--text          /* AI 正文，适中对比度 */
--text-bright   /* 标题、用户气泡、激活菜单项 */
--text-muted    /* 次要信息（时间戳、标签） */
--text-subtle   /* 极淡辅助（placeholder） */

/* 语义化交互 Token（解决暗/浅色 rgba 值不一致的核心方案） */
--session-active-bg  /* 会话列表激活背景 */
--session-hover-bg   /* 会话列表悬停背景 */
--newchat-bg         /* 新建对话按钮背景 */
--newchat-border     /* 新建对话按钮边框 */
--layer-border       /* 区域分隔线 */
--card-bg            /* 卡片背景 */
--card-border        /* 卡片边框 */
--badge-bg           /* 标签背景 */
--input-border       /* 输入框边框 */
--shadow-input       /* 输入框阴影 */
--user-bubble        /* 用户气泡背景 */
--user-bubble-border /* 用户气泡边框 */
--shadow-user        /* 用户气泡阴影 */
--code-bg            /* 代码块背景 */
--code-border        /* 代码块边框 */
--scrollbar-thumb    /* 滚动条颜色 */
```

### 布局约束 Token

```css
--chat-width: 760px   /* 对话区最大宽度，对标 Claude 的阅读宽度 */
--radius:     8px
--radius-lg:  14px
--radius-xl:  22px    /* 输入框/用户气泡的圆角 */
```

---

## 5. 暗色模式重构

### 调色板：全换 Zinc 系（去掉原有蓝紫色调）

| Token | 值 | Tailwind 对应 |
|---|---|---|
| `--bg` | `#09090b` | zinc-950 |
| `--surface` | `#18181b` | zinc-900 |
| `--surface-high` | `#27272a` | zinc-800 |
| `--border` | `#3f3f46` | zinc-700 |
| `--text` | `#a1a1aa` | zinc-400 |
| `--text-bright` | `#e4e4e7` | zinc-200 |
| `--text-muted` | `#71717a` | zinc-500 |
| `--text-subtle` | `#3f3f46` | zinc-700 |

**关键决策**：正文 `--text` 用 zinc-400 而非 zinc-200，降低长时间阅读的视觉疲劳。只有标题、用户气泡、激活菜单项才使用亮色。

### 语义化交互 Token（暗色值）

```css
--session-active-bg: rgba(255,255,255,0.11)
--session-hover-bg:  rgba(255,255,255,0.055)
--newchat-bg:        rgba(255,255,255,0.06)
--layer-border:      rgba(255,255,255,0.04)
--card-bg:           rgba(255,255,255,0.03)
--shadow-input:      0 4px 24px rgba(0,0,0,0.5)
```

---

## 6. 浅色模式 + 双主题切换

### 实现机制

**CSS 层面**：`:root` 定义暗色默认值，`html.light` 覆盖为浅色值。

```css
:root { --bg: #09090b; ... }   /* 暗色（默认） */
html.light { --bg: #f8f8f8; ... } /* 浅色覆盖 */
```

**JS 层面**（`lib/useTheme.ts`）：

```typescript
export function useTheme() {
  const [theme, setTheme] = useState<Theme>('dark')

  useEffect(() => {
    const stored = localStorage.getItem('opsmind-theme') as Theme | null
    const initial = stored ?? 'dark'
    setTheme(initial)
    applyTheme(initial)
  }, [])

  const toggle = () => setTheme(prev => {
    const next = prev === 'dark' ? 'light' : 'dark'
    applyTheme(next)
    localStorage.setItem('opsmind-theme', next)
    return next
  })

  return { theme, toggle }
}

function applyTheme(t: Theme) {
  document.documentElement.classList.toggle('light', t === 'light')
}
```

**防闪烁**（`app/layout.tsx`）：在 React 水合前通过内联脚本应用主题类，避免 FOUC（Flash of Unstyled Content）：

```tsx
<head>
  <script dangerouslySetInnerHTML={{ __html: `
    try {
      var t = localStorage.getItem('opsmind-theme') || 'dark';
      if (t === 'light') document.documentElement.classList.add('light');
    } catch(e) {}
  `}} />
</head>
```

### 浅色调色板

| Token | 值 | Tailwind 对应 | 说明 |
|---|---|---|---|
| `--bg` | `#f8f8f8` | ≈zinc-50 | 拒绝纯白，减少刺眼 |
| `--surface` | `#ffffff` | white | 侧边栏纯白 |
| `--surface-high` | `#f4f4f5` | zinc-100 | 卡片/悬停 |
| `--border` | `#e4e4e7` | zinc-200 | |
| `--text` | `#52525b` | zinc-600 | AI 正文/非激活菜单 |
| `--text-bright` | `#18181b` | zinc-900 | 标题/激活菜单 |
| `--text-muted` | `#71717a` | zinc-500 | 次要信息 |
| `--text-subtle` | `#a1a1aa` | zinc-400 | 极淡 placeholder |

### 浅色语义 Token（与暗色对称）

```css
--session-active-bg: rgba(0,0,0,0.07)    /* 暗色是 rgba(255,255,255,0.11) */
--session-hover-bg:  rgba(0,0,0,0.04)
--newchat-bg:        rgba(0,0,0,0.04)
--layer-border:      rgba(0,0,0,0.06)
--shadow-input:      0 2px 16px rgba(0,0,0,0.07), 0 0 0 1px rgba(0,0,0,0.06)
--user-bubble:       #ffffff
--user-bubble-border: rgba(0,0,0,0.08)
--shadow-user:       0 1px 4px rgba(0,0,0,0.07), 0 0 0 1px rgba(0,0,0,0.05)
```

### 常见陷阱

- **不要在组件里硬编码 `rgba(255,255,255,...)`**，这在浅色模式下会接近不可见。一律用语义 token。
- **不要在组件里硬编码具体颜色值**（如 `'#27272a'`），改用 `var(--user-bubble)`。
- **`--text-muted` 的浅色值不能太淡**：zinc-400 在白底对比度不足（WCAG 不达标），改用 zinc-500。

---

## 7. 消息区排版升级

### 核心改动

| 维度 | 之前 | 之后 |
|---|---|---|
| AI 正文字号 | 14px | **16px** |
| 用户气泡字号 | 14px | **16px** |
| 输入框字号 | 14px | **16px** |
| AI 正文行高 | 1.7 | **1.8** |
| 字间距 | 0 | **0.005em** |
| 对话区最大宽度 | 720px | **760px** |
| 消息间距 | 16px | **24px** |
| 内容区顶部留白 | 20px | **32px** |

### 对话区居中布局

```tsx
{/* 外层滚动容器 */}
<div style={{ flex: 1, overflowY: 'auto', padding: '32px 24px 12px' }}>
  {/* 内容居中约束 */}
  <div style={{
    maxWidth:      'var(--chat-width)',  /* 760px */
    margin:        '0 auto',
    display:       'flex',
    flexDirection: 'column',
    gap:           '24px',
  }}>
    {messages.map(...)}
  </div>
</div>
```

这个"外层滚动 + 内层居中"模式是所有 AI 对话产品的标准布局。

---

## 8. 零依赖 Markdown 渲染器

### 背景
项目没有安装 `react-markdown`（`package.json` 依赖受 CLAUDE.md 保护，不允许随意添加）。手写一个轻量渲染器，支持 AI 回复中最常见的 Markdown 语法。

### 支持的语法

| 语法 | 渲染结果 |
|---|---|
| `# H1` / `## H2` / `### H3` | 层级标题，字号 22/19/17px，`--text-bright` |
| `- item` / `* item` | 无序列表，`disc` bullet，gap: 5px |
| `1. item` | 有序列表，`decimal`，gap: 5px |
| ` ```code``` ` | 代码块，monospace，半透明背景 |
| `` `inline` `` | 行内代码，小号背景框 |
| `**bold**` | 加粗 + `--text-bright` |
| `*italic*` | 斜体 |
| `---` | 水平分割线 |
| 空行 | 8px 段落间距 |

### 架构设计

```typescript
// MarkdownContent.tsx

// 1. 行内渲染（处理 bold/italic/code）
function renderInline(text: string): React.ReactNode[]

// 2. 游标组件（流式光标，内嵌在最后一个段落末尾）
const CursorSpan = () => <span style={{ animation: 'cursor-blink...' }} />

// 3. 主渲染器（逐行解析，管理 listBuffer/codeBuffer 状态机）
export function MarkdownContent({ content, showCursor = false }) {
  // 状态机：listBuffer 和 codeBuffer 处理多行结构
  let listBuffer: { type: 'ul' | 'ol'; items: string[] } | null = null
  let codeBuffer: string[] | null = null

  // flushList()：将缓冲的列表项一次性渲染
  // flushCode()：将缓冲的代码块渲染
  // 逐行 for 循环，按行首字符分发到各 case
}
```

### 光标内嵌技巧

流式消息的闪烁光标需要出现在**最后一行文字末尾**（inline），而非单独成块。实现方式：

```typescript
if (showCursor && elements.length > 0) {
  const last = elements[elements.length - 1]
  if (React.isValidElement(last) && (last.type === 'p' || last.type === 'h2' ...)) {
    // 用 cloneElement 把 CursorSpan 追加到最后一个元素的 children
    elements[elements.length - 1] = React.cloneElement(last, {}, ...children, <CursorSpan />)
  } else {
    elements.push(<CursorSpan key="cursor" />)
  }
}
```

### 使用方式

```tsx
// 已完成消息
<MarkdownContent content={message.content} />

// 流式消息（带光标）
<MarkdownContent content={streamingContent} showCursor={!error} />
```

---

## 9. 侧边栏重构

### 尺寸调整

| 参数 | 之前 | 之后 | 说明 |
|---|---|---|---|
| 宽度 | 248px | **288px** | 更宽松，对标 Gemini |
| 对话项 font-size | 13px | **14px** | 更清晰 |
| 对话项 padding | 7px 10px | **9px 14px** | 更舒适 |
| 对话项 min-height | — | **38px** | 保证触摸友好 |
| 对话项圆角 | 8px | **10px** | 更柔和 |
| 对话项 gap | 1px | **1px** | 保持紧凑 |

**重要**：`chat/layout.tsx` 中容器宽度也必须同步修改（有 3 处 260px 引用），否则 Sidebar 溢出覆盖主内容区：

```tsx
// 修改前（260px 容器 vs 288px 组件 = 溢出遮挡）
animate={{ x: isOpen ? 0 : -260 }}
style={{ width: '260px' }}
animate={{ width: isOpen ? 260 : 0 }}

// 修改后（三处统一）
animate={{ x: isOpen ? 0 : -288 }}
style={{ width: '288px' }}
animate={{ width: isOpen ? 288 : 0 }}
```

### 会话项激活态美学

Gemini 风格：背景色差异而非 border 来表现激活态：

```typescript
const bg = isActive
  ? 'var(--session-active-bg)'   // 暗色 rgba(255,255,255,0.11)，浅色 rgba(0,0,0,0.07)
  : hovered
  ? 'var(--session-hover-bg)'    // 暗色 rgba(255,255,255,0.055)，浅色 rgba(0,0,0,0.04)
  : 'transparent'

const textColor = isActive ? 'var(--text-bright)' : 'var(--text)'
// 激活：亮色(暗色 zinc-200，浅色 zinc-900)
// 非激活：正文色(暗色 zinc-400，浅色 zinc-600)
```

**注意**：非激活项用 `var(--text)` 而非 `var(--text-muted)`。在浅色模式下 `--text-muted`（zinc-500）已经偏淡，用于菜单项会影响可读性；`--text`（zinc-600）是更好的选择。

### Hover 显示操作按钮

操作按钮（重命名/删除）只在 hover 或确认删除时出现，减少视觉噪音：

```typescript
const [hovered, setHovered] = useState(false)
const showActions = (hovered || confirmDelete) && !isEditing

// 鼠标离开时同时取消删除确认态，防止状态残留
onMouseLeave={() => { setHovered(false); setConfirmDelete(false) }}
```

### 新建对话按钮

从实心品牌紫 → Ghost 按钮，避免每次打开侧边栏都被大色块抢眼：

```typescript
// 之前
background: 'var(--brand)'  // 实心紫色

// 之后
background: 'var(--newchat-bg)'   // 暗色: rgba(255,255,255,0.06)
border:     '1px solid var(--newchat-border)'  // 暗色: rgba(255,255,255,0.08)
```

---

## 10. 状态栏重构

### 之前
三个带边框的 `Card + Badge` 组件，线框感强，占用大量垂直空间。

### 之后
三个内联 `dot + label + value` 行，完全无边框，融入背景：

```tsx
function StatusItem({ dot, label, value }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: '7px' }}>
      <span style={{
        width: '5px', height: '5px',
        borderRadius: '50%', background: dot,
      }} />
      <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>{label}</span>
      <span style={{ fontSize: '11px', color: 'var(--text-muted)', opacity: 0.6 }}>{value}</span>
    </div>
  )
}
```

状态颜色语义：
- 绿点 `var(--success)`：正常/已加载
- 灰点 `var(--text-subtle)`：中性（模型名称）
- 黄点 `var(--warning)`：异常/未加载

---

## 11. 输入框重构

### 核心变化

```tsx
// 外层居中容器
<div style={{ maxWidth: 'var(--chat-width)', margin: '0 auto' }}>
  <div style={{
    borderRadius: 'var(--radius-xl)',        // 22px 大圆角，药丸形
    border:       '1px solid var(--input-border)',  // 语义 token，浅深色自适应
    boxShadow:    'var(--shadow-input)',      // 暗色强阴影，浅色弱阴影
    padding:      '12px 14px 12px 20px',     // 左边多 padding 提升文字起始位置质感
  }}>
    <textarea ... style={{ fontSize: '16px' }} />
    {/* 发送按钮：圆形，有内容时 bg=--text-bright（暗色近白，浅色近黑） */}
    <button style={{
      borderRadius: '50%',
      background: canSend ? 'var(--text-bright)' : 'rgba(255,255,255,0.07)',
      color:       canSend ? 'var(--bg)' : 'var(--text-subtle)',
    }}>↑</button>
  </div>
</div>
```

**发送按钮颜色逻辑**：激活态 `bg=var(--text-bright), color=var(--bg)`，利用前景/背景互换实现自适应反色按钮——暗色模式下是白按钮黑图标，浅色模式下是黑按钮白图标。

---

## 12. 组件细节清单

### MessageBubble

| 角色 | 背景 | 文字 | 形状 |
|---|---|---|---|
| 用户 | `var(--user-bubble)` + `var(--shadow-user)` | `var(--text-bright)` | `--radius-xl`(22px) |
| AI | 透明 | `var(--text)` | — |
| 错误 | `rgba(248,113,113,0.06)` | `var(--error)` | `--radius`(8px) |

### IntentBadge（DATA / RAG 标签）

从高饱和度彩色改为低调芯片：

```tsx
// 之前：bg: '${color}20', border: '1px solid ${color}40'
// 之后：
background: 'var(--badge-bg)',     // 暗色半透明深灰，浅色半透明浅黑
color:      'var(--text-muted)',   // 统一用次要文字色
// 圆点保留但降饱和：DATA #7c6fa0（低饱和紫），RAG #3d7a65（低饱和绿）
```

### ToolCallCard（工具调用卡片）

```tsx
background: 'var(--card-bg)'      // 极淡层次感
border:     '1px solid var(--card-border)'
// 移除 emoji 图标，改用纯文字标签，视觉更克制
```

### MessageSkeleton（加载骨架屏）

与消息区使用同一 `max-width: var(--chat-width)` 居中布局，避免切换时布局跳动。

---

## 13. 可复用的设计原则与技术模式

### 原则一：语义 Token 优先于原始颜色值

❌ 错误方式：
```tsx
background: 'rgba(255,255,255,0.11)'  // 暗色可用，浅色下透明
background: '#27272a'                  // 硬编码，无法随主题变化
```

✅ 正确方式：
```tsx
background: 'var(--session-active-bg)'  // 暗色/浅色自动切换
background: 'var(--user-bubble)'
```

### 原则二：主题切换的 CSS 变量覆盖模式

```css
:root { --x: dark-value; }    /* 默认（暗色） */
html.light { --x: light-value; }  /* 浅色覆盖 */
```

- JS 只需 `classList.toggle('light', isLight)`
- 所有组件自动响应，无需任何 prop 传递
- localStorage 持久化用户偏好
- 内联 script 防止 FOUC

### 原则三：四级文字层级系统

```
--text-bright  → 标题、激活项、用户气泡            (zinc-200 / zinc-900)
--text         → AI 正文、非激活菜单项              (zinc-400 / zinc-600)
--text-muted   → 时间戳、状态标签、次要信息          (zinc-500 / zinc-500)
--text-subtle  → placeholder、极淡辅助信息          (zinc-700 / zinc-400)
```

浅色模式中，`--text-muted` 的值不能低于 zinc-500，否则在白底上对比度不足（WCAG AA 要求 4.5:1）。

### 原则四：去线框化（Borderless）设计

- 用背景色明暗差分层，而非 `border`
- 必须有边框时用 `var(--layer-border)`（极淡的半透明色，两种模式下都柔和）
- `box-shadow` 比 `border` 更有层次感，尤其用于输入框、卡片

### 原则五：交互区域的 rgba 值必须语义化

`rgba(255,255,255,0.11)` 在暗色好看，在浅色透明。必须提取为 token：

```css
/* 暗色 */  --session-active-bg: rgba(255,255,255,0.11);
/* 浅色 */  --session-active-bg: rgba(0,0,0,0.07);
```

规律：**暗色用 `rgba(255,255,255, α)`，浅色用 `rgba(0,0,0, α)`，α 值相近**。

### 原则六：阅读宽度约束

对话内容区必须限制最大宽度（760px），否则在宽屏上每行字数过多影响阅读：

```css
--chat-width: 760px;  /* 对标 Claude 的阅读宽度 */
```

组件同时需要用同一宽度，骨架屏、空状态、MessageSkeleton 都要居中对齐，否则切换时有跳动感。

### 原则七：字号层级

| 位置 | 字号 | 说明 |
|---|---|---|
| 品牌 Logo | 15px | 不宜过大 |
| 侧边栏菜单项 | 14px | text-sm，与正文区分 |
| AI 回复正文 | 16px | text-base，舒适阅读 |
| 用户气泡 | 16px | 与 AI 对等 |
| 输入框 | 16px | 避免移动端自动缩放 |
| 状态标签/时间戳 | 11-12px | 明显降级 |

输入框字号 16px 很重要：iOS Safari 对 `font-size < 16px` 的 `<input>` 会自动缩放页面。

### 原则八：侧边栏容器宽度必须与组件宽度一致

`chat/layout.tsx` 中侧边栏有三处宽度引用：
1. 抽屉模式（md 断点）的 `x` 位移值
2. 抽屉模式的容器 `width`
3. 推入模式（lg/xl）的动画 `width`

修改 `Sidebar.tsx` 的宽度时必须**同步修改** `layout.tsx` 的三处，否则侧边栏溢出遮挡主内容区。

### 原则九：无依赖 Markdown 渲染的状态机模式

多行结构（代码块、列表）需要"缓冲+批量渲染"：

```typescript
let listBuffer: { type: 'ul' | 'ol'; items: string[] } | null = null
let codeBuffer: string[] | null = null

// 遇到普通行前，先 flush 缓冲区
const flushList = () => { /* 渲染累积的列表项 */; listBuffer = null }
const flushCode = () => { /* 渲染代码块 */; codeBuffer = null }

// 循环结束后也要 flush
flushList(); flushCode()
```

### 原则十：防止 FOUC 的主题初始化

任何基于 `localStorage` 的主题系统都需要在 React 水合前初始化，避免暗转白/白转暗的闪烁。用内联 `<script>` 是最可靠的方式：

```html
<script>
  try {
    var t = localStorage.getItem('opsmind-theme') || 'dark';
    if (t === 'light') document.documentElement.classList.add('light');
  } catch(e) {}
</script>
```

用 `try/catch` 包裹是因为隐私模式下 `localStorage` 可能抛出异常。

---

## 文件改动索引

### 新增文件

| 文件 | 说明 |
|---|---|
| `frontend/lib/useTheme.ts` | 主题切换 hook（localStorage 持久化 + classList 操作） |
| `frontend/components/ui/ThemeToggle.tsx` | 侧边栏底部主题切换按钮 |
| `frontend/components/chat/MarkdownContent.tsx` | 零依赖 Markdown 渲染器（支持标题/列表/代码块/加粗） |
| `docs/ui-redesign-summary.md` | 本文档 |

### 核心修改文件

| 文件 | 主要改动 |
|---|---|
| `frontend/app/globals.css` | 全套 CSS Token 体系 + `html.light` 浅色覆盖 |
| `frontend/app/layout.tsx` | 防 FOUC 内联脚本 |
| `frontend/app/chat/layout.tsx` | 侧边栏容器宽度 260→288px（三处） |
| `frontend/components/chat/MessageBubble.tsx` | 用户气泡语义化 + AI 回复接入 MarkdownContent |
| `frontend/components/chat/StreamingMessage.tsx` | 流式消息接入 MarkdownContent + showCursor |
| `frontend/components/chat/ChatPanel.tsx` | 居中布局 + 空状态优化 |
| `frontend/components/chat/MessageInput.tsx` | 16px 字号 + 语义 token + 居中约束 |
| `frontend/components/chat/StatusBar.tsx` | 全面重写为无边框点状指示器 |
| `frontend/components/chat/IntentBadge.tsx` | 去高亮 → 低调芯片 |
| `frontend/components/chat/ToolCallCard.tsx` | 语义 token + 去 emoji |
| `frontend/components/chat/MessageSkeleton.tsx` | 与消息区同步居中布局 |
| `frontend/components/sidebar/Sidebar.tsx` | 宽度 288px + 引入 ThemeToggle + 语义 token |
| `frontend/components/sidebar/SessionItem.tsx` | Gemini 风格激活态 + hover 显示操作按钮 |
| `frontend/components/sidebar/NewChatButton.tsx` | Ghost 按钮 + 语义 token |
| `frontend/components/sidebar/FileUploadZone.tsx` | 虚线框语义 token |
| `src/api/routers/files.py` | 列名强制字符串化（Bug 修复）+ 结构检测 |
| `src/api/schemas.py` | StructureInfo + TableConfigRequest |
| `src/api/routers/sessions.py` | PATCH /table-config 接口 |
| `src/main_workflow.py` | table_config 注入 data_engine |
| `frontend/types/index.ts` | StructureInfo + TableMeltConfig 类型 |
| `frontend/lib/api.ts` | setTableConfig() 函数 |
