# OpsMind 聊天驱动的分析协作设计

状态：`CURRENT / C1-C3 IMPLEMENTED / OFFLINE ACCEPTANCE`

日期：2026-11-03 · 版本：1.0

依据：用户明确要求“AI 主动推进、分析师随时介入”，专业工作台的大部分字段由 AI 填写，人审核与修改，初始页面保持简洁；本轮要求按此方向推进。本文将产品方向收敛为具体实施合同。查询/结果/图表/看板 Q1/Q2 已实现；C1～C3 已按用户明确授权实施；本轮验证与剩余边界见第 9 节，Q1/Q2 的旧回归数字不作为本轮验收。根目录 AGENTS.md 第 3 节要求协议、持久化和跨模块重构在明确方案、影响、风险与回滚后获得 Level 2 授权；本轮具体范围见第 8 节。

## 1. 首个完整用户旅程

在有只读来源的项目中，用户直接描述问题，例如“比较近半年各渠道收入”。AI 检查结构、组织查询、填写字段和参数，以小型工作卡片呈现依据、假设与结果。用户通过聊天纠正“按周看”“只看官网”，或打开专业编辑器修改。AI 从同一对象的新状态继续，按需要产生图表，最后可以将指定图表保存为看板。

```text
进入项目 → 一个对话输入框 + 数据源提示
    ↓
AI 读取结构 / 已有工作 → 有界探索，或提出关键口径澄清
    ↓
简洁工作卡片：当前口径、结果预览、关键限制、可继续的动作
    ├─ 用户自然语言纠正 → 更新明确对象的草稿 → 继续执行
    ├─ 用户打开编辑器 → 修改同一草稿 → AI 读取新 revision
    └─ 用户要求图表或看板 → AI 填好配置 → 人审阅/精修 → 保存
```

查询可以独立结束；回答解释、查看结构、复用历史结果不强制创建图表。一次任务可以经过多轮对话，工作成果独立于消息保存。此切片不承诺任意根因分析、多源建仓、定时任务或正式指标认证。

验收样例：

1. 输入“看最近半年的月度销售额”；AI 自动发现表和字段，填好 SQL、时间参数与口径摘要。口径不足时最多集中询问 1～2 个影响结果的问题。
2. 用户确认必要业务选择；AI 运行只读查询，对话显示有时间/来源/范围标注的结果预览，不出现整页表单。
3. 用户说“按周看”；AI 明确指出将改变统计粒度，更新查询草稿并重跑，旧结果仍绑定旧版本。
4. 用户展开 SQL 手改筛选并保存，再说“按这个继续”；AI 读取最新人工版本，不复用旧草稿覆盖它。
5. 用户说“用折线展示”；AI 填好类型、维度、数值和标题，复用兼容结果生成图表，不重新查询。
6. 用户说“把这两张图保存为经营概览”；AI 填好图表引用、布局和公共参数映射，展示可审阅草案并保存。以后可继续用专业看板工具编辑或刷新。

## 2. 实施前代码接缝（2026-10-26）

`CURRENT STATIC` · last_verified：2026-10-26。

| 当前事实 | 对本轮的约束 |
|---|---|
| `src/api/routers/chat.py` 将 ChatRequest 交给 QueryRuntime；旧输入只有 query/session/preset/mode | 聊天需要明确的协作入口和焦点引用，不能通过在自然语言里拼接数据库路径传递权限 |
| Runtime factory 已用 WorkspaceQueryExecutor 包装 Analytics/Harness/Legacy | 协作 Executor 应使用同一 Runtime 与父 Run，不能从正在执行的聊天再启动同一 Session 的 Runtime 造成冲突 |
| AnalystWorkspace.start 每个独立动作创建一个内部 Session | 聊天内的子动作直接复用父 Run 的执行上下文，不再把每个步骤创建成侧栏里的普通会话 |
| save_query/save_chart/dashboards.save、execute_query/render_snapshot 已有真实服务边界 | 查询、渲染和批次继续共用这些内核；禁止复制 SQL/图表业务逻辑到聊天或仅通过浏览器自动填表实现 AI |
| 查询提案只支持 QueryDraft；人工编辑器仍有本地 draftRef/parameterRef | 图表/看板也需要可审阅草稿；未保存编辑必须同步或阻止 AI 直接覆盖，不能只把旧 head 传给模型 |
| 前后端 response_blocks 当前只接受 paragraph/chart_ref/table_ref | 需要新的有类型 workspace_ref 卡片，并同时处理流式结果、消息保存与历史重开；未知块不能静默丢失 |
| DesktopWorkbench 默认展开调查轨迹；项目默认打开专业编辑器 | 新项目协作入口默认对话；工具、轨迹、资产目录、完整编辑器按需展开 |

