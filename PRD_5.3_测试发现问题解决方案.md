# PRD：5.3 UI 全链路测试发现问题解决方案

> 关联文档：[PRD_DataSpace_Analytics.md](./PRD_DataSpace_Analytics.md) 主线 PRD
> 触发来源：2026-05-03 MCP Playwright UI 全链路自动化测试（5 场景 × 18 项发现）
> 定位：主线 PRD 第七周期，UI 体验层补强

---

## 背景与范围

本 PRD 覆盖测试报告中 18 项发现里**需要改代码解决的 15 项**。3 个已确认为好的设计保留不动（修复轨迹可发现性、错误恢复 UI、FK 检测精度）。

按破坏力分三级：P0 影响核心流程、P1 影响用户信任、P2 视觉优化。

---

## P0 · 必修项（影响核心流程，上线前必须解决）

### F2 · 创建 DataSpace 16 秒全程无反馈

**现象**：点击创建后，按钮不变化、没有转圈、没有任何提示，用户以为卡死会反复点击或直接关掉。

**根因**：按钮点击后没有 disable + loading 状态处理。

**解法**：
- 点击创建按钮后立即设为 disabled + 显示 spinner
- API 响应前不可再点（防止重复提交）
- 创建失败时恢复可点击状态并显示错误提示

**涉及文件**：DataSpace 创建表单组件（前端）

---

### F8 · 挂载入口 5 步太深，新用户无法自行完成

**现象**：DataSpace 创建 → 上传 → KB 构建完成后，「→ 完成后到聊天页绑定」链接跳到通用 /chat，没有任何挂载引导。用户需要自己找到侧边栏工具 → 展开 → 找到数据空间 → 下拉选择 → 点挂载，5 步操作，新用户必然迷路。

**根因**：DataSpace 管理页与聊天页是两个独立的产品流程，中间没有引导衔接。

**解法（分两处改动）**：

改动一：DataSpace 详情页新增「下一步」引导区

- KB 构建完成后，在详情页底部展示一个持久展示的引导卡：
  - 标题：「数据空间已就绪，前往聊天使用」
  - 按钮文案：「在新会话中使用 →」
  - 点击后跳转：`/chat?attach_space={space_id}`（新会话，携带待挂载参数）
- KB 未构建时引导卡灰显并提示「请先构建知识库」

改动二：聊天页支持 URL 参数自动挂载

- `/chat?attach_space={space_id}` 进入后自动触发挂载流程
- 挂载成功后展示一次性的 toast 提示「已绑定：{space_name}」
- URL 参数处理完后从地址栏清除（避免刷新重复触发）

**涉及文件**：DataSpace 详情页组件（前端）、聊天页入口（前端）、挂载 API 调用逻辑

---

### F9 · 挂载成功后顶栏「数据 未加载」最多 8 秒不更新

**现象**：挂载完成后，顶栏的数据状态显示仍然是「未加载」，用户以为挂载失败，实际只是还没到下次轮询时间。

**根因**：StatusBar 采用每 8 秒定时轮询，挂载成功的通知没有触发即时刷新。

**解法**：
- 挂载成功后，在 `handleAttach` 的成功回调里发送一个自定义浏览器事件 `dataspace-attached`
- StatusBar 监听该事件，收到后立即触发一次 `getStatus` 而不等下次轮询
- 不需要引入全局状态管理库，用原生 `CustomEvent` + `addEventListener` 即可

**涉及文件**：`SidebarDataspaceAttach.tsx`、`StatusBar.tsx`

---

### F12 · 全屏图表右半部分黑色空白

**现象**：点击图表全屏按钮后，Plotly 图表只占左侧约 60%，右侧大面积黑色空白。

**根因**：全屏容器 CSS 已正确设置（`position: fixed; inset: 0`），iframe 宽度也是 `100%`，但 Plotly 生成的 HTML 图表在 iframe 内部不感知容器变化。全屏前图表按原始容器尺寸渲染，全屏后容器放大，图表不会自动重新布局。

**解法**：
- 在 `ChartViewer` 的 `isFullscreen` 变为 `true` 时，等 iframe 渲染完成后，执行：
  ```js
  iframeRef.current?.contentWindow?.dispatchEvent(new Event('resize'))
  ```
  这会触发 Plotly 的内置响应式重绘，无需改后端。
