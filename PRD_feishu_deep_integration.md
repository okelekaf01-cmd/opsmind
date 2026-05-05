# PRD：飞书深度集成——双向调用与生态融合

> 关联文档：[PRD_DataSpace_Analytics.md](./PRD_DataSpace_Analytics.md) 主线 PRD
> 触发来源：用户需求——飞书双向调用、Bitable 数据接入、MCP 生态探索
> 定位：主线 PRD 第八周期，飞书作为第一公民交互界面

---

## 背景：现状与缺口

周期 5 已经完成了飞书 Bot 的基础框架，比预想的完整得多。以下是当前真实状态：

**已真实实现（非 mock）**

- 飞书 Bot Webhook 接收端点：URL 验证（v1/v2 schema）、token 校验、群聊 @bot 检测
- `_process_and_reply`：真实调用 `OpsMindCore.process_query`，走完整 ReAct Agent 链路
- `push_text`：真实调用飞书 IM API 发送文本消息
- `push_file`：真实上传文件到飞书群
- `push_bitable`：真实写入飞书多维表格（最多 500 行/批次）
- Agent 工具 `push_to_feishu`：支持 `file` 和 `bitable` 两种推送模式

**真实存在的缺口（影响产品完整性）**

1. **无法从飞书读取数据**：只能写入 Bitable，不能从 Bitable 读取数据作为分析输入——"从飞书拿数据"这个方向完全空缺
2. **回复格式原始**：Agent 分析结果只能发纯文本或文件，没有富文本卡片（数字、表格、图表缩略图无法在飞书消息里直接展示）
3. **DataSpace 绑定无持久化**：聊天会话与 DataSpace 的映射（`_CHAT_TO_SESSION`）存在进程内存里，服务重启即失效
4. **飞书 → DataSpace 没有用户控制入口**：Bot 不知道该用哪个 DataSpace 回答，目前每个群聊固定绑定一个 session，用户无法在飞书内切换数据源
5. **加密事件不支持**：企业版飞书要求 webhook 加密，目前直接返回 400，阻塞企业部署
6. **图表无法在飞书展示**：Agent 生成的 Plotly 图表（HTML 文件）无法转成飞书支持的图片格式直接展示

---

## 目标

让飞书成为 OpsMind 的**第一公民交互界面**：

- 在飞书里能做的事，和在 Web 界面里一样完整
- 数据可以从飞书流入（Bitable → DataSpace），分析结果可以流回飞书（文本/卡片/Bitable）
- 企业可以把 OpsMind 完全部署在飞书生态内，无需访问 Web 界面

### 不在本周期

- 飞书文档作为 RAG 知识库来源（文档解析复杂度高，放后续周期）
- 飞书审批流集成
- 飞书视频会议数据接入

---

## 核心架构决策：双向 MCP 生态集成（已决议）

### 决策方向：OpsMind 自身成为 MCP Server

不使用 lark-openapi-mcp Go 二进制（部署复杂、跨语言维护成本高）。取而代之的是：

- **飞书侧**：用 Python 直接调用飞书 Open API（延续 feishu_pusher.py 的模式），封装到 `FeishuConnector`
- **对外侧**：OpsMind 自身暴露一个标准 MCP Server 端点，Claude Code、其他 AI 工具可以把 OpsMind 当作 MCP 工具来调用

这个方向的价值比"使用飞书 MCP 二进制"更大：

```
旧思路（单向）：
OpsMind → 调飞书 MCP → 获取飞书数据

新思路（双向生态）：
OpsMind ←→ 飞书（直接 API，读+写）
Claude Code / 外部 AI → 调 OpsMind MCP Server → 使用 OpsMind 的数据分析能力
```

用户在 Claude Code 里只需一条命令，就能把 OpsMind 的全部分析能力变成自己的工具箱：

```bash
claude mcp add opsmind http://localhost:8000/mcp
# 之后在 Claude Code 里可以直接说：
# "用 OpsMind 分析 CloudWork 数据集的 MRR 趋势"
```

### MCP Server 的技术选型

