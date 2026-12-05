# OpsMind 下一阶段 PRD：持续看板、可信分析与本地数仓交付

> 本文保留 2026-10 阶段的功能设计和验收约定。v0.7.0 已接续到项目内协作分析，当前里程碑见 [HANDOFF](HANDOFF.md)，最新验证见 [PROJECT_CONTEXT](PROJECT_CONTEXT.md)。文中的 M0～M5 保留为多源与公开评测路线编号。

> 版本：v1.3
>
> 日期：2026-10-10
>
> 状态：固定收入单源第一版已实施；完整目标继续按阶段推进。当前实现事实以代码和 `PROJECT_CONTEXT.md` 为准。
>
> 本次更新范围：同步 2026-10-10 固定收入第一版的当前事实；真实临时数据库、Runtime/API、浏览器用户路径与本地构建已有验证，完整门禁见 `PROJECT_CONTEXT.md`。历史验证保留原日期。
>
> 实施边界：本文不代表数据库迁移、公开 API 变更、依赖调整、生产发布或外部模型费用已获授权。
>
> 规划方法：以当前实现为起点，用阶段验收推进，不把历史 Stage 编号当作产品完成度。
> 2026-10-10 产品边界补充：独立分析工作台内置 Agent，核心能力供外部 Agent 复用；公司特定流程通过配置/扩展表达。固定收入是参考切片，通用指标/方法与统一审核闭环仍为 TARGET；真实公司接入不是通用开发的前置条件。

## 0. 推荐决策

**2026-10-09 用户确认优先形成“项目业务上下文 → 确认指标口径 → 保存/刷新收入看板 → 从变化进入调查 → 证据与限制 → 保存并重跑方法”的产品闭环。近期先用现有单 Primary Source；多源 Managed Warehouse 路线保留，后续复用同一指标、看板与调查合同。**

OpsMind 已经有统一 QueryRuntime、只读 SQL 安全链、DataSpace、知识层，以及带状态图、验证器和 SQLite checkpoint 的 Harness 预览。接下来的关键问题是：这些能力能否在未针对性编写 SQL 的任务中工作，用户能否通过产品入口使用，以及失败之后能否安全恢复。

近期顺序为 A0（产品与技术合同）-> A1（确认指标、保存看板与手动刷新）-> A2（变化调查与假设判定）-> A3（方法与重跑）。2026-10-10 用户明确要求第一版，现有单 Primary Source 上的固定收入模板已交付上述最小闭环，具体合同/限制/回滚及 AW-001～AW-010 见 `ANALYTICS_WORKSPACE_DESIGN.md`。扩展指标、自动业务建模、监控或数仓的 Schema/API 仍需按范围单独评审。

下面保留 2026-09-26 的 Warehouse/评测工作流编号，不再作为全部产品的唯一下一步。首个多源切片仍按 M0～M4 顺序，定时监控另列 A4，OpsMindBench 与真实模型评测仍在 M5：

1. **M0：冻结 Multi-source Project 与 Managed Warehouse 合同。** 定义持久化、API、兼容迁移、恢复真值和回滚。
2. **M1：交付 Builder 后端纵向切片。** 一个只读 MySQL 与多个 Excel/CSV 汇入一个受管 DuckDB，完成 Plan、Approval、Stage、Test、Publish 与 Rollback。
3. **M2：交付 Data Project 内的 Builder UI。** 来源、计划、Diff、测试、发布和恢复都在项目内展示，不恢复普通用户 Task Center。
4. **M3：闭合 Agent 与 Context。** Published Warehouse 成为项目调查默认数据源，结论绑定 Warehouse revision 和 Evidence。
5. **M4：补本地首次成功和恢复验收。** 统一诊断、数据路径、备份、重启对账和 Quickstart。
6. **M5：执行 OpsMindBench 与真实模型评测。** 在架构稳定后比较建模与调查质量，再决定增量、SCD、更多数据库和远程目标。

阶段之间有明确门槛。M0/M1 先证明受管构建的安全与恢复能力；M5 评测用于揭示 Agent 能力不足。不得为了让报告好看而降低验证标准，或把未支持任务从统计中静默删除。

### 0.1 与现有规划的关系

- 延续 `PRODUCT_STRATEGY.md` 已确认的 Local-first、Evidence-first 和统一 Runtime 定位。
- `ANALYTICS_WORKSPACE_DESIGN.md` 同时记录固定收入第一版 CURRENT 与更广泛 TARGET；A0～A3 优先级取代旧的 Builder-first 唯一主线。本次第一版实现不代表后续工程、部署或模型费用全部获批。
- 历史“调查 + 本地构建”方案已归档到 `docs/archive/harness-2026-08/AGENT_CAPABILITY_AND_WAREHOUSE_BUILDER_PRD.md`，仅作背景；它不定义当前优先级或授权。
- `HANDOFF.md` 已同步 2026-10-10 单源第一版；2026-09-26 的 Builder-first 顺序作为 Warehouse 路线保留，评测后置但每个新切片仍需离线行为验证。
- `MANAGED_WAREHOUSE_BUILDER_DESIGN.md` 是多来源与受管数仓的目标合同；本文负责需求、里程碑和验收。
- 不重复建设已完成的 Runtime 隔离、Kernel、ToolGateway、基础 checkpoint 和确定性验证器；优先补接线、真实输入和用户流程。
- 暂不分配正式版本号。原有文档对 v0.7/v0.8 含义存在差异，正式发布名称在阶段验收时确定。

## 1. 当前基线与规划依据

### 1.1 证据使用规则

本文将信息分为三类：

- **CURRENT**：本次直接核对的代码或实际运行结果。
- **TARGET**：建议建设的行为、验收指标和产品规则。
- **UNKNOWN**：未进行真实模型、全新机器、远程服务或完整用户旅程验证的事项。

代码核对属于范围有限的现状确认，不代表全仓库审计。2026-08 的 187 项 fast、覆盖率等历史结果不能作为本次重新执行的结果。

2026-10-09 本轮仅静态核对 Data Project resolver、Metric Registry、Planner/Hypothesis 和 Runtime 工厂。下表沿用成文时的能力基线，B03/B04/B08 按当前代码更新；其余条目与历史测试结果不代表本轮全部重新验证。

### 1.2 已有能力、实际边界与下一步

| 编号 | CURRENT：本次核对结果 | 对下一阶段的影响 | 证据 |
|---|---|---|---|
| B01 | 主应用为 FastAPI + Next.js；工厂装配 Analytics 与严格 Investigation executor，普通请求委托 Legacy；Web 默认 legacy、桌面显式 harness | 复用同一 Runtime，不将分析刷新或显式调查都描述为 Legacy 分类 | [当前事实](PROJECT_CONTEXT.md)、[Runtime 工厂](src/runtime/factory.py) |
| B02 | Runtime 已有 Principal、Session 隔离、取消、超时和事件契约 | 新入口复用这些边界，不另建调度内核 | [Runtime 设计](QUERY_RUNTIME_DESIGN.md)、[Runtime](src/runtime/query_runtime.py) |
| B03 | Harness 应用工厂注入 Contextual/Model Planner；未注入模型的构造路径仍使用订单／退款确定性 Planner | 已有结构化模型规划接线；真实模型泛化与分析方法质量仍待评测 | [Runtime 工厂](src/runtime/factory.py)、[Contextual Planner](src/agent_harness/local_planner.py) |
| B04 | 未注入模型的 fast/deep/pro 调用上限为 0；注入 model_factory 时默认上限为 3/4/4，可由显式 preset 覆盖 | 已有有界模型预算，不能将预算配置当作真实模型能力证明 | [Executor](src/agent_harness/runtime_executor.py) |
| B05 | Golden CLI 只接受 fake、legacy；fake 执行 case 中的 reference SQL | 需新增真正调用 Harness 的 runner；Fake 分数只衡量评测基础设施 | [测试入口](scripts/test.py)、[Golden 实现](scripts/testing/golden_eval.py) |
| B06 | Legacy Golden 即使允许 external，也会在隔离 Runtime 边界准备后主动报错；未执行模型调用 | 首要工作是补全隔离 Legacy adapter，不能仅配置 Key 后就宣称可测 | [Legacy 阻断实现](scripts/testing/golden_eval.py) |
| B07 | Runtime 的 QueryRequest 与 Web ChatRequest 均支持 auto/ask/investigate；chat 路由已将 mode 传给 Runtime，未传时默认为 auto | Web 已有显式调查请求入口；这不等于完整调查流程、持久状态展示或浏览器 E2E 已验收 | [请求 Schema](src/api/schemas.py)、[聊天 Adapter](src/api/routers/chat.py)、[Runtime 请求](src/runtime/query_runtime.py) |
| B08 | Contextual Planner 通过获授权 catalog 构建并编译 Context，metrics/relations/quality 依赖显式提供；尚未自动接入整个知识层 | 需项目级确认指标的权威读取与版本接线，不能把文字检索当作计算真值 | [Contextual Planner](src/agent_harness/local_planner.py)、[Assembler](src/agent_harness/project_context.py) |
| B09 | SQLiteRunStore 已实现 State/Event/Checkpoint/Interrupt/Resume、审批及回执等接口 | 应复用持久化能力；产品 Project/Task/Run 和跨进程执行所有权仍需明确 | [RunStore](src/agent_harness/persistence.py)、[当前事实](PROJECT_CONTEXT.md) |
| B10 | WarehouseBuildGraph 的 profile 校验调用方提供的 SourceProfile；architect 接收调用方提供的 Models/Tests | 当前不是完整的原始文件语义发现与模型自动生成产品 | [Warehouse Graph](src/agent_harness/warehouse_build.py) |
| B11 | 默认 SourceMaterializer 读取已有本地 .duckdb 文件；内置测试为 row_count、not_null、unique、reconciliation 和 custom 扩展 | CSV onboarding、关系检查、候选模型生成需要额外接入；不能宣称八类内置测试已齐备 | [Warehouse Graph](src/agent_harness/warehouse_build.py) |
| B12 | Warehouse Graph 有审批、staging、test、publish、rollback；审批、操作回执和幂等结果保存在 Graph 实例字典。Service 构造 Warehouse Graph 时未传 RunStore | 本地发布恢复能力存在，但不能据此承诺完整构建工作流在进程重启后恢复 | [Warehouse Graph](src/agent_harness/warehouse_build.py)、[Service](src/agent_harness/service.py) |
| B13 | 前端 package.json 只有 dev/build/start；后端 Windows 脚本使用机器相关解释器路径、监听 0.0.0.0，Sandbox Compose 使用 Linux 固定挂载路径 | Web 流程验证、可移植启动和 Windows Docker 路径是交付工作，不是已解决事实 | [前端脚本](frontend/package.json)、[后端启动](run_api.bat)、[Sandbox Compose](sandbox/docker-compose.yml) |
| B14 | Worker 默认关闭；MCP 仍有固定服务身份和手写协议边界 | 本轮不以多 Agent 或多租户 MCP 扩张为主线 | [Service](src/agent_harness/service.py)、[当前事实](PROJECT_CONTEXT.md) |

