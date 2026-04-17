# A × B 协作握手文档

> 更新时间：2026-04-17  
> 用途：A/B 双方在 PR 之间的异步对齐，接口合约、待确认项、进度备注都写这里

---

## 一、接口合约（Day 1 定死，不得单方面改）

### 1.1 EvidencePack.create()

B 提供，A 在 SSE 结束时调用：

```python
# src/services/evidence_pack.py
EvidencePack.create(
    session_id: str,
    message_id: str,
    user_id: str,
    verified: bool,
    execution_mode: str,          # "sandbox" | "analysis" | "db_query"
    tool_calls_log: list,
    artifacts: dict,              # {"charts": [], "tables": [], "downloads": []}
    model_version: str,
    error_info: dict | None,
) -> str                          # 返回 pack_id
```

**状态**：B 实现中（Week 1 任务 3）

---

### 1.2 schema_context 骨架格式

A 产出（由 db_list_tables + db_describe_table 组装），B 用 `enrich_schema_context()` 补充语义：

```json
{
  "tables": {
    "table_name": {
      "comment": "...",
      "partition_key": "ds",
      "columns": {
        "col_name": {
          "type": "DECIMAL",
          "comment": "...",
          "business_formula": "",
          "enum_map": {}
        }
      },
      "recommended_joins": {}
    }
  },
  "partitioned_tables": []
}
```

**状态**：⚠️ 待对齐 —— A 实际用了三个工具（`db_list_tables` / `db_describe_table` / `db_sample_table`）代替了原定的单个 `inspect_database_schema`，骨架的具体字段结构请 A 在下方留注。

---

## 二、待对齐事项

### [B → A] schema_context 骨架确认

A 的 `db_describe_table` 返回值的字段结构是什么？B 的 `enrich_schema_context(skeleton)` 需要知道 `skeleton` 的准确格式才能做语义补充。  
请 A 在此贴一个真实返回示例，或指向代码行号。

> A 回复：（待填写）

---

### [B → A] enrich_schema_context 调用时机

`enrich_schema_context()` 应该在 Agent 的哪个环节被调用？  
建议：`db_list_tables` 返回表列表后，Agent 拿到所有表描述再统一调用一次 enrich。还是每次 `db_describe_table` 后就调？

> A 回复：（待填写）

---

### [A → B] EvidencePack.create() mock 时间

A 的 Week 2 任务（Verified 判定）需要调用 B 的 `EvidencePack.create()`。  
B 最晚什么时候能提供 mock 实现（即使只写入内存/临时表也行）？

> B 回复：Week 1 末 mock 版本可用，Week 2 初切换真实写库版本。

---

## 三、各自进度备注

### A（全栈）

- [x] Week 1：DB 引擎 + 双链路分发 + 前端侧边栏 — PR `feat/nl2sql-agent-and-sse-keepalive` 已合并
- [ ] Week 2：Verified 判定（调用 `EvidencePack.create()`）+ Explain Panel + Drill-down 前端
- [ ] Week 3：Drill-down API + Feature Flags + Demo

**[B → A] Week 2 新增调用约定：**

A 在 `_handle_db_execute_sql()` 执行 SQL 前，建议调用 B 的 `guardrails.validate_sql()` 做策略预检：

```python
from src.services.guardrails import validate_sql as guardrail_validate
result = guardrail_validate(sql, table_hints=available_tables,
                            session_id=session_id, user_id=user_id)
if not result.passed:
    return json.dumps({"success": False, "error": result.errors[0]}, ensure_ascii=False)
# 继续原有 SQLValidator + connector.execute_sql() 流程
```

- `table_hints` 传 `available_tables`（你已有这个变量）
- 拦截时会自动写 `guardrail_blocked` event，无需额外处理
- Guardrail 策略由管理员通过 `PATCH /api/settings/guardrails` 热更新，不需重启

### B（全栈）

- [x] Week 1：Evidence Pack schema + SQLite 建表 + 写入/读取 API + Metric Registry 三层灌入
- [x] Week 2：Guardrail 策略层 + events 埋点 + 格式化 Excel 导出 + `export_to_excel` tool
- [ ] Week 3：飞书推送 + Metric CRUD + Demo 配合

---

## 四、合并前检查清单

每次 PR 合并前两人各自确认：

- [ ] `pytest tests/ -q` 无新增失败
- [ ] `session_mode="file"` 链路回归测试通过（文件分析不受影响）
- [ ] 冲突高频文件（`src/agent.py` / `src/utils/database.py` / `src/api/main.py`）新增代码追加到末尾，不改已有逻辑
- [ ] `EvidencePack.create()` 签名未变更
