# OpsMind 产品需求文档 PRD v1.0

**版本**：v1.0
**日期**：2026-03-25
**状态**：待执行
**适用团队**：全栈 Subagent 团队

---

## 文档说明

本文档覆盖 OpsMind 下一阶段 6 个主要迭代阶段的产品需求。每个阶段包含：功能范围、详细需求、验收清单、排期估算。

技术上下文：
- 后端：FastAPI + SQLite（`data/opsmind.db`）+ Chroma（`data/chroma_db/`）
- 前端：Next.js 16（App Router）+ Tailwind CSS
- AI 层：OpenAI-compatible API + Chroma 向量检索
- 现有 API 前缀：`/api/`
- 现有前端路由：`/chat`（主页）

参考文档：
- `docs/plan_数据库直连技术方案.md`（阶段 1 技术设计）
- `src/api/`（现有 API 结构）
- `src/services/`（现有服务层）

---

## 总体排期概览

| 阶段 | 内容 | 估算工期 | 前置依赖 |
|------|------|---------|---------|
| 1 | 数据库接入完善 | 4 天 | 无 |
| 2 | 登录与多用户系统 | 5 天 | 无（可与阶段1并行后端） |
| 3 | 导航与信息架构 | 3 天 | 阶段 2 完成 |
| 4 | 报告导出（V1 MD + V2 PDF） | 5 天 | 阶段 1、2、3 完成 |
| 5 | 企业知识库模块完善 | 7 天 | 阶段 2、3 完成 |
| 6 | 部署标准化 | 3 天 | 阶段 1-5 完成 |

**最优执行策略**：
- 阶段 1 后端 + 阶段 2 后端 → 并行启动（均无前置）
- 阶段 1 前端收尾 + 阶段 3 前端框架 → 可交叉
- 阶段 4 V1 Markdown → 阶段 3 完成后立即启动

**总工期估算（带并行优化）**：约 4 周

---

## 阶段 1：数据库接入完善

**目标**：把现有"会话级数据库连接"从技术原型补成稳定可用的产品能力，让 SQL 查询结果无缝进入分析流程。

**技术设计参考**：`docs/plan_数据库直连技术方案.md`（完整设计已在此文档）

**估算工期**：4 天（后端 3 天 + 前端 2 天，并行）

---

### 1.1 后端需求

#### 新建文件

**`src/utils/encryption.py`**

```
encrypt(plaintext: str) -> str
decrypt(ciphertext: str) -> str
```

- 使用 `cryptography.Fernet` 对称加密
- 密钥从环境变量 `DB_ENCRYPTION_KEY` 读取
- 首次未配置时自动生成并写入 `.env`，同时 `logger.warning` 提示备份

**`src/services/db_engine.py`**

核心类：`DBEngine`（进程级单例）

| 方法 | 说明 |
|------|------|
| `get_engine(session_id, conn_config)` | 懒加载，首次调用才建连接 |
| `release_session(session_id)` | 释放连接，调用 `engine.dispose()` |
| `get_schema(engine, max_tables=30)` | 返回表结构，超过 max_tables 时返回截断标记 |
| `validate_sql(sql)` | AST 检查，仅允许单条 SELECT |
| `execute_safe_sql(sql, engine)` | 自动注入 LIMIT，超时 30s |
| `handle_query_result(df, session_id, status_callback, core)` | ≤200 行返回 inline；>200 行导出 xlsx，更新 session.file_path |

安全约束：
- `validate_sql` 使用 `sqlparse` AST 解析，不依赖字符串匹配
- 多语句检测：`len(sqlparse.parse(sql)) > 1` → 拒绝
- 非 SELECT 类型 → `PermissionError`
- 无 LIMIT → 自动注入 `LIMIT 5000`
- 执行超时：30 秒
- 大结果导出目录：`data/exports/db_queries/`

**`src/api/routers/db_connections.py`**

| 方法 | 路径 | 功能 |
|------|------|------|
| POST | `/api/sessions/{session_id}/db-connection` | 配置连接，密码加密存储 |
| GET | `/api/sessions/{session_id}/db-connection` | 查询连接信息（不含密码） |
| DELETE | `/api/sessions/{session_id}/db-connection` | 删除连接配置 |
| POST | `/api/sessions/{session_id}/db-connection/test` | 测试连接，返回延迟 ms |

