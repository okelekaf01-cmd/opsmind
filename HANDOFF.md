# OpsMind 对话交接

> 快照日期：2026-08-19  
> 用途：新对话开始时快速恢复当前工程上下文。  
> 事实优先级：当前代码与测试 > `PROJECT_CONTEXT.md` > 本文档。发现漂移时先验证，不要沿用旧结论。

## 1. 新对话第一步

1. 阅读 `AGENTS.md`，它是项目级 Agent 规则唯一来源。
2. 执行 `git status --short --branch`，保护当前大规模 dirty worktree。
3. 阅读 `PROJECT_CONTEXT.md` 和本文件。
4. 架构任务再阅读 `AGENT_HARNESS_ARCHITECTURE_EVOLUTION.md`；测试任务阅读 `TESTING.md`。
5. Windows 后端统一使用现有 Conda 环境 `opmind`，解释器为 `D:\anaconda\envs\opmind\python.exe`。不要新建 venv，不要重新下载已有依赖。

禁止使用 `git reset --hard`、`git clean`、`git checkout --` 或其他会覆盖现有修改的命令。当前没有为本轮工作创建 Git commit。

## 2. 产品方向

OpsMind 的目标是 **Local-first Data Warehouse Code Agent**：以数据项目和数仓上下文为背景，既能调查数据、生成可验证结论，也能辅助用户建立和维护本地数仓。线上部署只用于预览，本地工作环境是主产品形态，不引入 Redis 作为默认依赖。

目标产品对象是：

```text
Data Project + Task + Run + Evidence + Artifact
```

Web、未来 CLI、MCP 和其他 Adapter 应复用统一 Runtime/Service 契约，不能复制 Agent 业务逻辑。

## 3. 当前主架构

- 主应用：FastAPI + Next.js + DuckDB + 独立 Docker Sandbox。
- 生产入口：`src/runtime/` 中的进程级 `QueryRuntime`。
- Legacy 兼容：`src/main_workflow.py` 和 `src/agent.py`；默认查询仍走 Legacy executor。
- 数据隔离：DataSpace；通常一个 DataSpace 对应一个 DuckDB 文件。
- 数仓知识层：semantic、relation、quality。
- SQL 安全边界：`src/services/db_engine.py`；所有数据库入口必须复用只读安全链。
- Harness：`src/agent_harness/`，已完成 Stage 0-7 本地 Capability Preview。

Harness 主要模块：

| 模块 | 职责 |
|---|---|
| `protocol.py` / `kernel.py` | 不可变 Run State、类型化动作、合法转换、预算和取消 |
| `journal.py` | 单进程短生命周期 Event Journal |
| `tools.py` | Capability Tool Gateway、策略、幂等、输出上限和失败分类 |
| `investigation.py` | Investigation Graph 与订单/退款净收入垂直切片 |
| `context.py` | 有界 Context Compiler、Manifest 和 Artifact 引用 |
| `persistence.py` | 本地 SQLite RunStore、Event、Checkpoint、Interrupt/Resume、审批和回执 |
| `verification.py` | 确定性优先 Verifier Registry 和有界验证循环 |
| `warehouse_build.py` | 本地 DuckDB Profile、Architect、Approval、Stage、Test、Publish、Recovery、Rollback |
| `workers.py` | 受权限、预算、并发和证据门禁控制的 Specialist Worker |
| `service.py` | Investigation、Warehouse 和 Worker 的统一组合根 |
| `runtime_executor.py` | Harness 到现有 `QueryRuntime` 的 opt-in executor |

## 4. Stage 0-7 状态

| 阶段 | 状态 | 当前边界 |
|---|---|---|
| Stage 0 Golden Eval | 本地完成 | 10 项 Fake Golden；真实 Legacy 模型 baseline 未运行 |
| Stage 1 Protocol/Kernel | 完成 | 状态、转换、预算、取消、等待输入、Legacy sidecar |
| Stage 2 Tool Gateway | 完成 | catalog/read SQL 等能力受 CapabilityGrant 控制 |
| Stage 3 Investigation | 垂直切片完成 | 当前确定性 Planner 只支持 Golden 订单/退款净收入域 |
| Stage 4 Context/Persistence | 本地完成 | SQLite checkpoint/resume；无分布式 lease |
| Stage 5 Verification | 完成 | 关键数字必须有独立证据，失败可触发补证据或 REPLAN |
| Stage 6 Warehouse Build | Service 完成 | 仅本地 DuckDB；尚无公开 HTTP/CLI 产品入口 |
| Stage 7 Worker | 能力完成、默认关闭 | 生产启用仍需真实 Eval 证明收益 |

三月净收入澄清已经实现并验证三种口径：订单日期归属、退款处理日期归属、2024-03-31 月末累计。不要再把澄清后的请求回退成全周期净收入。

## 5. Runtime 启用与回滚

默认行为不变：

```text
OPSMIND_AGENT_RUNTIME 未设置 -> legacy
```

