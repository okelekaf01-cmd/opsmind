# OpsMind 项目简历描述

## 项目一：OpsMind 企业智能运营助手

### 项目简介
基于 LLM + ReAct Agent 架构的企业级智能数据分析平台，支持自然语言交互、多轮对话、智能图表生成，服务于财务、人力、增长、政务四大业务领域。

---

### 简历版本 A：架构师视角（突出架构设计）

**项目名称**：OpsMind 企业智能运营助手  
**技术栈**：Python / DeepSeek LLM / ReAct Agent / Plotly / Streamlit / SQLite  
**项目角色**：架构设计 & 核心开发

**架构设计亮点**：

1. **ReAct Agent 架构设计**
   - 自主设计并实现基于 ReAct (Reasoning + Acting) 模式的智能代理架构
   - 通过 Tool Calling 机制实现 LLM 自主决策，替代传统硬编码 Pipeline
   - 支持 RAG/DATA/MIXED 三种意图的动态识别与混合处理
   - 设计最大 6 轮迭代循环，实现"思考-行动-观察"闭环

2. **三维意图识别系统**
   - 设计 primary（路由）× domain（业务领域）× logic（分析逻辑）三维分类体系
   - 定义 10 种分析逻辑模式（ACHIEVING/COMPOSITION/FLOW/DISTRIBUTION 等）
   - 实现上下文注入机制，将业务背景知识动态注入 LLM Prompt

3. **配置驱动的图表生成架构**
   - 设计 CHART_RENDER_SPEC 渲染规范，定义 35+ 种图表的字段约束
   - 实现"LLM 图表类型判断 → LLM 列映射配置 → 配置驱动绘制"两阶段流程
   - 通过 Schema 验证机制确保配置完整性，代码量减少 50%

4. **多轮对话上下文管理**
   - 设计会话级上下文持久化方案（SQLite + 内存双层缓存）
   - 实现 LLM 驱动的对话摘要压缩，支持长对话场景
   - 设计文件-会话关联机制，支持多文件切换分析

**项目成果**：
- 图表类型从 15 种扩展至 35+ 种，覆盖 10 种分析场景
- 意图识别准确率 > 95%，支持混合意图处理
- 代码重构后维护成本降低 50%，新增图表只需配置无需改代码

---

### 简历版本 B：技术深度视角（突出技术实现）

**项目名称**：OpsMind 企业智能运营助手  
**技术栈**：Python / DeepSeek LLM / OpenAI Function Calling / Plotly / Streamlit  
**项目角色**：核心开发

**核心技术实现**：

1. **ReAct Agent 引擎**
   ```python
   # 核心架构：Think → Act → Observe 循环
   for iteration in range(max_iterations):
       response = llm.chat(messages, tools=TOOLS, tool_choice="auto")
       if not response.tool_calls:
           return final_answer
       for tool_call in response.tool_calls:
           result = execute_tool(tool_call.name, tool_call.args)
           messages.append(tool_result)
   ```

2. **Tool Calling 工具链设计**
   - `query_knowledge_base`：企业知识库问答（RAG）
   - `get_data_info`：数据结构探测（列名/类型/缺失率/高基数检测）
   - `analyze_data`：完整数据分析（图表+表格+洞察）

3. **LLM Prompt 工程**
   - 设计领域背景知识注入模板（DOMAIN_CONTEXT / LOGIC_CONTEXT）
   - 实现图表字段规范自动生成（从 CHART_RENDER_SPEC 动态构建）
   - 优化温度参数：分类任务 0.1，分析任务 0.7，配置生成 0.05

4. **数据预处理流水线**
   - 诊断 → 清洗 → 衍生属性生成 → LLM 衍生建议
   - 支持缺失值填充、异常值处理（IQR cap）、高基数列检测

**项目成果**：
- 支持 35+ 种交互式图表（子弹图/桑基图/漏斗图/甘特图等）
- 实现配置驱动架构，新增图表类型开发时间从 2 天缩短至 2 小时
- 项目进度 83%，已完成核心功能开发

---

### 简历版本 C：产品视角（突出业务价值）

**项目名称**：OpsMind 企业智能运营助手  
**技术栈**：Python / LLM / Streamlit / Plotly  
**项目角色**：技术负责人

**项目背景**：
企业运营人员日常需要处理大量数据分析任务，传统 BI 工具学习成本高、操作复杂。本项目旨在通过自然语言交互降低数据分析门槛。

**核心功能**：
1. **智能问答**：支持政策/制度/流程等知识库问答
2. **数据分析**：上传 Excel/CSV，自然语言描述需求，自动生成图表和洞察
3. **多轮对话**：支持上下文关联的连续提问
4. **专业图表**：35+ 种图表，覆盖进度达成、结构占比、流转损耗等 10 种分析场景

**技术亮点**：
- 采用 ReAct Agent 架构，LLM 自主选择分析路径
- 三维意图识别（路由×领域×逻辑），精准理解用户需求
- 配置驱动图表生成，支持快速扩展

**业务价值**：
- 数据分析效率提升 10 倍（从小时级到分钟级）
- 零代码操作，降低 80% 学习成本
- 支持 4 大业务领域（财务/增长/人力/政务）

---

### 面试问答准备

#### Q1: 为什么选择 ReAct Agent 架构？

**回答要点**：
1. **灵活性**：传统 Pipeline 是硬编码的路由规则，无法处理混合意图。ReAct 让 LLM 自主决策，支持 RAG+DATA 混合查询
2. **扩展性**：新增功能只需定义 Tool，无需修改核心逻辑
3. **可观测性**：tool_calls_log 记录完整决策链，便于调试和优化

#### Q2: 三维意图识别的设计思路？

**回答要点**：
1. **primary**：一级路由，区分知识问答(RAG)和数据分析(DATA)
2. **domain**：业务领域（财务/增长/人力/政务），注入领域背景知识
3. **logic**：分析逻辑（达成/结构/流转/分布等），决定图表类型推荐
4. **价值**：三维分类比单一分类提供更精准的上下文，提升分析准确性

#### Q3: 配置驱动架构的设计过程？

**回答要点**：
1. **问题发现**：generate_charts() 代码膨胀至 800 行，职责混乱
2. **根因分析**：配置生成和绘制逻辑耦合
3. **方案设计**：分离配置生成(_generate_chart_config)和绘制(generate_charts)
4. **实现细节**：CHART_RENDER_SPEC 定义字段约束，LLM 生成配置，Schema 验证
5. **成果**：代码量减少 50%，新增图表只需配置

#### Q4: 项目中遇到的最大挑战？

**回答要点**：
1. **挑战**：LLM 生成的列映射配置不稳定，经常使用不存在的列名
2. **解决**：
   - 设计 CHART_RENDER_SPEC 明确字段约束
   - 实现 Schema 验证机制（必填字段检查 + 列名有效性检查）
   - 在 Prompt 中注入数据上下文（列名列表 + 统计信息）
3. **成果**：配置有效率从 60% 提升至 95%

---

### 项目亮点关键词（用于简历标签）

```
# 架构设计
ReAct Agent | Tool Calling | 三维意图识别 | 配置驱动架构 | 上下文管理

# 技术实现
LLM Prompt 工程 | Function Calling | Schema 验证 | 数据预处理流水线

# 业务价值
35+ 图表类型 | 10 种分析场景 | 4 大业务领域 | 零代码分析

# 工程质量
代码重构 | 职责分离 | 可扩展性 | 可观测性
```

---

### 项目链接（建议添加）

- GitHub: [项目地址]
- 技术博客: [博客地址]
- 在线演示: [演示地址]
