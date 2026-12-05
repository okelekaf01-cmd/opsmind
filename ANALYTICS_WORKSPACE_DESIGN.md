# OpsMind 持续看板与可信分析工作台设计

状态：`FIRST SINGLE-SOURCE SLICE IMPLEMENTED / BROADER TARGET`

日期：2026-10-10（产品方向确认于 2026-10-09）

范围：Data Project 内的指标、持续看板、调查、证据与可重跑方法。

> 用户于 2026-10-10 明确要求实现第一版。当前已交付固定收入模板的单源 A1～A3 切片，实施合同见第 11 节；任意指标、自动口径提案、多源数仓和持续监控仍为 TARGET。未调整依赖、旧存储 Schema、部署或公开 SSE。

> 2026-10-24 协作方向已落地：查询/结果/图表独立、SQL 提案与人工编辑、单图与通用看板 Q1/Q2 见 [分析师与 AI 协作工作台设计](ANALYST_WORKSPACE_DESIGN.md)。本文继续描述既有固定收入切片及其证据/刷新合同，RevenueDefinition 未改成通用看板；新协作页不自动继承收入模板的调查验收含义。

## 1. 产品决策

OpsMind 采用 Local-first、Project-first、Evidence-first 的独立分析工作台定位，内置 Agent 并向外部 Agent 复用同一核心。公司特定流程通过配置或扩展表达。当前固定收入是参考切片，通用指标/方法契约与统一提案/审核仍为 TARGET；真实公司接入不是通用开发前置条件。用户的主要分析旅程变为：

```text
建立项目业务上下文
  -> 确认指标口径
  -> 生成并保存看板
  -> 从指标变化发起调查
  -> 查看证据、限制与结论
  -> 保存并重跑分析方法
```

看板是项目中可持续使用的分析对象。刷新复用已确认的指标和查询计划；每次刷新产生新的结果引用，历史结果不被覆盖。聊天用于创建、修改和追问，看板可脱离原聊天再次打开。

首个产品切片从现有单 Primary Source 项目起步，支持手动刷新与主动调查。多个只读来源汇入 Managed Warehouse 的方向继续保留；建仓与分析共用指标、来源和版本合同，Warehouse 发布后接入同一分析流程。

持续看板不等同于定时监控。定时检测、告警去重、恢复通知和无人值守调查属于后续 A4；首个切片不承诺这些行为。

## 2. 当前依据与缺口

下表是 2026-10-09 的设计基线。2026-10-10 新增的分析路径使用独立确认定义与固定模板，未改写旧 Metric Registry 或 Harness 的 Hypothesis 契约。

| 状态 | 事实 | 证据与含义 |
|---|---|---|
| CURRENT CODE | Data Project 当前绑定一个 Primary Source，Session 通过 Project resolver 取得来源 | `src/services/data_project.py`、`src/runtime/session_authorizer.py`；首个切片可复用当前来源边界 |
| CURRENT CODE | QueryRuntime 工厂默认 Legacy；Harness 显式启用后接入结构化 Planner 与 InvestigationGraph | `src/runtime/factory.py`、`src/agent_harness/runtime_executor.py`；不能假定所有查询已有 Harness 验收 |
| CURRENT CODE | 指标登记保存名称、文字公式、枚举与规则，并有 CRUD API | `src/services/metric_registry.py`、`src/api/routers/metrics.py`；尚不足以作为版本化计算真值 |
| CURRENT GAP | `enrich_schema_context()` 有实现，但在本轮搜索的 `src/` 中未找到分析主链调用 | 指标知识存在不代表每次查询已按该口径执行 |
| CURRENT CODE | Contextual Planner 可接收显式提供的 metrics、relations、quality 与业务说明 | `src/agent_harness/local_planner.py`、`src/agent_harness/project_context.py`；尚需项目级权威上下文接线 |
| CURRENT GAP | Hypothesis 当前只包含编号与陈述；模型计划要求 SQL 结果与交叉核验 | `src/agent_harness/protocol.py`、`src/agent_harness/model_planner.py`；没有完整的假设验收合同 |
| CURRENT FIRST SLICE | 项目级收入定义 revision、显式确认、持久看板/刷新、确定性假设判定与方法重跑 | `src/services/analytics_workspace.py`、`analytics_store.py`、`revenue_analysis.py`、`src/api/routers/analytics.py`；浏览器与临时 SQLite/DuckDB 验证；泛化指标/模型提案仍为 TARGET |

