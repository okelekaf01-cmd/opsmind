# PRD：知识大脑——领域专业知识 + 产品文档双层知识库

**版本**：v1.0  
**日期**：2026-04-02  
**范围**：`src/agent.py` · `src/services/chroma_engine.py` · `src/services/kb_ingestor.py` · `src/api/routers/knowledge.py`

---

## 背景

OpsMind 当前的知识库（ChromaDB）仅用于存储企业上传的内部制度文档，作为 RAG 问答的数据源。Agent 在执行数据分析时**完全不具备领域背景**：

- 分析财务数据时，不知道毛利率正常区间是多少，不知道哪些指标需要环比
- 分析 HR 数据时，不知道离职率高于多少算异常，不知道该看哪些维度切分
- 用户问"图表在哪里导出"，Agent 无法回答——这是自己产品的功能，却不在知识库里

本质上，当前的 Agent 是一个**无背景的分析师**：会操作工具，但没有行业经验，也不了解自己所处的产品。

本 PRD 定义两个层次的扩展，将知识库升级为 Agent 的"外置大脑"：

| 层次 | 内容 | 作用 |
|------|------|------|
| **领域知识层** | 行业指标定义、分析方法论、业务经验 | 让 Agent 在分析前知道"该看什么、该怎么看" |
| **产品文档层** | 功能说明、设置路径、操作指引 | 让用户问任何关于 OpsMind 的问题都能得到准确回答 |

---

## 目标

| 目标 | 当前状态 | 改进后 |
|------|---------|--------|
| 分析前注入领域背景 | Agent 无行业知识，全靠 LLM 通识 | 分析前自动检索相关指标定义和分析重点 |
| 产品自我认知 | 用户问功能位置，Agent 无法回答 | 检索产品文档，给出准确的功能路径和说明 |
| 知识按场景路由 | 所有知识混在一个 collection | 按 domain / product_docs / enterprise 分层检索 |
| 知识内容管理 | 只支持上传文件 | 支持结构化条目直接录入（指标定义、FAQ 等） |

---

## 架构设计

### Collection 分层

在现有 `enterprise`（用户文档）和 `system`（管理员文档）基础上，新增两个 collection 类型：

```
enterprise      ← 已有：公司内部制度、政策文档
system          ← 已有：管理员上传的通用知识
domain_{key}    ← 新增：领域分析知识（domain_finance / domain_hr / domain_growth / domain_govt）
product_docs    ← 新增：OpsMind 产品功能文档
```

### 检索路由策略

Agent 在不同场景下，优先检索不同 collection：

| 触发条件 | 优先检索 | 兜底 |
|---------|---------|------|
| 有数据文件 + domain 字段已识别 | `domain_{key}` | `system` |
| 有数据文件 + domain 未知 | `domain_*`（全搜） | `system` |
| 无数据文件 + 问的是功能/操作 | `product_docs` | `system` |
| 无数据文件 + 问的是政策/制度 | `enterprise` | `system` |

路由判断依赖 session_metadata 里已有的 `domain` 字段（FINANCE / HR / GROWTH / GOVT）以及 router.py 的意图分类结果，**不新增推断步骤**。

### Agent 注入时机

在 `agent.py` 的 `run()` 里，**ReAct 循环开始前**注入一条 system 消息：

```
system_prompt
analysis_memory         ← 已有：上次分析记忆
history                 ← 已有：历史对话
system: [领域知识背景]  ← 新增：RAG 检索结果
user: query
```

如果检索无结果或知识库为空，跳过注入，不影响现有流程。

---

## 需求详情

---

## Part A：领域知识层

---

### P0 · A1：新增 domain collection 支持

**当前问题**

`ChromaKBEngine` 只支持 `enterprise` 和 `system` 两种 collection，`ask_knowledge_base()` 接口不支持按 domain 路由检索。

**方案**

#### A1.1：扩展 collection 命名规范

`src/services/chroma_engine.py` 中新增 collection 类型识别逻辑：

```python
DOMAIN_COLLECTION_PREFIX = "domain_"
PRODUCT_DOCS_COLLECTION = "product_docs"

# 合法的 domain collection key
VALID_DOMAIN_KEYS = {"finance", "hr", "growth", "govt"}
```

#### A1.2：`ask_knowledge_base()` 支持 collection_priority 参数

现有接口已有 `collection_priority` 参数（`["enterprise", "system"]`），扩展为支持动态传入：

```python
# 数据分析场景：优先查领域知识
ask_knowledge_base(query, collection_priority=["domain_finance", "system"])

# 产品使用场景：优先查产品文档
ask_knowledge_base(query, collection_priority=["product_docs", "system"])
```

**改动文件**：`src/services/chroma_engine.py`  
**改动范围**：
- `ask_knowledge_base()` collection 检索逻辑，约 +20 行
- 新增 `_resolve_collections()` 方法，根据 priority 列表动态构建查询范围，约 +15 行