- 同时确认后端生成 Plotly HTML 时加了 `responsive: true` 的 config（若没加则补上）

**涉及文件**：`ChartViewer.tsx`（前端）、`interactive_charts.py`（后端，确认 responsive 配置）

---

### F17 · 等待全程（0～40s）没有任何工具执行进度

**现象**：发送问题后，用户只能看到「正在思考…」，不知道 AI 在做什么、做到哪步了、还要等多久，体感是"卡死"。

**根因**：后端已实时通过 SSE 发送 `tool` 和 `agent_trace` 两类事件，但前端在 loading 状态下只显示「处理中…」摘要，工具卡片被折叠在「状态」面板里，没有主动展开。另外当前 `tool` 事件 payload 只有 `{name, status}`，缺少参数摘要和耗时，显示内容偏粗糙。

**解法分两步**：

**Step 1（前端，无需改后端）**：在 loading 气泡下方追加一个实时工具进度区，把已有的 `tool` 和 `agent_trace` 数据渲染出来，格式参考：

```
🔄 查询表结构...
✅ 表结构获取完成
🔄 执行 SQL 查询...
✅ SQL 完成（返回 10 行）
🔄 生成图表中...
```

- loading 期间滚动到最新一条，streaming 完成后收起进度区，仅保留最终的「N 步完成」徽章

**Step 2（前端 + 后端，实现 Path Y 完整体验）**：

后端 `_emit_progress` 给 `tool` 事件增加两个可选字段：

- `args_summary?: str`：该工具调用的参数摘要，限 60 字符以内（例如："执行 SQL：SELECT country, COUNT(*) FROM..."）
- `started_at?: float`：工具开始时间戳（`time.time()`）
- done 事件中同步发 `duration_ms?: int`

涉及约 8～10 处 `_emit_progress("tool", ...)` 调用，每处加 2～3 个参数。

前端 `ToolCall` 类型同步增加字段，进度区展示参数摘要和耗时：

```
✅ 执行 SQL（SELECT country, COUNT(*)...）· 1.2s
```

**涉及文件**：`src/agent.py`（多处 emit 调用）、`frontend/types/index.ts`（ToolCall 类型）、`frontend/app/chat/page.tsx`（loading bubble 渲染）

---

## P1 · 重要项（不阻流程但影响用户信任）

### F6 · 文件名直接变表名，临时文件名破坏 FK 检测

**现象**：上传 `tmp_test_dim_tenant.csv` 后表名变成 `tmp_test_dim_tenant`，知识库的外键检测会因为表名前缀不匹配而漏检，导致 JOIN 路径丢失，影响后续的 Agent 分析质量。用户必须手动重命名文件再上传，门槛极高。

**根因**：`DatasetIngestor._csv_to_table_name()` 只做非法字符替换，不过滤临时前缀；上传 API 也没有自定义表名的参数。

**解法（前端 + 后端）**：

后端改动：

- `POST /dataspaces/{space_id}/ingest` 新增可选参数 `table_name_overrides: dict[str, str]`，key 为原始文件名（无扩展名），value 为用户指定的表名
- 有 override 时用指定名，没有时走现有 `_csv_to_table_name` 逻辑
- `_csv_to_table_name` 同时新增自动剥离常见临时前缀的逻辑，按顺序剥离：`tmp_`、`temp_`、`test_`、`bak_`、`backup_`（剥离后若结果为空则不剥离，保留原始转换结果）

前端改动：

- 上传文件选择后，每个文件旁显示「将创建表：{推断的表名}」预览
- 预览的表名可以直接点击进行内联编辑
- 表名实时校验（只允许字母数字下划线，不以数字开头），不合法时标红提示
- 提交时把用户填写的自定义表名作为 `table_name_overrides` 字典传给后端

**涉及文件**：`src/services/dataset_ingestor.py`、`src/api/routers/dataspaces.py`（ingest 路由）、前端上传组件

---

### F3 · 创建成功后无引导，需手动找「管理」入口

**现象**：DataSpace 创建成功后停留在原页面，没有跳转也没有引导，用户需要手动找到新建的空间点「管理」才能进入上传页面。

