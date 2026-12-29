# OpsMind 文档导航

适用版本为 v0.7.0 本地预览。当前推进顺序仅在 [HANDOFF](HANDOFF.md) 维护。

本页是文档入口。实现事实以代码、自动化测试和 [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) 为准；目标方案不能作为能力已经交付的证明。执行规则只维护在 [AGENTS.md](AGENTS.md)。

## 第一次访问

- **体验产品** · [五笔订单示例](docs/QUICKSTART.md) · [使用与配置](docs/REFERENCE.md) · [English](README.en.md)
- **理解实现** · [架构图](ARCHITECTURE.md) · [退款对账案例](docs/REFUNDS.md) · [评测与结果](docs/EVALUATION.md)
- **参与开发** · [贡献指南](CONTRIBUTING.md) · [安全反馈](SECURITY.md) · [版本历史](CHANGELOG.md)

## 维护者入口

| 需求 | 文档 | 用途 |
|---|---|---|
| 使用和本地启动 | [README](README.md) | 当前能力、入口、限制和启动命令 |
| 接手开发 | [HANDOFF](HANDOFF.md) | 阅读顺序、近期交付和待办边界 |
| 核对当前架构 | [PROJECT_CONTEXT](PROJECT_CONTEXT.md)、[PROJECT_STRUCTURE](PROJECT_STRUCTURE.md) | CURRENT/TARGET、代码职责和证据 |
| 查看架构图与框架选型 | [ARCHITECTURE](ARCHITECTURE.md) | 当前执行路径、业务时序、自研成本与性能对照方案 |
| 理解产品方向 | [PRODUCT_STRATEGY](PRODUCT_STRATEGY.md) | 独立分析工作台、可复用工具、公司流程扩展边界 |
| 运行测试 | [TESTING](TESTING.md)、[TESTING_STRATEGY](TESTING_STRATEGY.md) | 当前命令、门禁与测试策略 |
| 查看本次能力更新 | [CHANGELOG](CHANGELOG.md) | 按日期记录交付；旧版本记录只代表当时状态 |

## 分析与数据项目

| 文档 | 当前用途 | 实现边界 |
|---|---|---|
| [聊天驱动的分析协作](CHAT_COLLABORATION_DESIGN.md) | 项目默认对话、AI 自动填字段、共同草稿、审阅卡片与按需专业编辑 | CURRENT；C1～C3、共享草稿 v3 与父 Runtime 已实施，离线 Web/Electron 旅程验证；真实模型及完整宿主启动另计 |
| [分析师与 AI 协作工作台](ANALYST_WORKSPACE_DESIGN.md) | 查询/结果/图表/看板分离、SQL 人机协作、Q1/Q2 存储/API/验收与回滚 | Q1/Q2 已实现；SQLite/DuckDB 离线与合成浏览器旅程验收，真实模型/外部来源和部署未验收 |
| [分析工作台](ANALYTICS_WORKSPACE_DESIGN.md) | 指标确认、看板、变化调查、方法重跑 | 单主数据源固定收入 A1～A3 已实现；通用指标/方法、统一审核闭环和监控仍为 TARGET |
| [Data Project](DATA_PROJECT_DESIGN.md) | 项目、主数据源、会话和兼容解析 | 一个 Primary Source 已实现；Sources[] + Managed Warehouse 未实现 |

## 执行、恢复与评测

| 文档 | 当前用途 | 实现边界 |
|---|---|---|
| [Query Runtime](QUERY_RUNTIME_DESIGN.md) | 授权、隔离、取消、事件与 Adapter 契约 | 核心已实现；原第一阶段迁移章节保留为设计依据 |
| [Harness 架构](AGENT_HARNESS_ARCHITECTURE_EVOLUTION.md) | Graph、工具、证据、checkpoint 和内部构建能力 | 本地 Preview；Stage 编号不等于完整产品交付 |
| [Harness 本地升级](HARNESS_LOCAL_UPGRADE_DESIGN.md) | 模型规划、上下文和失败重规划 | 有代码与离线验证；真实模型基线未完成 |
| [Agent Mode](OPSMIND_AGENT_MODE_DESIGN.md) | 后台持久任务、Step DAG 与审核账本 | 后端有实现；普通客户端没有 Task Center，完整产品旅程未验收 |
| [事实与结论依赖](CLAIM_DEPENDENCY_DESIGN.md) | 任务可靠性、真实证据验收与结论失效传播 | 2026-10-13 内部切片已实现；跨会话持久化、审核/UI 与通用因果方法仍为 TARGET |
| [桌面方案](OPSMIND_DESKTOP_PRD.md) | Electron 宿主、进程管理与分发 | 宿主已有代码；安装器和干净机器分发仍待交付 |
| [Golden Eval](GOLDEN_EVAL_DESIGN.md) | 评测合同与能力标签 | 10 项 Fake 基线已实现；真实模型结果不能由 Fake 成绩替代 |

## 后续规划

| 文档 | 当前用途 | 实现边界 |
|---|---|---|
| [持续分析与数仓规划](OPSMIND_NEXT_PHASE_PRD.md) | 固定收入参考切片及监控、多源数仓、评测的设计背景 | 规划顺序保留历史语境，当前里程碑见 HANDOFF |
| [Managed Warehouse](MANAGED_WAREHOUSE_BUILDER_DESIGN.md) | 多源建仓、审批、测试、发布和回滚 | 保留的 TARGET，不是当前通用分析开发的前置条件 |

## AI 使用的操作手册

[src/knowledge/product_docs](src/knowledge/product_docs/) 包含数据空间、对话、知识库、图表及指标看板的当前操作说明。Agent 的 `search_product_docs` 工具使用这组文件；仅更新 README 不会同步这些说明。

文档内容变更后，内置知识库在下次初始化时检测指纹并尝试重新索引。该过程可能调用嵌入服务；本次清理只更新文件，没有触发索引或模型调用。

## 历史材料

[docs/archive/README.md](docs/archive/README.md) 是历史索引。已完成的 Stage 1 设计、旧路线图、早期技术 PRD 和开发博客已归档，不能覆盖活跃方案或当前代码。

`docs/` 中部分旧笔记和可视化未纳入 Git，保留在本机；历史索引会标注这种边界。

## 更新方式

行为变化先核对代码和测试，再更新当前事实与用户说明。方案发生替代时，将旧稿放入 archive，修正活跃文档的链接，并在新稿写明 CURRENT/TARGET、验证日期、证据和限制。授权与规则以 AGENTS.md 为准。