证据：`src/runtime/factory.py`、`legacy_executor.py`、`workspace_executor.py`、`query_runtime.py`、`src/services/analyst_workspace.py`、`analyst_store.py`、`dashboard_workspace.py`、`src/utils/chat_assets.py`、`frontend/app/chat/page.tsx`、`frontend/components/chat/AssistantResponseBlocks.tsx`、`frontend/lib/responseBlocks.ts`、`frontend/components/desktop/DesktopWorkbench.tsx`、`frontend/components/database/AnalystWorkspace.tsx`。

## 3. 界面与人的参与方式

### 3.1 初始页面

进入项目首先显示项目名称、当前来源、简短输入提示及已有对话。输入区域可以直接开始新问题；创建 Session 发生在首次发送，不因仅打开项目制造空会话。SQL、字段表单、图表工具、运行轨迹与全量资产目录不默认铺开。原专业工作台保留明确入口，已有临时聊天和显式 investigate 模式保持可用。

### 3.2 对话里的工作卡片

卡片只展示本轮必要内容：AI 正在做的可观察动作、关键口径/假设、数据范围、结果小预览，以及“查看依据/编辑/继续”的相关操作。进度只呈现实际动作和状态，不展示模型私有推理。SQL、列映射、参数声明与模型工具日志默认折叠。没有结果或提案时不制造占位卡片。

卡片引用真实对象及版本：query/result/chart/dashboard/draft。自然语言摘要不是对象身份；“这张图”“按这个继续”使用当前焦点解析。有多种合理目标时询问或让人选择，不能猜“最近一次查询”。旧消息固定保留当时的结果/版本，并标出当前已存在更新；不把历史证据改成最新内容。

### 3.3 同一份草稿与专业编辑器

点击卡片时，在对话旁按需展开当前对象的编辑面板；窄屏使用可返回的编辑视图。复用现有字段校验、SQL 编辑与图表/看板配置，AI 已填写的内容直接进入表单。聊天保持可见或可返回，保存后继续原任务。

人工编辑先写入共享草稿，使用草稿 revision 做 compare-and-swap。发送下一轮前先 flush 本地未同步修改；同步失败时保留输入并提示处理。AI 规划绑定读到的草稿 revision，迟到计划不得覆盖新编辑。人工保存资产后产生新的不可变 asset revision，下一轮从最新服务端状态重建上下文。直接保存、对话操作和第二个窗口修改遵守同一冲突合同。

### 3.4 自主推进与审阅

| 动作 | 默认行为 |
|---|---|
| 读取已授权结构、解析字段、补齐可确定配置 | AI 直接推进，受统一预算限制 |
| 新查询的有界探索、读取历史结果 | 可直接执行，保持未确认口径标签，结果可以只呈现表格 |
| 缺少分母、退款归属、时间含义等关键业务条件 | 集中澄清；不靠 SQL 能执行就宣布口径正确 |
| 对“改标题/改颜色”等明确展示要求做兼容修改 | 复用结果更新展示草稿，不重新查库 |
| 改 SQL、时间粒度、过滤、去重或分母 | 明示口径影响；基于明确目标修订并重新执行，不在截断预览上二次统计 |
| 接受正式业务口径、替换已有人工定义或保存看板 | 绑定具体提案和版本审阅；清楚的保存指令可以执行，不为每个普通字段再弹确认 |
| 人工正在编辑的草稿与 AI 提案冲突 | 保留人工草稿，将提案呈现为可比较候选，不自动合并业务条件 |

模型输出的 `approved/confirmed` 不能成为授权；正式确认来自经过鉴权、绑定提案与 revision 的人类操作。SQL 来源始终只读，不开放写库、删除数据或外部发布动作。

## 4. 运行与共享资产边界

增加有类型的 CollaborationRequest/Context 与外层协作 Executor。新项目协作对话明确选用该路径；不把所有普通聊天通过关键词匹配强行转成资产操作。已有 auto/ask/investigate 默认兼容；项目归属仍由 Session resolver 推导并授权，客户端 project_id 不能替换服务器身份。

协作计划采用严格结构化动作集合：澄清/回答、起草或修订查询、运行查询、选择或修订图表、组合看板、读取已有成果。动作只能引用经授权解析的资产，客户端不能提交来源凭证、物理路径或任意 Python。模型仅负责提出有界动作与填字段，应用服务负责验证、执行、落盘与状态推进。