**解法**：
- 创建成功后弹出 toast，toast 里带一个操作按钮「立即上传 →」，点击直接跳到新建 DataSpace 的详情页
- toast 自动消失时间延长到 5 秒（给用户足够时间看到）

**涉及文件**：DataSpace 创建表单组件（前端）

---

### F4 · 详情页暴露完整服务器文件路径

**现象**：DataSpace 详情页顶部直接显示 `D:\opsmind\data\dataspaces\xxx.duckdb`，泄露服务器物理路径，生产环境不可接受。

**解法**：
- 后端 DataSpace 详情接口的响应中，`db_path` 字段只返回 Space ID 或相对路径标识（如 `{space_id}.duckdb`）
- 前端详情页展示：「数据文件：{space_id}.duckdb」

**涉及文件**：`src/api/routers/dataspaces.py`（详情接口响应）

---

### F11 · 数据库连接表单预填了默认账号密码

**现象**：新建数据库连接时，表单预填 `admin@opsmind.local` + 默认密码，存在安全隐患，用户也容易忽略去修改。

**解法**：
- 密码字段：清空预填，placeholder 改为「请输入密码」
- 主机 / 端口保留预填（这类配置通常是固定的，预填合理）
- 用户名可保留但加视觉提示「建议修改」

**涉及文件**：数据库连接表单组件（前端）

---

## P2 · 优化项（不阻流程，视觉与交互打磨）

### F7 · 小表 PK 候选过多，误报严重

**现象**：`dim_plan`（5 行）检测到 6 个主键候选列（含 `monthly_price` 这种明显不是主键的列），信噪比太低。

**解法（纯 UI）**：
- PK 候选数 > 3 时折叠展示，默认只显示前 3 个，其余收起
- 折叠按钮文案：「另有 N 个候选，置信度较低」
- 不改后端检测逻辑（后端算法本身是保守的，小表上多报是预期行为）

---

### F13 · 全屏模式侧边栏仍可见，不是真正全屏

**现象**：点图表全屏后，左侧侧边栏仍然覆盖在图表上方。

**根因**：全屏容器 `z-index: 50`，但侧边栏的 `z-index` 可能更高。

**解法**：
- 全屏时把容器 `z-index` 提升到 `9999`
- 或在全屏时给 `body` 加 `overflow: hidden` 并临时隐藏侧边栏（进入/退出全屏时 toggle）

---

### F14 · 图表嵌入聊天气泡时出现水平滚动条

**现象**：在聊天气泡宽度不足时，嵌入的图表会超出气泡产生横向滚动条，影响阅读。

**解法**：
- 图表容器加 `overflow-x: hidden`
- 后端生成 Plotly HTML 时确认 `autosize: true`（与 F12 的 responsive 修复同步）

---

## 不需要改动的保留项

以下 3 项在测试中表现优秀，维持现状：

- 修复轨迹：2 次点击可到达，内容完整（`classify → rule_repair → llm_repair → retry_execute`）
- 错误恢复 UI：断线后琥珀色 banner + 一键重发，设计完整
- FK 检测精度：正确命名文件时 100% overlap 精准识别（`dim_channel.tenant_id → dim_tenant.tenant_id`）

---

## 技术栈与依赖约束

延续主线 PRD「不动环境」原则，**全部修改不引入任何新依赖**：

- 后端：纯 Python，复用现有 FastAPI / Pydantic / DuckDB 栈
- 前端：复用现有 Next.js / React 栈
- 自定义事件通信（F9）：原生 `CustomEvent` + `addEventListener`，无需 Zustand / Redux
- Plotly resize 触发（F12）：`contentWindow.dispatchEvent(new Event('resize'))`，无需引入新库
- 新增 URL 参数处理（F8）：Next.js 内置 `useSearchParams`，已有依赖

---

## 新增 / 修改文件清单

**后端**

- `src/services/dataset_ingestor.py`：F6 · `_csv_to_table_name` 加前缀剥离 + ingest 接收 overrides
- `src/api/routers/dataspaces.py`：F6 · ingest 路由加 `table_name_overrides` 参数；F4 · 详情接口脱敏 db_path
- `src/agent.py`：F17 · 约 10 处 `_emit_progress("tool", ...)` 调用增加 `args_summary` + `started_at` + `duration_ms`

