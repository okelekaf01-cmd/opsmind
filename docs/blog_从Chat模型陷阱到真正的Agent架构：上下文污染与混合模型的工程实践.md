# 从 Chat 模型陷阱到真正的 Agent 架构：上下文污染与混合模型的工程实践

> 这篇文章不是在聊某一次优化，而是在聊一个认知转变——从"疯狂堆功能"回到"把主流程做对"，以及我为什么认为这才是一个产品真正成熟的标志。

---

## 一、被 Chat 模型骗了很久

我用的是 DeepSeek，OpenAI 兼容接口，调用方式极其简单。

简单本身是一个陷阱。

当你只需要 `client.chat.completions.create(model="deepseek-chat", messages=messages)` 就能让系统"跑起来"，你很容易把这个模型当成一个万能胶——路由分类用它，Agent 规划用它，工具失败反思用它，多步结果综合也用它。

它确实都能做。每一步单独测试，效果不差。

但当你把这些步骤真正串成一个 ReAct 循环，问题就开始出现了：

- 第 3 轮迭代，模型开始重复调用相同的工具
- 第 4 轮，它明明有了结论，却还在向前推
- 第 5 轮，它在回答里开始出现上一轮失败工具的幻觉

这不是模型本身的问题。这是**架构设计的问题**：同一个 Chat 模型被同时用于规划、执行调度和结论生成，没有任何角色分离，没有上下文管理，只有越来越脏的 messages 数组。

---

## 二、真正的问题：上下文污染

在我 OpsMind 的 Agent 实现里，每轮工具调用结束后，结果会原文追加进 `messages`：

```python
messages.append({
    "role": "tool",
    "tool_call_id": tc.id,
    "content": tool_result   # 原始 JSON，几千字符
})
```

`plan_analysis` 会返回完整的 `chart_plan` 和 `table_plan`，包含所有图表的列映射配置。  
`execute_analysis` 会返回洞察文本、图表列表、清洗报告。  
`get_data_info` 会返回所有列的统计信息。

到第 3 轮迭代，messages 数组里已经有 3 条完整 JSON 工具结果，可能超过 8000 tokens。而模型在生成下一步决策时，需要从这堆原始结构化数据里自己筛选有用信息。

这不是 Chat 模型擅长的事情。

更糟糕的是，我最初实现的"压缩"（方案 D）只在**超过最大迭代次数之后**才触发。这等于说：模型在整个有效执行期间，都在一个越来越脏的上下文里工作；只有在它已经失控之后，我们才开始清理。

这是一个典型的**被动防御**设计——等问题暴露再处理，而不是在问题出现之前主动管理。

---

## 三、去看别人怎么做的

有个机会让我去看了另一个成熟的 Agent 系统的源码（claude-code-haha，即 Claude Code 的源码）。

它处理上下文污染的方式让我印象深刻——不是一个补丁，而是一条有序的**5 层压缩流水线**，在每次 LLM 调用前依序执行：

```
1. applyToolResultBudget()    → 单条 tool result 超 50KB → 写磁盘，消息里只留 2KB 预览
2. snipCompactIfNeeded()      → 历史片段裁剪
3. microcompactMessages()     → 距上次消息 >1小时 → 清除过期 tool result
4. applyCollapsesIfNeeded()   → 上下文折叠
5. autocompact()              → 整体超限时 → 用轻量模型对旧消息做摘要，替换原始内容
```

关键不是每一层的具体实现，而是整体设计思路：**压缩是主动的、逐轮的，不是被动的、超限才触发的。**

它在每次把 messages 送给 LLM 之前，都会清理一遍。不是因为快爆了才清，而是因为干净的上下文是好决策的前提。

这是一个完全不同的认知：**上下文管理不是兜底机制，而是 Agent 执行的基础设施。**

---

## 四、我做了什么改动

理解了差距之后，我对 `agent.py` 做了三件事：

### 1. 角色分离：推理模型 + 快速模型

原来两次 LLM 调用全部用 `deepseek-chat`：

```python
# 主循环：每轮决策
response = self._get_client().chat.completions.create(
    model="deepseek-chat", ...
)

# 终局：最终文案生成
final_response = self._get_client().chat.completions.create(
    model="deepseek-chat", ...
)
```

现在：

```python
# __init__ 中配置
self._plan_model = os.getenv("AGENT_PLAN_MODEL", "deepseek-reasoner")
self._fast_model = os.getenv("AGENT_FAST_MODEL", "deepseek-chat")

# 主循环：推理模型负责规划决策
response = self._get_client().chat.completions.create(
    model=self._plan_model, ...
)

# 终局：快速模型负责生成最终文案
final_response = self._get_client().chat.completions.create(
    model=self._fast_model, ...
)
```

