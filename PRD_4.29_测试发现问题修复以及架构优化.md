# PRD：4.29 测试发现问题修复以及架构优化

> 关联文档：[PRD_DataSpace_Analytics.md](./PRD_DataSpace_Analytics.md) 主线 PRD
> 触发来源：2026-04-29 周期 5 收尾手测（B1-B5 场景）
> 定位：主线 PRD 第六周期补丁式增量，**架构层根治**而非局部 bug 修复

---

## 目标

把 OpsMind 从「SQL 写得准」推进到「**给用户的最终答案可信**」。

主线 PRD 已经把基础设施做到了能跑 37 张真表、能自修复 SQL、能体检结果合理性。但 4.29 手测暴露一个被严重低估的事实——**SQL 之后的"自然语言总结"是整条链路最薄弱、最不可控、用户最直接消费的一环**。本周期的目标就是把这一环拉到与 SQL 同等的可信级别，并把已经发现的两个统计学/语义错误（IQR 错用、CHAT 模式幻觉 schema）和一个可观测性盲区（Sanity 失灵无感知）一并解决。

### 不在本周期的事
- 多模态输入（图片表格识别）
- Agent 跨会话记忆扩展
- KB 自动 incremental update
- 飞书 Bot 富卡片回复

---

## 问题陈述

4.29 手测在已经"基础设施全绿"的状态下，暴露 4 个严重问题。按对用户决策的破坏力排序：

### P0 · LLM 下游解读公然撒谎

B3 MRR 查询：表格 / 图表层正确显示 `mrr_total: US=534438, GB=530091, ...`，下方 LLM 自然语言总结却写"数据集中缺少 MRR 字段，实际展示的是 enterprise_count"。

B1 同类：图表 + 表格正确显示 10 个国家及企业数，LLM 在「数据洞察」段写"由于未提供具体国家名称…无法按国家列出"。

**为什么这是 P0**：
- SQL 错会被 SQLValidator + RepairOrchestrator 兜住
- 结果异常会被 ResultSanityChecker 兜住
- **自然语言总结的事实幻觉没有任何兜底**，直接到用户眼前
- 用户面对「图表正确 vs 文字胡说」会陷入"我该信谁"的认知崩溃——这种产品比"明显报错"更难被信任

### P1 · CHAT 模式自信编造 schema

历史对话出现："当前数据空间中实际存在的表：dim_tenant, fact_order"——`fact_order` 根本不存在（实际是 `fact_subscription`）。LLM 没调任何 KB / DB 工具，凭训练先验硬答；后续用户明确说"列出所有表名"才走真查询，列出正确的 7 张。

根因：CHAT 模式没有"涉具体 schema 名词必须工具调用"的强制约束，LLM 默认走"流畅 + 自信"路径。

### P2 · IQR 截断错用于聚合结果

"各国企业数"查询返回 10 行国家级聚合数据，系统又对 `enterprise_count` 列跑了一遍 IQR 异常值截断，把 SG 的真实值 62 静默改写成 59.12。

根因：`_handle_outliers` 被无差别应用于所有数值列，没有"原始明细 vs 聚合结果"的区分。这不是 bug 是架构问题——把"数据治理"和"查询响应"耦合在了同一条流水线上。

### P3 · Sanity 层在实战中几乎不触发

LLM 在生成 SQL 阶段已经够聪明（问"上个月新增"自己就加 WHERE），导致 ResultSanityChecker 三条规则在真实流量里基本不触发。短期看是好事（少打扰），长期看：
- 没人能确认 sanity 链路是否真的接好了
- 某天 sanity 失效（依赖模块改名 / 配置漂移）也无人感知
- 这是"沉默的失效"——比报错更危险

---

## 解决方案

四个问题的根本归宿，是**同一个产品理念升级**：

> **从"AI 生成的回答可能正确"转向"AI 生成的每一条事实主张都必须有数据出处"。**

这个理念落到架构上是 4 个相互衔接的能力建设阶段，外加一条可观测性主线。