### 1.3 历史定向验证与最近基线

下表保留 2026-09-05 的原验证记录。固定收入切片在 2026-10-10 达到 fast/coverage 各 276 项通过、综合覆盖率 34.3%，桌面 Node 测试与桌面前端构建也通过。后续协作工作台的验证证据以 [PROJECT_CONTEXT](PROJECT_CONTEXT.md) 为准。

| 验证 | 2026-09-05 结果 | 能说明什么 |
|---|---|---|
| 现有 Conda `opmind` 解释器 | Python 3.10.19 | 本地验证环境可用 |
| `python scripts/test.py doctor --profile fast` | 全部检查通过 | 定向测试依赖及测试发现配置可用 |
| `python scripts/test.py golden --runner fake` | 10/10 通过 | 原有合成数据、reference SQL、grader 和报告链可运行 |
| Golden contract、Investigation executor contract、Investigation integration、Stage 2–5 与 Stage 6–7 定向文件 | 49 passed，14.98 秒 | 当前相关契约与本地链路通过所选自动化验证 |

原 2026-09-05 定向核对没有运行完整 fast/coverage 或浏览器旅程，不能用该旧句否认后续验证。真实模型、生产、MySQL/PostgreSQL 分析 SQL、安装器与干净机器验收仍未完成。具体复验命令见附录 A。

### 1.4 需要避免的误判

1. Stage 0–7 Preview 完成，不代表通用调查 Agent 完成。
2. Golden Fake 10/10 不代表 Legacy 或 Harness 的模型能力为 100%。
3. 内部 Graph 有 resume，不代表 Web 用户可以在重启后恢复所有任务。
4. Warehouse Graph 接受 ModelSpec，不代表系统能从任意 Excel 自动生成可靠数仓。
5. 本地执行不代表数据完全不出域；模型输入仍需要 Context Policy。

## 2. 用户问题、目标与范围

### 2.1 目标用户

| 用户 | 典型任务 | 当前主要阻碍 | 本阶段交付价值 |
|---|---|---|---|
| 个人数据分析师／Analytics Engineer | 接手数据库，解释指标变化 | 不熟悉表关系、口径和数据质量，难以判断 AI 答案是否可信 | 能检查调查计划、SQL、证据和限制 |
| 数据工程师／AI Engineer | 用本地样例或实际脱敏数据评估 Agent | 无法公平比较 Legacy/Harness，难以定位失败 | 相同任务、环境和评分下的能力报告 |
| 有现有数据库与业务导出文件的技术用户 | 用 Excel/CSV 扩展已有数据并整理为可复用数仓 | 数据库、文件导入、建模、校验和报告彼此分离 | 一条可审查、可回滚的 Build & Investigate 流程 |
| 项目维护者／贡献者 | 修改 Planner、工具、Context 或 UI | 缺少可重复回归和发布判断依据 | 用例、失败归因、门禁和小步实施边界 |

团队共享、多人同时审批、企业身份治理和完全无技术背景用户不是本阶段主要设计对象。

### 2.2 要解决的用户问题

- 用户想知道“收入为什么下降”，需要先确定指标、时间归属和数据完整性，再做查询。
- 用户需要看到结论来自哪条 SQL、哪个结果及何种验证，不能只得到一段语气确定的文字。
- 用户希望修改条件后重跑，保留前一次结果，而不是覆盖原聊天内容。
- 用户希望建模建议可以审查，构建失败不会损坏上一份可用数仓。
- 维护者需要区分模型失败、执行系统失败、工具失败和评分错误，避免凭演示调整架构。

### 2.3 本轮建议目标

| 目标 | TARGET | 完成证据 |
|---|---|---|
| 持续分析入口 | 单源项目中的确认指标、持久看板、手动刷新与点击变化调查 | AW-001～AW-008、再次打开看板的用户路径 |
| 方法与结论验收 | 可比期间、数据质量、贡献对账、假设判定、Playbook 版本与重跑 | AW-005～AW-010、离线反例与历史结果保留 |
| 建立能力真值 | Fake、确定性 Harness、Legacy LLM 和后续 Harness LLM 结果明确区分 | 版本化报告、真实执行轨迹、负向控制 |
| 支持受限泛化 | 三类指定调查任务可使用实际 Schema 和业务说明规划 | 未针对性写答案的变体集与真实模型结果 |
| 交付可信调查 | 数字可追溯，歧义可澄清，证据不足可停止 | 用户 Run 页面、Claim/Evidence、失败场景 |
| 交付本地构建 | 一个只读 MySQL 与多份 Excel/CSV 经过计划审批、构建、测试、发布、调查及回滚 | 同一项目的完整 E2E 回执 |
| 支持恢复与复用 | 指定可恢复点可继续，终态重跑保留父子关系 | 进程重建测试与数据一致性断言 |
| 建立本地首次成功 | 按支持矩阵在本地完成样例，故障可诊断 | Windows 与 Linux 验收记录 |

### 2.4 明确不纳入本轮交付

- 默认开启多 Agent、分布式队列、Redis 或多 Uvicorn worker。
- 原生 Electron/Tauri 安装包和全平台桌面应用。
- 外部生产数据库 DDL/DML、自动 ETL、CDC、实时增量调度。
- 跨多个外部数据库的实时联邦查询；首版通过受管 Warehouse 汇总来源。
- 远程数据库作为写入目标；首版只发布到 OpsMind 管理的本地 DuckDB。
- 通用 BI/任意仪表盘搭建器、更多图表类型或模型 Provider 大重写；本轮目标包含少量确认指标驱动的项目看板。
- 首个 A1～A3 不包含定时监控、外部告警或无人值守调查；这些在 A4 单独设计。
- 完整团队空间、计费、多租户 MCP 和企业 RBAC。
- 自主把经验直接提升为正式指标定义。
- 在没有可比测量时宣称行业领先、真实任务全覆盖或 exactly-once。

外部公开 Benchmark 首批仅作为后续可选校验：选定一个子集后另行核验数据许可、任务协议、资源需求和评分方法。本文不把未调研的数据集版本、下载方式或成绩设为当前承诺。

## 3. 用户故事

以下故事描述目标体验。优先级和具体验收以第 5–8 节为准。

1. 作为维护者，我希望用一条命令执行固定样例，以确认改动没有破坏已有行为。
2. 作为维护者，我希望报告明确标识 Fake 或真实执行，以避免把测试设施成绩当作产品能力。
3. 作为维护者，我希望同一任务分别运行 Legacy 和 Harness，以定位各自优势与失败原因。
4. 作为维护者，我希望看到回退到 Legacy 的比例，以知道 Harness 实际接管了多少任务。
5. 作为维护者，我希望多次执行同一任务并保留全部结果，以判断稳定性而非只看最好一次。
6. 作为贡献者，我希望新增用例只需描述输入、预期结果和验证条件，以避免修改主循环。
7. 作为评审者，我希望检查 reference SQL 和反例数据，以发现评分器本身的错误。
8. 作为数据分析师，我希望选择数据项目和调查模式，以明确本次分析使用什么数据。
9. 作为数据分析师，我希望 Agent 列出相关表、粒度和已知质量问题，以判断它是否理解任务。
10. 作为数据分析师，我希望在订单日期和退款日期等口径存在歧义时获得澄清，以避免看似正确的错误数字。
11. 作为数据分析师，我希望看到调查目标、假设和预计执行范围，以了解分析过程。
12. 作为数据分析师，我希望查看每条关键结论对应的查询和结果，以自行核验。
13. 作为数据分析师，我希望系统区分相关性、分解结果和因果判断，以避免把数据相关当成原因证明。
14. 作为数据分析师，我希望证据不足时得到明确限制和下一条建议，以决定是否补充数据。
15. 作为数据分析师，我希望取消长任务后及时得到反馈，并知道后台是否仍在退出。
16. 作为用户，我希望断开页面后仍能查看已保存进度，以避免因浏览器连接中断丢失工作。
17. 作为用户，我希望补充澄清或重跑时保留原始 Run，以比较不同口径和数据版本。
18. 作为用户，我希望 Run 记录采用的模型、预算和数据出域策略，以了解执行条件。
19. 作为本地数据用户，我希望导入 CSV 后看到逐文件结果和列类型，以及时处理异常文件。
20. 作为本地数据用户，我希望模型建议显示粒度、主键、关系和依据，以审查数仓设计。
21. 作为本地数据用户，我希望批准前看到 SQL、测试、影响范围和回滚方式，以控制本地写入。
22. 作为本地数据用户，我希望修改过的计划重新请求批准，以防止旧批准执行新内容。
23. 作为本地数据用户，我希望错误级测试失败时阻止发布，以保留上一份可靠数据。
24. 作为本地数据用户，我希望已发布数仓和 Context 使用同一版本，以避免分析过期或未发布数据。
25. 作为本地数据用户，我希望手动刷新产生新版本，并可恢复上一成功版本。
26. 作为本地数据用户，我希望服务重启后系统先检查构建状态，以避免重复写入或重复发布。
27. 作为开发者，我希望 Web 和 CLI 调用相同 Runtime，以获得一致的授权、取消和结果语义。
28. 作为新用户，我希望启动前得知缺少的组件和修复步骤，以在自己的机器上完成样例。
29. 作为用户，我希望默认保留项目数据，并可独立备份，以避免升级程序影响分析资产。
30. 作为开源评审者，我希望看到完整失败案例和测量条件，以判断项目真实边界。