两条 SQL 的数值一致证明计算结果的一致性，不能单独证明业务定义正确，也不能证明因果关系。实施时同时验收口径、数据质量、计算与解释。

漂移触发器：Project resolver、Metric API、Context assembler、Planner/Verifier、Artifact 持久化或公开请求契约改变后，重新核对上述事实。

## 3. 用户可见工作空间

Data Project 保持一级入口，包含概览、指标与看板、调查与证据、数据来源和构建信息。Session 仍是交互线程；普通客户端不恢复独立 Task Center。

| 位置 | 用户可完成的动作 | 必须展示的信息 |
|---|---|---|
| 项目概览 | 继续打开已保存看板，查看最新成功结果与失败提示 | 数据来源、统计截止、更新时间、质量问题 |
| 指标 | 查看和确认定义，审查定义变更 | 公式、来源、时间归属、粒度、过滤、版本与确认状态 |
| 看板 | 修改维度和筛选，手动刷新，点击指标发起调查 | 指标定义、当前/比较期间、数值、变化、SQL、数据截至时间 |
| 调查 | 查看计划、假设、检查、证据和结论 | 支持/否定/证据不足，未解释部分、相关性或因果证据等级 |
| 分析方法 | 保存已验证流程，在新期间重跑 | 方法版本、参数、前置条件、检查与输出合同 |

每张指标卡区分“数据截至”“查询完成”和“当前展示的成功版本”。刷新失败时保留上一成功版本并标记旧数据；不能更新成功时间或把缺数渲染为零。

语义未确认、数据不完整、计算未核验和证据不足分别展示。不能用一个笼统的“已验证”标签涵盖全部状态。

## 4. 领域对象与真值合同（TARGET）

本节描述拟议逻辑合同，不声明已有数据表或 API。A0 后续技术细化必须决定存储位置、唯一 writer、兼容迁移、请求形状和恢复路径。

| 对象 | 最小信息 | 真值与关系 |
|---|---|---|
| Project Context Revision | project_id、来源/结构版本、实体、关系、质量、指标版本、业务说明 | 编译前做项目授权与精确版本读取；模型和向量检索不能覆盖确认版本 |
| Metric Definition | metric_id、project_id、revision、定义/公式、来源列、grain、时间字段/时区、过滤、聚合、允许维度、确认记录 | 项目级结构化定义为计算真值；Chroma 只辅助检索与说明 |
| Dashboard Definition | dashboard_id、project_id、revision、指标版本、图表/卡片布局、参数及已核验查询计划引用 | 长期保存的定义；模型生成候选修改，刷新不重新猜测公式 |
| Dashboard Refresh | refresh_id、definition revision、参数、Context/来源 revision、as_of、运行与结果引用、状态 | 一次刷新产生不可变结果；成功后才切换 latest_successful 引用 |
| Change Finding | 指标版本、当前/基线期间、差值/变化率、检测规则版本、质量门禁结果 | 首版描述期间变化；只有指定检测规则通过后才称异常 |
| Investigation | run_id、触发指标/refresh、问题、版本、计划、假设、证据、结论等级 | 复用 QueryRuntime/Harness 的运行与证据边界，另存业务关联 |
| Hypothesis Assessment | hypothesis_id、可验证陈述、检验方法、接受条件、观察、证据、判定 | 判定为 supported、refuted 或 inconclusive；失败和缺数不能判为 refuted |
| Analysis Playbook | playbook_id、project_id、revision、适用条件、参数、必查项、计算/验收规则、输出 | 保存可执行方法与约束，排除上次答案、凭证和临时文件路径 |

Metric 的必填语义至少覆盖：

- 指标业务目的、单位/币种、统计实体与去重键。
- 业务时间字段、时区、订单/退款归属、数据截至时间和完整期间规则。
- 分子分母、空值/零分母、排除条件、合法 Join 与聚合方式。
- 来源映射、允许下钻维度、确认版本；不可直接相加的指标明确标记。

指标定义与来源版本改变后生成新 revision；历史刷新和调查继续引用原版本。新定义不得被静默用于旧期间比较，用户需选择保持旧口径或按新口径重算两期。

业务确认与数仓发布批准是不同动作。只有业务确认才能将候选指标转为确认定义；确认指标不授予外部来源写权限。