```
用户 query
   │
   ▼
[Stage A · Schema-Aware Routing]   ← 解决 P1
   │
   ▼
[ReAct Agent 生成 SQL]
   │
   ▼
[执行 SQL → result_df]
   │
   ▼
[Stage C · 数据治理与查询解耦]      ← 解决 P2
   │
   ▼
[Stage B · 事实卡 + Grounding Verifier] ← 解决 P0（核心创新）
   │
   ▼
[渲染层]
   │
   ▼
[Stage D · Sanity 可观测性 + 角色升级]  ← 解决 P3
```

---

### 阶段 A · Schema-Aware Routing 与命名实体校验（解决 P1）

**目标**：彻底消除"LLM 凭训练先验编造表名 / 字段名"的可能性。

**前置说明：RAG 模式当前职责现状（影响本阶段作用域）**

本 PRD 立项时核查代码现状：
- RAG 当前**只做文档型问答**（请假流程、加班补偿制度、政策话术等纯文本知识）
- ExperienceStore 经验库**目前只写不读**（DATA 模式 SQL 成功后会 upsert，但全 src 目录无任何 search/recall 调用）
- 因此 RAG **没有承担"分析经验复用"的角色**

基于此现状本阶段范围内的处理策略：
- **DATA 模式**：必须强制走 SCHEMA Router + NER Guard + 事实卡（Stage B）
- **RAG 模式**：不引入事实卡（无数字事实可校验），但**仍需过 NER Guard**——以防 RAG 输出"根据 fact_order 表的政策..."这种伪装成文档答案的 schema 幻觉
- **未来扩展**：若后续接通 ExperienceStore 读侧、RAG 开始复用历史分析经验，再单独评估是否引入 RAG 专用的弱版事实卡

**Sub-A1 · Router 增加 SCHEMA 维度**

主线 router 当前为 RAG / DATA / CHAT 三类。新增 SCHEMA 类。

触发关键词（中英混合，可扩展配置化）：
- 表 / table / 哪些表 / 表名 / table list
- 字段 / 列 / column / schema / 结构
- 能 join / 关联 / 主键 / 外键
- 这个数据空间里有什么 / 数据有哪些

SCHEMA 类的处理流程**绕开 LLM 自由发挥**：
1. 强制走 `db_list_tables` + 必要时 `kb_get_table_overview`
2. 用模板化方式渲染答案（"当前数据空间共 N 张表：..."）
3. LLM 只负责对模板补充自然语言润色，不参与"决定有哪些表"

**Sub-A2 · 命名实体强校验（NER Guard）**

任何 LLM 生成的回答（包括 CHAT/RAG/DATA 三类）发送给用户前，必须过一道命名实体校验：

1. 提取回答中所有像 schema 标识符的 token：
   - 匹配 `^(fact|dim|stg|tmp|raw|ods|dws|ads)_\w+` 等数仓常见前缀
   - 匹配 snake_case 多段词
   - 匹配反引号 / 中括号包裹的标识符
2. 在当前 DataSpace 的 KB 中查这些 token 是否真实存在
3. 处理策略：
   - 全部命中 → 放行
   - 部分未命中 → 在回答中给未命中的 token **加红色波浪线 + tooltip** "此名称在当前数据空间未找到，可能为 LLM 幻觉"
   - 未命中比例 > 50% → 直接拦截，回炉重生成（最多 2 次）

**Sub-A3 · CHAT 模式 system prompt 硬约束**

CHAT 模式 system prompt 增加：

> 你不能凭记忆回答任何关于本数据空间的具体表名 / 字段名 / 数值。
> 任何此类问题必须先调用 db_list_tables / kb_search / db_describe_table。
> 违反此约束的回答会被系统拦截，且会被记录为 LLM 失信事件。

涉 schema 关键词时，OpenAI tool_choice 强制 `required`，不让 LLM 走"直接回答"分支。

---

### 阶段 B · 事实卡 + Grounding Verifier（解决 P0，本周期核心创新）

**目标**：把 LLM 从"自由作家"约束成"填证据卡的填表员"，从架构层根除文字幻觉。

**Sub-B1 · 事实卡 Schema 设计**

