# OpsMind 外接数据库技术方案

## 背景与设计意图

当前工作流：用户从数据库手工导出 CSV/Excel → 上传 → 分析，导出步骤是核心摩擦点。
目标：配置数据库连接后，直接用自然语言查询和分析，无需导出文件。

**产品定位（Codex 模型）**：每个 session 对应一个数据库，就像 Codex 不同项目不同会话，
作用域隔离，切换时懒加载，不做全局连接池。

---

## 一、核心架构

```
用户 session（绑定一个 DB）
    │
    ├── get_db_schema(session_id)    ← 了解表结构
    │       └── 懒加载：第一次调用时才建立连接
    │
    ├── execute_sql(sql, session_id)  ← 执行 SELECT
    │       ↓
    │   结果大小判断（threshold: 200 行）
    │       ├── 小结果：inline TableViewer 展示
    │       └── 大结果：导出 xlsx → 存为 session.file_path
    │                           → SSE 推送预览（前10行）
    │                           → 后续查询走正常 DATA 路由
    │
    └── [用户说"帮我分析/画图"]
            └── process_query() → DATA 路由 → Agent → execute_analysis()
                                   （file_path 已是导出的 xlsx）
```

**关键设计**：大结果导出后直接复用现有文件分析 pipeline，不重复造轮子。
session.file_path 既可以是用户上传的文件，也可以是 DB 查询导出的文件，下游无感知。

---

## 二、连接管理：Session 级存储 + 懒加载

### 连接配置存 session.metadata

```python
# session.metadata["db_connection"] 结构
{
    "name":         "HR 数据库",          # 用户命名
    "db_type":      "mysql",             # "mysql" | "sqlite"
    "host":         "192.168.1.100",     # sqlite 时为文件路径
    "port":         3306,                # sqlite 时为 None
    "database":     "hr_db",
    "username":     "readonly",
    "password_enc": "gAAAAABh..."         # Fernet 加密
}
```

### 懒加载：进程内缓存（不持久化连接）

```python
# src/services/db_engine.py

class DBEngine:
    _engines: Dict[str, Any] = {}   # session_id → SQLAlchemy Engine（进程内）

    def get_engine(self, session_id: str, conn_config: dict):
        """第一次调用时才建连接，进程内复用，session 切换时不预加载。"""
        if session_id not in self._engines:
            engine = self._create_engine(conn_config)
            self._engines[session_id] = engine
        return self._engines[session_id]

    def _create_engine(self, c: dict):
        password = decrypt(c["password_enc"])
        if c["db_type"] == "sqlite":
            url = f"sqlite:///{c['host']}"
        elif c["db_type"] == "mysql":
            url = f"mysql+pymysql://{c['username']}:{password}@{c['host']}:{c['port']}/{c['database']}"
        return create_engine(url, pool_pre_ping=True, pool_size=2)

    def release_session(self, session_id: str):
        """session 切换时释放缓存，避免长期持有连接。"""
        engine = self._engines.pop(session_id, None)
        if engine:
            engine.dispose()
```

**释放时机**：`main_workflow.py` 的 `switch_session()` 调用 `db_engine.release_session(old_session_id)`

### 密码加密

```python
# src/utils/encryption.py
from cryptography.fernet import Fernet
import os

def get_fernet() -> Fernet:
    key = os.environ.get("DB_ENCRYPTION_KEY")
    if not key:
        key = Fernet.generate_key().decode()
        # 首次自动写入 .env，并 logger.warning 提示用户备份 key
    return Fernet(key.encode())

def encrypt(plaintext: str) -> str:
    return get_fernet().encrypt(plaintext.encode()).decode()

def decrypt(ciphertext: str) -> str:
    return get_fernet().decrypt(ciphertext.encode()).decode()
```

---

## 三、SQL 安全层