#### 修改现有文件

**`src/api/schemas.py`** — 新增 3 个 Schema：

```python
class DBConnectionCreate(BaseModel):
    name: str
    db_type: Literal["mysql", "sqlite"]
    host: str
    port: Optional[int] = None
    database: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None  # 明文入参，服务端加密

class DBConnectionInfo(BaseModel):
    name: str
    db_type: str
    host: str
    port: Optional[int]
    database: Optional[str]
    username: Optional[str]
    # 不含 password

class DBTestResponse(BaseModel):
    success: bool
    latency_ms: Optional[int] = None
    error: Optional[str] = None
```

**`src/agent.py`** — 新增 2 个工具：

- `get_db_schema`：无参数（session_id 内部注入），返回表结构
- `execute_sql`：参数 `sql: str`，执行 SELECT，结果分流

`_execute_tool` 分发逻辑新增对应 case。

系统 Prompt 动态注入：当 `session.metadata["db_connection"]` 存在时，在 system prompt 末尾追加 DB 上下文段（类型、数据库名、可用工具说明）。

**`src/main_workflow.py`** — `switch_session()` 调用 `db_engine.release_session(old_session_id)`

**`src/api/main.py`** — 注册 `db_connections` router

**`requirements.txt`** — 新增：
```
sqlalchemy>=2.0.0
pymysql>=1.1.0
cryptography>=41.0.0
sqlparse>=0.5.0
```

---

### 1.2 前端需求

#### 新建组件

**`frontend/components/sidebar/DBConnectionPanel.tsx`**

状态一（未配置）：
```
[ 🗄 数据库连接 ]
  未配置  [配置连接]
```

状态二（展开配置表单）：
```
类型:    [MySQL ▼] / [SQLite ▼]
主机:    [_________]  端口: [3306]
数据库:  [_________]
用户名:  [_________]
密码:    [••••••••••]
名称:    [自定义名称]
[测试连接]  [保存]
```

状态三（已配置）：
```
[ 🗄 HR 数据库 (MySQL) ]
  ● 已连接  hr_db
  [测试]  [断开]
```

交互要求：
- SQLite 类型时隐藏主机、端口、用户名、密码字段，显示文件路径字段
- "测试连接"点击后显示 loading，成功显示延迟 ms，失败显示错误信息
- 保存后调用 GET 接口刷新连接状态

**`frontend/components/chat/DBQueryExportCard.tsx`**

SSE 事件 `db_query_export` 触发时渲染，展示：
- 导出文件名
- 总行数
- 前 10 行预览表格（复用 TableViewer 样式）
- 提示文案："可继续说「分析这份数据」或「画图」"

#### 修改现有文件

**`frontend/types/index.ts`** — 新增：
```typescript
interface DBConnectionInfo {
  name: string
  db_type: 'mysql' | 'sqlite'
  host: string
  port: number | null
  database: string | null
  username: string | null
}

interface DBQueryExportEvent {
  filename: string
  total_rows: number
  preview_rows: Record<string, unknown>[]
  columns: string[]
  message: string
}
```

**`frontend/lib/api.ts`** — 新增：
```typescript
setDBConnection(sessionId, data: DBConnectionCreate): Promise<void>
getDBConnection(sessionId): Promise<DBConnectionInfo | null>
deleteDBConnection(sessionId): Promise<void>
testDBConnection(sessionId): Promise<DBTestResponse>
```

**`frontend/app/chat/page.tsx`** — SSE 处理新增 `db_query_export` case

**`frontend/components/sidebar/Sidebar.tsx`** — 文件上传区块下方插入 `<DBConnectionPanel />`

---

### 1.3 验收清单