放弃让 LLM 直接输出 markdown 散文这种范式。所有自然语言总结改为先输出结构化事实卡：

```json
{
  "key_findings": [
    {
      "claim_id": "f1",
      "claim_text": "美国 (US) 的 MRR 最高",
      "evidence": {
        "source": "result_table",
        "row_index": 0,
        "columns": {
          "country": "US",
          "mrr_total": 534438
        }
      }
    },
    {
      "claim_id": "f2",
      "claim_text": "前三名国家 MRR 总和占整体 78%",
      "evidence": {
        "source": "computed",
        "formula": "(534438 + 530091 + ?) / total",
        "inputs": [
          {"row_index": 0, "col": "mrr_total"},
          {"row_index": 1, "col": "mrr_total"},
          {"row_index": 2, "col": "mrr_total"}
        ]
      }
    }
  ],
  "narrative_template": "本期数据共 {N} 个国家。{f1.claim_text}（{f1.evidence.columns.mrr_total}），{f2.claim_text}。",
  "data_quality_notes": [
    "本次结果未做异常值截断（聚合结果默认禁用）"
  ]
}
```

**关键约束**：
- LLM **不能在 narrative_template 里直接写数字**，所有数字必须用 `{f1.evidence.columns.mrr_total}` 引用
- 任何 claim 必须有 evidence
- evidence 类型只允许 `result_table` / `computed` / `kb_lookup` 三种

**Sub-B2 · GroundingVerifier 后端校验器（规则先行 + LLM 兜底的级联模式）**

新建模块 `src/services/grounding_verifier.py`，对每张事实卡做对账。**采用两段级联，绝大多数 query 在第一段就跑完，只有规则不能确定的 claim 才进入第二段，避免无谓的 LLM 调用成本**。

**第一段：纯规则校验（毫秒级、零 LLM 成本）**

1. **直接引用类**（`source: result_table`）：
   - 在 result_df 里查 `df.iloc[row_index][col]`
   - 与 evidence.columns.value 对比，允许浮点容差
   - 不一致 / 行不存在 → claim 标记 `unverified`