引入 Python `mcp` 包（Anthropic 官方 MCP SDK，本项目本周期唯一新增依赖）。该包提供 `Server` 类，可以直接在 FastAPI 中挂载 SSE 传输层，无需手工实现 JSON-RPC 2.0 协议细节。

新增依赖：`mcp[server]`（Anthropic 官方包，维护活跃，无重量级传递依赖）

---

## 解决方案

按照"完成现有闭环 → 打通数据输入 → 丰富回复格式 → 企业级能力"的顺序分四个阶段。

---

### 阶段 A · 完成 Bot 核心对话闭环（P0）

当前最大的问题是：Bot 能收消息、能调 Agent，但 Agent 不知道该查哪个数据空间，回复格式也太简陋。

#### Sub-A1 · DataSpace 绑定命令

在飞书群 / 私聊里，用户可以用斜杠命令告诉 Bot 使用哪个数据空间：

用法示例：

```
/bind cloudwork        # 按名称绑定
/bind ds_abc123        # 按 ID 绑定
/status                # 查看当前绑定的数据空间和会话状态
/unbind               # 解绑
```

实现要点：
- `_process_and_reply` 在调 Agent 前先检查消息是否是命令（以 `/` 开头）
- 命令解析器识别 `/bind`、`/status`、`/unbind`
- 绑定关系写入 SQLite（新建 `feishu_bindings` 表），key 为 `chat_id`，value 为 `space_id + session_id`
- 绑定成功后回复一条确认消息："已绑定数据空间「{name}」，现在可以直接提问了"

#### Sub-A2 · 会话与绑定持久化

当前 `_CHAT_TO_SESSION` 是进程内字典，重启即失效。

改为 SQLite 持久化（与 ExperienceStore 共用 `data/feishu_state.db`）：

表结构：
```sql
CREATE TABLE feishu_bindings (
    chat_id     TEXT PRIMARY KEY,
    space_id    TEXT,
    session_id  TEXT,
    bound_at    REAL,
    updated_at  REAL
);
```

服务启动时从 DB 恢复状态到内存缓存；绑定变更时同步写 DB。

#### Sub-A3 · 回复内容降级策略完善

当前回复逻辑：文本 < 3000 字 → push_text；否则 → push_file。

问题：Agent 生成的分析结果通常超过 3000 字，每次都发文件，飞书里体验很差。

改为三级降级：

- Tier 1（默认）：飞书交互卡片（Sub-B1 实现后启用）
- Tier 2（卡片发送失败 / 未配置）：push_text（摘要版，限 1500 字，截断加"完整报告见附件"）
- Tier 3（超长原文）：push_file（HTML 或 txt）

---

### 阶段 B · 飞书富文本卡片回复（P1）

#### Sub-B1 · 实现 push_card 接口

在 `FeishuPusher` 里新增 `push_card(chat_id, card_content)` 方法，调用飞书 IM API 的 `interactive` 消息类型。

分析结果卡片结构（飞书卡片 JSON 格式）：

```
┌────────────────────────────────────────┐
│  📊 OpsMind 分析结果                    │
│  数据空间：CloudWork · 2026-05-04      │
├────────────────────────────────────────┤
│  你的问题：各国家企业数分布              │
├────────────────────────────────────────┤
│  关键发现                               │
│  • 🇺🇸 US：1,247 家企业（占比 31%）    │
│  • 🇬🇧 GB：982 家企业（占比 24%）      │
│  • 🇸🇬 SG：62 家企业（占比 1.5%）     │
│  ··· 共 10 个国家                      │
├────────────────────────────────────────┤
│  [查看完整报告 →]  [导出 Bitable]      │
└────────────────────────────────────────┘
```

卡片内容来自 Agent 的 `evidence_pack`（response_blocks 里的结构化数据），不需要改 Agent 逻辑，只需要把现有数据映射到飞书卡片格式。

卡片的"查看完整报告"按钮带 session_id 参数，点击跳转到 OpsMind Web 界面的对应会话。

#### Sub-B2 · 图表推送：PNG 缩略图 + 具体会话深链接

Agent 生成的 Plotly 图表是交互式 HTML，飞书消息不能内嵌。采用"静态图预览 + 交互链接"双轨并发：

