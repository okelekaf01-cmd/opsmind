# OpsMind 历史文档索引

状态：`LEGACY` · 整理日期：2026-10-10

这里保存被替代的方案、已完成阶段的实施稿和开发记录。保留原文用于追溯，不代表当前接口、部署、优先级或能力。当前入口见 [文档导航](../../DOCUMENTATION.md) 和 [项目事实](../../PROJECT_CONTEXT.md)。

## 已完成或被替代的 Harness 方案

以下四份原根目录文件随仓库版本管理：

- [Agent 能力与数仓 Builder 早期 PRD](harness-2026-08/AGENT_CAPABILITY_AND_WAREHOUSE_BUILDER_PRD.md)：早期 PROPOSED 范围，现行产品方向见 PRODUCT_STRATEGY、分析工作台设计和下一阶段 PRD。
- [Harness 协议原始设计](harness-2026-08/AGENT_HARNESS_PROTOCOL_DESIGN.md)：Stage 1 历史设计，当前协议以代码为准。
- [Runtime Adapter 原始设计](harness-2026-08/AGENT_HARNESS_RUNTIME_ADAPTER_DESIGN.md)：Stage 1 接线依据，现行边界见 QUERY_RUNTIME_DESIGN。
- [Stage 1 收尾设计](harness-2026-08/AGENT_HARNESS_STAGE1_CLOSURE_DESIGN.md)：已完成阶段，不作为新的待实施任务。

## 本机保留的旧材料

下列目录中的材料原本未被 Git 跟踪。本次只在本机移动保留，没有批量将旧日志、博客或部署记录加入仓库；全新 clone 可能没有这些文件。

| 位置 | 内容 | 替代入口 |
|---|---|---|
| `legacy-plans/` | 旧 ROADMAP、云沙箱/鉴权/知识库 PRD、协作草案、人工检查记录和沙箱重构计划，共 17 份 | 根目录当前事实和对应活跃技术方案 |
| `blogs/` | 9 份开发博客，保留写作时的原有描述 | 仅供历史叙述与复盘 |
| 本目录原有文件 | 4～5 月 PRD、飞书/DataSpace 早期设计及部署调试博客 | 不作为部署操作指令 |

`docs/opsmind-agent-architecture.*` 与 `docs/opsmind-agent-mode-target.*` 可视化资产保持原路径。这些图是历史架构/目标快照，没有同步最新分析工作台，不标记为当前全系统架构。

正文中的旧代码路径、审批状态、测试数量和日期属于当时记录。需要复用某项设计时，应先核对当前实现并在活跃方案中记录采用的合同。