每轮规划前重新读取当前资产/草稿 revision、来源指纹、有限历史和必要结果摘要；不只把整段聊天拼给模型。不向模型发送完整明细表、源密码或全部历史资产；大结果保持 result_id 引用。回答中的确定数字应可追溯至本轮或明确引用的结果；计算一致不等于因果证明。

一次协作轮由一个父 QueryRuntime Run 管理，子查询/渲染使用父 cancellation_token 与有限动作身份，记录在统一操作轨迹。对 Q1 服务做有界的 prepare/execute/publish 提取，让独立 workspace API 和协作共用；聊天内不调用 runtime.start 等待自己、不重复保存用户消息、不建立第二套查询执行器。

预算初值：单轮 90 秒、最多 2 次模型调用、6 个动作、3 次 SQL 尝试（含修复）、24 次工具调用，初始最多展开 8 张表。所有子动作共享调用前预扣预算，不能靠多建 Session 或子动作重置；独立 Q1/Q2 默认预算继续保留。复杂任务明确续轮，不隐藏无限后台链路。新看板整批刷新继续使用既有批次合同，不在一个普通回答里无条件刷新全部卡片。

本轮 AI 动作产生的资产修订与结果先 staging，同轮后续动作使用服务器生成的内部引用继续计算。只有 Runtime 确定成功或需要等待审阅后，finalizer 才在一次 workspace 事务中提交允许发布的草稿/资产/结果引用及 turn 状态；提交时重验人工草稿 revision、来源和预算。流式进度不把尚未发布的候选标成成功。不得由 worker 在 token 检查后直接提交结果，留下取消与落盘竞争窗口。

“取消本轮”禁止迟到发布，Session lease 直到 worker 退出才释放。此前轮次的成功资产和本轮人工主动保存的内容继续保留；本轮 AI 未发布产物不覆盖它们。失败可以显示已执行动作及未发布原因，不把整个过程渲染成成功。workspace 事务不覆盖应用消息库或外部来源，不能宣称跨库事务回滚。

## 5. 协议与持久化最小增量

以下可选协议和 v3 存储已实施；旧请求省略协作字段时继续委托原路径。

### 5.1 聊天与服务接口

- ChatRequest 追加可选的协作上下文：request_key、conversation_revision、当前焦点对象及 draft revision、可选的明确审阅动作。旧调用省略时保持旧行为。principal、project、来源和运行身份仍由服务器生成。
- QueryRequest 追加相应的可选有类型字段，与现有 analysis/workspace 调用互斥；协作轮继续使用已有流式 status/token/response_blocks/done/error 和取消通路。
- response_blocks 增加 `workspace_ref` 变体：project/session/turn 引用、asset kind/id/revision、可选 draft/result 引用、卡片状态。显示标题和摘要是投影，读取/编辑仍需服务端再授权。旧客户端至少保留文字说明和可导航链接，不把卡片伪装成旧 chart_ref URL。
- workspace 项目 API 增加协作状态/轮次读取、共享草稿读取与 CAS 保存、明确接受/拒绝提案操作。重试标识相同但内容不同返回 409；过期 revision 返回 409；跨项目引用返回 404。采用现有 bearer 鉴权，不新增权限策略或 MCP 能力。
- 原 query/chart/dashboard 接口继续使用；新专业编辑面板从相同 draft/asset 接口读取，不能另存一份仅前端可见的“AI 状态”。

### 5.2 独立 workspace 库 v3

迁移只增以下表与索引，保留 v1/v2 查询/图表/看板及其历史。升级前通过 SQLite backup 保存 v2 库，并沿用停写、等待 worker、保留受管文件的一致备份要求。

| 对象 | 最小内容与约束 |
|---|---|
| workspace_conversations | session/project/owner、state_revision、当前焦点和工作引用；不复制连接凭证；Session 归属与项目绑定每次重验 |
| workspace_drafts | kind、project/owner、base asset revision、draft revision、definition、author、状态与来源指纹；人工和 AI 使用相同 CAS |
| collaboration_turns | turn_id、Session/project/owner、request_key、冻结上下文/草稿版本、父 run 引用、动作记录、状态和已发布引用；同 Session/request_key 唯一，活动轮唯一 |

现有 QueryProposal 可作为查询候选历史保留；通用 draft 承担跨 query/chart/dashboard 的协作草稿，不修改旧提案 JSON 的含义。结果文件发布与 operation 终态仍经 PublicationReceipt，不因对话里已有文字就报告保存成功。