## 5. 模型、程序与用户的分工

| 责任方 | 负责 | 验收约束 |
|---|---|---|
| 用户 | 确认业务目的、实体、口径与重要歧义，审查候选定义变更 | 未确认语义可探索，但不发布为正式指标 |
| Agent | 选择 Playbook、提出假设、生成候选查询/看板、补充调查和表达结论 | 使用已授权 Context 与版本；说明缺口，不自行改正式口径 |
| 程序 | 授权、版本解析、SQL 安全、实际计算、确定性检查、结果发布与证据关联 | 关键数字来自实际结果；失败关闭，保留上一成功版本 |

首版选少量指标模板与有界结构化参数。指标查询计划形成后保存并验证；自由文字公式不直接变成无约束可执行表达式。模型产出候选 SQL 仍通过现有只读安全链和业务验收。

沿用 Adapter -> Application Service -> QueryRuntime / ToolGateway -> Data Source 的边界。看板与调查共享 Metric resolver、Project Context、数据授权和安全链，不在前端、CLI 或新 Router 复制计算逻辑。具体是否扩展 QueryRequest/事件在 A0 定稿，不能直接在聊天 query 字符串里隐式编码持久对象和全部参数。

## 6. 分析方法与验收

| 环节 | 必做检查 | 不满足时的行为 |
|---|---|---|
| 问题与口径 | 指标、目的、实体、版本、当前/比较窗口与时间归属 | 有歧义则澄清或返回候选定义，不生成正式结论 |
| 数据可信性 | freshness、期间完整性、重复键、空值、Join cardinality、统一过滤 | 阻断受影响结论或显示明确限制，不按正常业务下降解释 |
| 变化确认 | 同一口径和可比窗口，差额/变化率，零基线与节假日/季节性适用性 | 没有检测规则时只报告变化，不声明异常 |
| 分解定位 | 加法指标按互斥分组对账，复合指标按明确分解规则计算 | 报告未分配残差；不能将不同维度的贡献再次相加 |
| 假设验证 | 预先声明检验方法与接受条件，对照证据逐项判定 | 缺少检验所需数据时 inconclusive，标出所需补充 |
| 结论与行动 | 数字/口径证据、替代解释、限制、行动后待观察的指标 | 贡献或相关证据不自动升级为因果判断 |
| 保存与重跑 | 版本、参数、数据快照或提取结果、SQL、规则与输出可追踪 | 来源不支持历史重放时明确只能审计原结果，不能宣称完全复现 |

方法按任务复杂度选择：单指标 ask 使用必要口径与数据检查；变化调查使用完整 Playbook；正式报告增加方法、限制和建议。统计方法按前提选取，不把显著性检验强行用于全部业务差额。

最终业务结论至少区分：事实/变化、数学贡献、关联解释、具备识别设计的因果估计。首个切片交付前三类，并明确因果证据尚不支持的部分。

## 7. 首个垂直切片：收入看板到变化调查

### 7.1 输入与范围

- 一个已有 Primary Source：只读外部数据库或 DataSpace/DuckDB。
- 本地合成订单/退款 fixture 用于验收；真实业务数据需要另行确认映射和口径。
- 三个候选核心指标：已支付订单金额、纳入口径的退款金额、净收入。净收入模板为前两者之差，正式确认需确定退款归属、截止、币种及税费等边界。
- 一个已确认且可安全 Join 的下钻维度，例如渠道；来源没有该维度时明确不支持，不能生成假字段。
- 一个看板、手动刷新、当前期与可比基线、主动调查和一次参数化重跑。

### 7.2 用户路径

1. 选择项目，Agent 发现结构并列出需要确认的口径，只读取有界授权元数据。
2. 用户确认候选指标；系统保存定义与来源映射版本。
3. 系统生成收入看板候选与查询计划；通过语义、数据与计算检查后保存首个成功版本。
4. 用户再次打开看板，调整合法筛选或手动刷新；查看 SQL、口径、数据截至和验证明细。
5. 用户对净收入变化点击“分析变化”；调查绑定该卡片的指标版本、来源/refresh 与比较窗口。
6. Playbook 先检查可比性和质量，再计算 `净收入变化 = 已支付金额变化 - 退款金额变化`，按单一互斥维度下钻并对账。
7. Agent 对订单金额变化、退款变化等假设分别记录证据和判定；没有活动、投放或实验数据时明确限制原因解释。
8. 保存方法，选择新窗口重跑；输出新 Run/Refresh 并保留原结果。与不同版本结果比较前先解决口径兼容性。