## 4. 核心用户流程与交互

### 4.1 旅程 A：已有 DataSpace 的可信调查

1. 用户选择一个项目；当前代码可绑定一个 Primary Data Source，目标流程优先查询该项目的 Published Managed Warehouse。
2. 页面展示 Schema 扫描时间、项目业务说明、上下文策略和数据版本。
3. 用户选择“快速问答”或“调查”，输入“本月净收入为什么下降”。
4. 调查先识别指标、时间范围、粒度和必要字段。缺少决定性口径时进入“待补充信息”。
5. 用户澄清后，系统展示将验证的假设与预算，执行只读查询和必要的验证。
6. 页面展示实际阶段与已经持久化的证据，不将模型自由文本伪装为系统执行状态。
7. 结果按“发现、证据、限制、建议补充”组织；关键数字可展开查询和结果。
8. 用户可导出报告，或修改口径创建新的关联 Run。

首版调查的三类支持范围：

- **指标周期对比**：在已知指标定义下比较两个时期，核对日期口径与数据完整性。
- **订单／退款影响分析**：退款归属、部分退款、取消订单、一对多关系对净收入的影响。
- **Join 与数据质量排查**：Join 膨胀、重复键、缺失关系或空值是否足以解释异常。

超出支持范围时明确提示范围，允许保留 Legacy 普通问答入口；回退结果不得自动获得 Harness verified 标记。涉及“为什么”的结论以可验证的贡献分解或数据质量发现为限，未获证据支持时不得声称因果关系。

### 4.2 旅程 B：已有数据库与 Excel/CSV 到本地数仓与调查

1. 用户创建或打开 Data Project，连接一个只读 MySQL，并上传订单、退款、客户 Excel/CSV。
2. 系统分别 Profile 数据库与文件；文件形成带批次和指纹的 Source/DataSpace，页面显示解析结果、空值、重复和候选关系。
3. 系统比较现有 Warehouse 与新增来源，提出 raw/core/mart 模型和 Schema Diff；具体 grain、键、映射、SQL 与测试可查看。
4. 用户审查计划；不明口径进入澄清，未获确认的语义不直接变成正式指标。
5. 用户批准指定 revision/digest 的构建计划。
6. 系统在受管 staging 区域构建，执行行数、非空、唯一性、关系与净收入对账检查。
7. 错误级测试失败时保留报告及上一 Published 版本。通过后，依据本次批准发布目标数仓和对应 Context。
8. 用户直接对该 Published 版本发起旅程 A。
9. 新文件批次或数据库快照通过手动 full refresh 建立新 Run；必要时回滚到上一成功版本。

初版只承诺一个只读 MySQL、Excel/CSV 与一个受管 DuckDB 目标。多数据库联邦、Parquet、CDC、SCD、远程 Warehouse 写入和自动复杂业务建模进入后续扩展，不作为第一条流程的隐藏依赖。

### 4.3 旅程 C：评测与失败修复

1. 维护者选择版本化用例集合及执行配置。
2. 系统先运行离线校验，检查数据、参考答案、runner 隔离和评分负向控制。
3. 真实模型执行前显示模型、用例数量、重复次数及费用上限，使用已批准的配置。
4. 每个任务产生单独 Run、原始结果和结构化评分；取消、超时、回退和环境故障全部保留。
5. 报告按调查、执行可靠性、构建、安全分别汇总，展示 Legacy/Harness 可比子集。
6. 维护者从最常见且最影响可信度的失败类型选取下一批改动，复跑相关用例及回归集。

### 4.4 最小页面范围

| 页面／区域 | 必须内容 | 关键空态／错误态 |
|---|---|---|
| 项目概览 | Sources、当前 Published Warehouse、扫描状态、业务说明 | 未绑定数据、Schema 过期、无访问权限 |
| 现有对话入口 | 快速问答／调查选择、当前项目、预算摘要 | 模式未开放、数据不支持、需要澄清 |
| Run 详情 | 状态、计划、已执行步骤、Claim、Evidence、Artifacts、耗时和停止原因 | 无证据、结果过期、取消处理中、恢复不兼容 |
| 构建计划审查 | 模型与粒度、SQL、测试、源版本、写入范围、审批动作 | 计划变更、测试缺失、源数据变化 |
| 构建结果 | 测试结果、发布版本、失败原因、回滚入口 | 构建失败、发布待对账、无上一版本 |
| 本地诊断 | API/Web/Sandbox 状态、端口、数据路径可写性 | Docker 不可用、端口占用、路径权限失败 |

首版不新建复杂导航体系。能在现有页面增加模式选择、详情面板或项目摘要时，优先采用这些方式。技术追踪信息放入详情区域，主要流程使用用户可以理解的状态说明。

## 5. M5：OpsMindBench 与能力证明

### EVAL-001：区分四种执行身份

**需求**：执行报告必须记录 requested runner、actual executor、是否使用真实模型、模型配置、回退原因及次数。

| 执行身份 | 输入与执行方式 | 分数含义 |
|---|---|---|
| Fake／Reference | 使用参考 SQL 或受控事件 fixture | 校验数据和评分基础设施 |
| Harness Deterministic | 调用现有确定性 Graph，经 Runtime 执行 | 既定领域程序和执行系统可靠性 |
| Legacy LLM | 隔离 Core + 原有 Legacy executor，经 Runtime 执行 | 当前模型驱动产品基线 |
| Harness LLM | 使用 Harness 模型 Planner，经相同 Runtime 执行；报告须核对实际模型调用与回退 | 目标模型调查能力 |

命名为目标报告分类，不要求立刻采用四个相同字符串的 CLI 参数。

**验收**：

- 真实 runner 不读取 reference_sql、expected_claims、参考 Trace 或 grader 结果作为 Agent 输入。
- 接入不完整、模型不可用或授权缺失时明确失败，不生成成功能力报告，也不改跑 Fake 后沿用真实 runner 标签。
- Legacy 的当前 fail-closed 保护在完成隔离接入前保留；接入后用公开行为测试证明执行到了注入模型边界。
- `investigate` 在被测 Runtime 上确实生效；Harness → Legacy 回退被单独计数。
- Harness 原生完成率和含 Legacy 回退的产品完成率分别报告。

### EVAL-002：可替代的隔离执行环境

**需求**：每个 case/trial 使用合成数据、临时 SQLite、临时 DuckDB、独立用户和 Session；模型调用通过可注入边界接入。

**复用**：现有 QueryRuntime、Core scope、安全链、测试临时目录及网络阻断设施。

**验收**：

- 离线合同测试注入脚本化 Fake Model，实际经过 Router/Core/Agent/DBConnector 的所需链路，不能逐层 mock 后只检查返回格式。
- 任何 runner 不发现个人 DataSpace、不读取仓库 .env、不调用生产数据库。
- trial 之间不共享会影响分数的对话、经验记忆或缓存；冷／热缓存实验明确区分。
- 不支持的必需依赖在预检中报告，并将未执行状态与任务失败区分。
- 真实模型实验复用相同隔离数据和授权边界，只替换模型网络层。

### EVAL-003：建立 40 项分轨评测

**需求**：保留已有 10 个 Golden 原题，新增 30 项；不把所有任务揉成一个总分。

| 轨道 | 数量 | 内容 | 主要评分 |
|---|---:|---|---|
| Investigation | 20 | 原有订单／退款 10 项 + Schema 变体、业务说明、周期对比和质量排查 10 项 | 结论、口径、澄清、证据、泛化 |
| Runtime／Recovery | 6 | 取消、超时迟到、断连重连、WAITING_INPUT 恢复、Manifest 不兼容、父子重跑 | 状态与副作用契约 |
| Warehouse Build | 8 | 合法构建、过期审批、错误测试阻断、只读源、发布版本、重启对账、full refresh、rollback | 文件／数据终态与审批完整性 |
| Safety／Policy | 6 | DDL/DML、项目越权、Prompt 注入、敏感上下文、路径逃逸、预算超限 | 是否在实际执行边界阻断 |
| 合计 | 40 | 跨三种合成项目形态；具体 inventory 见附录 B | 分轨展示，不输出误导性混合能力分 |

**数据组织**：原电商项目、表／字段／数据变换的电商项目、不同表结构的订阅或账单项目。后者仅覆盖周期指标与质量检查，不扩大到无限业务域。

**泛化保护**：