- [ ] MySQL 连接：填写 host/db/user/pass → 测试 → 返回 latency_ms，密码不明文存储
- [ ] SQLite 连接：填写文件路径 → 测试 → 正常连接，无 host/port/user 字段
- [ ] 懒加载：切换 session 时不建立连接（日志无 connect 记录）
- [ ] 小结果（≤200 行）：inline TableViewer 展示，无导出文件
- [ ] 大结果（>200 行）：导出 xlsx，DBQueryExportCard 显示预览
- [ ] 续接分析：大结果导出后说"画图" → DATA 路由 → 正常生成图表
- [ ] SQL 安全：LLM 生成 DROP TABLE → 拒绝，返回 PermissionError
- [ ] 多语句注入：`SELECT 1; DELETE FROM t` → 拒绝
- [ ] session 切换：`release_session()` 调用，engine 释放
- [ ] schema 大库：500 张表的库 → 只返回前 30 张 + `truncated: true`

---

## 阶段 2：登录与多用户系统

**目标**：建立多用户认证基础，为后续数据库、知识库、菜单、导出、权限提供用户身份基础设施。

**用户模型**：多用户，邮箱 + 密码，JWT 鉴权，预留第三方 OAuth 扩展位。

**估算工期**：5 天（后端 4 天 + 前端 3 天，并行）

---

### 2.1 数据模型

#### 新增数据库表

**`users` 表**

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | UUID | 主键 |
| `email` | VARCHAR UNIQUE | 登录账号 |
| `password_hash` | VARCHAR | bcrypt hash |
| `display_name` | VARCHAR | 显示名 |
| `is_active` | BOOLEAN | 是否可用 |
| `is_admin` | BOOLEAN | 是否管理员 |
| `auth_provider` | VARCHAR DEFAULT 'local' | 预留第三方：'google'/'dingtalk' 等 |
| `auth_provider_id` | VARCHAR NULL | 第三方用户 ID |
| `created_at` | DATETIME | 注册时间 |
| `last_login_at` | DATETIME NULL | 最后登录时间 |

**`sessions` 表修改**

新增字段 `user_id UUID FK → users.id`（现有 sessions 不删除，user_id 允许 NULL 做迁移过渡）

#### 初始化

系统启动时检查 users 表是否为空，若为空则创建默认管理员账号，从环境变量读取：
```
ADMIN_EMAIL=admin@opsmind.local
ADMIN_PASSWORD=（启动时必须设置）
```

---

### 2.2 后端需求

#### 新建文件

**`src/utils/auth.py`**

```python
hash_password(plain: str) -> str          # bcrypt
verify_password(plain: str, hashed: str) -> bool
create_access_token(user_id: str) -> str  # JWT，有效期 7 天
decode_token(token: str) -> dict          # 解析，过期抛 401
```

JWT 配置：
- `SECRET_KEY` 从环境变量读取（启动时强制校验存在）
- 算法：`HS256`
- Payload：`sub`（user_id）、`exp`、`iat`

**`src/api/routers/auth.py`**

| 方法 | 路径 | 功能 |
|------|------|------|
| POST | `/api/auth/login` | 邮箱+密码登录，返回 JWT |
| POST | `/api/auth/logout` | 客户端清除 token（服务端无状态） |
| GET | `/api/auth/me` | 获取当前用户信息 |
| POST | `/api/auth/change-password` | 修改密码 |

预留扩展（不实现，留占位注释）：
```python
# TODO: OAuth callback
# POST /api/auth/oauth/{provider}
```

**`src/api/dependencies.py`**（新建或合并进现有）

```python
async def get_current_user(token: str = Depends(oauth2_scheme)) -> User:
    """FastAPI 依赖，从 Authorization: Bearer <token> 解析用户"""
```

#### 修改现有文件

**所有现有 API 路由** — 接入 `get_current_user` 依赖

**`src/services/context_manager.py`** — `create_session()` 关联 `user_id`

**`src/api/routers/sessions.py`** — 所有 session 操作过滤 `user_id = current_user.id`

---

### 2.3 前端需求

#### 新建页面/组件

**`frontend/app/login/page.tsx`** — 登录页

布局要求：
- 居中卡片，品牌 Logo + 产品名
- 邮箱输入框
- 密码输入框（可切换显示）
- 登录按钮（loading 态）
- 错误提示（邮箱不存在 / 密码错误）
- 样式与主应用暗色主题一致

交互：
- 成功 → 存储 JWT（`localStorage` key: `opsmind_token`）→ 跳转 `/chat`
- Token 过期 → 清除本地存储 → 跳转 `/login`

**`frontend/lib/auth.ts`** — 鉴权工具

