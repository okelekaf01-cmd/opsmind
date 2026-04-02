# Agent 编排四项修复：从结构性问题到工程落地

> 这篇文章记录的不是"我发现了几个 bug"，而是一次对 Agent 编排层做系统审查之后，真正看清了哪些地方是在用"侥幸"撑着的，然后一项一项把它们改掉的过程。

---

## 一、问题是怎么被看见的

做 LLM 应用开发有一个很常见的处境：

系统已经能跑。用户能提问，Agent 能调工具，图表也能出来。看起来没什么大问题。

但如果你不满足于"能跑"，开始认真看每一个失败场景是怎么发生的，你会发现有一类问题特别隐蔽——

**它不是功能缺失，而是架构上的一种脆弱性。**

在一次参考 Claude Code 源码的架构对比分析之后，我重新审视了 OpsMind 的编排层，识别出三个结构性问题。它们在简单场景下不会暴露，但在真实的企业使用场景下，会稳定地造成失败。

下面逐一拆解。

---

## 二、问题一：迭代上限在数据库场景下刚好用完

OpsMind 的 ReAct Agent 有一个 `max_iterations = 6` 的硬上限。

这个设计本身是合理的。无限循环比截断更危险。

问题在于：**6 这个数字是按文件分析场景设计的，没有考虑数据库分析路径。**

数据库分析的标准路径是：

```
get_db_schema (1) → execute_sql (2) → get_data_info (3) → plan_analysis (4) → execute_analysis (5)
```

5 步工具调用，刚好在 6 轮内完成——但这是零容错的。任何一步失败需要重试，就直接触发上限。而 `get_data_info` 在这条路径里其实是冗余的：`execute_sql` 的返回值里已经包含了列名，根本不需要再单独读一次。

上限触发后会发生什么？Agent 进入"噪声压缩"模式，把工具结果浓缩成摘要，然后让 LLM 在信息残缺的状态下生成结论。用户看到的是一个空洞的回答，而不是图表和洞察。

**修复方案：两步并行解决。**

一是把 `max_iterations` 从 6 改为 10，给复杂路径足够的空间，同时保留时间预算机制（`AGENT_TOTAL_TIMEOUT_SECONDS`）作为真正的安全网；

二是在 system prompt 中告诉 LLM：`execute_sql` 成功后可以直接调 `plan_analysis`，返回值里的列名已经够用，不需要再绕一圈 `get_data_info`。

这两个改动加在一起，数据库分析路径从"零容错"变成了"有一次重试余地"。

---

## 三、问题二：chart_plan 透传——一个隐藏的可靠性陷阱

这是这次审查里发现的最值得写的问题。

`plan_analysis` 负责制定分析计划，`execute_analysis` 负责执行。为了把计划从前者传到后者，当前的设计是：

> plan_analysis 把完整的 `chart_plan` 和 `table_plan`（包含所有图表类型和列映射）放进返回值，LLM 再把它们原样传给 execute_analysis。

这个设计在流程图上看起来很干净。但它有一个关键假设：**LLM 会把复杂 JSON 对象原样传递，不会改动任何字段。**

这个假设不成立。

LLM 在序列化工具调用参数时，会对复杂对象做各种处理：

- 精简嵌套字段（把 `{"status": "ok", "x_col": "日期", "y_col": "销售额"}` 简化成 `{"x_col": "日期", "y_col": "销售额"}`，丢掉 `status` 字段）
- 重写字段名（把 `x_col` 改成 `x_axis`，因为它觉得这更"规范"）
- 双重 JSON 转义（嵌套 JSON 字符串在序列化时变成转义字符，解析失败）

任何一种情况发生，`execute_analysis` 内部解析列映射时就会出错，最终表现是图表渲染失败，或者用了错误的列。

这就是为什么"图表属性映射出错"这个问题从来没有被真正解决过——修好一个列名，下次又出现另一个字段丢失。根因不在列名选择，在于传递本身是不可靠的。

**修复方案：不要让 LLM 透传大型 JSON。**

`plan_analysis` 把完整计划存入服务端的 `_session_plans` 字典，只给 LLM 返回一个 8 位的 `plan_id`：

```python
plan_id = uuid.uuid4().hex[:8]
self._session_plans[plan_id] = {
    "chart_plan": result.get("chart_plan", {}),
    "table_plan": result.get("table_plan", {}),
    "file_path": file_path,
}
```

LLM 调用 `execute_analysis` 时只需传 `plan_id`，handler 内部自己去取计划：

```python
stored = self._session_plans.get(plan_id)
chart_plan = stored["chart_plan"]
table_plan = stored["table_plan"]
```

LLM 再也没有机会改写任何列映射字段。服务端取出的就是 `plan_analysis` 原封不动存进去的那份配置。

