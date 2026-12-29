# OpsMind 开发交接

当前基线为 **v0.7.0 本地预览**。功能范围见 [CHANGELOG](CHANGELOG.md)，运行事实与原始证据见 [PROJECT_CONTEXT](PROJECT_CONTEXT.md)。新接手先读 [AGENTS](AGENTS.md)，再按 [文档导航](DOCUMENTATION.md) 查对应设计。

## 当前产品路径

从数据项目进入“协作分析”，用自然语言提出目标，审阅和修改 AI 起草的查询、图表或看板，再让 AI 基于同一份草稿继续。查询、结果、图表和看板可以在项目内重开。“数据与工具”保留专业编辑入口、手动看板刷新和固定收入分析模板。新协作路径使用单一 SQLite 或 DuckDB 来源，模型沿用 PLAN 配置。

固定收入模板已支持确认口径、对账、调查、记录证据、保存方法和换期重跑。后台 Task DAG、恢复与核验仍可在服务端使用。Electron 宿主复用 Web 工作台，完整宿主启动和安装分发待验收。

## 下一项里程碑

**用真实模型验收一个单源项目内的协作分析旅程。** 选一个有预期答案的合成 SQLite 或 DuckDB 样例，比较两期收入变化。用户审阅并修正退款归属，核对金额与来源，保存查询或看板，重新打开项目并换期运行。验收记录应能回答三件事：

1. 数字能否和预期结果对账。
2. 人工口径能否进入下一轮，并反映在 SQL 和结果里。
3. 保存的版本能否重开和复现，换期结果能否独立核对。

根据验收发现安排通用指标、方法或工作台改进。多源受管数仓、定时监控、CLI/MCP 扩展和安装分发仍有各自的设计入口，具体切片随用户场景确定。公开 benchmark 路线继续保留。

## 验证边界

2026-12-29 已完成本地开源文档整理，复验见[评测记录](docs/EVALUATION.md)。已添加单题 PLAN 对照入口，真实调用和跨期任务仍待验收。

2026-12-04 收口复验通过后端 fast 401 项、桌面 Node 10 项、落地页 Node 7 项、TypeScript 检查及 Web 和桌面前端构建。通过本地 HTTP 检查 `/api/health` 和 OpenAPI，两个入口与 Web、桌面包元数据均报告 `0.7.0`。Windows 快测使用独立 `--basetemp` 目录，见 [TESTING](TESTING.md)。

2026-11-03 的协作验收使用临时 SQLite/DuckDB 和模型替身，覆盖 Web、Electron 隔离窗口及关联 API/Runtime，后端 fast 与 coverage 各 401 项通过。具体边界见 [协作设计](CHAT_COLLABORATION_DESIGN.md#9-当前实现与验收2026-11-03)。真实模型、外部数据库、完整桌面启动及生产应用仍待各自验收。

## 存储与恢复

应用库保存 Session/Evidence，对话协作和项目资产使用 `analyst_workspace.db` 与配套受管文件，固定收入使用 `analytics_workspace.db`，Harness 与 Task 各有独立存储。当前工作台支持单 Runtime 进程。备份前停止新运行并等待 worker 结束，成套保留应用库、相关分析库与受管文件。具体存储和回滚见 [项目现状](PROJECT_CONTEXT.md) 与关联技术方案。