规划和文案生成是两种完全不同的认知任务。前者需要推理能力——理解当前状态、判断还缺什么、决定下一步调用哪个工具。后者只需要流畅的文字生成。

让推理模型去写文案是浪费；让 Chat 模型去做多步规划是强人所难。

### 2. 每轮主动压缩：`_prepare_messages_for_llm()`

新增了一个静态方法，在每次 LLM 调用前执行：

```python
@staticmethod
def _prepare_messages_for_llm(messages: List[Dict]) -> List[Dict]:
    COMPRESS_THRESHOLD = 1500
    KEEP_RECENT = 2

    tool_indices = [i for i, m in enumerate(messages) if m.get("role") == "tool"]
    compress_set = set(tool_indices[:-KEEP_RECENT]) if len(tool_indices) > KEEP_RECENT else set()

    result = []
    for i, msg in enumerate(messages):
        if i in compress_set and len(msg.get("content", "")) > COMPRESS_THRESHOLD:
            compressed = OpsMindAgent._compress_old_tool_result(msg["content"])
            result.append({**msg, "content": compressed})
        else:
            result.append(msg)
    return result
```

逻辑非常简单：最近 2 条工具结果保留原文（LLM 的当前决策依赖最新结果），更早的超过 1500 字符就压缩。

### 3. 精准压缩：`_compress_old_tool_result()`

压缩不是截断，而是字段提取：

```python
@staticmethod
def _compress_old_tool_result(content: str) -> str:
    data = json.loads(content)

    keep_keys = {
        "success", "status", "error",
        "rows", "columns", "data_shape",
        "ok_charts", "skip_charts", "ok_tables",
        "charts_generated", "failed_charts", "table_types",
        "mode", "filename", "truncated",
    }
    summary = {k: v for k, v in data.items() if k in keep_keys}

    for text_key in ("insight_summary", "answer"):
        if text_key in data:
            val = str(data[text_key])
            summary[text_key] = val[:200] + "…" if len(val) > 200 else val

    summary["_compressed"] = True
    return json.dumps(summary, ensure_ascii=False)
```

一条 `execute_analysis` 的原始结果可能有 3000 字符，压缩后只剩 200 字符——但 `charts_generated`、`failed_charts`、`ok_tables` 这些 LLM 做决策真正需要的字段全部保留。

---

## 五、从"疯狂加功能"到"把主流程做对"

回头看这半年，OpsMind 的开发节奏是这样的：

- 先跑通基础流程
- 加知识库，加数据分析，加图表推荐
- 加交互式图表，加宽表检测，加数据清洗
- 加 DB 直连，加报告生成，加 Skill 快捷工具
- 再加，再加……

每加一个功能，系统看起来就更强大一点。演示效果很好。但我在这个过程里欠下了一笔技术债：

主流程的质量在下降，因为我在往一个不够稳固的地基上堆楼层。

这次停下来还债，让我意识到一件事：

**功能堆叠解决的是"能不能做"的问题，架构优化解决的是"能不能一直做好"的问题。**

前者适合产品早期快速验证，让用户看到价值、给出反馈。后者是产品进入稳定迭代期之后必须面对的事。

一个对产品生命周期没有感知的工程师，会把两个阶段的工作混为一谈——在该做架构的时候还在堆功能，或者在该快速出货的时候陷进细节优化。

而真正的架构能力，不只是知道怎么写好的代码，还包括**知道什么时候该停下来把基础夯实**。

---

## 六、任务分配与架构设计

这次改动背后还有一个更深的认知：**模型分工就是任务分配，任务分配就是架构设计。**

把所有工作都交给同一个 Chat 模型，和把所有工作都交给同一个人做，犯的是同样的错误——你以为这样最省事，但你实际上是在让一个不够专精的角色承担超出他能力范围的责任。

推理模型适合处理：状态判断、路径规划、失败反思、多步协调。  
快速模型适合处理：文本生成、格式化输出、简单分类、短回复。

分开之后，每个模型都在自己最擅长的位置工作，上下文也因为主动压缩而保持干净。整个 ReAct 循环不再依赖同一个模型的"运气"，而是依赖明确的职责分工。

这不是一个复杂的改动——改了不到 80 行代码。  
但它背后的认知转变，花了很长时间。

---

> 好的产品不是功能最多的产品。  
> 好的 Agent 不是工具最多的 Agent。  
> 好的架构不是最复杂的架构。  
>
> 它们都是**在对的时间做了对的事情**的结果。