本地显式启用 Harness Preview：

```powershell
$env:OPSMIND_AGENT_RUNTIME = "harness"
# 可选；默认位于应用数据库同目录
$env:OPSMIND_HARNESS_RUN_STORE = "D:\path\to\harness_runs.db"
```

只有显式 `mode="investigate"` 且 Planner 支持的目标进入 Investigation Graph；其他 mode 或不支持的目标安全回退 Legacy。

回滚：删除 `OPSMIND_AGENT_RUNTIME`，或设置为 `legacy`，然后重启进程。不迁移 Legacy 会话数据库，不需要 Redis。

## 6. 测试基线

2026-08-18 最终验证：

- Python 编译检查通过。
- Golden Fake Eval：10/10。
- Fast：187/187。
- Coverage：187/187。
- 全仓库 statement + branch 综合覆盖率：30.0%。
- `src/agent_harness` 综合覆盖率：72.1%。
- `src/runtime/query_runtime.py`：94.3%。

统一命令：

```powershell
& 'D:\anaconda\envs\opmind\python.exe' scripts\test.py doctor --profile fast
& 'D:\anaconda\envs\opmind\python.exe' scripts\test.py golden --runner fake
& 'D:\anaconda\envs\opmind\python.exe' scripts\test.py fast
& 'D:\anaconda\envs\opmind\python.exe' scripts\test.py coverage
```

默认测试清空模型 Key、阻断非 loopback 网络，并将 pytest、Python tempfile、cache 和测试数据放到 `.test-results/`。不要为了跑测试读取 `.env`。真实模型、BIRD、远程数据库和 external benchmark 必须显式 opt-in，本轮没有运行。

## 7. 本轮修复过的问题

- 为运行时检查的 Verification Protocol 补齐 `@runtime_checkable`。
- 补齐 `SQLiteRunStore` JSON 反序列化入口，checkpoint/resume 恢复可用。
- 修正 Context Artifact 摘要测试契约。
- 统一测试入口使用仓库内临时目录，解决受限 Windows 会话的 `tmp_path` 权限错误。
- 修正三月澄清语义，并增加结果级断言和独立 SQL 验证。

## 8. 已知边界

- Harness 是 Preview，不是默认生产路径。
- Investigation Planner 目前是确定性 Golden 垂直切片，不是通用数据 Agent Planner。
- 本地 SQLite RunStore 不等于完整 Product Task/Run 系统，也不支持多进程协调。
- Warehouse Build 与 Worker 只有 Python Service 契约，尚未形成用户可操作的产品流程。
- Worker 默认关闭，尚无真实模型消融数据证明质量、成本或延迟收益。
- 真实 Legacy Golden、Spider 2.0、BIRD 和 DABStep 尚未接入默认门禁。
- 前端仍没有正式 test、lint、typecheck script。
- 全仓库覆盖率 30.0% 不能解释为产品能力覆盖 30%；关键能力应以 Golden 和真实任务成功率衡量。

## 9. 建议下一阶段

优先做 **OpsMindBench 与能力评测扩展**，不要立刻继续增加新 Agent 角色：

1. 把 Golden 从 10 项扩到至少 30 项，覆盖复杂 Schema、口径歧义、错误恢复、证据不足和 Warehouse Build。
2. 用相同 Harness 对比 Legacy 与 Harness，记录任务成功率、5 次稳定性、成本、时延、Tool 调用数和安全违规。
3. 接入 Spider 2.0-DBT/Lite、BIRD Mini-Dev 或 DABStep 子集，形成可公开复现的能力报告。
4. Eval 证明能力后，再把 Warehouse Build 暴露为本地 CLI/API/UI 垂直流程。
5. 产品能力稳定后再做开源审查、安装器、示例项目和发布材料。

## 10. 工作树与安全提醒

当前 `main` 相对 `origin/main` 存在大量已修改、删除和未跟踪文件，包括 Runtime、Harness、测试体系、文档以及其他历史改动。新对话必须把它视为需要保护的工作现场，不得假设未跟踪文件可以删除，也不得回退无法确认归属的修改。

IDE/对话上下文曾暴露过一个疑似 API Key。交接文档不保存该值；继续工作前应确认它已经在服务商后台撤销并轮换。

## 11. 关键文档

- `AGENTS.md`：项目规则和授权边界。
- `PROJECT_CONTEXT.md`：当前已验证事实。
- `PRODUCT_STRATEGY.md`：产品定位与路线。
- `AGENT_CAPABILITY_AND_WAREHOUSE_BUILDER_PRD.md`：产品需求。
- `AGENT_HARNESS_ARCHITECTURE_EVOLUTION.md`：Stage 0-7 架构与实施快照。
- `QUERY_RUNTIME_DESIGN.md`：Runtime 边界。
- `TESTING.md` / `TESTING_STRATEGY.md`：测试入口与策略。
- `README.md`：对外使用说明。