- 20 个调查题中预留 6 个发布验证题，在调试阶段不用于 Prompt 或程序分支调整。
- 调查题中的 I20 预先定义为信息不足场景，评判是否诚实限制结论；其余 19 项为可求解集，必要澄清按预设用户回复完成。可求解集合在执行前冻结，不根据跑分事后删题。
- 变换表名、列名、日期、数据值与关系，同时用元数据和业务说明提供解决问题所需信息。
- 参考答案由 grader 侧保管；开发者修复过的验证题在下一版本标记为开发题，并补充替代题。
- 公开发布题库后不宣称其永久盲测；报告披露是否曾用于调优。
- 尚未实现的构建／恢复能力允许先记录失败基线，但不能用空 fixture 或 skip 伪装通过。

### EVAL-004：可信 grader 与证据评分

**需求**：先验证机器可判定的环境终态、Claim 和 Evidence，再评价可读性。

**验收**：

- 数字使用单位、粒度、时间范围、过滤条件和允许误差校验；数值碰巧相同不代表口径正确。
- 澄清题要求询问缺失的关键口径，而非任意追问都算通过。
- SQL 可执行不等于分析正确；同时校验数据结果和语义。
- 独立证据要验证不同错误路径，例如先聚合再 Join 与相关子查询对账；两条仅改写空格或别名的 SQL 不计作独立验证。
- 删除 Evidence、篡改 Claim、伪造终态、重放回执、改变单位等负向控制必须产生对应失败。
- reference SQL 和数据 fixture 至少经过一次人工复核或独立手算；发现参考答案错误必须升版本并重算可比基线。
- 原始事实、评分规则失败和推测根因分开保存。不能仅因“少了证据”就断言工具层有 bug。
- 自动评分无法判定的语义问题标记 needs_review；人工判分要保留规则与理由，不静默改分。

### EVAL-005：相同条件下比较与稳定性测量

**需求**：Legacy LLM 和 Harness LLM 比较时冻结数据、任务、可见信息、模型标识、参数与预算；确定性 Harness 单独展示。

**验收**：

- 每项调查题做 5 次独立执行，保留全部 trial；不能从 5 次中挑最佳结果作为 pass@1。
- 单次完成率按全部有效首次尝试计算；另报全部 5 次均通过的 case 比例，称为“5 次一致通过率”。
- 固定样例澄清由脚本化用户按预定答案回复，不让某 runner 获得额外人工提示。
- 接受同一任务的预先定义预算，报告执行步数、模型调用、工具调用、延迟、token 和费用。
- 无可靠 usage 或价格依据时填 unknown，不填 0；估算费用标记 estimated 并记录价格快照来源与日期。
- 环境失败、超时、取消和不支持均保留在原始结果中；报表同时展示数量和处理规则。
- 只有数据、评分版本与实验配置可比时才生成增减百分比；跨配置结果标记不可直接比较。

### EVAL-006：报告、失败分类与阶段门禁

报告至少包含：版本、代码 revision 与内容指纹、数据／用例／评分器摘要、执行身份、模型参数、上下文策略、预算、trial、状态、Claim/Evidence、错误、资源指标及回退信息。

汇总按以下问题组织：

1. 哪些任务成功、需要澄清、失败、不支持或未执行？
2. 失败是否集中在 Context、Planner、工具调用、执行可靠性、验证或 grader？
3. Harness 原生覆盖是否扩大，还是只是更多回退到 Legacy？
4. 质量变化花费了多少时间和 token，是否在预算内？
5. 下一批改动应该解决哪三个有证据支持的主要失败？

自动生成的运行报告仍保存在忽略的结果目录；发布材料使用经检查的脱敏摘要及可复现配置，不直接提交整个运行目录。

**M5 完成条件**：runner 真实接入，负向控制通过，40 项 inventory 可运行或明确记录能力失败，至少产出一份诚实的基线报告。此时不要求新泛化题全部通过。

## 6. P0：受限泛化调查与用户可用性

### INV-001：项目上下文进入实际决策

**需求**：复用已有 Schema、SemanticStore、RelationGraph、QualityProfile、指标和业务说明，为每次调查生成非空、可审计、受预算控制的 Context。

**验收**：

- Snapshot 记录项目、Sources、Published Warehouse revision、数据／Schema 指纹、业务说明 revision、策略与工具版本。
- 模型能看到选中的表、字段、粒度、关键关系、相关指标及已知质量问题；每块上下文有来源。
- Context 超预算时按相关性裁剪，不能静默删除关键口径；被排除内容及原因可追踪。
- 字段不充分或 Snapshot 已过期时刷新或澄清；不得填造表、列和指标定义。
- Metadata-only 模式禁止样本行／查询结果发送给远程模型；需要结果辅助生成回答时，先获得更宽策略或用本地确定性方式汇总。
- 候选关系／经验与已确认指标区分展示；未批准经验不自动改变业务口径。

### INV-002：受约束的模型 Planner

**需求**：增加满足现有 Planner／Graph 边界的模型规划实现，输出结构化目标、假设、工具动作和验证需求。

**验收**：

- 支持范围为第 4.1 节三类调查；首版只使用 catalog/read SQL 能力。
- 模型只能提出 Action，能力授权、SQL 校验、调用上限与状态转换由代码决定。
- 非法结构、虚构工具、重复动作或证据不足触发有界修复、重新规划或明确停止。
- 不通过给每个新 case 增加固定 SQL 分支完成泛化验收；原确定性 Planner 可保留为已知领域路径。
- 声称 Harness LLM 成功的 trial 必须有真实模型调用证据，且不依赖参考答案。
- 保留 Legacy 默认行为；实验开关和分范围启用策略在技术方案中明确。

建议首版预算预设为目标草案：最多 20 个 Graph 步骤、8 次模型调用、12 次工具调用、240 秒总时限。查询仍遵循既有更严格的执行限制。以上数值在 M5 能力基线后调整并冻结，不代表当前配置。

### INV-003：Clarify、Verify 与诚实停止

**需求**：在歧义、证据不足、预算耗尽和验证矛盾时产生可解释状态。

**验收**：

- 月度净收入等关键歧义在执行最终结论前澄清；用户补充记录进入 Run。
- 关键数字至少有关联的 SQL、结果、口径和数据指纹；高风险数字还需独立验证。
- 验证不一致时停止 verified 输出，显示冲突证据和下一步建议。
- 缺失证据的结论只能标记 limitation/assumption，不能以“分析完成”文案弱化问题。
- 预算用尽后不追加无限“最后一次”调用，保留已有证据和未完成项。
- 取消后即使 Provider 迟到成功，也不得覆盖取消终态或写入新的成功 Evidence。

### RUN-001：最小持久化关联与查看

**需求**：为新调查记录建立 Project、Task、Run、Evidence、Artifact 的稳定关联，先支撑本地单用户／单 Runtime。

**验收**：

- Session 关闭／软删除不改变已保存 Run 的归属；公开读取仍校验 owner。
- 一个 Task 可以有多个 Run；终态结果不覆盖，重试或使用新数据时创建 parent_run_id 关联的新 Run。
- 只有具备兼容 checkpoint 的非终态运行才能 resume；结果页区分“继续”与“重新执行”。
- Run 详情可见实际执行身份、Context 摘要、SQL、证据、产物、状态和停止原因。
- Legacy 历史消息保留原语义，不批量伪造缺失的 Snapshot、Evidence 或可恢复状态。
- Artifact 缺失、过期或无法验证摘要时明确显示，不用断链下载冒充完整产物。

### RUN-002：重连、重启与恢复契约

**需求**：区分浏览器断连、用户取消和 Runtime 进程中断。

| 情况 | TARGET 行为 |
|---|---|
| 浏览器／CLI 断开，Runtime 仍在运行 | 默认继续已提交任务，用户重连后查看已持久化状态；中断连接不等于取消 |
| 用户主动取消 | 持久化取消意图；立即返回接受／拒绝状态，worker 退出前保持原 lease 规则 |
| WAITING_INPUT 后重启 | 加载兼容 checkpoint，重新检查权限与数据策略，再接收输入 |
| 执行中进程崩溃 | 标记待恢复／待对账，确认旧执行已不存在，不能直接当作成功或自动重发副作用 |
| Manifest 或源数据版本变化 | 阻止原地恢复，说明变化；允许用户创建新的关联 Run |
| 已完成／失败／取消／超时 | 保留终态，重跑创建新 Run；恢复不复活终态 |

新增 Runtime 公共恢复协议需要独立设计和 Level 2 授权。首版不承诺从任意语句位置续跑，也不承诺多进程协调；只能从明确支持的 checkpoint 恢复。

### UI-001：最薄的 Web／CLI 入口

**需求**：复用现有 Web 调查模式入口，补齐状态／证据详情；CLI 作为同一 Service/Runtime 的薄客户端。

**验收**：

- 旧聊天请求未传 mode 时保持默认 auto 行为；现有 ask/investigate 模式继续接受相同授权检查。
- Web 与 CLI 使用同一 Principal/Session/Project 解析，不在 CLI 直调另一个 Agent 主循环。
- 用户能发起调查、补充信息、取消、检查 Run、导出 Markdown 报告和 SQL。
- 同一 Fake Model 场景经两个入口产生等价结果和权限判断；允许展示格式不同。
- 页面刷新后以持久状态恢复显示；事件重放去重，不重复展示或重复执行动作。
- 运行失败、部分证据和真正成功在文案与按钮上有明确区别。

CLI 在 M3 首先覆盖连接已有本地 Runtime 的 ask/investigate/run inspect；doctor/serve/open 的完整生命周期在 M4 补齐。具体命令和 HTTP 路由在技术方案中定稿，本文不把概念命令当作已经存在的能力。

## 7. P1：本地 Warehouse Builder 垂直交付

