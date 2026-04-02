# PRD：Agent 鲁棒性升级计划

**版本**：v2.0  
**日期**：2026-04-01  
**来源**：Claude Code 源码分析 + Agent 编排结构审查  
**范围**：`src/agent.py` · `src/api/main.py` · `frontend/`

---

## 背景

OpsMind Agent 存在两类问题：

1. **编排结构性问题**：在真实使用场景（尤其是数据库分析）下会直接导致功能失败，优先级最高
2. **工程稳定性问题**：在部署和长会话场景下影响体验，参考 Claude Code 源码识别出 6 项改进点

本 PRD 将两类问题统一排期，按影响程度排优先级。

---

## 目标

| 目标 | 当前状态 | 改进后 |
|------|---------|--------|
| **数据库分析完整执行** | 6 轮上限在 DB 工作流下刚好用完，常在最后一步截断 | 上限扩至 10，DB 流程 100% 能跑完 |
| **图表属性映射准确率** | plan→execute JSON 透传，LLM 常精简或改写字段导致映射错误 | plan 存服务端，execute 只传 plan_id，消除 LLM 透传 |
| **图表迭代调整效率** | 图表不满意须重跑全流程，消耗 3-4 轮配额 | 新增单图重绘工具，1 轮完成调整 |
| 长对话连接稳定性 | SSE 无心跳，容易静默断连 | 心跳检测 + 自动重连，会话不中断 |
| 超长 context 处理 | 硬上限截断，不感知 token | prompt_too_long 错误触发精准压缩 |
| 用户操作效率 | 每次需要重新描述需求 | 预设 Skill 模板一键触发常用分析 |

---

## 需求详情

---

## Part A：编排核心修复（直接影响功能完整性）

---

### P0 · Fix 1：放宽迭代上限 + 优化 DB 工作流路径

**问题根因**