**PNG 截图轨**：
- 调用 `plotly.io.write_image()`（`kaleido` 已在 requirements.txt）生成 PNG
- 走 `push_file` 发到飞书群，飞书消息里直接展示图片
- kaleido 渲染失败时降级到纯文本，不中断主流程

**会话深链接轨**：
- 卡片底部加"查看交互图表 →"按钮，链接格式：`{WEB_BASE_URL}/chat?session={session_id}&highlight=chart`
- `session_id` 来自本次 Agent 执行结果，点击直接跳到对应会话、对应图表位置
- `WEB_BASE_URL` 从环境变量读取（本地开发 = `http://localhost:3000`，生产 = 实际域名）

飞书卡片最终效果：
```
[PNG 图表缩略图]
━━━━━━━━━━━━━━━━━━━━━━
关键发现：US MRR 最高（534,438），占比 28%
━━━━━━━━━━━━━━━━━━━━━━
[查看交互图表 →]  [导出 Bitable]
```

---

### 阶段 C · 从飞书读取数据（P1，双向调用核心）

这是整个飞书集成里唯一完全空缺的方向——从飞书流入数据。

#### Sub-C1 · FeishuConnector 读取能力

新建 `src/services/feishu_connector.py`（与 `feishu_pusher.py` 拆职责），负责**读**飞书数据：

```python
class FeishuConnector:
    def read_bitable_fields(self, app_token: str, table_id: str) -> List[dict]
    """读取 Bitable 表的字段列表（类型、名称）"""

    def read_bitable_records(
        self,
        app_token: str,
        table_id: str,
        page_size: int = 500,
        filter_formula: str | None = None,
    ) -> List[dict]
    """分页读取 Bitable 记录，返回 dict 列表，字段名为 key"""

    def bitable_to_dataframe(self, app_token: str, table_id: str) -> pd.DataFrame
    """直接返回 DataFrame，供 DatasetIngestor 使用"""

    def parse_bitable_url(self, url: str) -> tuple[str, str]
    """从飞书 Bitable 分享链接解析 app_token + table_id"""
```

调用的飞书 Open API：
- `GET /bitable/v1/apps/{app_token}/tables/{table_id}/fields` — 读取字段结构
- `GET /bitable/v1/apps/{app_token}/tables/{table_id}/records` — 分页读取记录（page_size ≤ 500）

#### Sub-C2 · Bitable → DataSpace 管道

两个触发方式：

**方式一：Bot 命令**

用户在飞书里发：
```
/import https://abcde.feishu.cn/base/BkAbcXXX?table=tblYYY
```

Bot 响应：
1. 调 `FeishuConnector.parse_bitable_url()` 解析 URL
2. 调 `bitable_to_dataframe()` 读取数据
3. 调 `DatasetIngestor.ingest_dataframe()` 写入当前绑定的 DataSpace（或新建）
4. 回复："已导入「销售数据」表，共 1,247 行 × 8 列，知识库构建中..."
5. KB 构建完成后 push 一条通知

**方式二：Agent 工具 `feishu_read_bitable`**

在 agent.py 里新增工具：

```python
# 工具：feishu_read_bitable
# 用途：从飞书多维表格读取数据，返回 DataFrame 供分析
# 参数：
#   app_token: str  # Bitable app token
#   table_id: str   # 表格 ID
#   filter_formula: str | None  # 飞书过滤公式（可选）
```

使用场景：用户说"帮我分析飞书里这张销售表 https://..."，Agent 主动调这个工具读取数据，然后直接分析，无需先创建 DataSpace。

#### Sub-C3 · 权限处理

读 Bitable 需要 Bot 有对应文档的"编辑者"或"查看者"权限（或 Bitable 已开启"允许应用读取"）。

处理策略：
- 读取失败（403 权限不足）时，Bot 回复友好提示："无法访问该 Bitable，请确认已将应用添加为「查看者」，并在表格设置里开启应用权限"
- 错误信息里带飞书权限设置的文档链接

---

### 阶段 D · 企业级能力补强（P2）

#### Sub-D1 · 加密事件支持