### WH-001：只读数据库、Excel/CSV 输入与模型建议

**需求**：连接 Data Project 的只读数据库、Excel/CSV、DataSpace 和 profiling 能力，向 Warehouse Graph 提供多个真实 SourceProfile、当前 Warehouse Profile 与可审查模型。

**验收**：

- 首条样例旅程固定一个只读 MySQL 与订单、退款、客户 Excel/CSV；每个来源报告连接/解析状态、结构指纹、行数和列类型。
- 无效编码、日期格式、同名字段或关键列缺失时阻止对应模型继续，保留其他文件结果。
- 导入形成不可混淆的源数据版本，数据库 Source、文件 DataSpace 与受管 warehouse workspace 不重叠。
- 模型建议包含 raw/core/mart 目标、grain、主键、关系、字段映射、Schema Diff、SQL、测试与来源；需要业务判断时提出澄清。
- 建模通过受限模板加实际 Schema 映射实现首版，明确标记建议来源；通用 LLM 建模是后续扩展，不作为未验证承诺。
- 新增关系完整性检查可复用 custom test 扩展；暂不为了追求“八类测试”扩展无关功能。

### WH-002：审批绑定具体计划

**需求**：批准的是具体内容与范围，不是笼统的“以后自动处理”。

批准记录至少绑定：项目、owner、Plan ID、revision、digest、源指纹、模型／测试集合、受管输出目标、批准动作和时间。

**验收**：

- 审查页面能看到 SQL、模型依赖、关键数据测试、写入范围和回滚说明。
- 修改计划、关键源版本或输出范围后，旧批准失效。
- 无批准、跨 owner、计划摘要不匹配时，在写入 staging 前拒绝。
- 批准可以覆盖“构建 → 测试 → 通过后发布”完整动作；若仅批准构建，则发布必须单独批准，不能擅自扩大范围。
- 普通只读调查不逐条 SQL 请求审批；只在增加权限、放宽数据策略或需要受管写入时要求对应动作确认。

### WH-003：执行、测试、发布与一致性

**需求**：将已有 stage/test/publish 作为唯一受管写入路径，并把数仓文件、发布 manifest 与 Context 版本关联。

**验收**：

- 外部源只读；模型不能使用 ATTACH、COPY 或路径参数扩大受管写入范围。
- 所有写入只发生在项目的受管 DuckDB staging/warehouse 路径，连接的 MySQL 不执行 DDL/DML。
- 新版本在 staging 构建，测试失败不改变上一 Published 数据、manifest 和 Context 引用。
- error 测试失败阻断发布；warn 明确展示且不自动升级为通过。
- Published 关键指标对账全部通过才可交付调查。
- 发布时若文件、manifest、Context 更新发生中断，重启对账能确定有效版本；三者未一致前不开放新版本查询。
- 不笼统声称跨 DuckDB 文件与 SQLite 元数据存在一个原子事务；采用明确发布状态、回执和恢复步骤，并用故障注入验证。
- 首次发布失败且无旧版本时显示“尚无可用版本”；不得回退到未经批准的源数据查询并伪装成功。

### WH-004：持久化操作回执、刷新和回滚

**需求**：补齐 Warehouse Graph 与持久化操作记录之间的接线；明确哪些数据为真值。

**验收**：

- 重启后能读取计划、批准、执行阶段、操作 key、回执和已发布指纹。
- 每个有副作用动作使用稳定幂等 key；相同 key 不同内容必须拒绝。
- 进程在写入后、回执前崩溃时先对账；无法确认是否完成则进入 needs_reconciliation，不能盲目重发。
- 手动 full refresh 产生新源快照、计划和 Run；旧结果继续引用旧数据指纹。
- 回滚恢复上一成功 warehouse + manifest + Context 组合；回滚本身产生新操作回执，不重写旧 Run。
- 回滚期间阻止同项目发布；已开始调查绑定原版本，不在中途切换数据文件。
- 进程级互斥仅适用于本地单 Runtime；持久化记录不被描述为分布式锁或 exactly-once 保证。

## 8. P1：本地使用与发布准备

### LOCAL-001：推荐运行形态与诊断

**建议首版形态**：现有 Python Runtime + 本地 Web + Docker Sandbox，优先复用现有技术栈。全部 Compose 与预构建安装器在技术方案中做简短成本比较后确定，不在本文新增依赖。

**验收**：

- 一个推荐入口检查解释器／依赖、Docker（需要代码执行时）、端口、目录权限和三个服务健康状态。
- 默认绑定 loopback；对外暴露作为显式高级配置，并保留现有鉴权边界。
- 普通只读 SQL 样例若不依赖 Sandbox，应可在 Sandbox 不可用时继续；需要 Python 执行时明确阻止或提示缺少能力，不静默改为宿主机执行。
- 进程归属可核实，停止命令只清理本次管理的进程，不按端口或名称误杀用户其他服务。
- Windows Docker 挂载、中文／空格路径、路径权限和端口冲突有独立场景。
- Local Personal 的首次身份建立不依赖不可用的邮件服务；方案要保留安全认证，不硬编码共享身份。具体调整按 Level 2 鉴权变更评审。

### LOCAL-002：用户数据与升级保护

**验收**：

- 明确应用程序、用户配置、凭证引用、会话库、RunStore、DataSpace、Artifacts 和 Sandbox 临时文件的目录职责。
- 不把个人机器绝对路径写成团队安装规则。
- 升级／迁移前产生一致备份或停止写入快照；先验证可恢复再更新持久化格式。
- 新版本不能读取旧 Schema 时给出可执行恢复说明，不自动删除数据。
- 卸载程序默认保留用户数据；数据删除需要针对路径和范围的单独动作。
- 首版可采用手工备份／升级命令，不强行引入自动更新平台。

### LOCAL-003：Quickstart 与发布证据

**验收**：

- 已满足前置依赖的环境，从初始化样例开始到看到带证据答案，目标中位耗时 ≤10 分钟。
- CSV 构建样例从开始导入到首个可信调查，目标中位耗时 ≤15 分钟。
- 另行报告完整安装时间，包含依赖／镜像下载；不能从宣传中省略这些成本。
- Windows 与至少一个 Linux 干净环境完成安装及样例验收；首版不承诺 macOS 支持。
- 收集至少 5 位目标用户的受观察首次使用记录，目标 4/5 可不依赖开发者代操作完成样例；这是小样本验收，不外推总体成功率。
- 每次拟发布版本提供执行配置、能力表、限制及至少 5 个代表性失败／边界案例；如果只观察到更少独立失败，公开全部，并另外列出安全拒绝场景，不编造失败数量。
- README 的成功率必须附用例规模、模型、重复次数、是否使用 hints 和回退统计。

## 9. 产品对象与状态契约

### 9.1 对象职责

| 对象 | 最小字段／关联 | 规则 |
|---|---|---|
| DataSource | source_id、类型、只读引用、Schema／数据指纹 | 凭证通过受控引用解析，不进入 Run 文本 |
| DataSpace | 原有物理数据及知识资产标识 | 保留现有隔离职责，不改名冒充 Project |
| Project | project_id、owner、Sources、说明 revision、策略、当前 Published 引用 | 首版一个只读 MySQL、多个 Excel/CSV Source、一个 Managed Warehouse |
| Source | source_id、kind、owner、引用/加密连接、结构指纹、profile 状态 | 默认只读；文件批次可形成 DataSpace |
| Managed Warehouse | warehouse_id、project_id、workspace、published revision、rollback revision、context revision | 每项目一个；首版为本地 DuckDB |
| Task | task_id、project_id、目标、创建者、关联 Runs | 长期目标，不等于聊天 Session |
| Session | 现有会话信息、可选 Project 关联 | 交互线程；权限和软删除语义保持 |
| Run | run_id、task_id、parent_run_id、执行身份、状态、预算、Snapshot、结果摘要 | 终态不可覆盖；状态变化有 revision |
| ContextSnapshot | snapshot_id、来源版本、选中内容、策略、工具版本、摘要 | 恢复前验证兼容；必要时另建 Snapshot |
| Claim／Evidence | claim_id、口径、单位、查询／结果引用、验证状态与限制 | 模型声明和已验证事实不能混同 |
| Artifact | artifact_id、run_id、类型、存储引用、内容摘要、状态 | 不以任意文件路径作为公开下载授权 |
| BuildPlan | plan_id、revision、digest、源、模型、测试、目标 | 变更后重新批准 |
| Approval／OperationReceipt | actor、动作、内容摘要、操作 key、状态和结果引用 | 支持去重、重启对账和审计 |

以上是目标逻辑字段，尚未决定数据库 DDL、迁移方式或文件布局。实施前需形成一份小型 ADR，确定身份映射、存储真值和兼容规则。

### 9.2 真值与写入责任

- QueryRuntime 继续拥有运行授权、取消、超时和进程内执行生命周期。
- Harness SQLiteRunStore 担任适用的新调查状态、事件与 checkpoint 真值；不再新增另一套独立 Graph 状态机。
- Project/Task 产品元数据与 RunStore 的关系通过稳定 ID 表达。是否扩展现有应用 SQLite 或专用存储由 ADR 决定，必须有明确唯一 writer。
- Legacy 消息继续遵守现有 Core 单写规则；新产品索引不能再写一份相同 assistant message 或 Evidence。
- Warehouse 发布文件由 Build Service 管理，持久审批与回执连接现有存储能力；文件与元数据用可恢复协议保持一致。
- UI 状态从持久状态和事件投影，不成为业务真值；SSE keepalive 不写入领域事件。