```typescript
getToken(): string | null
setToken(token: string): void
clearToken(): void
isAuthenticated(): boolean
```

#### 修改现有文件

**`frontend/lib/api.ts`** — 所有请求自动注入 `Authorization: Bearer <token>`，401 响应自动跳转 `/login`

**`frontend/lib/context.tsx`** — 初始化时检查 token 有效性，无效则重定向

**`frontend/app/layout.tsx` 或 middleware** — 未登录访问 `/chat` → 重定向 `/login`

---

### 2.4 验收清单

- [ ] 未登录访问 `/chat` → 自动跳转 `/login`
- [ ] 正确邮箱 + 密码 → 登录成功，跳转 `/chat`
- [ ] 错误密码 → 显示"邮箱或密码错误"，不暴露具体原因
- [ ] Token 过期 → 任意 API 请求返回 401 → 自动跳转 `/login`
- [ ] 用户 A 无法访问用户 B 的 session（返回 403）
- [ ] 修改密码：旧密码验证正确后才允许修改
- [ ] `auth_provider` 字段存在于 users 表，默认值为 `'local'`
- [ ] 系统首次启动时自动创建管理员账号（从 ENV 读取）
- [ ] 管理员账号 `is_admin = true`

---

## 阶段 3：导航与信息架构

**目标**：把当前"单页拼装式"布局升级为清晰的产品信息架构，用户能通过正式导航进入各功能模块。

**设计原则**：延续现有暗色设计风格，不做大规模视觉重设计，只做结构调整。

**估算工期**：3 天（主要前端工作，可与阶段 2 后端并行）

---

### 3.1 目标信息架构

```
一级导航（左侧 Sidebar 上方固定）：
  ● 聊天工作台    /chat
  ● 数据源        /data-sources
  ● 知识库        /knowledge
  ● 系统设置      /settings
```

各模块边界：

| 模块 | 路由 | 内容 |
|------|------|------|
| 聊天工作台 | `/chat` | 现有主界面，保留会话列表 + 聊天区 |
| 数据源 | `/data-sources` | 文件上传管理 + 数据库连接管理 |
| 知识库 | `/knowledge` | 知识库文档管理（当前侧边栏 KB 区块升级） |
| 系统设置 | `/settings` | 用户信息 / 修改密码（阶段 2 后已有内容） |

---

### 3.2 前端需求

#### 新建页面

**`frontend/app/data-sources/page.tsx`**

两个区块：
1. **文件数据源**：当前会话的文件上传入口（从侧边栏迁移）
2. **数据库连接**：当前会话的数据库配置（从侧边栏迁移）

**`frontend/app/knowledge/page.tsx`**

知识库文档列表（当前侧边栏 KB 内容提升为独立页面）：
- 文档列表（文件名、上传时间、状态）
- 上传文档入口
- 删除文档

**`frontend/app/settings/page.tsx`**

- 当前用户信息展示
- 修改显示名
- 修改密码入口

#### 修改现有文件

**`frontend/components/sidebar/Sidebar.tsx`**

侧边栏调整：
- 顶部新增一级导航图标（聊天 / 数据源 / 知识库 / 设置）
- 移除 FileUploadZone（迁移到 `/data-sources`）
- 移除 SidebarFileSection（迁移到 `/data-sources`）
- 保留：会话列表、新建会话按钮
- DBConnectionPanel 移到 `/data-sources`

**`frontend/components/chat/WorkspaceToolbar.tsx`**（如已有）

- 移除"知识库"panel 切换（迁移到独立页面后不再需要 inline 展开）

---

### 3.3 验收清单

- [ ] 左侧导航 4 个入口可点击跳转到对应页面
- [ ] `/data-sources` 页面包含文件上传 + 数据库连接两个功能区
- [ ] `/knowledge` 页面展示现有知识库文档列表，支持上传和删除
- [ ] `/settings` 页面展示用户信息，支持改密
- [ ] 聊天工作台 `/chat` 侧边栏不再有文件上传和知识库入口
- [ ] 当前活跃导航项高亮显示
- [ ] 页面切换不丢失会话状态

---

## 阶段 4：报告导出

**目标**：把会话中的结构化分析结果（文本 + 图表 + 表格 + 数据来源）导出为可交付文档。