当前 `max_iterations = 6`（[src/agent.py:250](src/agent.py#L250)）。标准数据库分析路径：

```
get_db_schema (1) → execute_sql (2) → get_data_info (3) → plan_analysis (4) → execute_analysis (5)
```

恰好消耗 5 轮，任何一步失败重试即触发上限。上限触发后方案D压缩上下文，LLM 在"不知道 execute_analysis 还没跑"的情况下生成空洞结论。

**方案**

#### Fix 1.1：上限从 6 改为 10

```python
# src/agent.py L250
max_iterations: int = 10  # 原来 6
```

10 轮覆盖最复杂的混合场景（KB查询 + DB查询 + 数据分析 + 重试 1 次），同时保留安全网。

#### Fix 1.2：`execute_sql` 成功后跳过 `get_data_info`

`execute_sql` 的返回值已包含列名、行数、样本数据（注册为 session 数据集时写入）。`get_data_info` 对已注册数据集是冗余调用，可省 1 轮。

在 `_handle_execute_sql()` 返回结果中补充 schema 摘要字段，并在 system prompt 中说明：

```
"execute_sql 成功后，返回值已包含数据结构摘要，无需再调用 get_data_info，
 可直接调用 plan_analysis。"
```

**改动文件**：`src/agent.py`  
**改动范围**：
- L250 修改默认值，1 行
- `_build_system_prompt()` 补充说明，约 +3 行
- `_handle_execute_sql()` 返回值补充 schema 摘要，约 +15 行

**验收标准**
- [ ] 完整 DB 分析路径（schema → sql → plan → execute）在单次请求内完成
- [ ] sql 执行失败后重试，总轮次不超过 10
- [ ] 原有文件分析路径行为不变

---

### P0 · Fix 2：消除 plan_analysis → execute_analysis JSON 透传

**问题根因**

当前 `execute_analysis` 要求 LLM 把 `plan_analysis` 返回的完整 `chart_plan`、`table_plan` JSON 对象原样传入（[src/agent.py:157-163](src/agent.py#L157)）。LLM 在序列化 `arguments` 时会：
- 精简嵌套字段（丢掉列映射细节）
- 重写 key 名（`x_col` → `x_axis`）
- 双重 JSON 转义导致解析失败

这是当前"图表属性映射出错"最主要的来源，比 LLM 选错列更根本。

**方案**

#### Fix 2.1：plan 存服务端 session，execute 只传 plan_id

**后端改动**（`src/agent.py` + `src/api/routers/chat.py`）：

1. `_handle_plan_analysis()` 执行完毕后，将 `chart_plan` / `table_plan` 以 `plan_id`（UUID）为 key 存入 session 级内存 dict（`session_plans: Dict[str, Dict]`，挂载在 Agent 实例或 session context 上）

2. 返回给 LLM 的结果改为：
```json
{
  "plan_id": "a3f7c2d1",
  "chart_count": 3,
  "table_count": 2,
  "chart_summary": ["趋势折线图(销售额/月份)", "分组柱状图(部门/人数)", ...],
  "next_step": "调用 execute_analysis(plan_id='a3f7c2d1') 执行渲染"
}
```

3. `execute_analysis` 的工具 schema 改为只接受 `plan_id`（必填）+ `file_path` + `query`，移除 `chart_plan` / `table_plan` 参数

4. `_handle_execute_analysis()` 内部用 `plan_id` 从 session dict 取回完整 plan，原样传给 `DataAnalysisEngine`

**工具 schema 变更对比**：

```python
# 改前
"required": ["file_path", "query", "chart_plan", "table_plan"]

# 改后
"required": ["file_path", "query", "plan_id"]
```

**plan 存储生命周期**：session 结束时清理，同一 session 内最多保留最近 5 个 plan（避免内存无限增长）。

**改动文件**：`src/agent.py`  
**改动范围**：
- `TOOLS` 中 `execute_analysis` schema，约 -15 / +5 行
- `_handle_plan_analysis()` 返回值处理，约 +20 行
- `_handle_execute_analysis()` 入参解析，约 +10 行
- `OpsMindAgent.__init__()` 新增 `_session_plans` dict，约 +3 行

**验收标准**
- [ ] 图表列映射准确率（chart_plan 字段完整传入 DataAnalysisEngine，无 LLM 二次改写）
- [ ] `execute_analysis` 不再要求 LLM 传 chart_plan / table_plan
- [ ] plan_id 在同一 session 内可复用（用于 Fix 3 的图表重绘）

---

### P1 · Fix 3：新增单图重绘工具 `refine_chart`

**问题根因**

当前图表调整路径：`plan_analysis` → `execute_analysis` → 用户不满意 → 重新 `plan_analysis` → 重新 `execute_analysis`，消耗 3-4 轮配额，且会重新生成所有图表（包括用户满意的那些）。

**方案**

#### Fix 3.1：新增 `refine_chart` 工具

```python
{
  "name": "refine_chart",
  "description": "修改单张图表的类型或列映射并重新渲染。用于：图表类型不合适、轴映射出错、需要换用不同字段。不重新生成其他图表。",
  "parameters": {
    "plan_id": "str, 来自 plan_analysis 的 plan_id",
    "chart_index": "int, 要修改的图表序号（从 0 开始）",
    "new_chart_type": "str, 可选，新的图表类型",
    "new_column_mapping": "object, 可选，新的列映射 {x_col, y_col, color_col 等}"
  }
}
```

#### Fix 3.2：实现逻辑

1. 从 `_session_plans[plan_id]` 取出 chart_plan
2. 按 `chart_index` 定位并修改指定图表的配置
3. 只重新渲染该图表，调用 `DataAnalysisEngine` 的单图渲染路径
4. 返回新图表的 SSE 事件
5. 更新 `_session_plans[plan_id]` 中该图表的配置（保持 plan 最新）

**改动文件**：`src/agent.py`，`src/services/data_engine.py`  
**改动范围**：
- `TOOLS` 新增 `refine_chart` schema，约 +30 行
- `_handle_refine_chart()` 新增 handler，约 +50 行
- `DataAnalysisEngine` 需暴露单图渲染入口（当前 `generate_all_charts` 是全量渲染），约 +30 行

**验收标准**
- [ ] 用户说"把第一张图改成折线图"，agent 只重新渲染该图，不影响其他图表
- [ ] refine 后 plan 更新，后续再次 refine 基于最新配置
- [ ] `chart_index` 越界时返回明确错误

---

## Part B：工程稳定性改进

---

### P0 · Phase 1：SSE 连接稳定性

**问题**  
当前 `src/api/main.py` 的 SSE 端点在没有数据时不发送任何内容。客户端（浏览器 / Nginx 代理）在长分析任务（30s~2min）期间因超时静默断开，用户看到请求挂起或空白。

**方案**

#### 1.1 后端：SSE 心跳

在 `src/api/main.py` 的 SSE generator 中，每 **15 秒**发送一个注释帧（不影响前端解析逻辑）：

```
: heartbeat\n\n
```

实现方式：`asyncio.wait_for` + 超时后注入心跳帧，继续等待下一个 chunk。

**改动文件**：`src/api/main.py`  
**改动范围**：SSE 路由 generator 函数，新增 heartbeat 逻辑，约 +20 行

#### 1.2 前端：断线重连

在 `frontend/` 的 SSE 消费侧（chat 页面），检测 `EventSource` / `fetch` 连接关闭事件，触发重连：

- 重连策略：指数退避，1s → 2s → 4s → ... → 30s 上限
- 重连携带 `Last-Event-ID`（需后端支持序列号，Phase 2 实现）
- 当前阶段：重连后重新发起请求（不恢复进度，但不丢失连接）
- UI 状态：显示"重新连接中..."提示，成功后自动消失

**改动文件**：`frontend/app/chat/`（具体文件待定位）  
**改动范围**：SSE fetch 封装，约 +30 行

**验收标准**  
- [ ] 分析任务执行 60 秒，连接不中断
- [ ] 断网 5 秒后恢复，客户端自动重连并继续接收
- [ ] 心跳帧不在聊天界面产生任何可见输出

---

### P0 · Phase 2：Token 感知的 Reactive Compaction

**问题**  
当前 `src/agent.py` 的上下文压缩（方案D）在**第 6 轮**硬触发，与实际 token 数量无关：
- 短对话（每轮工具返回很少）6 轮根本不会超限，压缩是浪费
- 长数据（大 DataFrame / 大 insight）可能 3 轮就超限，但没有触发

**方案**

#### 2.1 捕获 `context_length_exceeded` 错误

DeepSeek API（OpenAI 兼容）在 prompt 过长时返回：
```json
{
  "error": {
    "code": "context_length_exceeded",
    "message": "..."
  }
}
```

在 `agent.py` 的 API 调用层捕获此错误，触发压缩后**立即重试**（不计入 iteration 次数）。

#### 2.2 压缩策略（复用现有方案D，改为按需触发）

现有方案D逻辑（`L287-313`）保持不变，但触发时机改为：

```
原来：iteration >= max_iterations - 1 时压缩
改为：
  1. 正常情况不压缩，保留完整上下文
  2. 捕获 context_length_exceeded 时立刻压缩，重试
  3. max_iterations 硬上限保持不变（作为安全网）
```

#### 2.3 Token 使用量日志

从 API 响应的 `usage` 字段记录每轮的 `prompt_tokens` / `completion_tokens`，写入 audit log，便于后续分析哪类查询最耗 token。

**改动文件**：`src/agent.py`  
**改动范围**：
- `run()` 方法内 API 调用的异常处理，约 +25 行
- 压缩触发条件调整，约 -5 / +10 行
- token usage 日志，约 +10 行

**验收标准**  
- [ ] 发送超长 context 查询时，agent 自动压缩后重试，不报错给用户
- [ ] 短对话（≤3 轮）不触发压缩
- [ ] audit log 包含每轮 token 用量

---

### P1 · Phase 3：工具结果大小截断

**问题**  
`get_data_info` / `analyze_data` 等工具的返回内容可能非常大（完整的 DataFrame 概况、图表 base64、长篇 insight），全部堆入 messages 列表会快速消耗 context window。

**方案**

#### 3.1 工具结果阈值配置

在 `agent.py` 顶部定义：
```python
TOOL_RESULT_MAX_CHARS = 4000  # 超过此长度则文件化
```

#### 3.2 结果文件化

对每个工具的返回值，在加入 messages 前检查长度：

```python
def _maybe_truncate_result(tool_name: str, result: str) -> str:
    if len(result) <= TOOL_RESULT_MAX_CHARS:
        return result
    # 将完整结果写入 /tmp/opsmind_tool_results/{uuid}.txt
    # 返回: "[结果已存储，路径: /tmp/.../xxx.txt，摘要: {result[:500]}...]"
```

#### 3.3 摘要保留策略

文件化时，结果前 **500 字符**仍保留在 context 中作为摘要，确保 LLM 不会对结果一无所知。

**改动文件**：`src/agent.py`  
**改动范围**：工具执行后的结果处理逻辑，约 +30 行

**验收标准**  
- [ ] `get_data_info` 返回 200 列的宽表时，context 中只保留摘要
- [ ] 文件化的结果可通过路径被后续工具读取（如需要）
- [ ] 短结果（< 4000 字符）行为不变

---

### P1 · Phase 4：预设 Skill 模板

**问题**  
用户每次需要月报、部门对比分析等常用场景，都需要重新描述需求，效率低、描述质量不稳定。

**方案**

#### 4.1 Skill 定义格式

在 `src/skills/` 目录下，每个 Skill 是一个 YAML 文件：

```yaml
# src/skills/monthly_report.yaml
name: monthly-report
display_name: 月度运营报告
description: 生成指定月份的运营数据分析报告，包含核心指标、趋势和异常洞察
icon: 📊
arguments:
  - name: month
    label: 月份
    placeholder: "2026-03"
    required: true
  - name: department
    label: 部门（可选）
    placeholder: "全公司"
    required: false
prompt_template: |
  请为 {month} 生成运营月报{dept_clause}。
  包含：核心指标概况、环比趋势、异常分析、改进建议。
  要求：先查询相关考核制度，再拉取数据进行分析，最后生成报告。
```

#### 4.2 Skill 触发入口

- **聊天界面**：输入框旁增加"快捷分析"按钮，展开 Skill 列表
- **选择 Skill**：弹出参数填写表单（根据 YAML arguments 自动生成）
- **提交**：将 `prompt_template` 渲染后作为用户消息发送

#### 4.3 内置 Skill 清单（初版）

| Skill | 触发词 | 参数 |
|-------|--------|------|
| 月度运营报告 | 月报 | month, department |
| 部门对比分析 | 部门对比 | metric, period |
| 异常排查 | 异常分析 | metric, threshold |
| 数据概况 | 数据速览 | （无，直接分析当前数据源） |

**改动文件**：
- 新增 `src/skills/` 目录及 4 个 YAML 文件
- 新增 `src/api/routers/skills.py`（返回 Skill 列表）
- `frontend/app/chat/`：UI 入口 + 参数表单

**验收标准**  
- [ ] 点击"月报"技能，填写月份后一键发送
- [ ] 技能列表通过 API 动态加载，增加技能无需改前端
- [ ] 技能参数不填写时，提示"必填项"而非报错

---

### P2 · Phase 5：SSE 断点续传（序列号追踪）

> 依赖 Phase 1 完成后实施

**问题**  
Phase 1 的重连会重新发起请求，导致 Agent 重新执行（浪费 token，可能产生重复结果）。

**方案**

#### 5.1 后端：事件序列号

每个 SSE 事件携带 `id` 字段：
```
id: 42
data: {"type":"text","content":"分析完成"}

```

Agent 的输出流存入 Redis（或内存 dict），key 为 `session_id`，value 为事件列表。

#### 5.2 客户端：Last-Event-ID

重连时携带 `Last-Event-ID: 42`，后端从第 43 条事件开始回放，不重新执行 Agent。

**改动文件**：`src/api/main.py`，`frontend/app/chat/`  
**改动范围**：中等，需引入短期事件存储

**验收标准**  
- [ ] 断网 30 秒内恢复后，输出从断点继续，无重复内容
- [ ] Agent 不重新执行（无重复 token 消耗）

---

## 不纳入范围

以下参考项评估后认为当前阶段不适合实施：

| 功能 | 原因 |
|------|------|
| 工具并发执行 | 需重构 agent 主循环，风险较大；当前性能瓶颈在 LLM 调用而非工具执行 |
| 完整 Hook 系统 | 架构级改动，当前规模无必要；`business_context` 参数方案已满足联动需求 |
| 成本计算 / 配额追踪 | 内部工具，暂无计费需求 |

---

## 实施顺序

```
Week 1  ───  Fix 1（迭代上限 + DB 路径优化）        ← P0，1 行改动，立刻见效
Week 1  ───  Fix 2（消除 plan JSON 透传）            ← P0，直接修复图表映射错误根因
Week 1  ───  Phase 1（SSE 心跳 + 前端重连）          ← P0，可与 Fix 1/2 并行
Week 2  ───  Fix 3（单图重绘工具）                   ← P1，依赖 Fix 2 的 plan_id 机制
Week 2  ───  Phase 2（Token 感知压缩）               ← P1
Week 3  ───  Phase 3（工具结果截断）                 ← P1，改动小
Week 3  ───  Phase 4（Skill 模板）                   ← P1，前后端均有工作量
Week 4  ───  Phase 5（SSE 断点续传）                 ← P2，依赖 Phase 1
```

---

## 风险

| 风险 | 概率 | 缓解 |
|------|------|------|
| Fix 1：上限放大导致某些问题场景死循环更长 | 低 | 时间预算保护（AGENT_TOTAL_TIMEOUT_SECONDS）独立于轮次，是最终兜底 |
| Fix 2：plan_id 跨 session 复用导致 plan 错乱 | 低 | plan_id 与 session_id 绑定，跨 session 的 plan_id 无效 |
| Fix 2：session_plans 内存无限增长 | 中 | 每个 session 最多保留最近 5 个 plan，LRU 淘汰 |
| Fix 3：单图重绘时 DataAnalysisEngine 无单图入口 | 中 | 需在 data_engine.py 新增单图渲染方法，是该项最大工作量 |
| 心跳帧被前端误解析为消息 | 低 | SSE 注释帧（`: heartbeat`）规范上不触发 `onmessage` |
| Reactive compaction 触发后重试仍超限 | 低 | 压缩后仍超限则返回"上下文过长，请开启新对话"提示 |
| Skill 模板参数注入导致 prompt injection | 中 | 参数值做白名单校验（日期格式/部门名称长度限制） |
| 事件存储（Phase 5）内存泄漏 | 中 | TTL 设为会话结束后 5 分钟自动清理 |