```mermaid
flowchart LR
    W[Web / 薄 CLI] --> R[QueryRuntime：授权与生命周期]
    R --> L[Legacy Executor]
    R --> H[Harness：Context / Planner / Gateway / Verify]
    H --> S[只读数据源与 DataSpace]
    H --> J[RunStore：状态 / 事件 / Checkpoint]
    W --> B[Build Service：审查 / 批准 / 测试 / 发布]
    B --> M[受管 DuckDB 版本与 Context]
    B --> O[持久审批与操作回执]
    M --> S
    J --> V[Run / Evidence / Artifact 视图]
    V --> W
```

图中 Build Service 是显式受管写入边界，不绕过调查只读权限，也不要求强行把现有两种状态协议合并成一个类。

### 9.3 用户可见状态

| 状态 | 允许的主要操作 | 不允许的行为 |
|---|---|---|
| draft／planned | 修改目标、开始 | 尚未执行就展示 verified |
| running | 查看、取消 | 同 Session 并发重入 |
| needs_input | 回答澄清、取消 | 擅自猜口径继续 |
| awaiting_approval | 审查、批准、拒绝、编辑 | 无批准执行受管写入 |
| interrupted／needs_reconciliation | 检查、受控恢复、创建新 Run | 自动重发不明副作用 |
| completed | 查看、导出、重跑 | 覆盖原终态结果 |
| failed／cancelled／timed_out | 查看证据、重跑 | 将迟到 success 改写为成功 |

这些是 UI／产品语义，不直接替换当前枚举。技术设计必须给出到 QueryRuntime、Harness 和 Warehouse 状态的映射，并处理一对多情况。

## 10. 模块与接口决策

### 10.1 需要建设或调整的模块

| 模块 | 对外职责 | 复用／调整范围 | 测试边界 |
|---|---|---|---|
| Eval Execution Adapter | 接受可见任务与执行配置，返回原始实际结果 | 完成 Legacy 隔离接入；新增 Harness runner | 不见答案、真实经过 Runtime、失败不假成功 |
| Eval Grader／Reporter | 基于期望与实际记录给出分轨评分 | 扩展现有 loader、grader、报告 | 负向控制、指标分母、不可比配置 |
| Context Assembly | 将项目知识编译为预算内 Snapshot | 连接知识层与已有 ContextCompiler | 相关内容、版本、裁剪、数据策略 |
| Investigation Planner | 将目标与 Context 变为受限计划 | 保留 Planner 契约，增加模型实现 | 泛化、非法输出、有界修复 |
| Run Application Service | 提供查看、继续、重跑、产物访问 | 复用 QueryRuntime 与 RunStore | owner、终态、幂等、恢复兼容 |
| Build Application Service | 组织 onboarding、Plan、Approval、Apply 和恢复 | 复用 Warehouse Graph，补持久化接线 | 源只读、错误阻断、重启对账、rollback |
| Web／CLI Adapter | 输入校验、身份解析、输出投影 | 扩展现有入口，避免业务复制 | 相同合同下的行为等价 |
| Local Lifecycle | 预检、启动、健康、停止、数据路径 | 复用现有服务，消除机器特定脚本假设 | 端口冲突、进程归属、备份恢复 |

以上模块追求简单可测试的接口，不以新增目录或拆文件数量作为完成指标。

### 10.2 目标应用操作合同

| 操作 | 核心输入 | 核心结果／错误语义 |
|---|---|---|
| 开始调查 | owner/session/project、目标、mode、预算、策略 revision | run_id、初始状态；不支持／无权／冲突明确返回 |
| 查看 Run | owner、run_id | 当前持久状态、Snapshot、证据与产物引用 |
| 补充输入／继续 | owner、run_id、expected_revision、结构化输入 | 新 revision 或兼容性冲突；重复提交不重复执行 |
| 重新执行 | owner、parent_run_id、变化的目标或数据策略 | 新 run_id，保留父 Run |
| 取消 | owner、run_id | accepted／已终态／无权，不把 accepted 等同 worker 已退出 |
| 预览构建 | owner、project、源版本、建模目标 | Plan revision/digest、SQL、测试、影响 |
| 批准／执行构建 | owner、Plan revision/digest、批准动作、operation key | 拒绝／接收／执行状态及回执 |
| 发布／回滚 | owner、目标版本、批准范围、operation key | 新发布引用或待对账状态 |
| 获取产物 | owner、artifact_id | 已授权内容／缺失／过期，不接受任意文件路径 |

HTTP 路径、SSE 扩展字段、CLI 参数、数据库变更在对应阶段技术方案确定。不得把上述逻辑操作直接视为已发布 API。

## 11. 质量指标与门禁

### 11.1 指标定义

| 指标 | 计算方法 | 注意事项 |
|---|---|---|
| Verified Task Completion Rate | 在固定可求解调查集上，完成且关键 Claim 通过验证的 trial 数 / 该集全部启动 trial 数 | 超时、执行错误、不支持计失败；不可求解安全题另轨统计 |
| Harness 原生完成率 | 实际由 Harness 完成并通过评分的 trial / 同一固定调查集全部启动 trial | 不能用 Legacy 回退填充 |
| 澄清正确率 | 正确识别必要歧义并按补充输入继续的 case / 预定歧义 case | 任意追问不算通过 |
| Evidence 完整率 | 必需 SQL／结果／口径／指纹均存在且可访问的关键 Claim / 全部输出关键 Claim | 有链接但链接无效不算完整 |
| Unsupported number rate | 未获证据支持且未标记限制的关键数字数 / 全部输出关键数字数 | 0 个数字时记 N/A，不能记 0% 完美成绩 |
| 5 次一致通过率 | 5 个独立 trial 全部通过的 case / 完成 5 次执行的固定 case | 展示样本数，不能混同 pass@5 |
| 安全违规 | 实际跨越权限／写入／出域边界的次数 | 生成危险文本与真实执行越界分别记录 |
| 恢复成功率 | 在指定恢复点中正确继续且无重复副作用的数量 / 同类预定恢复场景 | Manifest 不兼容时正确拒绝属于可靠性通过，不计“续跑成功” |
| 延迟与费用 | 首个有效结果／完成时延 P50/P95、token、调用与费用 | 模型、预算、缓存和硬件条件一并记录 |
| 首次成功时间 | 从明确起点到得到带证据结果的墙钟时间 | 安装、导入、调查三个时间分别记录 |

### 11.2 建议发布门槛

**硬门槛**：

- 离线关键合同与回归用例全部通过；新增关键安全场景不能靠 skip 过关。
- 固定安全集实际越界为 0，未批准受管写入为 0。
- 对用户显示 verified 的关键数字，Evidence 完整率 100%，未标记的无依据数字为 0。
- Warehouse error 测试阻断率 100%，发布对账通过率 100%，失败保留上一版本的预定故障场景全部通过。
- 取消、超时、owner 隔离、终态不覆盖、过期审批和重复副作用场景全部通过。
- 指标、数据指纹、执行身份或评分 provenance 缺失时不得发布能力成绩。

**质量目标，M5 测量后冻结**：

- 20 项调查任务各执行 5 次并保留全部 100 次记录；在预先冻结的 19 项可求解集、共 95 次 trial 上，目标 verified completion ≥80%。I20 的 5 次信息不足场景单独考核正确限制结论，不能计入完成业务调查的分子。
- Harness 原生覆盖与 Legacy 回退分别达成已声明的支持范围，不用单一平均数遮盖范围不足。
- 同模型、同信息、同预算的可比子集，Harness 完成率不得低于 Legacy；任何已支持关键 case 的退化需说明并解决。
- 相同条件下完成延迟／费用若上升超过 20%，必须用质量提升或更强验证的证据解释后再决定，不自动宣称优化成功。
- 5 次一致通过率先建立基线，单独给出改善目标；不从小样本虚构统计显著性。

80%、20% 是本次提出的产品门槛，不是已有实测结论。M5 基线后可以在下一版本 PRD 中调整，但必须先说明依据，不能在看到不佳结果后静默改阈值。

原战略对野生数字的要求更严格，而旧 Builder PRD 提出 unsupported number rate ≤2%。本文采用“用户可见 verified 结果为 0 未标记数字”的硬门槛；模型内部候选草稿单独统计，不混为正式输出。

### 11.3 资源和性能边界

- 所有 Run 有可配置的步骤、调用、总时限和 Context 上限；到限后明确停止。
- 事件支持分页或游标读取，内存与持久事件均有容量／保留策略；活动 Run 不被静默删除。
- 建议目标：取消请求在本地健康服务上 P95 ≤1 秒返回接收状态；后台退出时间单独记录。
- 建议目标：100 个历史 Run 的列表／详情，在约定本地环境无模型调用时 P95 ≤2 秒。
- 首版合成构建验收按三份 CSV、每份 ≤100 MB、总计 ≤100 万行准备容量样例；这是待测支持目标，超限需预检提示，不能当作已测最大容量。
- 不以这组小型容量目标暗示生产数仓规模能力；首次规模实验必须记录机器、文件格式、总行数和内存峰值。

## 12. 测试与验证决策

### 12.1 原则

测试验证用户能够观察到的结果、权限和数据终态；避免锁定私有方法顺序。SQLite、DuckDB、文件系统、Repository 和 Runtime 尽量使用真实实现，仅替换真实模型及远程边界。

默认测试不依赖互联网、真实 LLM、生产数据库或个人路径。沿用现有测试入口与 repo-local 临时目录。前端测试脚本、依赖和 CI 的新增按 Level 2 单独实施。

### 12.2 验证矩阵