这个改动同时做了一个小优化：返回给 LLM 的不再是几百字的 JSON，而是一行 `plan_id` + 图表摘要。context window 更干净，LLM 决策也更清晰。

内存方面，`_session_plans` 最多保留最近 5 个 plan，超出时淘汰最旧的，不存在泄漏风险。

---

## 四、问题三：图表调整的代价太高

用户说"把第一张图改成折线图"。

Agent 怎么处理这个请求？

在修复之前，答案是：重新调用 `plan_analysis`（一次 LLM 调用），重新调用 `execute_analysis`（重新渲染所有图表，再一次 LLM 洞察生成）。

不管用户只想改一张图，系统都要把整个分析流程重跑一遍。

这不是 bug，而是工具设计的缺失。工具箱里只有"全量重规划"和"全量重执行"，没有"局部修改"。

**修复方案：新增 `refine_chart` 工具。**

```
refine_chart(plan_id, chart_type, new_chart_type?, new_column_mapping?)
→ 修改 _session_plans 中该图表的配置
→ 返回同一 plan_id，通知 LLM 直接调 execute_analysis
```

具体逻辑：

- 如果只更新列映射（比如 x 轴换一列），直接合并到现有配置里
- 如果更换图表类型（比如 bar → line），把旧类型从 `chart_types` 列表中替换掉，原有列映射迁移到新类型键下
- 修改完成后 plan 原地更新，plan_id 不变，LLM 用同一个 id 调 `execute_analysis` 即可

路径对比：

| 场景 | 修复前 | 修复后 |
|------|--------|--------|
| 修改图表类型 | plan_analysis + execute_analysis = 2 次 LLM 调用 | refine_chart（无 LLM）+ execute_analysis = 1 次 LLM 调用 |
| 修正列映射 | plan_analysis + execute_analysis = 2 次 LLM 调用 | refine_chart（无 LLM）+ execute_analysis = 1 次 LLM 调用 |
| 渲染失败重试 | plan_analysis + execute_analysis = 浪费 2 轮 | refine_chart + execute_analysis = 定向修正 |

`refine_chart` 本身不调用 LLM，执行几乎是瞬时的。节省的是 `plan_analysis` 那一次规划调用，以及重新渲染所有图表的时间。

---

## 五、Phase 1：SSE 心跳，一个容易被忽视的稳定性问题

前三个问题是功能层面的。这个是连接层面的。

OpsMind 的分析请求有时需要 30 秒甚至更长时间。在这段时间里，SSE 连接如果没有任何数据流动，Nginx 代理或浏览器的空闲超时机制会把连接关掉。用户看到的是请求挂起，或者"连接中断，内容可能不完整"的错误提示。

这个问题在本地开发时不明显（没有 Nginx，超时阈值更宽松），在服务器部署后会稳定复现。

修复很简单，但需要知道 SSE 规范里的一个细节：

**以冒号开头的行在 SSE 规范中是注释行，客户端不会触发 `onmessage` 回调。**

利用这个特性，在后端的事件 generator 里，把原来的阻塞等待改成带超时的等待，超时时发送注释帧：

```python
_HEARTBEAT_INTERVAL = 15.0
while True:
    try:
        item = await asyncio.wait_for(queue.get(), timeout=_HEARTBEAT_INTERVAL)
    except asyncio.TimeoutError:
        yield ": heartbeat\n\n"  # 注释帧，前端不可见
        continue
```

每 15 秒确认一次连接存活，不影响任何业务逻辑，不在聊天界面产生任何输出。

---

## 六、这次改动的本质是什么

回顾这四项修复，表面上看是四个独立的点：一个数字、一个 ID 替换、一个新工具、一段心跳代码。

但它们指向同一个方向：

**把原来依赖"LLM 自律"或"侥幸运行"撑着的地方，换成可预期的工程保证。**

- `max_iterations` 不够用，是没有对真实路径建模
- chart_plan 透传，是把数据完整性寄托在 LLM 的序列化行为上
- 没有 `refine_chart`，是工具设计只考虑了"全量"路径，没有考虑"局部修改"路径
- 没有心跳，是假设网络连接永远不会因为空闲而断掉

每一项单独来看都不致命，合在一起，它们构成了一个在复杂场景下很容易失败的系统。

做 Agent 产品最难的部分，可能正是这些"能跑但不稳"的中间地带。功能实现了，演示也过了，但真实用户在真实场景下遇到的问题，往往就藏在这里。

---

## 七、改动文件一览

| 文件 | 改动内容 |
|------|---------|
| `src/agent.py` | max_iterations 6→10；新增 `_session_plans`；plan_analysis 存 plan_id；execute_analysis 改用 plan_id；新增 refine_chart 工具和 handler；system prompt 更新 |
| `src/api/routers/chat.py` | event_generator 改为带超时等待，超时发心跳注释帧 |