### 7.3 产品验收

| ID | 必须可观察的结果 |
|---|---|
| AW-001 | 看板归属项目，离开原 Session 后可再次打开；其他用户/项目无法访问其定义、结果和调查 |
| AW-002 | 口径含糊或未确认时不会发布正式指标；业务确认记录与 revision 可查 |
| AW-003 | 每张卡可查看来源、口径版本、期间、SQL、数据截至与分项验证；数值来自实际结果 |
| AW-004 | 手动刷新复用确认定义；失败保留上一成功结果并标记失败/旧数据；无数据、缺数、零值区分 |
| AW-005 | 半月对整月、不同退款归属或不同分母不能静默比较；缺少完整数据时限制结论 |
| AW-006 | 从卡片发起调查继承结构化版本与窗口，不依赖模型从聊天重建口径 |
| AW-007 | 金额分解与互斥分组贡献可对账，未解释部分可见；缺少原因证据时结论标为 inconclusive |
| AW-008 | 修改指标生成新版本，历史调查保留原定义；旧的双 SQL 一致不替代语义验收 |
| AW-009 | Playbook 可在新期间生成新结果并保留历史证据；缺少来源快照时声明重现能力边界 |
| AW-010 | 取消、预算耗尽、重启或保存失败不生成成功刷新、不重复发布结果；现有 ask/chat 行为兼容 |

## 8. 分阶段实施与既有 Builder 的关系

| 阶段 | 交付 | 进入下一阶段的条件 |
|---|---|---|
| A0 产品与技术合同 | 本文产品方案；细化指标/看板存储、API、版本、迁移与回滚 ADR | 产品方向已确认；本文尚未完成具体 Schema/API 的实施评审 |
| A1 指标与保存看板 | 项目级确认指标、查询计划、单源看板与手动刷新，覆盖 AW-001～AW-004/AW-008 | 存储/API 的 Level 2 范围明确获批，关键合同与失败路径自动化通过 |
| A2 从变化进入调查 | 期间/质量门禁、确定性金额贡献、假设判定、Evidence 关联，覆盖 AW-005～AW-007 | 合成反例通过；用户完整路径可操作 |
| A3 方法保存与重跑 | Playbook 参数与版本、历史保留、重启恢复，覆盖 AW-009～AW-010 | 重跑不覆盖历史，兼容、取消与恢复验收通过 |
| M0～M4 Warehouse 数据基础 | 保留既有多源 Builder 合同、构建、UI、发布与恢复里程碑 | 在 Published Warehouse 上复用 A1～A3；M3 覆盖 Warehouse/Context/指标版本一致 |
| A4 持续监控 | 定时规则、基线、异常事件、去重与恢复、授权调查 | 刷新与恢复已可靠；调度/通知成本和产品边界另行定稿 |
| M5 能力评测 | OpsMindBench 与真实模型评测覆盖构建及看板到调查的完整能力 | external 成本另行批准；不以离线合同结果宣传模型能力 |

近期按 A0 -> A1 -> A2 -> A3 完成最小单源闭环；这是 2026-10-09 对旧“Builder 是唯一下一步”的调整。M0～M4 保留为 Warehouse 工作流里程碑，不改为看板阶段编号；多来源任务仍先满足构建和发布门禁。

每个代码切片随改动补自动化验证；M5 后置不意味着 A1～A3 免测。定时监控及多源实施日期暂不承诺。

## 9. 验证、影响与回滚

### 本轮文档任务

- Level 1 非敏感文档更新；影响本文、产品战略、下一阶段 PRD、项目事实与交接。
- 验证：当前入口静态核对、文档引用/需求映射/阶段一致性检查、任务增量空白检查、无关既有文件哈希核对。
- 未执行代码测试、模型调用、数据库迁移、构建、部署或真实用户旅程。
- 回滚：仅撤回本轮文档增量；保留原有未提交内容，不使用工作树整体 reset/checkout。

### 后续工程切片