**验收标准**
- [ ] `ask_knowledge_base(query, collection_priority=["domain_finance"])` 只检索财务领域知识
- [ ] priority 中某个 collection 不存在时，跳过该项，不报错
- [ ] 多个 collection 结果按相关度合并排序

---

### P0 · A2：Agent 分析前自动注入领域背景

**当前问题**

Agent 拿到数据文件后直接开始分析，没有任何领域上下文。LLM 的通用知识不精准——它可能知道"毛利率是收入减成本除以收入"，但不知道"对于这类零售数据，毛利率低于 20% 需要标注，环比下降超过 3% 需要说明原因"。

**方案**

#### A2.1：`_fetch_domain_context()` 新方法

在 `agent.py` 新增私有方法：

```python
def _fetch_domain_context(
    self,
    query: str,
    session_metadata: Dict[str, Any],
) -> Optional[str]:
    """
    ReAct 循环开始前，检索领域背景知识注入 context。
    返回格式化后的知识文本，或 None（无相关知识时跳过注入）。
    """
    domain = str((session_metadata or {}).get("domain") or "").upper()
    domain_key = {
        "FINANCE": "finance", "HR": "hr",
        "GROWTH": "growth", "GOVT": "govt",
    }.get(domain)

    collections = []
    if domain_key:
        collections.append(f"domain_{domain_key}")
    collections.append("system")

    try:
        engine = self._get_knowledge_engine()
        result = engine.ask_knowledge_base(
            query,
            collection_priority=collections,
            metadata_filters=None,   # 领域知识全员可见
        )
    except Exception:
        return None

    if result.get("status") != "success" or not result.get("answer"):
        return None

    answer = result["answer"]
    if len(answer) > 1200:
        answer = answer[:1200] + "…（更多详情可通过 query_knowledge_base 查询）"

    return answer
```

#### A2.2：在 `run()` 中注入

在 `run()` 的 messages 构建阶段（history 之后、用户 query 之前）：

```python
domain_context = self._fetch_domain_context(query, session_metadata)
if domain_context:
    messages.append({
        "role": "system",
        "content": (
            "【领域知识背景】\n"
            "以下是与当前分析任务相关的领域专业知识，包含关键指标定义和分析重点。\n"
            "在生成分析计划和洞察时，请参考这些知识，确保分析维度和判断标准符合业务实际。\n\n"
            f"{domain_context}"
        )
    })
```

**改动文件**：`src/agent.py`  
**改动范围**：
- 新增 `_fetch_domain_context()` 方法，约 +40 行
- `run()` messages 构建段落，约 +10 行

**验收标准**
- [ ] 上传财务数据 + domain=FINANCE 时，系统消息中包含财务领域知识
- [ ] 知识库为空时，跳过注入，agent 行为与现在完全一致
- [ ] 注入内容不超过 1200 字符，不压缩其他 context 空间
- [ ] 普通问答场景（无文件）不触发领域注入

---

### P1 · A3：领域知识内容管理接口

**当前问题**

现有入库方式只支持上传文件（`.txt/.md/.pdf/.docx`），不适合结构化的指标定义条目（一条指标定义只有 3-5 行文字，不值得单独建文件）。

**方案**

#### A3.1：新增条目式录入接口

`src/api/routers/knowledge.py` 新增管理员接口：

```
POST /api/knowledge/entries
```

请求体：
```json
{
  "collection": "domain_finance",
  "title": "毛利率",
  "content": "毛利率 = (营收 - 营业成本) / 营收。零售行业正常区间 25%-45%，低于 20% 需重点关注...",
  "tags": ["财务", "盈利能力", "核心指标"]
}
```

- `collection` 必须是合法的 domain collection 或 `product_docs`
- 单条入库，不走文件分块，作为完整 chunk 存入 Chroma
- 返回 `entry_id`，支持后续更新/删除

#### A3.2：条目列表与搜索

```
GET /api/knowledge/entries?collection=domain_finance&keyword=毛利率
DELETE /api/knowledge/entries/{entry_id}
PATCH /api/knowledge/entries/{entry_id}
```

**改动文件**：`src/api/routers/knowledge.py`、`src/services/chroma_engine.py`  
**改动范围**：
- knowledge router 新增 4 个接口，约 +80 行
- `chroma_engine.py` 新增 `add_entry()` / `delete_entry()` 方法，约 +40 行

**验收标准**
- [ ] 管理员可通过 API 直接录入指标定义，无需上传文件
- [ ] 录入后立即可检索（不需要重建索引）
- [ ] 删除条目后检索不再返回该内容

---

## Part B：产品文档层

---

### P0 · B1：产品文档 collection 初始化与入库

**方案**

#### B1.1：collection 初始化

应用启动时，`ChromaKBEngine` 自动创建 `product_docs` collection（若不存在）：

```python
# src/services/chroma_engine.py
self.client.get_or_create_collection("product_docs", ...)
```

#### B1.2：初版文档内容（结构化条目）

由项目维护者通过 A3.1 的接口录入，或在 `src/data/product_docs/` 下建立 `.md` 文件由 `KBIngestor` 批量入库。

