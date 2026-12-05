# Harness 本地架构升级实施边界

原始升级日期：2026-09-09；last_verified：2026-10-10（静态核对）。状态：内部 Model/Context/Graph 升级已有实现和离线验证，真实模型基线未完成。

ChatRequest 的 auto/ask/investigate 已公开并接入工作台；本文“高影响扩展”中的 Chat mode 项是历史提案，不能再标记未实施。Warehouse 公开 Builder API 与计划/审批重启恢复仍为 TARGET，独立 Task/Approval 存储不等于该能力已经接通。

## 本轮目标

按当前用户要求先补代码和本地架构，真实模型 Benchmark 与能力评分推迟。离线行为测试、权限测试和恢复故障测试用于本轮工程验收。

1. 模型 Planner：结构化计划、模型调用预算预扣、可取消、受限重新规划；使用实际上下文，不绑定订单退款 SQL 模板。
2. Context Assembly：实际 Schema、关系、质量与业务说明进入有界 Context，元数据默认不含样本、凭证或连接配置。
3. Graph 执行：规划与工具反馈闭环；关键数字只由查询结果生成；证据不足失败；保留确定性 Planner 兼容。
4. Runtime 集成：复用现有 QueryRuntime 和 SQL ToolGateway，通过既有 Harness opt-in 路径提供本地能力；默认 Legacy 保留。
5. Warehouse 本轮：现有 CSV 导入报告到本地 SourceProfile 的桥接、目录与行数核对、源文件稳定性检查。后续目标：计划、审批、幂等回执持久化与重启对账；未知副作用状态拒绝自动重发。

## 原高影响扩展范围与当前状态

- CURRENT：公开 Web ChatRequest 已有可选 `mode=auto|ask|investigate`（默认 auto），工作台已接入；旧 SSE 名称和鉴权不变，不再作为待实施项。
- Warehouse 使用可选本地 journal 持久保存批准计划和操作状态。优先复用现有 SQLiteRunStore；若需要新增表或存储格式，使用独立版本化存储，不迁移现有会话库、DataSpace 或生产数据。具体存储方案经代码核对后写入本文。
- 内部新增节点用量记录和可恢复状态接线，沿用既有 State/Event 字段；不批量转换旧 Run。

## 影响、风险与回滚

主要风险是模型输出不合法、预算消耗脱离实际调用、工具反馈泄露敏感数据、重复构建、重启后审批与结果不一致，以及新入口破坏旧聊天行为。

控制：模型输出严格校验；调用前扣预算；元数据允许列表；真实 DBConnector 只读链；批准绑定 revision/digest；幂等内容校验；未知操作阻断；旧请求兼容测试；受限模型替身与真实临时 SQLite/DuckDB 测试。

回滚：保留确定性 Planner 和 Legacy 默认；关闭新增 Planner 接线。Web 可还原可选 mode 字段，旧请求不受影响。Warehouse journal 为新增可选路径，停用不删除旧数据；仅在无活动构建时回退到上一实现，保留所有回执与受管数据库备份。不会修改现有 .env、依赖、CI、容器、端口或生产服务。

## 分工与验收

- 降级实现代理（gpt-5.6-sol）分别负责 Model Planner 与自适应集成测试、Project Context、Warehouse onboarding 桥接，文件所有权分开。
- 主代理负责接口约束、Graph/Runtime 接线、交叉审查、完整 fast/coverage 与文档更新。
- 不执行 Golden 扩容、外部模型调用、Benchmark、推送或部署。

交付时逐项列出已接通入口、实际测试结果及仍未验证的模型效果，不将离线测试描述为通用数据调查能力证明。

## 当前实现契约

### 一次调查

1. QueryRuntime 完成 Session 授权、lease、取消/超时管理；内部显式 investigate 交给 Harness。
2. Graph 创建既有 State/Event/Checkpoint；调用前预扣 model/tool 次数并持久化。失败调用仍计数，不能靠解析失败隐性重试。
3. Contextual Planner 经同一只读 Gateway 获取目录与最多 8 张表的结构；不读取样本。ProjectContextAssembler 投影明确传入的关系、质量、指标和业务说明，ContextCompiler 编译有界 PLAN 上下文。
4. 模型只返回 JSON 计划、catalog/read_sql 动作及证据索引。run/project/action ID、权限、幂等 key、预算、结果渲染由代码控制。
5. 执行 SQL 后校验 claim_key/claim_value、结果形状和交叉查询一致性。所有模型定量 claim 强制关键数字核验，模型不能自报 verified 或提交最终数值。
6. 格式错误、SQL 失败、证据不足最多共享两次重规划机会；还受总模型/工具/步骤限额约束。重规划反馈不包含结果单元格或原始驱动异常。
7. 只在完成核验和状态终结后返回结果；取消或预算耗尽后停止后续动作。模型连接由每次执行结束时释放。

模型路径预算：fast 为 24 steps / 3 model calls / 24 tool calls，deep 为 32 / 4 / 32，pro 为 40 / 4 / 40。元数据发现也计入工具预算。同步外部模型调用的中途停止仍需等待 SDK 返回或超时，QueryRuntime 保留 lease 至 worker 退出。

### 当前能力边界

- Web mode 入口、CLI 产品命令和 Warehouse 审批/操作状态持久化未实施。无需改数据库格式即可使用本轮内部能力；不会自动恢复在途调查或跨进程重放。
- Context 只自动获取获授权数据库的结构，知识库关系/质量/业务口径需调用方明确提供；超限内容截断或拒绝。任意自由文本中的敏感信息不能保证完全识别。
- 模型 SQL 交叉核验只能检查形式约束和结果一致性，不能证明两份 SQL 语义独立或业务定义正确。真实模型、成本、准确率和性能评测均留待下一轮。
- Warehouse 桥接复用既有 DatasetIngestor 和 WarehouseBuildGraph，不自动生成建模方案，也不自动审批或发布。文件指纹与 stat 检查不提供跨进程写锁；应对已完成导入且不再修改的源使用。
- 现有 Warehouse materializer 在 stage 时只读附加源文件，尚不重新校验该文件与 SourceProfile 指纹是否一致。桥接检查覆盖建档期间的变化；建档后的源变动仍需调用方阻止或重新生成 profile/计划。

### 本轮验收记录（2026-09-09）

- 既有 Kernel/Graph/Runtime 定向测试加模型适配器测试：62 passed。
- Context/Model/自适应调查/Warehouse onboarding 定向测试：41 passed；metadata-only SQL 边界：2 passed。
- 完整 `python scripts/test.py fast`：237 passed。
- 最后补充非有限结果和重复 claim 回归后，`python scripts/test.py coverage` 对完整 fast 范围执行：239 passed，0 failed/skipped。全仓库 statement + branch 综合覆盖率 32.7%，Harness 73.3%。
- `git diff --check` 通过。未修改依赖、配置、数据库 Schema、公开 API 或部署；未运行真实模型/Benchmark。

以上为离线工程验证，不能视为真实模型准确率、成本或生产稳定性结果。

### 后续实施顺序

1. 单独批准 Web mode 与 Warehouse 持久化范围后，补产品入口和重启对账。
2. 将 ProjectContextProvider 接入现有 Knowledge Base 的已授权元数据读取，保留明确来源与限额。
3. 下一轮执行真实模型对照评测，验证口径选择、SQL 修复率、预算和延迟，再决定是否改变默认 Runtime 或启用 Specialist Worker。
