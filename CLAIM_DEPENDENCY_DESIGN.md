# 事实、假设与结论依赖：首个内部切片

状态：`CURRENT INTERNAL CORE / PERSISTENT PRODUCT TARGET`

last_verified：2026-10-13（代码与离线自动化；完整门禁结果见 PROJECT_CONTEXT）

## 实施边界

本轮修复后台 Task 创建/读取及过期租约提交，接通注册 SQL/Report Worker 的真实 Evidence Pack 验收，并实现运行期结论依赖内核。没有新增依赖、数据库字段、迁移、公开 API/SSE/MCP 字段、端口或桌面 Task Center。

Task DAG 管理“先执行什么”；Claim Graph 管理“哪些事实/假设支撑结论，以及前提失效后哪些结论需要重验”。两个对象不互相替代。普通会话、固定收入分析与后台 Task 仍是各自已有入口，不强制把所有请求变成后台任务。

## CURRENT：任务可靠性

- Task 所有权读取直接查询 task_id/principal_id，避免在 tasks 表上引用不存在的 run_id。
- HTTP 自定义 steps/plan 的 input 不能覆盖服务器从当前用户与已授权会话确定的 principal_id/session_id；保留其他自定义输入。
- Planner、Verifier 和 Step 的提交在 SQLite 写事务中校验当前 token 与到期时间；Planner/Verifier 到期但尚未重新认领时也拒绝提交。迟到写入不会新增成功状态或验收事件。
- 集成测试直接覆盖任务创建/读取、跨用户隔离、循环拒绝、依赖就绪、重试上限、取消后迟到成功、重新打开任务库与有序事件。

证据：`src/agent_tasks/store.py`、`src/api/routers/tasks.py`、`tests/automated/integration/test_agent_task_runtime.py`。

## CURRENT：应用验收

`QueryRuntimeTaskVerifier` 在已有结构验收之后，从应用数据库读取 SQL Worker 引用的 Evidence Pack，复用当前用户过滤，并要求会话匹配且 verified 为真。Report Worker 不能追加不属于已验收调查的证据引用。证据不存在、跨用户/会话或未验证时进入 NEED_MORE_EVIDENCE，不能进入任务成功。

已有 Step.acceptance_checks 现在执行支持的结构合同：version、require_output、required_output_keys、required_evidence_refs、allowed_output_keys。未知检查不会被静默忽略，而是进入 WAITING_INPUT。自由文字业务验收和因果结论不能靠字段存在判断；它们仍需后续方法合同。

`DeterministicVerifier` 仍是输出结构检查器。生产 FastAPI Task 调度器显式注入 QueryRuntimeTaskVerifier；独立构造 Scheduler 的宿主也必须选择适合自己的验收器，不能把默认结构 PASS 当成业务事实证明。

证据：`src/api/task_runtime.py`、`src/api/main.py`、上述集成测试；测试替代真正模型边界，Task Store、应用 SQLite、Evidence Pack、Router、调度器与确定性 Report Worker 使用真实实现。

## CURRENT：结论依赖内核

`src/agent_harness/claim_graph.py` 提供不可变 ClaimNode、ClaimGraph、EvidenceBinding 和报告投影：

| 对象/状态 | 含义 |
|---|---|
| FACT / HYPOTHESIS / CONCLUSION | 节点角色；角色本身不表示验证通过 |
| VERIFIED | 有节点自身的验收证据，且所需前提当前已验证 |
| HYPOTHESIS | 允许作为有明确不确定性的假设展示；不能提升为确定事实 |
| REJECTED | 本节点被否定，不进入允许输出的报告投影 |
| STALE | 依据/版本已变化，旧验收不能继续使用，须重验 |

规则：

1. 检查节点唯一性、依赖存在和无环；一个结论可以依赖多个前提。
2. 前提均 VERIFIED 不自动验证下游；下游还需要自己的验收证据。只有受信验证层应用 verdict，模型的自我声明不构成证据。
3. 前提被否定、陈述修订或绑定的证据指纹变化，遍历反向依赖，撤销所有受影响下游旧 VERIFIED 状态。无关节点保持可用。
4. 前提恢复后，下游 STALE 保持失效，必须独立重验；证据版本变化或被移除后，旧指纹不能重用来恢复 VERIFIED。旧快照保持不变。
5. 报告投影分别返回 verified、hypotheses、withheld，拒绝/失效内容不能混入确定结论。

Harness 现有 VerificationReport 到 Claim 发布的转换已使用这套内核，拒绝没有自身证据的 VERIFIED Claim。当前调查输入仍是结果支撑的叶子 Claim；没有新增自由提交依赖图的协议。

证据：`src/agent_harness/verification.py`、`tests/automated/unit/agent_harness/test_claim_graph.py`。循环/缺失依赖、条件假设、传递失效、版本变化、局部重验、旧快照与发布门禁均有测试。

## TARGET 与限制

- Claim Graph 当前只在运行期内存中工作，不具备跨会话持久化、发布版本、审核记录或前端追溯。
- EvidenceBinding 保存引用/指纹，不自动扫描数据源变化；新指纹由调用方提供。这个内核不能证明提供者的证据内容正确。
- 当前 Harness 发布接入的是叶子 Claim，通用模型提案 → 有依赖结论 → 方法验证 → 人工审核的产品链路尚未形成。
- 普通 Legacy 的 Grounding 标记和 verified 字段仍保持已有行为，不能用本轮 Task 门禁替代其语义。
- 数值一致、口径确认、数学贡献与因果证明是不同验收，当前固定收入切片不宣称因果归因能力。

后续持久化需要先定稿节点/证据版本、所有权、状态机、迁移、回滚与统一发布 writer；新的 API、审核入口及存储格式按 AGENTS.md 的高影响变更规则给出方案并明确授权。

## 回滚与知识维护

应用数据库、Task v3 和 Harness 存储格式保持不变。撤回本轮代码和新测试即可回退，无需删除数据或逆向迁移；回退会恢复原租约与验收缺陷，不能作为生产可靠性保障。

本轮同步 PROJECT_CONTEXT、Agent Mode 的当前边界和文档导航，不修改 AGENTS.md。漂移触发器：Task Store/调度器、Evidence Pack 读取或 verified 语义、Claim 依赖/指纹合同、公开协议或持久化接线变化。