```python
# src/services/db_engine.py

import sqlparse

ALLOWED_STMT_TYPES = {"SELECT"}
DB_QUERY_EXPORT_THRESHOLD = 200    # 超过此行数导出文件
DB_QUERY_MAX_ROWS         = 5000   # 绝对上限，防止 OOM
DB_QUERY_TIMEOUT_SEC      = 30

def validate_sql(sql: str) -> None:
    sql = sql.strip().rstrip(";")

    # 1. 多语句检测（SQL 注入主要向量）
    statements = sqlparse.parse(sql)
    if len(statements) > 1:
        raise ValueError("不允许多条语句，请拆分为单独查询")

    # 2. 语句类型检测（AST 解析，不靠字符串匹配）
    stmt_type = statements[0].get_type()
    if stmt_type not in ALLOWED_STMT_TYPES:
        raise PermissionError(
            f"禁止执行 {stmt_type} 语句，本系统只允许 SELECT 查询"
        )

def execute_safe_sql(sql: str, engine, max_rows: int = DB_QUERY_MAX_ROWS) -> pd.DataFrame:
    validate_sql(sql)

    # 3. 自动注入 LIMIT（防止 LLM 忘写导致全表扫描）
    if "LIMIT" not in sql.upper():
        sql = f"SELECT * FROM ({sql}) AS _q LIMIT {max_rows}"

    with engine.connect() as conn:
        result = conn.execute(
            text(sql).execution_options(timeout=DB_QUERY_TIMEOUT_SEC)
        )
        df = pd.DataFrame(result.fetchall(), columns=result.keys())

    return df
```

---

## 四、查询结果分流策略

```python
# src/services/db_engine.py

DB_QUERY_EXPORT_DIR = "./data/exports/db_queries"

def handle_query_result(
    df: pd.DataFrame,
    session_id: str,
    status_callback: Callable,
    core,                          # OpsMindCore 实例，用于更新 session file_path
) -> dict:
    """
    小结果（≤200行）：返回 inline table 供 TableViewer 展示
    大结果（>200行）：导出 xlsx，设为 session.file_path，推送预览
    """
    rows = len(df)

    if rows <= DB_QUERY_EXPORT_THRESHOLD:
        # 路径 A：小结果，直接转为 TableItem 展示
        return {
            "mode":      "inline",
            "rows":      rows,
            "dataframe": df,
        }
    else:
        # 路径 B：大结果，导出 xlsx
        import os, time
        os.makedirs(DB_QUERY_EXPORT_DIR, exist_ok=True)
        ts        = int(time.time())
        filename  = f"db_{session_id}_{ts}.xlsx"
        file_path = os.path.join(DB_QUERY_EXPORT_DIR, filename)
        df.to_excel(file_path, index=False)

        # 关键：复用现有 file_path 机制，后续分析走 DATA 路由
        core.context_manager.set_session_file(session_id, file_path)

        # 推送预览（前10行）给前端
        preview_df = df.head(10)
        status_callback("db_query_export", {
            "filename":     filename,
            "total_rows":   rows,
            "preview_rows": preview_df.to_dict(orient="records"),
            "columns":      list(df.columns),
            "message":      f"查询返回 {rows} 行，已导出为 {filename}，可继续分析",
        })

        return {
            "mode":      "exported",
            "rows":      rows,
            "file_path": file_path,
            "filename":  filename,
        }
```

**前端 SSE 新事件 `db_query_export`**：展示导出提示卡片 + 预览表格头部。

---

## 五、Agent 工具集成

### 新增 Tool Schema（src/agent.py TOOLS 列表追加）

```python
# Tool 5: get_db_schema
{
    "type": "function",
    "function": {
        "name": "get_db_schema",
        "description": (
            "获取当前 session 关联数据库的表结构（所有表名、列名、数据类型）。"
            "执行 SQL 查询前必须先调用此工具了解可用的表和列。"
        ),
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],   # session_id 由 agent 内部注入，无需 LLM 传参
        },
    },
},

# Tool 6: execute_sql
{
    "type": "function",
    "function": {
        "name": "execute_sql",
        "description": (
            "对当前 session 关联的数据库执行 SELECT 查询，返回结果数据。"
            "只允许 SELECT 语句。结果超过 200 行时自动导出文件，"
            "导出后可直接对该数据进行分析。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "sql": {"type": "string", "description": "要执行的 SELECT SQL 语句"},
            },
            "required": ["sql"],
        },
    },
},
```

**注意**：`connection_id` 不暴露给 LLM，Agent 内部从 `session_id` 拿 `db_connection` 配置，
降低 LLM 需要记住的参数数量，也防止越权访问其他 session 的连接。

### 系统 Prompt 动态注入（当 session 有 DB 连接时）