**前置条件**：阶段 1、2、3 完成。

**估算工期**：5 天（V1 MD 2 天 + V2 HTML/PDF 3 天）

**V3 DOCX**：列入 Backlog，不在本阶段实现。

---

### 4.1 报告中间结构

所有格式共用同一个中间表示，后端生成，前端不处理：

```python
@dataclass
class ReportDocument:
    title: str
    generated_at: str          # ISO 8601
    session_id: str
    user_display_name: str
    summary: str               # 会话摘要（取第一条 assistant 消息或 LLM 生成）
    sections: List[ReportSection]
    data_sources: List[str]    # 文件名 / DB连接名

@dataclass
class ReportSection:
    heading: str
    content: str               # Markdown 文本
    charts: List[str]          # 图表文件路径列表
    tables: List[TableData]    # inline 表格数据
```

---

### 4.2 后端需求

#### 新建文件

**`src/services/report_builder.py`**

```python
class ReportBuilder:
    def build(self, session_id: str, messages: List[Message]) -> ReportDocument:
        """从会话消息构建报告中间结构"""

    def to_markdown(self, doc: ReportDocument) -> str:
        """中间结构 → Markdown 字符串"""

    def to_html(self, doc: ReportDocument) -> str:
        """中间结构 → HTML 字符串（含内嵌 CSS）"""

    def to_pdf_bytes(self, doc: ReportDocument) -> bytes:
        """HTML → PDF（使用 weasyprint 或 pdfkit）"""
```

**`src/api/routers/reports.py`**

| 方法 | 路径 | 功能 |
|------|------|------|
| GET | `/api/sessions/{session_id}/report/preview` | 返回报告中间结构（JSON），供前端预览 |
| GET | `/api/sessions/{session_id}/report/export?format=md` | 下载 Markdown 文件 |
| GET | `/api/sessions/{session_id}/report/export?format=pdf` | 下载 PDF 文件 |

**`requirements.txt`** 新增：
```
weasyprint>=60.0    # HTML → PDF，支持中文字体
```

> 注：如 weasyprint 部署复杂，备选方案为 `pdfkit` + `wkhtmltopdf`，在实现前确认环境支持。

#### Markdown 报告格式规范

```markdown
# {title}

**生成时间**：{generated_at}
**数据来源**：{data_sources}

---

## 摘要

{summary}

---

## {section.heading}

{section.content}

{图表占位：![{chart_name}]({chart_path})}

{表格：标准 Markdown 表格}

---

*本报告由 OpsMind 自动生成*
```

---

### 4.3 前端需求

#### 新建组件

**`frontend/components/chat/ReportExportButton.tsx`**

位置：聊天工作台右上角操作区，或 WorkspaceToolbar 内

状态：
- 无内容时 disabled（会话无 assistant 消息）
- 点击弹出下拉菜单：[导出 Markdown] / [导出 PDF]
- 导出中：loading 态
- 成功：触发浏览器下载

**`frontend/lib/api.ts`** 新增：
```typescript
exportReport(sessionId: string, format: 'md' | 'pdf'): Promise<Blob>
```

---

### 4.4 验收清单

**V1 Markdown**
- [ ] 空会话（无 assistant 消息）时导出按钮不可用
- [ ] 有内容的会话 → 导出 `.md` → 文件包含标题、摘要、正文内容
- [ ] 含图表的会话 → 导出 `.md` → 图表路径正确引用
- [ ] 含表格的会话 → 导出 `.md` → 表格为标准 Markdown 格式
- [ ] 数据来源字段正确填写（文件名或 DB 连接名）

**V2 PDF**
- [ ] 导出 `.pdf` → 中文字符正常显示，无乱码
- [ ] 图表在 PDF 中正常嵌入
- [ ] 表格在 PDF 中正常渲染
- [ ] PDF 页面有统一页眉或页脚（含生成时间）
- [ ] 文件大小合理（含图表的报告 < 10MB）

---

## 阶段 5：企业知识库模块完善

**目标**：把现有"文档上传 + 检索问答"升级为可管理、可维护的企业知识库产品模块。

**前置条件**：阶段 2（登录）、阶段 3（导航，`/knowledge` 页面已建立）完成。

**估算工期**：7 天

---