应用库继续保存聊天消息；消息 metadata 追加版本化的协作引用，不嵌入完整数据文件。workspace turn/资产状态为卡片权威源，消息投影失败时明确标记待恢复，重开或同 request_key 重试只补展示，不重跑 SQL 或重复创建资产。跨应用库/workspace 库没有原子事务；实施必须包含“资产成功但消息保存失败”的恢复测试，不能承诺跨库 exactly-once。旧消息解析器保留原类型。

## 6. 实施切片

| 阶段 | 用户可见结果 | 必须同时完成 |
|---|---|---|
| C1 聊天查询与共同草稿 | 对话起草、必要澄清、运行并查看表格；专业编辑后对话继续 | 父 Runtime、真实来源、草稿 CAS、流式/历史卡片、取消/失败与授权 |
| C2 图表与看板延续 | 自然语言改图、专业精修、指定图表组合成看板 | 结果复用、固定引用、AI 填写映射、审阅、共享草稿及原批次合同 |
| C3 入口与完整旅程 | 项目默认简洁协作入口，专业工具按需展开 | Web + Electron 同一流程、原专业入口兼容、重开与多窗口冲突 |

C1/C2/C3 是一个产品闭环的增量，不把只有聊天 UI 或只能调一次 SQL 声称为聊天融合完成。不新增独立“AI 工作台”页面、全局 Task Center 或新的工具选择墙。

## 7. 验收合同

| ID | 可观察行为 |
|---|---|
| CHAT-COL-01 | 新项目先看到对话和来源，未请求编辑时不铺开 SQL/图表/看板表单；没有数据源时给出简洁接入入口 |
| CHAT-COL-02 | 自然语言到查询草稿、澄清、执行和带来源/范围的表格卡片；SQL-only 正常结束且 renderer 调用为 0 |
| CHAT-COL-03 | 人工改变 SQL 或参数后，下一轮看到新 revision；在 AI 等待期间编辑，迟到提案不能覆盖；双窗口冲突明确 |
| CHAT-COL-04 | 同名对象/“这张图”歧义要求选择；焦点跨项目、跨用户、过期提案或不匹配结果全部拒绝 |
| CHAT-COL-05 | 自然语言改标题/颜色/兼容类型不查来源；改时间粒度或统计口径产生新的查询执行，保留旧结果 |
| CHAT-COL-06 | AI 填好看板引用/布局/公共参数映射，人可以审阅修改；原同查询去重、固定版本、失败保留旧批次成立 |
| CHAT-COL-07 | 一轮共享预算/取消/唯一终态，不递归启动同 Session Runtime，不产生每步一个普通会话 |
| CHAT-COL-08 | 资产保存失败不得报告成功；资产成功但消息投影失败可恢复且不重查、不重复创建；request_key 重试幂等 |
| CHAT-COL-09 | 关闭重开后对话卡片及成果可恢复；旧消息固定引用历史版本，新一轮从当前草稿状态继续 |
| CHAT-COL-10 | 原普通聊天、显式调查、固定收入工作台、独立 query/chart/dashboard API 与旧消息仍通过兼容回归 |
| CHAT-COL-11 | v2→v3 只增表、备份可查，原资产/图表文件不变；重启标 interrupted，不自动重放业务动作 |
| CHAT-COL-12 | 完整浏览器/桌面旅程：说目标 → AI 草案 → 人修改一项 → AI 继续 → 改图 → 保存看板 → 重开；模型仅用可注入替身时明确标注 |

自动化以合成 SQLite/DuckDB、临时应用库/workspace 库/文件系统和真实 Runtime/HTTP 链路为主，只替换模型网络边界；包含模型坏 JSON、无模型配置、超预算、澄清、冲突、取消、消息保存和发布失败。沿用 scripts/test.py 定向、fast、coverage；前端做有意义的状态合同验证、TypeScript、Web/桌面构建及隔离旅程。真实模型评测需另有题目/模型/成本上限，不属于本轮自动授权。

## 8. 本轮 Level 2 确认范围、风险与回滚

用户已明确授权按以下范围实施 C1～C3：

1. workspace v2→v3 的新增协作表、共享草稿/轮次与备份兼容；消息 metadata 增加协作引用。
2. 可选 ChatRequest/QueryRequest 协作上下文、workspace_ref 消息块与配套项目协作/草稿/审阅 API；保留旧消息、SSE 事件名、原接口默认值与鉴权策略。
3. 父 Run 内的协作 Executor 和有界模型动作；提取并复用 Q1/Q2 执行/发布内核，复用现有模型配置和依赖，不把每个动作作为新聊天启动。
4. 项目默认对话入口、内嵌工作卡片、按需专业编辑面板，以及 Web/桌面共用的前端接线；保留原专业入口与调查能力。
5. 上述离线自动化、隔离合成数据旅程、文档同步与现有构建验证；不修改依赖、.env、构建/测试配置、端口、Electron 进程管理、生产数据、部署、公开 MCP 或 AGENTS.md。