**前端**

- `frontend/types/index.ts`：F17 · `ToolCall` 增加 3 个可选字段
- `frontend/app/chat/page.tsx`：F17 · loading bubble 追加实时进度区；F8 · 处理 `?attach_space` URL 参数
- `frontend/components/chat/ToolCallCard.tsx` 或新建 `ToolProgressStream.tsx`：F17 · 工具进度实时展示组件
- `frontend/components/sidebar/StatusBar.tsx`：F9 · 监听 `dataspace-attached` 事件立即刷新
- `frontend/components/sidebar/SidebarDataspaceAttach.tsx`：F9 · 挂载成功后 dispatch `dataspace-attached`
- `frontend/components/visualization/ChartViewer.tsx`：F12 · 全屏后 dispatch resize；F13 · z-index 提升
- `frontend/components/dataspaces/UploadArea.tsx`（或对应上传组件）：F6 · 表名预览 + 内联编辑；F2 · 按钮 loading 状态
- `frontend/components/dataspaces/DataSpaceDetail.tsx`（或详情页）：F8 · 「下一步」引导卡；F4 · 仅显示 space_id
- `frontend/components/dataspaces/CreateDataSpaceForm.tsx`（或创建表单）：F3 · 成功后带 CTA 的 toast；F2 · 按钮 disable
- `frontend/components/db/ConnectionForm.tsx`（或连接表单）：F11 · 清空密码预填

**不动的文件**

- 知识库三层结构（`semantic_store.py` / `relation_graph.py` / `quality_profile.py`）
- 飞书 Bot 路由（`feishu_bot.py`）
- 自修复链路（`repair_orchestrator.py`）
- 经验库（`experience_store.py`）
- 现有 215 个自动化测试全部保持兼容

---

## 实施分期

### 执行阶段 1（P0，全部并行可做）

- F2 · 按钮 loading 状态
- F9 · 挂载后即时刷新 StatusBar
- F12 · 全屏 resize 触发
- F17 · 实时工具进度展示（Step 1 前端部分先上，Step 2 后端 emit 增强同步跟上）

**验收信号**：
- 创建 DataSpace 等待期间按钮变灰 + spinner 可见
- 挂载成功后顶栏 2 秒内刷新（而不是最多 8 秒）
- 图表全屏打开后无黑色空白
- 发送问题后 loading 气泡内逐步出现工具调用文字

### 执行阶段 2（P1）

- F6 · 表名预览 + 改名（前端 + 后端同步）
- F8 · DataSpace 详情「下一步」引导卡 + chat URL 参数自动挂载
- F3 · 创建成功带 CTA 的 toast
- F4 · db_path 脱敏
- F11 · 清空密码预填

**验收信号**：
- 上传 `tmp_test_dim_tenant.csv` 时，预览区显示「将创建表：dim_tenant（已自动去除临时前缀）」，可点击修改
- 从 DataSpace 详情页点「在新会话中使用」后，聊天页自动完成挂载，顶栏显示已加载
- 详情页不显示服务器物理路径

### 执行阶段 3（P2）

- F7 · PK 候选折叠
- F13 · 全屏 z-index
- F14 · 图表水平滚动

**验收信号**：
- 全屏时侧边栏不再遮挡图表
- 图表在聊天气泡内无横向滚动条

### 执行阶段 4（回归验收）

- 跑原有 215 个自动化测试全绿
- 复现 Playwright 测试报告中的 5 个场景，按原截图时序重新截图对比
- 确认 F10（FK 检测正确）、修复轨迹可发现性等保留亮点未受影响

---

## 验收指标

**功能性**
- 18 项发现中 15 项有代码修复，3 项保留
- P0 六项：对应场景复测 0 复现
- P1 五项：对应场景复测 0 复现
- 现有 215 个测试全绿

**体验性**
- 从「DataSpace 创建完成」到「在聊天里开始提问」：操作步骤 ≤ 3 步（创建 → 详情页点「去使用」→ 自动挂载进入聊天）
- 发送问题后 5 秒内出现至少一条工具进度文字（当前是全程无任何更新）
- 挂载成功后 2 秒内顶栏刷新
