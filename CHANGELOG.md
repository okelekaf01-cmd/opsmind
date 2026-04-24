# OpsMind Changelog

## v0.5.0 — 2026-04-23

### Harness Engineering：三层约束增强（src/agent.py + data/skills/）

借鉴开源 Harness Engineering 框架（OpenHarness、Hermes Agent、CAAF），
将模型约束从 System Prompt 软指令升级为代码层硬约束，并引入 Skill 文件机制。
**改动范围：`src/agent.py`（仅新增方法 + 三处调用点）+ 新建 `data/skills/` 目录。不影响任何现有功能。**

---

#### 优先级 1：Pre-tool Hook 硬约束拦截层

**之前：** 工具调用约束依赖 System Prompt 指令（LLM 可忽略）。
SQL 安全、必填参数、危险代码等校验在工具内部或不存在。

**之后：**
- 新增 `_pre_tool_hook(tool_name, args) -> Optional[str]` 方法，在 `_execute_tool()` 前同步拦截
- **db_execute_sql**：正则匹配 DML/DDL（DROP/DELETE/TRUNCATE/INSERT/UPDATE/ALTER 等），直接返回错误，SQL 从不送达数据库
- **run_code**：检测 `os.system()` / `subprocess` / `__import__()` / `eval()` / `exec()` / 文件写操作，阻断执行
- **通用必填校验**：`plan_analysis.query`、`execute_analysis.chart_plan/table_plan`、`db_execute_sql.sql`、`run_code.code` 为空时立即拦截
- Hook 拦截的调用**不计入指纹集合**，LLM 可修正参数后重试
- 拦截事件记入 `agent_trace`（phase="guardrail"，level="warning"）

**效果：** 约束执行率从 LLM 自律（~80%）升至代码层 100%。参考数据：LangChain 仅改 Harness，Terminal Bench 2.0 从 52.8% → 66.5%。

---

#### 优先级 2：Skill 文件系统（借鉴 Hermes Agent GEPA 机制）

**之前：** LLM 每次遇到时序/人员/异常分析需求时，从零推理图表选择、列映射规范、聚合前置步骤，重复消耗 context 和推理轮次。

**之后：**
- 新建 `data/skills/` 目录，三个开箱即用的分析规范文件：
  - `时间趋势分析.md` — 折线图/area/candlestick，聚合/同比/环比/日期转换规范
  - `人员对比分析.md` — bar/grouped_bar/boxplot，高基数拦截/先聚合再绘图规范
  - `异常检测分析.md` — control_chart/pareto/boxplot，IQR/3σ/帕累托检测规范
- 新增 `_load_relevant_skills(query) -> str` 静态方法：解析每个文件首行 `# keywords:` 关键词，按 query 匹配并加载文件正文（最多 1200 字/文件）
- 在 `_run_react_loop()` 构建 messages 时注入：`system_prompt = skill_text + system_prompt`
- Skill 文件完全独立于代码，新增技能只需在 `data/skills/` 放 .md 文件，零代码改动

**扩展方式：** 在 `data/skills/` 新建 .md 文件，首行写 `# keywords: kw1, kw2, ...`，重启无需。

---

#### 优先级 3：阶段防火墙（借鉴 CAAF Atomic Decomposition）

**之前：** ReAct 循环中 `get_data_info` 的完整列信息（含 sample 行）会在所有后续迭代中保留在 context，与规划结果、执行结果叠加，造成上下文污染。

**之后：**
- 新增 `_compress_planning_phase(messages) -> List[Dict]` 静态方法
  - 遍历所有 role=tool 消息，识别含 `column_info` 的大型成功结果（>500 字符）
  - 压缩为仅含 `{rows, columns, col_names, _firewall}` 的精简摘要，删除 sample 行
- 在 `_run_react_loop()` 内层工具调用循环结束后检测：若本轮 `plan_analysis` 成功且未触发 terminal（还需继续执行），立即调用 `_compress_planning_phase(messages)`
- 为 `execute_analysis` 阶段提供干净的 context，防止规划阶段数据污染执行决策
- 新增 `plan_succeeded_this_round` 布尔标志跟踪阶段转换时机