- Level 2：项目级 Metric/看板/刷新/方法的持久化、公共 API、可能的 SSE/请求扩展与兼容迁移；具体实施方案须包含唯一 writer、现有 Metric Registry 如何兼容、旧 Session 路径与字段版本冲突处理。
- 迁移前备份实际使用的应用/运行存储；在临时 SQLite/DuckDB 验证升级、旧路径读取、失败/重启、回退恢复。现有 Chroma 登记不能静默全部转为已确认指标。
- 单源闭环的外部 SQL 始终只读；保存应用定义/结果不意味着允许修改源数据库。刷新来源版本在 Run 内固定，结果发布使用原子引用切换。
- 权限验证在读取定义、执行 SQL、读取 Evidence/Artifact 和重跑前完成。前端不持有连接凭证，不成为业务状态真值。
- 回滚先停止/取消新路径，恢复兼容入口并保留新对象和历史结果；如果 Schema 不兼容则按已验证备份方案恢复，不将关开关视为数据回滚。

后续离线测试至少包含：未确认口径、跨月退款、重复 Join、部分期间、零基线/分母、缺失维度、指标版本冲突、跨项目访问、两条 SQL 同错、贡献不守恒、刷新失败保留旧值、取消后迟到结果与重启重跑。以真实临时 SQLite/DuckDB/Fake Model 链路从公开合同验证，不依赖互联网或真实业务库。

## 10. 外部参考与能力边界