```python
def _build_system_prompt(self, ...) -> str:
    db_conn = session_metadata.get("db_connection")
    if db_conn:
        db_section = (
            f"\n\n## 当前数据库连接\n"
            f"  类型：{db_conn['db_type']}，数据库：{db_conn['database']}\n"
            f"  可用工具：get_db_schema（了解表结构）→ execute_sql（执行查询）\n"
            f"  注意：只允许 SELECT，结果超 200 行自动导出供后续分析\n"
        )
        return base_prompt + db_section
    return base_prompt
```

---

## 六、Schema 体积控制

大型数据库可能有几百张表，全量 schema 会撑爆 context window。

```python
def get_schema(self, engine, max_tables: int = 30) -> dict:
    """
    默认只返回前 N 张表的结构。
    超出时返回表名列表，Agent 可通过追加查询获取具体表结构。
    """
    from sqlalchemy import inspect
    inspector = inspect(engine)
    table_names = inspector.get_table_names()[:max_tables]

    schema = {}
    for table in table_names:
        cols = inspector.get_columns(table)
        schema[table] = [
            {"name": c["name"], "type": str(c["type"]), "nullable": c["nullable"]}
            for c in cols
        ]

    return {
        "tables":       schema,
        "total_tables": len(inspector.get_table_names()),
        "truncated":    len(inspector.get_table_names()) > max_tables,
    }
```

---

## 七、API 端点

**新增 router**：`src/api/routers/db_connections.py`

| 方法 | 路径 | 功能 |
|------|------|------|
| POST | `/api/sessions/{session_id}/db-connection` | 配置连接（加密存储） |
| GET | `/api/sessions/{session_id}/db-connection` | 获取连接信息（不含密码） |
| DELETE | `/api/sessions/{session_id}/db-connection` | 移除连接 |
| POST | `/api/sessions/{session_id}/db-connection/test` | 测试连接可达性 |

### Pydantic Schema（src/api/schemas.py 新增）

```python
class DBConnectionCreate(BaseModel):
    name:     str
    db_type:  Literal["mysql", "sqlite"]
    host:     str                         # sqlite 时为文件路径
    port:     Optional[int] = None
    database: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None        # 明文入参，服务端加密

class DBConnectionInfo(BaseModel):
    name:        str
    db_type:     str
    host:        str
    port:        Optional[int]
    database:    Optional[str]
    username:    Optional[str]
    # 不含 password_enc

class DBTestResponse(BaseModel):
    success:    bool
    latency_ms: Optional[int] = None
    error:      Optional[str] = None
```

---

## 八、前端设计

### 侧边栏新增区块

```
┌─ 数据源 ──────────────────────────────┐
│  📁 文件上传                           │
│     [当前: —]  [上传文件]              │
│                                       │
│  🗄 数据库                             │  ← 新增
│     [未配置]  [配置连接]               │
│     ─ 或 ─                            │
│     ┌─ HR 数据库 (MySQL) ────────┐    │
│     │  ● 已连接  hr_db          │    │
│     │  [测试]  [断开]            │    │
│     └───────────────────────────┘    │
└───────────────────────────────────────┘
```

**新建连接表单**（Modal 或 inline 展开）：
```
类型:    [MySQL ▼]  [SQLite ▼]
主机:    [____________]  端口: [3306]
数据库:  [____________]
用户名:  [____________]
密码:    [••••••••••••]
名称:    [HR 数据库]       ← 用户自定义
         [测试连接]  [保存]
```

### 新增 SSE 事件：`db_query_export`

前端新增导出提示卡片（类似 PreprocessingAdvisorCard）：
```
┌─ 查询结果 ────────────────────────────┐
│  返回 1,240 行，已导出为 db_xxx.xlsx  │
│  预览（前10行）：                     │
│  ┌────┬──────┬────┐                  │
│  │部门│人数  │占比│                  │
│  ├────┼──────┼────┤                  │
│  │研发│ 120  │32% │  ...             │
│  └────┴──────┴────┘                  │
│  可继续说"分析这份数据" 或 "画图"      │
└───────────────────────────────────────┘
```

### 新增前端文件