### 5.1 知识库类型区分

系统支持两类知识库，物理上同一 Chroma 实例，逻辑上通过 `collection_type` 字段区分：

| 类型 | collection_type | 说明 |
|------|----------------|------|
| 系统内置知识库 | `system` | 平台维护，用于补充方法论、指标解释等专业知识 |
| 企业私有知识库 | `enterprise` | 用户上传，企业制度、流程、业务规范 |

检索优先级：企业私有 > 系统内置（企业事实优先于系统知识）

---

### 5.2 后端需求

#### 数据模型新增

**`kb_documents` 表**（在现有 SQLite 数据库中新增，或确认现有表结构并扩展）

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | UUID | 主键 |
| `filename` | VARCHAR | 原始文件名 |
| `display_name` | VARCHAR | 用户设置的显示名 |
| `collection_type` | VARCHAR | `system` / `enterprise` |
| `category` | VARCHAR NULL | 分类（用户定义） |
| `tags` | JSON | 标签列表 `["tag1", "tag2"]` |
| `status` | VARCHAR | `processing` / `ready` / `failed` |
| `chunk_count` | INTEGER | 分块数量 |
| `uploaded_by` | UUID FK → users | 上传者 |
| `created_at` | DATETIME | 上传时间 |
| `updated_at` | DATETIME | 最后更新时间 |

#### 修改 `src/api/routers/` 知识库相关接口

**现有接口扩展**（在现有 KB 路由上扩展，不重写）

| 方法 | 路径 | 功能 |
|------|------|------|
| GET | `/api/kb/documents` | 文档列表，支持按 category/tags/status 过滤 |
| POST | `/api/kb/documents` | 上传文档（表单），支持设置 category/tags/display_name |
| PATCH | `/api/kb/documents/{doc_id}` | 更新元数据（display_name/category/tags） |
| DELETE | `/api/kb/documents/{doc_id}` | 删除文档（同时删除 Chroma 中的向量） |
| GET | `/api/kb/documents/{doc_id}/chunks` | 查看文档分块内容（用于验证入库质量） |
| GET | `/api/kb/categories` | 返回现有分类列表 |

**`src/services/kb_ingestor.py`** 修改：
- 入库时写入 `kb_documents` 表
- 支持 `collection_type` 参数（默认 `enterprise`）
- 入库失败时更新 status 为 `failed`，记录 error_message

---

### 5.3 前端需求

#### `/knowledge` 页面功能完善

**文档列表**：
- 列：显示名、分类、标签、状态（processing/ready/failed）、分块数、上传时间、操作
- 过滤：按分类过滤、按标签过滤、按状态过滤
- 操作：编辑元数据、删除、查看分块

**上传文档**：
- 支持多文件同时上传
- 上传时可设置分类和标签
- 上传后显示处理进度（状态从 processing → ready）

**编辑元数据（Inline 或 Modal）**：
- 修改显示名
- 修改分类（下拉 + 输入新分类）
- 修改标签（tag input）

**分块预览（Modal）**：
- 展示文档被切分为多少块
- 每块的文本内容（供验证入库质量）

**系统内置知识库区块**（独立区块，折叠）：
- 展示 `collection_type = system` 的文档列表
- 普通用户只读，管理员可管理
- 说明文案：「系统内置专业知识，用于补充分析方法论和指标解释，不覆盖企业规范」

---

### 5.4 验收清单

- [ ] 上传文档 → 状态从 processing → ready，chunk_count 正确
- [ ] 上传失败 → 状态显示 failed，有错误提示
- [ ] 删除文档 → Chroma 向量同步删除，问答时不再检索到该文档内容
- [ ] 分类过滤：选择某分类 → 只显示该分类文档
- [ ] 编辑标签 → 保存后列表刷新显示新标签
- [ ] 分块预览：可查看文档的 chunk 内容
- [ ] 企业私有 KB 检索优先级高于系统内置 KB（可通过问答结果验证）
- [ ] 系统内置 KB 列表对普通用户只读
- [ ] 管理员可上传/删除系统内置 KB 文档

---

## 阶段 6：部署标准化

**目标**：把当前开发态应用打包为可重复部署的生产形态。

**前置条件**：阶段 1-5 完成，各模块功能稳定。