主要风险：AI 选错当前对象、业务含义在自动修改中漂移、人工未保存修改被覆盖、父子执行相互等待、跨库保存与消息状态不一致、旧客户端丢掉新卡片。分别由有类型引用/CAS、关键口径审阅、先同步草稿再发问、父 Run 统一执行、权威 turn 引用/恢复测试和文本回退控制。

回滚点为新增协作 Executor/Router、前端入口和卡片解析接线。停止新协作轮并等待/取消 worker 后回退这些接线，保留 v3 兼容 Reader、新表、消息引用和受管文件；原专业工作台继续读取既有资产。禁止 DROP、删除历史、整文件覆盖已有修改或恢复旧应用库造成其他数据丢失。已发布成果不会因回滚 UI 而删除。

用户已确认本节范围，实施不再重复请求同一授权。实施中若需要额外依赖、改部署或访问真实外部资源，重新列出越界部分，不能用此范围扩大授权。

## 9. 当前实现与验收（2026-11-03）

- CURRENT：项目默认协作分析，只在首次发送时创建会话。数据与工具折叠；查询/图表/看板编辑面板按需展开，旧专业入口与普通/调查聊天保留。侧栏重开协作会话会回到所属项目。
- CURRENT：`ChatRequest.collaboration` 可选；`CollaborationQueryExecutor` 在一个父 Run 内编排有界结构化动作，复用 QueryBoundary、execute_query、chart_definition、render_snapshot 和 DashboardWorkspace.definition，不递归 start，不创建每步普通会话。单轮 90 秒、6 个动作、3 次 SQL、24 次工具调用、8 张初始表；当前一次模型规划，最多 2 次的预算上限不代表实际调用两次。
- CURRENT：v3 以 CAS 保存 query/chart/dashboard 草稿与轮次。人工字段先同步再发送；发布事务检查规划时的草稿和资产 head，旧计划失败不会覆盖修改。新查询/图表作为待审阅候选保存，业务口径默认未确认；看板须绑定草稿 revision 审阅保存。人工 SQL 不自动修复。改变参数/SQL 后不能把旧结果直接画成新图；展示修改复用固定结果。
- CURRENT：worker 只 staging；Runtime 成功/待输入后的 finalizer 一次提交资产、操作、快照、草稿和轮次。取消/超时禁止迟到发布。应用消息为可恢复投影，同 request_key 同输入只补投影，输入不同 409；权威轮次含预算、动作引用与发布时草稿快照。历史卡片固定引用当时的结果和版本；编辑打开最新可编辑草稿或从当前资产建立草稿。
- CURRENT：GET conversation、GET turn 与 POST/PUT shared draft 位于 `/api/data-projects/{project_id}/workspace/conversations/{session_id}`；复用 bearer 与 Session/project 所有权。共享表只是新增，v1/v2 升级前 SQLite backup，重启将活动轮标 interrupted。
- 验证证据：`test_chat_collaboration.py`、`test_chat_collaboration_http.py`、`chat_shared_draft.json`、`chat_collaboration_browser.cjs`；既有 Query/Chart/Dashboard 与 Runtime 合同继续回归。fast 与 coverage 各 401 passed，综合覆盖率 40.0%；桌面 Node 10 passed、前端 Node 7 passed，TypeScript、Web/桌面构建及原专业工作台浏览器回归通过。
- 已验证 Web 与真实 Electron preload 的隔离窗口旅程，模型仅使用替身，数据为合成 SQLite/DuckDB。Electron 窗口连接本地验收服务；桌面专用前端构建与宿主 Node 测试另外执行。此证据不覆盖完整 Supervisor 3001/8001 启动、安装器、生产或真实模型质量。
- 边界：看板审阅保存后，整批刷新仍从“数据与工具 → 协作看板”显式运行，沿用 Q2 去重/固定版本/失败保留旧批次；聊天不无条件刷新全部卡片。高级 JSON 字段需应用后同步。Planner 上下文最多最近 6 轮、30 个当前草稿和 8 份结果摘要，超预算明确续轮；不承诺开放式无限 Agent 或跨数据库 exactly-once。未发布文件受原配额约束，无自动 GC。新快照路径仍仅 SQLite/DuckDB。