企业版飞书要求所有 webhook 事件加密（AES-256-CBC + Base64）。当前代码发现 `encrypt` 字段直接返回 400。

实现：
- 在 `feishu_bot.py` 里，若 payload 有 `encrypt` 字段，从环境变量 `FEISHU_ENCRYPT_KEY` 读取密钥
- 用标准 `cryptography` 库（requirements.txt 里已有）解密：AES-CBC，key 为 SHA-256(encrypt_key) 的前 32 字节
- 解密成功后走现有处理流程；密钥未配置时仍返回 400（友好提示"请配置 FEISHU_ENCRYPT_KEY"）

无需新增依赖（`cryptography` 已在 requirements.txt）。

#### Sub-D2 · OpsMind MCP Server（对外暴露能力）

新建 `src/api/routers/mcp.py`，用 `mcp[server]` 包实现标准 MCP Server，挂载在 FastAPI 的 `/mcp` 路径下，使用 SSE 传输层。

**对外暴露的工具列表**（第一版）：

- `analyze_data`：自然语言提问 → 运行 Agent → 返回分析结论 + 图表路径
- `build_knowledge_base`：对指定 DataSpace 触发 KB 构建
- `list_dataspaces`：列出所有可用的 DataSpace
- `query_sql`：对指定 DataSpace 执行 SQL 查询，返回结果表
- `read_feishu_bitable`：从飞书 Bitable 读取记录，返回结构化数据
- `push_feishu_message`：把文本或卡片推送到指定飞书群

工具描述语言使用英文（MCP 规范要求，便于外部 AI 客户端理解）。

**鉴权**：MCP Server 端点要求 `Authorization: Bearer {OPSMIND_API_KEY}` Header，复用现有 `src/api/dependencies.py` 的 token 验证逻辑。

**Claude Code 使用方式**（写入 PRD 作为验收文档）：
```bash
# 注册 OpsMind 为 MCP Server
claude mcp add opsmind --transport sse http://localhost:8000/mcp \
  --header "Authorization: Bearer {token}"

# 之后在 Claude Code 对话里可以直接说：
# "调用 OpsMind 分析 CloudWork 数据集各国家 MRR 趋势"
# Claude Code 会自动调用 analyze_data 工具并展示结果
```

**本周期不做**：定时推送（Scheduled Report）功能设计完整，但实现延后。具体形态：用户在飞书发 `/schedule daily 09:00 各国 MRR 汇总`，机器人每天定时查询并推卡片。实现上用 `asyncio` 后台任务 + SQLite 存配置，不需要新依赖，待后续周期补充。

---

## 通用约束

- 所有新增 API 调用走 `FeishuConnector`（读）+ `FeishuPusher`（写），不在路由层直接调飞书 API
- 飞书 App ID / App Secret / Encrypt Key 全部从环境变量读取，不 hardcode
- 新增依赖：仅 `mcp[server]`（Anthropic 官方 MCP SDK）；`cryptography`、`requests`、`kaleido` 均已在 requirements.txt，不重复引入
- 无飞书凭据时，所有推送走 mock 模式（现有行为保持不变），不影响本地开发
- 现有 215 + 35 个测试保持全绿

---

## 新增 / 修改文件清单

**后端新增**

- `src/services/feishu_connector.py` — Bitable 读取能力（Sub-C1）
- `src/api/routers/mcp.py` — OpsMind MCP Server 端点，SSE 传输，`/mcp` 路径挂载（Sub-D2）
- `data/feishu_state.db` — SQLite 持久化（运行时生成）

**后端修改**

- `src/api/routers/feishu_bot.py` — Sub-A1 命令解析、Sub-A2 持久化、Sub-D1 加密解密
- `src/services/feishu_pusher.py` — Sub-B1 push_card、Sub-B2 图表 PNG 转换
- `src/agent.py` — Sub-C2 新增 `feishu_read_bitable` 工具

**前端（无需改动）**

本 PRD 的所有能力均在飞书端和后端实现，不涉及 OpsMind Web 界面改动。

**不动的文件**