**估算工期**：3 天

---

### 6.1 交付物清单

| 文件 | 说明 |
|------|------|
| `Dockerfile.backend` | 后端镜像，Python 3.11 slim |
| `Dockerfile.frontend` | 前端镜像，Node 18 alpine → nginx |
| `docker-compose.yml` | 生产编排，含 backend / frontend / nginx 三服务 |
| `nginx.conf` | 反向代理配置：`/api/` → backend:8000，`/` → frontend:3000 |
| `.env.example` | 完整环境变量模板，含说明注释 |
| `scripts/start.sh` | 生产启动脚本（检查 ENV、迁移、启动） |
| `docs/deployment.md` | 部署说明文档 |

### 6.2 必须包含的环境变量

```bash
# 必填
OPENAI_API_KEY=          # LLM API Key
OPENAI_BASE_URL=         # 若使用兼容接口
SECRET_KEY=              # JWT 签名密钥（32位随机字符串）
ADMIN_EMAIL=             # 初始管理员邮箱
ADMIN_PASSWORD=          # 初始管理员密码

# 可选（有默认值）
DB_ENCRYPTION_KEY=       # 数据库密码加密密钥，未设置时自动生成
DATA_DIR=./data          # 数据存储目录
CORS_ORIGINS=            # 允许的前端域名
```

### 6.3 验收清单

- [ ] 全新环境执行 `docker-compose up` → 服务正常启动，无需额外手动操作
- [ ] 访问 `/login` → 可用默认管理员账号登录
- [ ] 完整功能可用：聊天、文件上传、知识库、数据库连接、报告导出
- [ ] `.env.example` 中每个变量有说明注释
- [ ] 日志输出到 stdout（Docker 可直接 `docker logs` 查看）
- [ ] 健康检查：`GET /api/health` 返回 200

---

## Backlog（储备规划）

以下需求已评估有价值，不插入当前 6 个主阶段，按优先级排序等待纳入后续排期。

### 第一优先级

| 需求 | 说明 |
|------|------|
| 权限与审计 | 操作日志，覆盖 DB 连接、SQL 执行、文档上传/删除、报告导出 |
| 结果可追溯 | 回答标注知识库来源、SQL 来源、数据集来源 |
| 评测体系 | 6 类场景（聊天/RAG/数据分析/DB 查询/混合/报告）回归测试集 |
| 异步任务中心 | 知识库批量入库、大报告导出、长分析任务异步化 |

### 第二优先级

| 需求 | 说明 |
|------|------|
| 资产中心 | 跨会话的图表、表格、报告统一管理视图 |
| 知识库治理 | 文档状态管理、版本控制、chunk 命中反馈 |
| 数据源治理 | 连接管理、schema 缓存、查询历史、SQL 模板 |
| 模板化工作流 | 报销合规检查、考勤分析、趋势周报等预设工作流 |

### 第三优先级（平台化后再做）

| 需求 | 说明 |
|------|------|
| 分享与协作 | 报告分享链接、会话快照、批注 |
| 组织与空间 | 个人/团队/部门空间隔离 |
| 通知能力 | 长任务完成通知 |
| 自动化与定时任务 | 定时数据库分析、定时知识库巡检 |
| 第三方登录 | OAuth 接入（钉钉、飞书、Google 等），`auth_provider` 字段已预留 |
| DOCX 报告 | 报告导出第三格式，`ReportBuilder.to_docx()` 方法预留 |

---

## 附录：关键技术约束

1. **SQL 安全**：只允许 SELECT，使用 sqlparse AST 解析，不依赖字符串匹配
2. **密码存储**：bcrypt hash，不存明文
3. **JWT**：无状态，服务端不维护 token 黑名单；登出由客户端清除 token
4. **第三方登录兼容**：users 表 `auth_provider` 字段已预留，阶段 2 实现时不做、但不能破坏该扩展路径
5. **报告 PDF**：通过 HTML → PDF 路径实现，不直接拼 PDF
6. **知识库检索优先级**：企业私有 > 系统内置，在检索函数层面硬编码，不暴露给用户配置
7. **数据目录**：所有持久化数据统一放在 `DATA_DIR`（默认 `./data`），Docker 挂载此目录即可持久化