初版覆盖范围：

| 分类 | 条目示例 |
|------|---------|
| 数据分析 | 如何上传数据、支持哪些文件格式、分析结果在哪里看 |
| 知识库 | 如何上传公司文档、知识库支持哪些格式、文档多久生效 |
| 数据库连接 | 如何配置数据库、支持哪些数据库类型、连接失败怎么排查 |
| 账号管理 | 如何修改密码、管理员账号是什么、如何创建新用户 |
| 图表与报告 | 图表在哪里导出、支持哪些图表类型、如何生成报告 |
| 常见问题 | 分析超时怎么办、图表不显示怎么排查、如何开启新对话 |

#### B1.3：检索路由接入

在 `_fetch_domain_context()` 的路由逻辑中，补充产品文档场景：

```python
# 无数据文件 + 疑似功能使用问题时，优先查产品文档
if not file_path and _looks_like_product_question(query):
    collections = ["product_docs", "system"]
```

`_looks_like_product_question()` 用简单关键词匹配（"怎么用"、"在哪"、"如何"、"设置"、"功能"），不调用 LLM。

**改动文件**：`src/services/chroma_engine.py`、`src/agent.py`  
**改动范围**：
- collection 初始化，约 +5 行
- `_looks_like_product_question()` 静态方法，约 +15 行
- `_fetch_domain_context()` 路由分支，约 +10 行

**验收标准**
- [ ] 用户问"图表怎么导出"，agent 从 `product_docs` 检索并给出准确路径
- [ ] 用户问"怎么连接数据库"，agent 返回配置步骤，不凭空编造
- [ ] `product_docs` collection 为空时，行为与现在一致

---

### P1 · B2：产品文档同步维护机制

**问题**

产品文档如果只是一次性录入，随着功能迭代会逐渐腐烂——用户按文档操作却发现界面已经不同了。

**方案**

#### B2.1：文档与代码共存

在 `src/data/product_docs/` 目录下维护 `.md` 文档，与代码在同一 repo 中：

```
src/data/product_docs/
├── data_analysis.md
├── knowledge_base.md
├── db_connection.md
├── account_management.md
├── charts_and_reports.md
└── faq.md
```

每个文档内以 `## 标题` 为分块单元，`KBIngestor` 按标题分块入库。

#### B2.2：启动时自动同步

应用启动时，检查 `product_docs` collection 的文档版本（存在 metadata 里的 `source_hash`），与磁盘文件 MD5 比对。有变更则重新入库：

```python
# src/services/kb_ingestor.py
def sync_product_docs(self, docs_dir: str) -> int:
    """同步 product_docs 目录到 collection，返回更新条目数。"""
```

**改动文件**：`src/services/kb_ingestor.py`、`src/main_workflow.py`（启动钩子）  
**改动范围**：
- `sync_product_docs()` 方法，约 +50 行
- `main_workflow.py` 启动时调用，约 +5 行

**验收标准**
- [ ] 修改 `src/data/product_docs/` 下任意文档后重启服务，新内容自动入库
- [ ] 未修改的文档不重新入库（避免无效写入）
- [ ] 同步失败时记录警告日志，不阻断服务启动

---

## 不纳入范围

| 功能 | 原因 |
|------|------|
| 知识库前端管理界面 | 当前通过 API 管理已足够，UI 投入产出不高 |
| 多语言文档支持 | 当前产品仅中文，不需要 |
| 知识图谱 / 实体关系 | 超出当前阶段需求，后续有 NL2SQL 需求时再考虑 |
| 用户个性化知识空间 | 当前权限模型（enterprise / system）已满足多租户需求 |

---

## 实施顺序

```
Week 1  ───  A1（domain collection 支持）            ← 基础设施，其他功能依赖它
Week 1  ───  A2（Agent 分析前注入领域背景）           ← 核心价值，改动小，立竿见影
Week 2  ───  B1（product_docs collection + 初版文档） ← 内容工作量大，工程量小
Week 2  ───  A3（条目式录入接口）                    ← 让领域知识可持续维护
Week 3  ───  B2（文档自动同步机制）                  ← 长期维护成本控制
```

---

## 风险

| 风险 | 概率 | 缓解 |
|------|------|------|
| 领域知识检索结果不准，注入错误背景 | 中 | distance 阈值过滤（现有 ≤0.7），低于阈值的结果不注入 |
| 注入内容过长压缩其他 context | 低 | 硬限 1200 字符；仅在首轮注入，后续轮次不重复 |
| 产品文档内容与实际功能不符 | 高（长期） | B2 的启动同步机制；在文档头部标注"最后更新版本" |
| `_looks_like_product_question()` 误判 | 低 | 关键词匹配保守设置，宁可漏判也不误判；误判最坏结果是多查一次知识库 |
| `product_docs` collection 初始内容为空时用户体验 | 中 | 空 collection 时跳过注入，不产生"我无法找到相关信息"的伪回答 |