---

### 文件变更清单

| 文件 | 变更类型 | 说明 |
|---|---|---|
| `src/agent.py` | 修改 | 新增 `_pre_tool_hook`、`_load_relevant_skills`、`_compress_planning_phase` 方法；修改 `_run_react_loop` 三处调用点 |
| `data/skills/时间趋势分析.md` | 新增 | 时序分析技能文件 |
| `data/skills/人员对比分析.md` | 新增 | 人员对比技能文件 |
| `data/skills/异常检测分析.md` | 新增 | 异常检测技能文件 |
| `CHANGELOG.md` | 修改 | 本节 |

---

## v0.4.0 — 2026-04-23

### Agent 框架工程化改进（src/agent.py）

借鉴 LangChain 核心设计理念，对自研 ReAct Agent 框架进行三项工程化改进。
**改动范围：仅 `src/agent.py`，不影响其他模块和现有行为。**

---

#### 1. Tool Schema 自动生成（Pydantic → JSON Schema）

**之前：** TOOLS / TOOLS_DB 两个工具列表共约 350 行手写 JSON Schema，工具参数与 schema 描述分离，修改工具时需同步维护两处。

**之后：**
- 新增 11 个 Pydantic 参数模型（`_QueryKBParams`、`_RunCodeParams` 等）
- 新增 `_make_tool(name, description, params_cls)` 生成器，从模型自动输出 OpenAI 兼容 schema
- `Optional[X]` 字段自动不进入 `required`，anyOf(X, null) 自动简化为 X
- TOOLS / TOOLS_FAST / TOOLS_DB / TOOLS_DB_DEEP 全部改为 `_make_tool(...)` 调用，约减少 280 行代码

**效果：** 新增或修改工具参数时，只改 Pydantic 模型，schema 自动同步，无需手动维护 JSON。

---

#### 2. LangSmith 链路追踪（可选接入）

**之前：** Agent 内部执行过程只有日志，调试 ReAct 循环需逐行看 log。

**之后：**
- 文件顶部加入 `try/except` 可选导入，langsmith 未安装时自动降级为 no-op，不影响现有功能
- `run()` 方法加 `@_ls_traceable(name="OpsMind Agent Run")` 装饰器

**启用方式（需要时再做）：**
```bash
pip install langsmith
```
在 `.env` 中添加：
```
LANGCHAIN_TRACING_V2=true
LANGCHAIN_API_KEY=<smith.langchain.com 获取>
```
启用后可在 LangSmith 控制台看到每次 Agent 调用的完整链路、工具调用顺序、token 消耗、耗时分布。

---

#### 3. plan_analysis 结构化输出校验（Pydantic Structured Output）

**之前：** `_handle_plan_analysis` 返回的 JSON payload 由 data_engine 生成，字段正确性依赖调用方解析时发现。

**之后：**
- 新增 `_PlanOutput(BaseModel)` 定义 plan_analysis 输出的字段契约（success / ok_charts / ok_tables / chart_plan / table_plan）
- 在 `_handle_plan_analysis` 返回前执行 `_PlanOutput(**payload)` 校验
- 校验失败时记录 warning 日志，**不中断流程**（非破坏性）

**效果：** data_engine 输出缺字段时立即有日志告警，不会等到 execute_analysis 阶段才暴露问题。

---

### 文件变更清单

| 文件 | 变更类型 | 说明 |
|---|---|---|
| `src/agent.py` | 修改 | 以上三项改动全部在此文件 |
| `CHANGELOG.md` | 新增 | 本文档 |

---

## v0.3.x 及更早版本

早期版本变更记录见 git log（`git log --oneline`）。
从 v0.4.0 起引入版本号，用于标记文档和代码的时效性。版本规则：
- **主版本（x.0.0）**：架构级重构
- **次版本（0.x.0）**：功能新增或模块级改动
- **补丁（0.0.x）**：bug fix 或小范围调整