2. **计算类**（`source: computed`）：
   - 把 inputs 中所有引用解析回真实值
   - 重新执行 formula（限定为 +/-/*/比例 这几种安全运算）
   - 与 claim_text 中的数值对比

3. **KB 引用类**（`source: kb_lookup`）：
   - 查 KB 中该实体（表 / 字段 / 关系）是否存在
   - 不存在 → unverified

4. **数字白名单**（兜底扫描）：
   - 扫描最终渲染的 narrative，提取所有 4 位以上数字
   - 必须能在 result_df 里 grep 到（容差匹配）
   - 任何"野生"数字 → unverified

**第二段：LLM 兜底校验（仅当第一段判 unverified 时触发）**

第一段判 `unverified` 的 claim 不立刻标红，先丢给 cheap LLM 二次评估：

- 输入：当前 claim 的 `claim_text` + result_df 摘要（前 N 行 + 列名 + dtype）+ 第一段失败原因
- 任务：判断该 claim 是否在语义上被 result_df 支持（处理"定性结论"如"增长强劲"、"集中度高"这类规则查不出的主张）
- 输出：`{verdict: "supported" | "unsupported", reason: "..."}`
- LLM 判 supported → claim 转为 `verified_by_llm`（弱验证）
- LLM 判 unsupported → claim 维持 `unverified`，进入降级渲染

**为什么级联而不并行**：绝大多数 claim 是"数字事实"，规则查 100% 够用，0 LLM 成本；只有少数定性结论才需要 LLM。级联模式让平均成本接近 0，而不是每条 claim 都翻倍调用。

**Sub-B3 · 渲染策略与降级**

| 校验结果 | 渲染行为 |
|---------|---------|
| 全部 verified | 正常渲染为正文 |
| 部分 unverified | unverified 部分加 ⚠️ 红框标注"此结论无数据支持" |
| unverified 比例 > 30% | 整段总结打回 LLM 重生成（携带失败原因，最多 2 次） |
| 重试仍失败 | 降级为"只展示表格 + 一句话标题"，不输出总结 |

**Sub-B4 · 上下文严格切片（消除污染）**

事实卡生成 LLM 的 prompt 必须严格切片：
- ✅ 只放当前 query 的 result_df（前 N 行 + 列名 + dtype）
- ✅ 只放当前 query 的 cleaning_report
- ✅ 只放当前 query 的 SQL 与 query 文本
- ❌ 禁止放历史 message
- ❌ 禁止放上一题的 chart_config / table_config
- ❌ 禁止放 session-level 状态

---

### 阶段 C · 数据治理与查询解耦（解决 P2）

**目标**：把"数据清洗"完全下沉到 ingest 阶段，查询结果绝对只读。

**Sub-C1 · 摘除 query 链路上的 outlier 处理（feature flag 默认关闭）**

`src/services/data_engine.py` 中：
- `_handle_outliers` 函数本体**保留**，加默认参数 `enabled=False`
- 调用方不再主动调用，但代码留在原位
- 同时新增配置项 `data_engine.outlier_handling_enabled: bool = false`（JSON 配置）作为总开关
- 平时跑：开关关着 → 不会再误改聚合结果（解决 SG=62 被静默改写为 59.12 的问题）
- 万一未来某场景确实需要异常值截断 → 改配置打开即可，不需要重写
- 同步从 `prepare()` 默认行为里移除 outlier capping
- `cleaning_report` 中的 `outliers` 字段变为"ingest 阶段记录的检测结果"，不再表示"已对此次查询做截断"

**为什么不直接删代码**：保留代码以备未来需要时复用，避免后续如果发现"某些场景确实需要异常值截断"时还要重新实现。git history 虽然能找回，但需要时不一定记得去哪个 commit 翻。

**Sub-C2 · ingest 阶段的 outlier 标记（新增能力）**

DatasetIngestor 入库时对 raw 表做 outlier 检测，**不修改值**，只新增标记列：
- `_is_outlier_<col>: bool`（每个数值列一个）
- 元数据存入 KB QualityProfile

这样未来用户想查"排除异常值后的版本"，是**显式 SQL 选择**：
```sql
SELECT * FROM tbl WHERE NOT _is_outlier_mrr
```
而不是系统偷偷改值。

**Sub-C3 · 查询结果只读契约**

明确架构原则并在代码层强制：
- query 后的 DataFrame 进入 chart/table/summary 三条管道时，**禁止任何 in-place 修改值**
- 允许的操作：选列、选行、聚合、排序、重命名
- 不允许的操作：填充、截断、变换值
- 在 `analyze()` 关键节点加 assert 守卫

**Sub-C4 · 必要时双值显示（保险机制）**

万一未来某条链路确实需要变换值（如对数变换辅助可视化）：
- 永不覆盖原值，新增列存调整后值
- UI 表格双列并排：`原始值 | 调整后值（理由）`
- 事实卡的 evidence 永远引用原值

---

### 阶段 D · Sanity 可观测性与角色升级（解决 P3）

**目标**：让 sanity 链路的健康状态可量化、可告警，并把它从"被动兜底"升级为"主动事实校验"。

**Sub-D1 · Grounding Rate 仪表盘（核心指标）**

新增产品级指标 **Grounding Rate** = 通过 GroundingVerifier 的 claim 数 / 生成的总 claim 数。

- 仪表盘按天 / 按 DataSpace 聚合
- 加入 `/api/health/grounding` 端点
- 阈值告警：
  - GR < 95% 黄色预警
  - GR < 85% 红色告警 + 自动收集失败 case 入 review queue

**Sub-D2 · Sanity 金丝雀池**

`tests/canary/test_sanity_canary.py` 维护一组 hand-crafted 查询，覆盖每条 sanity rule：
- result_empty rule：3 个正例（必触发）+ 3 个反例（必不触发）
- join_inflation rule：3 + 3
- missing_filter_hint rule：3 + 3
- GroundingVerifier rule（Stage B 新增后纳入）：3 + 3
- （未来加入的 rule 同等待遇）

**调度策略：分两步走，优先零依赖**

- **第一步（起步阶段）**：金丝雀做成普通 pytest 用例，**人工触发**——上线前 checklist 必跑 `pytest tests/canary/`，每次发版前看一眼 sanity 链路状态。零成本零依赖
- **第二步（产品稳定后）**：升级为 **Linux systemd timer**，每天定时跑一次，结果写入仪表盘。**不引入任何 Python 调度库**（不引入 APScheduler / Celery / GitHub Actions），只用 OS 自带的 systemd 配置文件

任一阶段验收口径相同：
- 正例触发率 = 100%
- 反例触发率 = 0%
- 任一不达标 → 告警 "Sanity rule X 可能已失效"

**Sub-D3 · Sanity Coverage 仪表盘**

每条 sanity rule 暴露：
- 近 7 天真实流量触发次数
- 近 7 天金丝雀触发率
- 最近一次触发时间戳

某条 rule 7 天内真实流量 0 触发 + 金丝雀也 0 触发 → 告警"该 rule 可能已死代码化"。

**Sub-D4 · Sanity 角色升级（融入 Grounding 主链路）**

把 ResultSanityChecker 的语义升级为"答案前置体检 + 后置事实校验"：
- **前置体检**（保留现状）：SQL 形状检查（join 膨胀嫌疑、缺过滤等）
- **后置体检**（新增）：调用 GroundingVerifier，把"自然语言总结的事实主张是否被 result_df 支持"也纳入 sanity 框架

这样 sanity 不再是 99% 时间睡觉的"空气保险"，而是**每条回答必过的强制关卡**。触发率会上升到接近 100%，可观测性立得住。

---

## 通用约束（贯穿四个阶段）

延续主线 PRD 的反过拟合约束：

- ✅ 所有规则 / 阈值 / 关键词列表必须配置化，不能 hardcode CloudWork 特征
- ✅ 事实卡 schema 与具体业务无关，对任何数仓通用
- ✅ NER Guard 的 schema 标识符模式可扩展，不绑定 `fact_*/dim_*` 命名约定
- ❌ 不得为修复 B1-B5 具体问题写"如果 query 包含 MRR 则 ..."这种 hack
- ❌ 不得在 grounding 校验里硬编码任何具体表名 / 字段名

---

## 实施分期

按依赖排序为 4 个执行阶段（Stage B 依赖 Stage C 的"结果只读"才能信任 evidence；Stage A 与 Stage C 互不依赖可并行）。**不设时间表，每个阶段验收信号达成即进入下一个**：

### 执行阶段 1（A + C 并行）

- **Stage A**：Router 加 SCHEMA 类、NER Guard 模块、CHAT 模式强约束 prompt
- **Stage C**：data_engine 摘除 outlier 调用（feature flag 默认关闭）、加查询结果只读 assert、DatasetIngestor 增加 outlier 标记列
- **验收信号**：
  - B2 IQR 误改场景（"各国企业数 SG=62"）跑 100 次 0 复现
  - "fact_order 不存在"类 schema 幻觉在 NER Guard 单测上 0 通过
  - 现有 215 测试保持全绿

### 执行阶段 2（Stage B）

- 事实卡 Pydantic schema 定义
- 事实卡生成 prompt（含上下文严格切片规则）
- GroundingVerifier 实现（规则先行 + LLM 兜底级联）
- 渲染层降级策略（标红 / 重生成 / 退化为表格 + 标题）
- **验收信号**：
  - B1/B3 文字幻觉场景（MRR 字段不存在 / 国家名缺失）100 次复测 0 复现
  - 在自建金丝雀池上 GroundingRate ≥ 95%

### 执行阶段 3（Stage D）

- 金丝雀池 pytest 用例（每条 sanity rule 3 正例 + 3 反例 + 新增 GroundingVerifier rule）
- Grounding Rate SQLite 持久化 + `/api/health/grounding` 路由
- 前端仪表盘页面（Next.js 新增 admin/grounding 页）
- ResultSanityChecker 角色升级（融入 GroundingVerifier 后置体检）
- **验收信号**：
  - 仪表盘上线，Grounding Rate 与 Sanity Coverage 可见
  - 所有 sanity rule 在金丝雀池上 100% 通过
  - 上线前 checklist 加入 `pytest tests/canary/`

### 执行阶段 4（端到端联调与验收）

- B1 / B2 / B3 三大手测场景全场景复测
- 真实 CloudWork 37 表跑通验收用例
- 主线 PRD 已有 215 测试 + 本周期新增金丝雀测试全绿
- 整理本周期文档与团队同步

---

## 验收指标

### 功能性
- B1 / B3 文字幻觉场景 100 次复测 0 复现
- B2 IQR 误改场景 100 次复测 0 复现
- "fact_order 不存在"类 schema 幻觉 0 复现
- 215 / 215 自动化测试保持全绿
- 新增金丝雀测试 100% 通过

### 可观测性（产品级新指标）
- **Grounding Rate ≥ 95%**（核心指标，决定产品可信度）
- Sanity Coverage 仪表盘上线，每条 rule 触发率可见
- Grounding Rate < 阈值时自动告警 + 失败 case 自动入 review queue

### 性能
- 事实卡 + GroundingVerifier 引入的额外延迟 < 单次 query 总时长的 15%
- NER Guard 引入的额外延迟 < 100ms

---

## 风险与缓解

### 风险 1：事实卡范式让 LLM 输出僵化、丧失"分析师感"
**缓解**：narrative_template 仍允许 LLM 自由组织语言，约束的只是"数字必须引用、不能凭空写"。文风灵活性不受影响。

### 风险 2：GroundingVerifier 误判（valid claim 被标 unverified）
**缓解**：
- 浮点容差、字符串归一化（trim、case、全半角）严格设计
- 失败 case 全部入 review queue，每周人工审核误判率
- 误判率 > 5% 触发规则调整

### 风险 3：Stage C 摘除 outlier 后某些图表观感变差（极值拉偏 y 轴）
**缓解**：
- 图表层可单独引入"显示用 zoom"（不改值，只改视觉范围）
- 用户可显式查询"排除异常值版本"

### 风险 4：GroundingVerifier 第二段 LLM 兜底成本失控
**缓解**：
- 设计上是"规则失败才进 LLM"的级联模式，绝大多数 query 在第一段就跑完 0 LLM 成本
- 加 metrics 监控"LLM 兜底触发率"，超过阈值（如 30%）说明事实卡 schema 设计需要调整或规则覆盖不足
- LLM 兜底统一走 cheap 模型（不用主 chat 模型）

---

## 已决议事项（PRD 立项时确认）

PRD 写作过程中识别到 6 个关键设计决策点，已与产品负责人确认：

### D1 · GroundingVerifier 校验路径 ✅ 级联模式
- **决议**：规则先行 + LLM 兜底（不并行、不全量 LLM）
- **执行落点**：Stage B Sub-B2 已按级联模式描述

### D2 · 事实卡是否对 RAG 模式强制 ✅ 不强制
- **决议**：基于代码现状（RAG 当前只做文档型问答 + ExperienceStore 只写不读），RAG 不引入事实卡，但仍过 NER Guard
- **执行落点**：Stage A 前置说明已写明

### D3 · SCHEMA Router ✅ 新增第四类
- **决议**：新增 SCHEMA 类，与 RAG/DATA/CHAT 平级
- **执行落点**：Stage A Sub-A1

### D4 · IQR 摘除策略 ✅ 保留代码 + feature flag 默认关闭
- **决议**：`_handle_outliers` 函数本体保留，加 `enabled=False` 默认参数 + JSON 配置开关
- **理由**：代码留着以备未来需要时复用，删了重写浪费
- **执行落点**：Stage C Sub-C1

### D5 · 金丝雀池位置与调度 ✅ tests/canary/ + 手动起步 + 后续 systemd
- **决议**：金丝雀池放 `tests/canary/`，做成普通 pytest 用例
- **调度起步**：上线前 checklist 人工 `pytest tests/canary/`，零依赖
- **后续升级**：产品稳定后改为 Linux systemd timer，每天定时跑（不引入 APScheduler / Celery 等 Python 调度库）
- **执行落点**：Stage D Sub-D2

### D6 · 优先级与并行策略 ✅ 4 阶段执行
- **决议**：阶段 1 并行 A+C；阶段 2 做 B；阶段 3 做 D；阶段 4 端到端联调
- **不设时间表**（AI 执行，按阶段验收信号推进）
- **执行落点**："实施分期"章节

---

## 技术栈与依赖约束

**严格不引入任何新依赖**——全部复用项目现有技术栈，与主线 PRD「不动环境」原则保持一致。

### 后端
| 模块 | 技术选型 | 复用基础 |
|---|---|---|
| 事实卡 schema 校验 | Pydantic v2 | FastAPI 已用 |
| LLM 调用（含 LLM 兜底校验） | DeepSeek，OpenAI 兼容 API | 与现有 chat_engine / build_kb 一致 |
| GroundingVerifier 内部实现 | 纯 Python + pandas + 正则 | 已有依赖，0 新增 |
| NER Guard 实现 | 正则提取 + KB SemanticStore 查询 | 已有 SemanticStore |
| Grounding Rate 持久化 | SQLite | 与 ExperienceStore 共用模式 |
| Grounding Rate API 暴露 | FastAPI 新增 `/api/health/grounding` 路由 | 已有 FastAPI |
| 配置文件 | JSON | 主线 PRD 已定，禁 YAML |

### 前端
| 模块 | 技术选型 | 复用基础 |
|---|---|---|
| 仪表盘页面 | Next.js（App Router）+ 现有 UI 组件库 | 已有前端栈，不引入新前端依赖 |
| 数据请求 | 现有 `lib/api.ts` 套路 | 不引入额外 fetch 封装 |

### 测试与调度
| 模块 | 技术选型 | 复用基础 |
|---|---|---|
| 金丝雀池 | pytest + 普通 Python 函数 | 项目已用 pytest |
| 金丝雀调度（起步） | 人工触发 `pytest tests/canary/` | 零依赖 |
| 金丝雀调度（后续） | Linux systemd timer | OS 自带，0 Python 依赖 |

### 严格禁止
- ❌ 不引入任何新的 Python 包（特别是 APScheduler / Celery / prometheus_client / PyYAML）
- ❌ 不引入任何新的前端 npm 包
- ❌ 不修改 requirements.txt / pyproject.toml / package.json 的依赖部分
- ❌ 不引入任何新的外部服务（不接 Redis / RabbitMQ / Grafana 等）

---

## 与主线 PRD 的关系

本 PRD 是主线 PRD `PRD_DataSpace_Analytics.md` 的**第六周期补丁**，不替换、不修改主线 PRD 已确立的任何架构决策（KB 三层、ReAct Agent、自修复链、经验库、飞书 Bot）。

### 新增文件
- `src/services/grounding_verifier.py` — Stage B 核心校验器
- `src/services/ner_guard.py` — Stage A 命名实体校验
- `src/api/routers/health.py` 中新增 grounding 子路由（如 health 路由不存在则一并创建）
- `tests/canary/__init__.py`
- `tests/canary/test_sanity_canary.py` — 金丝雀 pytest 用例
- `tests/canary/canary_data.json` — 金丝雀正反例配置（JSON）
- `frontend/app/admin/grounding/page.tsx` — Grounding Rate 仪表盘页

### 修改文件
- `src/router.py` — 加 SCHEMA 类
- `src/services/data_engine.py` — 摘除 outlier 调用、加查询结果只读 assert、feature flag
- `src/services/result_sanity.py` — 融合 GroundingVerifier 后置体检
- `src/agent.py` — 事实卡生成 prompt、上下文严格切片

### 不动的事
- KB 三层结构（SemanticStore / RelationGraph / QualityProfile）
- DataSpace ingest 主流程
- 飞书 Bot 路由
- ExperienceStore 写侧（读侧延后到后续周期）
- 现有 215 测试全部保持兼容