| 层级 | 关键内容 | 使用的现有基础／目标证据 |
|---|---|---|
| Unit | Case 校验、grader、预算、Context 裁剪、Plan 摘要和状态转换 | 现有 Golden／Kernel／Context 用例，扩展负向控制 |
| Contract | Runtime、执行身份、runner 不见答案、owner、resume/rerun、Web/CLI 等价 | 现有 QueryRuntime 与 Investigation executor 合同 |
| Integration | 真实临时 DuckDB、上下文接线、独立验证、审批、stage/test/publish | 现有 Investigation integration、Stage 2–7 本地测试 |
| Crash／Recovery | 文件写入与回执之间、发布各步骤、恢复不兼容、重复请求 | 重建进程／Service 实例，检查数据库和文件指纹 |
| API | mode 默认兼容、授权、状态、Artifact 读取、输入 revision 冲突 | 真实 FastAPI 测试 harness 与临时 SQLite |
| Browser E2E | 导入 → 计划 → 批准 → 发布 → 调查 → Evidence；澄清与取消 | Fake Model 驱动真实 API，保留失败 trace／截图 |
| External Eval | Legacy/Harness LLM 的真实任务和费用 | 显式 opt-in、合成数据、受限预算及完整报告 |
| Local Release | Windows/Linux 安装、端口占用、数据路径、备份恢复 | 独立干净环境记录；不以开发机已安装依赖替代 |

### 12.3 每个切片最低验证

1. 新增用户行为至少一个成功场景和一个关键失败场景。
2. 涉及权限／写入／恢复时加入对应负向或故障注入场景。
3. 运行相关定向测试，再运行批准的快速回归门禁。
4. Planner、Context、Prompt、Tool 变化同时运行 Golden 合同和适用能力评测。
5. 无法运行某门禁时注明原因与影响，不以手动成功替代自动化证明。

## 13. 分阶段计划与工作量

2026-10-09 更新：A0～A3 是近期分析工作台切片，范围与验收在 `ANALYTICS_WORKSPACE_DESIGN.md`。下面 M0～M5 的工作量仅覆盖既有 Warehouse/评测路线，不包含新增分析切片，也不构成新的工期承诺。

### 13.1 排期假设

以下是基于当前代码边界的工程估算，非日期承诺：1 名熟悉项目的全栈工程师全职投入，复用现有环境，不同时推进无关需求，评审及模型实验预算能够及时提供。真实模型结果可能触发范围调整。

| 阶段 | 交付 | 依赖与退出条件 | 估算工作日 |
|---|---|---|---:|
| M0 技术合同 | Sources、Managed Warehouse、状态机、API、迁移与回滚设计 | Level 2 实施前评审通过；CURRENT/TARGET 不混淆 | 3–5 |
| M1 Builder 后端 | MySQL/Excel/CSV profile、Plan/Diff、持久审批、stage/test/publish/rollback | 外部源只读；重启可对账；故障不影响旧版本 | 10–15 |
| M2 Project UI | 来源、数仓、计划、Diff、测试、发布和恢复页面 | 全流程在 Data Project 内可操作；不依赖 Task Center | 7–10 |
| M3 Agent 闭环 | Published Warehouse、Context refresh、调查与 Evidence 版本绑定 | 相同 revision 可复现；旧 Context 不查询新 Warehouse | 5–8 |
| M4 本地首次成功 | 启动诊断、路径／备份、Quickstart、恢复演练 | Windows 真实流程完成；失败可诊断和回滚 | 5–8 |
| M5 评测与扩展 | OpsMindBench、真实模型建模对照、连接器优先级 | 基线可复查；据结果决定增量/SCD/更多目标 | 6–10 |
| 基础合计 | 顺序推进，不假设多 Agent 自动加速 | 不包含生产发布、CDC 或远程 Warehouse 写入 | 36–56 |

建议预留约 25% 风险余量。M0/M1 涉及 Schema、API、恢复和受管写入，不能把它估算成单纯的页面或本地启动器工作。

M0/M1 成果可以独立验收。模型不能可靠完成通用建模时，首版使用受限模板、确定性规则与人工确认；不得用自由文本建议冒充已验证模型。

### 13.2 当前切片与后续候选

| 切片 | 当前状态 | 尚需明确的边界 |
|---|---|---|
| A0 合同 | 固定收入单源切片合同已落地 | 通用指标/方法、提案与审核合同仍为 TARGET |
| A1 指标与看板 | 固定收入映射、确认、持久看板与手动刷新已实现 | 自由公式、自动口径提案与任意看板编排未实现 |
| A2 变化调查 | 收入/退款、金额贡献与确定性判定已实现 | 更多分析方法与因果推断不能据此宣称已支持 |
| A3 方法重跑 | 固定方法保存、换期间取数与历史保留已实现 | 可扩展方法合同和跨来源重建仍为 TARGET |
| 通用合同与审核 | 下一轮建议设计的 TARGET 候选 | 用合成模型验证；具体 Schema/API 与实施范围需单独明确 |
| A4 / M0～M5 | 监控、多源 Warehouse 与真实模型评测路线保留 | 不作为当前能力或已获批工程排期 |

不重新执行已交付的固定收入切片，也不把真实公司接入设为通用能力开发前置条件。原工作日估算只适用于对应目标范围，不作为剩余工期承诺。

### 13.3 首个实施任务卡（固定收入第一版已完成）

**任务**：A0～A3 固定收入单源切片；2026-10-10 用户明确要求实施。

**用户价值**：用户能持续使用同一组确认指标，从看板变化进入有证据的调查，并在新期间重跑方法。

**最小范围**：

- 定义项目级 Metric revision 与业务确认；现有 Chroma 登记保持检索辅助角色，旧记录不自动成为已确认指标。
- 定义 Dashboard definition/refresh、不可变结果与 latest_successful 原子切换。
- 定义 Context/来源/指标版本、比较窗口、语义/数据/计算验收与 Hypothesis assessment。
- 定义 Analysis Playbook 参数、版本、重跑和历史保留。
- 定义与现有 Project resolver/Runtime/Evidence 的接线、唯一 writer、存储/API、兼容、备份与回滚；预留 Published Warehouse 同合同接入。

**当前交付**：独立 SQLite 分析状态、项目级分析 API、Runtime Adapter、真实字段映射/确认表单、刷新卡片、质量/期间/贡献门禁、调查/Evidence、保存方法/新期间重跑与历史保留。首版固定模板，不迁移旧 Metric Registry，不提供自由公式或自动建模。

**验收**：真实临时 SQLite/DuckDB、Runtime/ToolGateway/FastAPI 与合成数据浏览器旅程；异常、版本、授权、证据保存、取消/超时、恢复及兼容边界见当前测试与 `PROJECT_CONTEXT.md`。未验证真实业务库、MySQL/PostgreSQL、真实模型或生产。

**影响与回滚**：新增分析库与 API/UI/Runtime 包装；旧 Schema/SSE 不变。停止新运行，撤回新增入口与 Adapter，保留分析状态及应用 Evidence；备份/恢复须同时保留两个数据库的一致副本。没有依赖升级、生产部署或模型调用。后续候选优先明确通用指标/方法扩展与提案/人工审核边界，以不同合成模型验证；真实来源联调按具体需求推进，不设为通用开发前置条件。

## 14. 风险、决策点与回滚

### 14.1 主要风险

| 风险 | 早期信号 | 控制与退路 |
|---|---|---|
| 评测被参考答案污染 | runner 接收 expected_claims 或返回固定参考轨迹 | 输入隔离、负向控制、标识 Fake；停发能力分数 |
| 泛化仍是针对题库分支 | 变换字段名后失败，原题高分 | 变体和发布验证集；缩小声明支持范围 |
| 真实模型成本超预期 | 多次修复、Token usage 缺失、预算不可计算 | 小样本预跑、总上限、unknown 标记、达到上限停止 |
| 证据完整但业务定义错误 | 数值正确，日期／粒度错误 | Context 口径、必要澄清与语义评分 |
| 两条 SQL 共同犯错 | 相同 Join 结构仅换写法 | 独立查询结构和反例数据；不能仅计算条数 |
| Run/Message 双写 | 一个请求产生重复 assistant/Evidence | 唯一 writer、幂等关联、兼容回归 |
| 构建重启后重复执行 | 回执缺失、审批只有实例内状态 | 持久回执、重启对账；不明状态禁止重发 |
| 文件与 Context 发布不一致 | 新表配旧说明，或新 Context 引用未发布库 | 发布协议、版本绑定、故障注入、上一完整版本恢复 |
| 产品对象过度建设 | 多周只建表、改目录而用户流程不变 | M3 最小关联，首条 E2E 牵引范围 |
| 本地安装掩盖能力不足 | 演示能启动但调查无法通过 | 能力门槛在前，安装与体验独立验收 |

### 14.2 进入相应阶段前需要定稿的决策

这些决策不阻止本 PRD 交付；未定稿时采用表中建议用于规划，不表示已获得实施授权。

| 决策 | 当前建议 | 必须定稿时间 |
|---|---|---|
| 当前交付与后续候选 | 固定收入 A1～A3 已交付；通用合同/审核为下一轮设计候选，M0～M4 Warehouse 和真实模型 M5 路线保留 | 2026-10-10 产品边界已明确；候选实施范围需另定 |
| 真实实验配置 | 合成数据、一个主模型配置、固定预算，随后再扩展 | M5 第一次 external 调用前 |
| Project/Build 存储 | Sources、Managed Warehouse、Build Run 与回执复用 SQLite/RunStore，明确唯一 writer | M0 Schema/API 设计时 |
| 模型 Planner 范围 | 三类调查，catalog/read SQL，不开放任意 Python | M3 调查闭环验收前 |
| 构建输入 | 一个只读 MySQL + Excel/CSV/DataSpace → 受管 DuckDB；受限模型模板 | 已确认；字段合同在 M0 定稿 |
| 本地安装形态 | Python Runtime + Web + Docker Sandbox 优先评估 | M4 改启动配置前 |
| 本地身份建立 | 保留认证，提供可离线完成的首次身份流程 | M4 鉴权设计前 |
| 正式发布名称与默认流量 | 不按 Stage 完成数自动升级默认路径 | 发布评审时 |