| 文件 | 内容 |
|------|------|
| `frontend/components/sidebar/DBConnectionPanel.tsx` | 连接配置 + 状态展示 |
| `frontend/components/chat/DBQueryExportCard.tsx` | 导出结果卡片 |
| `frontend/lib/api.ts` 新增 | `setDBConnection`, `testDBConnection`, `removeDBConnection` |
| `frontend/types/index.ts` 新增 | `DBConnectionInfo`, `DBQueryExportEvent` |

---

## 九、依赖新增（requirements.txt）

```
sqlalchemy>=2.0.0          # 统一数据库抽象层（MySQL + SQLite 均用此）
pymysql>=1.1.0             # MySQL / MariaDB 驱动（纯 Python，零系统依赖）
cryptography>=41.0.0       # Fernet 对称加密（密码存储）
sqlparse>=0.5.0            # SQL AST 解析（安全验证，防注入）
```

SQLite 使用 Python 内置 `sqlite3`，无需额外驱动。
PostgreSQL / MSSQL 列入后续 backlog，当前不引入。

---

## 十、关键文件改动索引

| 文件 | 改动类型 | 关键内容 |
|------|---------|---------|
| `src/utils/encryption.py` | 新建 ~30 行 | Fernet encrypt/decrypt |
| `src/services/db_engine.py` | 新建 ~150 行 | DBEngine + validate_sql + handle_query_result |
| `src/agent.py` | 新增 ~60 行 | TOOLS 追加 + _execute_tool 分发 + system prompt 注入 |
| `src/main_workflow.py` | 修改 ~20 行 | switch_session 释放连接 + db_connection 传 Agent |
| `src/api/routers/db_connections.py` | 新建 ~80 行 | 4 个 endpoint |
| `src/api/schemas.py` | 新增 ~25 行 | 3 个 DB 相关 schema |
| `src/api/main.py` | 修改 1 行 | 注册新 router |
| `frontend/types/index.ts` | 新增 ~15 行 | DB 相关类型 |
| `frontend/lib/api.ts` | 新增 ~20 行 | DB 相关 API 函数 |
| `frontend/app/chat/page.tsx` | 新增 case | `db_query_export` SSE 处理 |
| `frontend/components/sidebar/DBConnectionPanel.tsx` | 新建 ~120 行 | 连接配置 UI |
| `frontend/components/chat/DBQueryExportCard.tsx` | 新建 ~80 行 | 导出结果卡片 |
| `frontend/components/sidebar/Sidebar.tsx` | 插入区块 | 引入 DBConnectionPanel |

---

## 十一、实施顺序

```
第一批（后端核心，不含 Agent 工具）：
  encryption.py                            30min
  db_engine.py（DBEngine + validate_sql）  2h
  handle_query_result()（分流导出）        1h
  db_connections router + schemas          1h

第二批（Agent 工具集成）：
  agent.py TOOLS 新增两个工具              30min
  agent.py _execute_tool 分发              1h
  agent.py system prompt 动态注入          30min
  main_workflow.py 释放 + 传 db_connection  30min

第三批（前端）：
  types.ts + api.ts                        20min
  DBConnectionPanel.tsx                    1.5h
  DBQueryExportCard.tsx + SSE case         1h
  Sidebar.tsx 集成                         20min
```

---

## 十二、验证方案

| 场景 | 输入 | 期望 |
|------|------|------|
| 配置 MySQL 连接 | 填写 host/db/user/pass → 测试 | 返回 latency_ms，密码加密存储，不明文 |
| 配置 SQLite 连接 | 填写文件路径 → 测试 | 正常连接，无需 host/port/user |
| 懒加载验证 | 切换 session → 不查询 | 无数据库连接建立（日志无 connect 记录） |
| 小结果（≤200行） | 查询返回 50 行 | inline TableViewer 展示，不导出文件 |
| 大结果（>200行） | 查询返回 1000 行 | 导出 xlsx，DBQueryExportCard 显示预览 |
| 续接分析 | 大结果导出后说"画趋势图" | DATA 路由 → Agent → execute_analysis → 图表正常生成 |
| SELECT 安全 | LLM 生成 DROP TABLE sql | validate_sql 拒绝，PermissionError |
| 多语句注入 | SELECT 1; DELETE FROM t | sqlparse 检测 2 条语句，拒绝 |
| session 切换释放 | 切换到其他 session | release_session() 调用，engine.dispose() |
| schema 超大库 | 连接含 500 张表的库 | get_schema 只返回前 30 张 + truncated=true |