- 知识库三层（`semantic_store.py` / `relation_graph.py` / `quality_profile.py`）
- ReAct Agent 核心循环（`agent.py` 的 `run()` 方法）
- 自修复链路（`repair_orchestrator.py`）
- DataSpace ingest 主流程

---

## 实施分期

**执行阶段 1（阶段 A：Bot 闭环）**

- Sub-A1：`/bind`、`/status`、`/unbind` 命令解析
- Sub-A2：会话绑定 SQLite 持久化
- Sub-A3：三级降级回复策略（此时 Tier 1 卡片暂用 Tier 2 替代，等阶段 B 的 push_card 完成）

验收：飞书里 `/bind cloudwork` 绑定成功 → 提问"各国企业数" → 收到摘要文字回复（不再是原始长文本）

**执行阶段 2（阶段 B + C：卡片 + Bitable 读取）**

- Sub-B1：`push_card` 接口 + 分析结果卡片模板
- Sub-B2：图表 PNG 转换（kaleido）
- Sub-C1：`FeishuConnector.read_bitable_records` 等读接口
- Sub-C2：`/import` 命令 + `feishu_read_bitable` Agent 工具

验收：
- 飞书收到分析卡片（有关键数字、"查看完整报告"按钮）
- `/import {bitable_url}` 成功把飞书表格导入为 DataSpace 并完成 KB 构建

**执行阶段 3（阶段 D：企业能力）**

- Sub-D1：加密事件解密（`feishu_bot.py` + 环境变量 `FEISHU_ENCRYPT_KEY`）
- Sub-D2：OpsMind MCP Server（`src/api/routers/mcp.py`，挂载 `/mcp`，SSE 传输，6 个工具）

验收：
- 配置 `FEISHU_ENCRYPT_KEY` 后加密 webhook 能正常处理，不返回 400
- `claude mcp add opsmind --transport sse http://localhost:8000/mcp` 注册成功，Claude Code 里能调 `analyze_data` 工具并收到结果

**执行阶段 4（回归验收）**

- 现有 35 个飞书 Bot 测试全绿
- 补充新功能的测试（`/bind` 命令、Bitable 读取、卡片发送 mock）
- 端到端测试：飞书提问 → Agent 分析 → 飞书收到卡片 + Bitable 写入

---

## 验收指标

**功能性**

- 飞书发消息 → Agent 分析 → 飞书收到卡片格式回复：全流程 ≤ 60s
- `/bind` 绑定后服务重启，再次提问仍使用绑定的 DataSpace（持久化验证）
- `/import {bitable_url}` 成功导入 Bitable 数据，行数与源表一致
- 加密事件（配置 FEISHU_ENCRYPT_KEY）能正常处理，不返回 400

**体验性**

- 从飞书到数据分析结果：用户操作步骤 ≤ 3（发送问题 → 等待 → 收到卡片）
- 错误场景（Bitable 无权限、大文件超时）给出友好提示，不是裸报错

---

## 已决议事项

### D1 · MCP 集成路线 ✅ 已决议

**决策：Method 2——OpsMind 自身成为 MCP Server，飞书侧用 Python 直接调飞书 Open API。**

不引入 `lark-openapi-mcp` Go 二进制。飞书读写统一走 `FeishuConnector`（读）+ `FeishuPusher`（写），OpsMind 同时通过 `src/api/routers/mcp.py` 对外暴露 MCP Server 端点，供 Claude Code 等外部 AI 工具调用 OpsMind 的分析能力。本周期完整实现，不分阶段激活。

### D2 · 定时推送 ✅ 已决议

**决策：本周期不实现。**

`/schedule` 定时推送功能不进入本周期实施范围。设计思路已在 Sub-D2 末尾记录（`asyncio` 后台任务 + SQLite 存配置），待后续周期有产品需求时补充。

### D3 · 图表推送形式 ✅ 已决议

**决策：PNG 缩略图 + 具体会话深链接并行。**

同时推 kaleido 渲染的 PNG 静态图（via `push_file`）和"查看交互图表 →"深链接（`{WEB_BASE_URL}/chat?session={session_id}&highlight=chart`）。kaleido 渲染失败时降级纯文本，不中断主流程。已在 Sub-B2 完整描述。