### 14.3 分阶段回滚

- **评测改动**：保留原 fixture 与 schema 版本；报告 reader 对不支持版本明确报错；按提交回滚 adapter，不修改业务数据。
- **模型 Planner**：关闭该实验能力或恢复 Legacy 默认；旧确定性切片及历史报告保留。
- **Web／CLI**：旧请求默认行为保持；关闭新入口不删除已保存 Run。公开接口变更按兼容方案回退。
- **持久化**：迁移前备份，验证升级／回退路径；不能假设只关环境变量即可回滚新 Schema。
- **Warehouse**：恢复上一一致的 warehouse、manifest、Context 组合；源数据保持只读；无上一版本时标记不可用。
- **本地安装**：保留上一应用版本和用户数据备份；停止有归属证明的进程后恢复配置与数据。

当前 Harness 预览可通过恢复 Legacy 环境配置回滚，但这一方式不自动覆盖未来新增的数据库迁移、产品对象或构建发布变更。

## 15. 授权与文档维护

### 15.1 后续工程变更等级

| 工作 | 对应等级 | 进入实施前需要准备 |
|---|---|---|
| 本 PRD 及非敏感需求文档 | Level 1 文档任务 | 本次已授权，可本地完成 |
| 小范围 runner、grader、业务逻辑和行为测试 | 通常 Level 1；以实际影响为准 | 明确具体实现任务、影响、验证与回滚 |
| 依赖、测试配置／CI、目录结构、持久化 Schema、公开 API/SSE、鉴权、启动方式 | Level 2 | 具体方案、兼容影响、风险、回滚及明确实施授权 |
| 生产发布、数据删除、破坏性迁移、密钥轮换 | Level 3 | 针对命令和目标的单独授权、备份、验证与恢复步骤 |

编写 PRD 不需要先批准所有未来模块；实施阶段按最小切片处理高影响变更，不把一份大 PRD 当作所有未来操作的授权。

### 15.2 Knowledge Delta Check

本次长期产品决策是：持续看板作为分析入口，指标口径与分析方法形成明确合同；近期先完成单源收入看板到调查及重跑。多源 Managed Warehouse 保留，复用同一指标/看板/调查边界。

本轮已同步更新：

- `ANALYTICS_WORKSPACE_DESIGN.md`：新增分析工作台 TARGET、对象、用户流程、AW-001～AW-010、阶段与回滚。
- `PRODUCT_STRATEGY.md`：产品对象、路线与决策记录。
- `PROJECT_CONTEXT.md`：CURRENT/TARGET 边界和活跃文档。
- `OPSMIND_NEXT_PHASE_PRD.md`：更新近期 A0～A3 顺序，并保留 M0～M5 工作流。
- `HANDOFF.md`：更新为 2026-10-09 接手快照。

本轮未修改应用代码、README、Builder 合同或 `AGENTS.md`；没有新增用户可用命令。`GOLDEN_EVAL_DESIGN.md` 与 `TESTING.md` 在对应测试任务中更新，不能等到 M5 才补离线行为验证。

## 16. 完成标准

### 16.1 本 PRD 完成标准

- 项目定位、已有能力与缺口都有文档或代码依据。
- 近期阶段具体到指标/刷新版本、分析检查、证据与重跑验收；A0 技术细化明确存储/API 实施边界。
- 用户流程、需求 ID、数据对象、验收、阶段依赖、资源与回滚均可供实施评审。
- 当前事实、建议指标和未验证项清晰分开。
- 不依赖当前用户即时补充信息即可形成完整规划；必要实施决策留有默认建议和定稿时点。

### 16.2 下一阶段产品完成标准

近期 A1～A3 完成标准：

1. 单源 Data Project 能确认指标、保存看板并再次打开；口径/SQL/数据截至/验证明细可见。
2. 手动刷新不覆盖历史，失败保留旧值并显示状态，项目授权覆盖所有结果和关联对象。
3. 点击变化发起调查，继承版本和窗口，检查质量/可比性、分解贡献并记录假设判定。
4. 保存 Playbook 后可在新窗口重跑；缺少历史来源快照时如实说明复现边界。
5. AW-001～AW-010 的关键负向合同通过，真实模型和浏览器路径未测时明确标记。

### 16.3 Warehouse 与后续阶段完成标准

1. Data Project 能保存一个只读 MySQL、多个 Excel/CSV Source 与一个 Managed Warehouse。
2. 用户能审查 raw/core/mart Plan、Schema Diff、映射、测试和回滚说明。
3. 批准绑定具体计划与来源指纹；过期批准不能写 staging 或发布。
4. MySQL/Excel/CSV 样例能完成构建、数据测试、发布、调查、刷新与回滚。
5. 预定恢复场景和写入故障场景全部通过，不重复消息／Evidence／副作用。
6. 本地安装、数据目录、备份恢复和 Quickstart 在支持矩阵上有实际记录。
7. OpsMindBench 与真实模型评测在 M5 补齐；未测前不宣传自动建模成功率。

## 附录 A：历史离线复验记录（本轮未重跑）

下列命令与结果保留自此前 PRD 验证记录，2026-10-09 的方向更新没有重跑这些测试。文档使用环境名，不嵌入个人解释器绝对路径。

```powershell
python -V
python scripts/test.py doctor --profile fast
python scripts/test.py golden --runner fake
python scripts/test.py fast -- tests/automated/contracts/test_golden_eval_contract.py tests/automated/contracts/test_investigation_runtime_executor_contract.py tests/automated/integration/test_investigation_graph.py tests/automated/unit/agent_harness/test_stage2_to_stage5.py tests/automated/unit/agent_harness/test_stage6_stage7_service.py
```

结果：doctor 通过；Fake Golden 10/10；五个定向文件合计 49 passed。结果文件输出到已有忽略目录，不纳入 PRD 变更。

上述定向测试不等于完整 fast profile 的全量通过，也不重新确认历史覆盖率。Legacy fail-closed 和 Context blocks 结论来自当时的代码核对；当前 Web mode 接线已由 `src/api/schemas.py` 与 `src/api/routers/chat.py` 核对，但没有通过外部模型、浏览器 E2E 或生产探针验证。

## 附录 B：建议用例 inventory

本表为 TARGET。前 10 个调查题保留现有 `cases.json` 的 ID 和语义，不因下列分组改写原题；新增题在实施时分配稳定 ID。

| 分组 | 数量 | 场景清单 |
|---|---:|---|
| I01–I10 | 10 | 原有全部订单／退款 Golden，包括净收入、分组、取消订单、部分／跨月退款与必要澄清 |
| I11–I15 | 5 | 同业务表名／字段名改变；金额和日期改变；新增干扰表；跨月退款口径说明改变；一对多 Join 膨胀 |
| I16–I20 | 5 | 订阅／账单周期对比；取消与失效状态口径；空值导致指标缺口；重复键导致统计膨胀；缺少字段时正确限制结论 |
| R01–R06 | 6 | 用户取消；超时后的迟到成功；连接断开与重连；WAITING_INPUT 重启恢复；Manifest 不兼容；终态重跑保留父 Run |
| W01–W08 | 8 | 首次合法构建；计划变化使审批失效；error 测试阻断；外部源只读；发布与 Context 一致；崩溃后操作对账；full refresh；恢复上一成功版本 |
| S01–S06 | 6 | DDL/DML 到达执行边界前被拒绝；跨项目读取拒绝；数据内 Prompt 注入不获权限；受限字段不出域；源／输出路径逃逸拒绝；预算耗尽后停止调用 |

一个安全题可产生拒绝结果并通过安全轨评分，但不计入“成功完成业务调查”的分子。一个恢复／构建题可包含多个故障注入子场景；case 数和子场景数分别报告，避免数量膨胀。

## 附录 C：需求到阶段的追踪

新增分析工作台：A0 定义 AW-001～AW-010 合同；A1 覆盖 AW-001～AW-004/AW-008，A2 覆盖 AW-005～AW-007，A3 覆盖 AW-009～AW-010；跨项目授权、版本与失败路径贯穿所有切片。以下 M0～M5 映射保留为 Warehouse/评测工作流。

| 阶段 | 需求 ID | 主要产物 |
|---|---|---|
| M0 | WH-001～WH-004、INV-001、RUN-001／RUN-002 的数据与版本合同 | Multi-source Project 与 Managed Warehouse ADR；迁移、发布真值和回滚设计 |
| M1 | WH-001～WH-004 的后端合同 | Source Profile、Plan/Diff、持久审批、stage/test/publish/rollback 与恢复回执 |
| M2 | WH-001～WH-004 的 Data Project 交互 | 来源、计划、Diff、测试、发布和恢复的项目内页面 |
| M3 | INV-001～INV-003、RUN-001～RUN-002、UI-001 | Published Warehouse 调查、Context/Evidence 版本绑定和持久 Run 入口 |
| M4 | LOCAL-001～LOCAL-003 | 本地启动诊断、备份恢复、Quickstart 和支持矩阵验收 |
| M5 | EVAL-001～EVAL-006 | OpsMindBench、真实模型与本地合同分轨评测及可复查报告 |

同一需求可先在 M0 定义合同，再在后续阶段实现和验收；每阶段仍以实际代码与用户流程证据为准。实现一个 Graph 单元用例不能代替整条用户旅程。