- [Claude Dashboards 产品公告（2026-10-08）](https://claude.com/resources/articles/dashboards-and-motion)：连接真实来源、看板持续使用、查询透明、数据刷新时间与自然语言修改；公开定位为快速探索，未作为完整治理/监控/因果系统的证据。
- [Dashboards 使用指南](https://support.claude.com/en/articles/17454700-get-started-with-claude-dashboards)：保存的 Artifact 与对话迭代体验。
- [官方 Data Context Extractor](https://github.com/anthropics/knowledge-work-plugins/blob/main/data/skills/data-context-extractor/SKILL.md)：获取实体、指标、排除条件和常见错误，逐步形成业务上下文。
- [官方 Analyze](https://github.com/anthropics/knowledge-work-plugins/blob/main/data/skills/analyze/SKILL.md)：按问题复杂度选择分析与输出。
- [官方 Validate Data](https://github.com/anthropics/knowledge-work-plugins/blob/main/data/skills/validate-data/SKILL.md)：口径、比较、计算、偏差、叙述与证据的交付验收。
- [官方 Statistical Analysis](https://github.com/anthropics/knowledge-work-plugins/blob/main/data/skills/statistical-analysis/SKILL.md)：异常、统计方法适用性与因果声明边界。

Data 插件公开文件是方法指导，不是 Dashboards 内部实现或程序门禁的证明。本方案把关键约束落实到 OpsMind 的合同与自动化验收；固定收入模板已实现，其余扩展仍为 TARGET。

## 11. 第一版实施合同（2026-10-10）

用户明确要求按本文实现第一版。本次范围为单源收入模板的 A1～A3：项目内保存/确认口径、手动刷新、基于已保存结果的变化调查、方法保存与新期间重跑。新增接口与独立存储仅服务此切片；无新依赖、外部数据库写入、旧指标迁移、部署或真实模型费用。

- 存储：应用数据库同目录的 `analytics_workspace.db`，独立 SQLite v1。`dashboards` 保存当前 revision 和最近成功刷新引用；`dashboard_revisions` 保存不可变定义及确认；`analytics_runs` 保存状态、Runtime/Session、窗口、结果和证据；`analysis_playbooks` 绑定定义 revision。唯一 writer 为 AnalyticsStore，成功发布在事务中切换引用。初始化只创建新存储，旧应用/Chroma/Task/RunStore Schema 不变。
- 接口：`/api/data-projects/{project_id}/analytics` 作为项目状态读取；下设 dashboards 创建/版本更新/确认、refresh 与 investigate 启动、runs 查询/取消、playbooks 保存/重跑。每个动作先校验 Project owner，并校验所属对象与 Session；外部请求不接收连接凭证、原始 SQL 或任意公式。
- Runtime：QueryRequest 新增默认空的结构化 analysis 字段；工厂增加可委托旧 executor 的分析 Adapter，旧聊天默认行为不变。运行授权、lease、取消与超时由唯一 QueryRuntime 管理；计算经 ToolGateway/ReadSqlTool/DBConnector，只有 Runtime 的 authoritative success 才发布结果。发布失败按持久状态显示，不能把 Runtime 算完等同于看板已保存。
- 收入口径：仅订单/退款固定模板，用户从真实 Schema 映射表、键、金额、业务时间、状态与可选维度，并确认退款按发生日或订单日归属；金额使用一致币种，来源时间已按声明时区对齐。比较窗口等长、结束日不含；数据完整截至由用户声明，显示为声明而非自动 freshness 证明。
- 证据与复现：保存查询、检查和聚合结果，并复用 EvidencePack 关联实际消息；调查复用指定刷新快照，变化贡献与未证实原因分别展示。新期间重跑保持原方法的确认 revision。首版保存分析结果，不能重建已变化的外部源快照；重启遗留运行标记 interrupted，重新运行生成新记录。
- 风险：独立存储与 Evidence 写入之间没有跨库事务，Evidence 失败阻止成功发布并保留原结果；原子发布仍校验定义/来源版本。当前仍限定单 Runtime 进程，不承诺分布式恢复。
- 回滚：停止新运行，撤回新增 Router/前端入口与 Runtime Adapter，保留独立 analytics 数据及历史 Evidence；旧数据库和聊天路径不需要反向迁移。编码前已保存本轮涉及文件与既有修改的基线；回滚只撤回本轮增量。
- 验证：真实临时 SQLite/DuckDB、QueryRuntime、ToolGateway、FastAPI 与合成订单/退款；目标测试、完整 fast/coverage、前端 TypeScript/生产构建和可行的本地浏览器检查。具体通过结果在交付时记录，不把此合同当成已运行证据。

## 12. 第一版验收记录（2026-10-10）

固定收入模板从项目详情的“数据与工具 → 指标与看板”打开。收入定义、三个指标、一个可选互斥维度及调查方法均为固定模板；用户通过实际字段映射和显式确认定义口径，不依赖模型推断或自由 SQL。方法重跑在一个新的 Runtime Run 内重新取数并重新判定假设，绑定原确认 revision，保留原调查/Evidence；历史 revision 的重跑不替换新口径的成功引用。

| 验收范围 | 实际证据 |
|---|---|
| AW-001 / AW-002 | 真实鉴权 HTTP 旅程、跨用户/项目返回 404、未确认口径不能运行 |
| AW-003 / AW-006 | 真实 SQL/聚合快照及 EvidencePack；浏览器从指定刷新发起调查，显示版本、窗口、数据声明截至和查询时间 |
| AW-004 / AW-005 | 空期间与零基线、等长/完整期间门禁、真实字段含空格仍安全取数；重复退款/坏日期/脏金额与保存失败拒绝发布、保留原成功引用 |
| AW-007 / AW-008 | 两种跨月退款归属、订单与退款差额、互斥渠道贡献对账；历史定义不可变；原因证据不足为 inconclusive |
| AW-009 / AW-010 | 方法保存/新窗口重跑/历史口径重跑，取消/超时的迟到结果不发布，SQLite 重开恢复 interrupted，普通 ask 与 Harness 开关行为兼容 |

- 自动化：`test_analytics_workspace.py` 32 项 + `test_investigation_runtime_executor_contract.py` 10 项，42 项验收用例均通过；最终完整 fast/coverage 各 276 passed，0 failed/skipped，综合 statement + branch 覆盖率 34.3%。离线真实数据库组件，模型 Provider 仅为受控替身，无互联网/生产库/模型调用。
- 前端：独立 `tsc --noEmit` 与 Next.js 生产构建通过；构建保留既有 TypeScript 5.0.2 推荐版本警告，未升级依赖。
- 浏览器：独立本地合成数据环境实际完成建板、口径确认、刷新、调查、保存方法、新期间重跑、从项目再次打开和恢复上次窗口。观察到当前净收入 80、基线 140、订单金额变化 -30、退款变化 +30、渠道贡献各 -30；活动/投放原因证据不足。浏览器无 error/warn，截图位于 `.test-results/analytics-workspace-v1-20261010.png`；临时服务已关闭。
- 未验收：真实业务映射/财务基准、MySQL/PostgreSQL 联调、桌面安装包、真实模型、生产、跨进程恢复、多来源和 A4 监控。SQLite 重开恢复测试不等同于全应用崩溃/备份恢复演练；用户声明的完整截至不证明真实入仓完整。

扩展模板/方法代码或存储版本后，须重新核对历史方法兼容与重跑语义。旧 Metric Registry/通用 Harness 的更广泛目标仍未自动接入此固定模板。
