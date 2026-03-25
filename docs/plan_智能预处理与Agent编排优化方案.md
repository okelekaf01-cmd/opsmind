# 智能数据预处理方案 v3（LLM 主导 + JSON Schema 约束）

## 设计原则

> LLM 直接识别问题 + 生成参数，不写规则检测器。
> JSON Schema 是唯一约束：LLM 只能输出 Schema 允许的 issue_type 和 params 结构。
> 唯一必须 hardcode 的是：**fix 函数**（确定性执行）+ **params 验证**（防幻觉兜底）。
> 预处理是 Agent 流程中的一个**独立 Branch 节点**，不是 wrapper。

---

## 整体架构

```
AgentFlow
    │
    ├── [Branch] PreprocessingBranch          ← 本方案
    │       │
    │       ├─ 1. build_df_context(df)
    │       │      → 结构化数据摘要（列名/类型/带索引的行样本/字符串列采样）
    │       │        目的：给 LLM 足够的上下文，识别各类问题
    │       │
    │       ├─ 2. LLMEvaluator.evaluate(df_context, query)
    │       │      → 单次 LLM 调用，JSON Schema 约束输出
    │       │        LLM 识别所有问题 + 生成参数 + 决定处理级别
    │       │
    │       ├─ 3. params 验证（jsonschema.validate per issue_type）
    │       │      → 防止 LLM 幻觉出错误参数，不通过则 skip 该 issue
    │       │
    │       └─ 4. Dispatcher
    │               ├─ auto   → FIXER_REGISTRY[type](df, params) + emit status
    │               ├─ ask    → FIXER_REGISTRY[type](df, params) + emit SSE card
    │               ├─ inform → emit SSE card only（不修改 df）
    │               └─ skip   → pass
    │
    └── [Node] DataAnalysisNode（用处理后的 df'）
```

**关键约束**：
- 没有规则检测器，LLM 直接从数据样本识别问题
- JSON Schema 限定 issue_type 枚举 + params 结构，LLM 不可输出未定义类型
- 整个 branch 最多一次 LLM 调用
- fix 函数是唯一的 hardcode，确定性执行，不可被 LLM 替代

---

## 第一层：问题类型定义（params_schema + fixer）

唯一需要 hardcode 的两件事：每种 issue_type 的 params 结构（供验证）+ fix 函数。

```python
# src/services/data_preprocessor.py

# params_schema：LLM 必须输出此结构，Python 层验证，防幻觉
PARAMS_SCHEMA: Dict[str, dict] = {
    "subtotal_rows": {
        "required": ["row_indices"],
        "properties": {
            # row_indices 必须是 0-based 整数列表，LLM 容易搞错 index，验证是关键
            "row_indices": {"type": "array", "items": {"type": "integer"}, "minItems": 1},
        },
    },
    "unit_in_colname": {
        "required": ["mapping"],
        "properties": {
            # mapping key 必须是 df 现有列名，LLM 可能幻觉出不存在的列
            "mapping": {
                "type": "object",
                "additionalProperties": {
                    "required": ["clean_name", "unit"],
                    "properties": {
                        "clean_name": {"type": "string"},
                        "unit":       {"type": "string"},
                    },
                },
            },
        },
    },
    "wide_table": {
        "required": ["id_vars", "value_vars", "var_name", "value_name"],
        "properties": {
            # id_vars / value_vars 必须是 df 现有列名的子集
            "id_vars":    {"type": "array", "items": {"type": "string"}, "minItems": 1},
            "value_vars": {"type": "array", "items": {"type": "string"}, "minItems": 2},
            "var_name":   {"type": "string"},   # 新维度列名，LLM 按语义命名（如"年份"）
            "value_name": {"type": "string"},   # 新数值列名，LLM 按语义命名（如"销售额"）
        },
    },
    "multi_header": {
        "required": ["groups"],
        "properties": {
            "groups": {
                "type": "array",
                "items": {
                    "required": ["header", "sub_cols"],
                    "properties": {
                        "header":   {"type": "string"},
                        "sub_cols": {"type": "array", "items": {"type": "string"}},
                    },
                },
            },
        },
    },
    "metadata_rows": {
        "required": ["header_row"],
        "properties": {
            # header_row 是真实列名所在行（0-based），LLM 从 indexed_rows 里判断
            "header_row": {"type": "integer", "minimum": 0, "maximum": 10},
        },
    },
    "special_missing": {
        "required": ["columns"],
        "properties": {
            "columns": {
                "type": "object",
                "additionalProperties": {
                    "required": ["markers"],
                    "properties": {
                        "markers": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                    },
                },
            },
        },
    },
    "transposed": {
        "required": ["index_col"],
        "properties": {
            # index_col 是第一列列名，LLM 直接从列名中取
            "index_col": {"type": "string"},
        },
    },
    "duplicate_cols": {
        # 无需 params：fix 函数直接扫描 df.columns 加后缀，不依赖 LLM 提供数据
        "required": [],
        "properties": {},
    },
}
```

---

## 第二层：数据上下文构建

**设计原则：最小 token，精准覆盖。不是规则检测，只是给 LLM 看到问题所需的最少信息。**

### 各问题类型的识别依据

| 问题类型 | 识别依据 | 需要哪段数据 |
|---------|---------|------------|
| `wide_table` | 列名含年份/季度/月份 | **列名全量** |
| `unit_in_colname` | 列名含括号单位 | **列名全量** |
| `duplicate_cols` | 列名重复 | **列名全量** |
| `multi_header` | 列名含 `Unnamed: N` | **列名全量** |
| `transposed` | 列数 >> 行数 | **shape + 列名** |
| `metadata_rows` | 前几行大部分为空/说明文字 | **前3行** |
| `subtotal_rows` | 某行含"合计/小计"关键词 | **关键词命中行（含行号）** |
| `special_missing` | 字符串列出现特殊占位符 | **字符串列 distinct 值** |

→ **列名类5种问题不需要行内容。行内容只给3行 + 关键词命中行 + 字符串采样。**

### 实现

```python
SUBTOTAL_KEYWORDS = {"合计", "小计", "总计", "汇总", "Total", "Subtotal"}

def build_df_context(df: pd.DataFrame) -> dict:
    """
    最小 token 上下文构建：
    - 列名全量（不截断）：覆盖5种列名类问题
    - 前3行（含行号）：识别 metadata_rows / 数据格式
    - 尾2行（含行号）：合计行有时在文件末尾
    - 关键词命中行：精确定位 subtotal_rows，无论在第几行
    - 字符串列 distinct 值：识别 special_missing
    不传大量行数据，LLM 不需要看完整数据集。
    """
    # 1. 前3行（带 0-based 行号，让 LLM 输出精确 row_indices）
    head_rows = (
        df.head(3)
        .reset_index()
        .rename(columns={"index": "_row_idx"})
        .to_dict(orient="records")
    )

    # 2. 尾2行（独立于 head_rows，避免小文件重复）
    tail_rows = (
        df.tail(2)
        .reset_index()
        .rename(columns={"index": "_row_idx"})
        .to_dict(orient="records")
    ) if len(df) > 3 else []

    # 3. 关键词扫描：O(n) 字符串搜索，把命中行连同行号传给 LLM
    #    这不是规则判断，只是上下文采集，LLM 自己决定是否是合计行
    keyword_rows = []
    for i, row in df.iterrows():
        if any(str(v).strip() in SUBTOTAL_KEYWORDS for v in row):
            keyword_rows.append({
                "_row_idx": i,
                **{str(c): row[c] for c in df.columns},
            })

    # 4. 字符串列 distinct 值（前15个），用于 special_missing 识别
    str_col_samples = {
        str(col): [str(v) for v in df[col].dropna().unique()[:15]]
        for col in df.select_dtypes(include="object").columns
        if df[col].dropna().nunique() > 0
    }

    return {
        "shape":            f"{len(df)} rows × {len(df.columns)} cols",
        "all_columns":      [str(c) for c in df.columns],   # 全量，不截断
        "dtypes":           {str(c): str(t) for c, t in df.dtypes.items()},
        "head_rows":        head_rows,        # 前3行
        "tail_rows":        tail_rows,        # 尾2行
        "keyword_rows":     keyword_rows,     # 关键词命中行，多数文件为 []
        "str_col_samples":  str_col_samples,  # 字符串列 distinct 值
        "null_counts":      {str(c): int(n) for c, n in df.isnull().sum().items() if n > 0},
    }
```

### Token 量对比

| 方案 | 行数据量 | 问题覆盖 |
|------|---------|---------|
| 旧方案（前40行） | 40行 × N列 | 全覆盖但冗余 |
| **本方案** | **3+2行 + 命中行** | **全覆盖，精准** |

列名类5种问题完全不占行 token；`subtotal_rows` 无论在第几行都能被命中，不靠"碰巧在前N行"。

---

## 第三层：LLM 识别 + 参数生成（JSON Schema 约束）

**LLM 直接从数据看问题，Schema 约束输出格式。**

### JSON Schema

```python
PREPROCESS_SCHEMA = {
    "name": "preprocess_diagnosis",
    "strict": True,
    "schema": {
        "type": "object",
        "required": ["issues"],
        "additionalProperties": False,
        "properties": {
            "issues": {
                "type": "array",
                "description": "检测到的所有预处理问题，未发现问题则返回空数组",
                "items": {
                    "type": "object",
                    "required": ["issue_type", "decision", "confidence", "user_message", "params"],
                    "additionalProperties": False,
                    "properties": {
                        "issue_type": {
                            "type": "string",
                            "enum": list(PARAMS_SCHEMA.keys()),
                        },
                        "decision": {
                            "type": "string",
                            "enum": ["auto", "ask", "inform", "skip"],
                        },
                        "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                        "user_message": {
                            "type": "string",
                            "maxLength": 80,
                            "description": "一句话说明问题和处理方式",
                        },
                        "params": {
                            "type": "object",
                            "description": "对应 issue_type 所需的修复参数，结构见系统提示中的说明",
                        },
                    },
                },
            },
        },
    },
}
```

### System Prompt（问题类型说明）

系统提示是 LLM 的"规则书"，替代了之前的规则检测器：

```python
PREPROCESS_SYSTEM_PROMPT = """你是数据预处理专家。分析用户数据集，识别以下8类问题并给出修复参数。

─── 问题类型与 params 格式 ───

1. subtotal_rows — 数据中混入合计/小计/汇总行
   识别：某行第一列或任意列出现"合计"/"小计"/"总计"/"汇总"/"Total"/"Subtotal"
   params: {"row_indices": [7, 22]}   ← 0-based 行索引，从 keyword_rows 的 _row_idx 字段取

2. unit_in_colname — 列名含单位（如"销售额（万元）"）
   识别：列名包含括号内的单位词（万元/亿元/%/人/次/kg 等）
   params: {"mapping": {"销售额（万元）": {"clean_name": "销售额", "unit": "万元"}}}
   注意：mapping 的 key 必须是 all_columns 中存在的列名

3. wide_table — 宽表：时间/分类维度被展开为列名
   识别：多个列名是年份(2020/2021)、季度(Q1/Q2)、月份或其他分类枚举值
   params: {"id_vars": ["省份"], "value_vars": ["2021","2022","2023"], "var_name": "年份", "value_name": "销售额"}
   注意：id_vars + value_vars 必须覆盖所有列，列名必须来自 all_columns

4. multi_header — 多级表头：Excel 合并单元格导致 Unnamed 列
   识别：all_columns 中出现"Unnamed: N"模式，且其前一个命名列是父级标题
   params: {"groups": [{"header": "销售指标", "sub_cols": ["Unnamed: 1", "Unnamed: 2"]}]}

5. metadata_rows — 前几行是说明文字，真实列名被偏移
   识别：head_rows 的前几行中，大部分列值为空或为说明性字符串
   params: {"header_row": 2}   ← 真实列名所在行的 0-based 索引，从 head_rows 的 _row_idx 字段取

6. special_missing — 特殊缺失值标记未被识别为 NaN
   识别：string_col_samples 中出现 "—"/"－"/"N/A"/"n/a"/"暂无"/"无"/"*"
   params: {"columns": {"备注": {"markers": ["—", "暂无"]}}}
   注意：只包含确认是缺失值语义的标记，不包含业务值

7. transposed — 行列颠倒：指标名在第一列，不同样本在列方向
   识别：列数远多于行数（cols > rows × 3），且第一列内容是指标名而非样本ID
   params: {"index_col": "指标名"}   ← 第一列的列名，必须是 all_columns[0]

8. duplicate_cols — 列名重复
   识别：all_columns 去重后数量少于原始数量
   params: {}   ← 无需参数，fix 函数自动处理

─── 决策标准 ───
- auto：问题确定，修复无歧义（合计行/重复列/特殊缺失值）
- ask：大概率正确但涉及结构变换，需用户确认（宽表/转置）
- inform：有多种解读，展示建议让用户决定（列名单位/多级表头）
- skip：判断为误报或与当前查询无关

─── 注意事项 ───
- row_indices 必须从 indexed_rows 的 _row_idx 字段读取（0-based）
- 列名类参数（id_vars / mapping key / index_col 等）必须是 all_columns 中的真实列名
- 同一数据集可能同时存在多个问题，全部输出"""
```

### 调用实现

```python
def llm_diagnose_and_evaluate(
    df: pd.DataFrame,
    query: str,
    llm_client,
) -> List[EvaluatedIssue]:
    """LLM 直接从数据摘要识别所有预处理问题，输出 JSON Schema 约束的结构。"""
    df_context = build_df_context(df)
    context_str = json.dumps(df_context, ensure_ascii=False, default=str)

    response = llm_client.chat.completions.create(
        model    = "gpt-4o-mini",
        messages = [
            {"role": "system", "content": PREPROCESS_SYSTEM_PROMPT},
            {"role": "user",   "content": (
                f"用户查询：{query}\n\n"
                f"数据集信息：\n{context_str}"
            )},
        ],
        response_format = {
            "type":        "json_schema",
            "json_schema": PREPROCESS_SCHEMA,
        },
        temperature = 0.1,
        max_tokens  = 800,
        timeout     = 30,
    )

    raw = json.loads(response.choices[0].message.content)
    result = []

    for item in raw["issues"]:
        issue_type = item["issue_type"]
        params     = item.get("params", {})

        # params 验证：防 LLM 幻觉（列名不存在 / row_index 越界）
        schema = PARAMS_SCHEMA.get(issue_type, {})
        try:
            # 1. jsonschema 结构验证
            jsonschema.validate({"type": "object", **schema}, params)
            # 2. 列名存在性验证（列名类参数）
            _validate_col_refs(df, issue_type, params)
        except (jsonschema.ValidationError, ValueError):
            continue   # 验证失败则 skip，不崩溃

        result.append(EvaluatedIssue(
            issue_type   = issue_type,
            decision     = item["decision"],
            confidence   = item["confidence"],
            user_message = item["user_message"],
            params       = params,
        ))

    return result


def _validate_col_refs(df: pd.DataFrame, issue_type: str, params: dict) -> None:
    """验证 params 中的列名引用是否存在于 df.columns，不存在则 raise ValueError。"""
    existing = set(df.columns.astype(str))
    if issue_type == "wide_table":
        for col in params.get("id_vars", []) + params.get("value_vars", []):
            if col not in existing:
                raise ValueError(f"wide_table: 列 '{col}' 不在 df.columns 中")
    elif issue_type == "unit_in_colname":
        for col in params.get("mapping", {}).keys():
            if col not in existing:
                raise ValueError(f"unit_in_colname: 列 '{col}' 不在 df.columns 中")
    elif issue_type == "transposed":
        if params.get("index_col") not in existing:
            raise ValueError("transposed: index_col 不存在")
    elif issue_type == "subtotal_rows":
        max_idx = len(df) - 1
        for idx in params.get("row_indices", []):
            if idx < 0 or idx > max_idx:
                raise ValueError(f"subtotal_rows: row_index {idx} 越界（max={max_idx}）")
```

---

## 第四层：Fix 执行注册表

**纯函数，类型安全，与 LLM 完全解耦。**

```python
# FIXER_REGISTRY 与 ISSUE_TYPE_REGISTRY 同步维护
FIXER_REGISTRY: Dict[str, Callable[[pd.DataFrame, dict], pd.DataFrame]] = {
    "subtotal_rows":   _fix_subtotal_rows,
    "unit_in_colname": _fix_unit_in_colname,
    "wide_table":      _fix_wide_table,
    "multi_header":    _fix_multi_header,
    "metadata_rows":   _fix_metadata_rows,
    "special_missing": _fix_special_missing,
    "transposed":      _fix_transposed,
    "duplicate_cols":  _fix_duplicate_cols,
}

def execute_fix(df: pd.DataFrame, issue_type: str, params: dict) -> pd.DataFrame:
    fixer = FIXER_REGISTRY.get(issue_type)
    if fixer is None:
        raise ValueError(f"No fixer registered for issue_type='{issue_type}'")
    return fixer(df, params)

# ── 各修复函数（纯函数，签名统一：(df, params) -> df）──────────────

def _fix_subtotal_rows(df: pd.DataFrame, params: dict) -> pd.DataFrame:
    return df.drop(index=params["row_indices"]).reset_index(drop=True)

def _fix_unit_in_colname(df: pd.DataFrame, params: dict) -> pd.DataFrame:
    rename_map = {k: v["clean_name"] for k, v in params["mapping"].items()}
    return df.rename(columns=rename_map)
    # 注：unit 信息写入 session metadata 供图表轴标签使用

def _fix_wide_table(df: pd.DataFrame, params: dict) -> pd.DataFrame:
    return pd.melt(
        df,
        id_vars    = params["id_vars"],
        value_vars = params["value_vars"],
        var_name   = params["var_name"],
        value_name = params["value_name"],
    )

def _fix_multi_header(df: pd.DataFrame, params: dict) -> pd.DataFrame:
    for group in params["groups"]:
        for i, col in enumerate(group["sub_cols"]):
            df = df.rename(columns={col: f"{group['header']}_{i+1}"})
    return df

def _fix_metadata_rows(df: pd.DataFrame, params: dict) -> pd.DataFrame:
    header_row = params["header_row"]
    new_header = df.iloc[header_row].tolist()
    df = df.iloc[header_row + 1:].copy()
    df.columns = new_header
    return df.reset_index(drop=True)

def _fix_special_missing(df: pd.DataFrame, params: dict) -> pd.DataFrame:
    for col, info in params["columns"].items():
        if col in df.columns:
            df[col] = df[col].replace(info["markers"], pd.NA)
    return df

def _fix_transposed(df: pd.DataFrame, params: dict) -> pd.DataFrame:
    df = df.set_index(df.columns[0]).T.reset_index(drop=True)
    df.columns.name = None
    return df

def _fix_duplicate_cols(df: pd.DataFrame, params: dict) -> pd.DataFrame:
    seen: Dict[str, int] = {}
    new_cols = []
    for col in df.columns:
        if col in seen:
            seen[col] += 1
            new_cols.append(f"{col}_{seen[col]}")
        else:
            seen[col] = 0
            new_cols.append(col)
    df.columns = new_cols
    return df
```

---

## 第五层：Agent Branch 集成

### `_check_and_advise_preprocessing()`

**文件**：`src/main_workflow.py`

```python
def _check_and_advise_preprocessing(
    self,
    file_path: str,
    query: str,
    session_id: str,
    status_callback: Callable,
) -> Optional[pd.DataFrame]:
    """
    Returns:
        修复后的 df（已应用 auto/ask 修复），或 None（无需处理 / 已处理过）。
        调用方用返回值替换 session 中的 df；None 表示继续用原始 df。
    """
    # 1. 幂等保护：同一 session 只触发一次
    if self._get_session_preprocess_config(session_id) is not None:
        return None

    # 2. 加载原始数据
    df = self._load_dataframe(file_path)

    # 3. 规则检测（无 LLM，< 50ms）
    raw_issues = [
        issue
        for issue_def in ISSUE_TYPE_REGISTRY.values()
        if (issue := issue_def.detector(df)) is not None
        and issue.rule_confidence > 0.3
    ]
    if not raw_issues:
        self._save_session_preprocess_config(session_id, {"checked": True, "fixes": []})
        return None

    # 4. LLM 单次评估（JSON Schema 约束）
    evaluated = self._ensure_preprocessor().llm_evaluate_issues(
        df, query, raw_issues, self._get_llm_client()
    )

    # 5. 分档 + 执行
    applied_fixes = []
    ask_issues    = []
    inform_issues = []
    auto_messages = []

    for ev in evaluated:
        if ev.decision == "skip":
            continue
        if ev.decision == "auto":
            df = execute_fix(df, ev.issue_type, ev.params)
            applied_fixes.append({"type": ev.issue_type, "params": ev.params})
            auto_messages.append(ev.user_message)
        elif ev.decision == "ask":
            df = execute_fix(df, ev.issue_type, ev.params)   # 临时应用，等用户确认
            applied_fixes.append({"type": ev.issue_type, "params": ev.params, "pending_confirm": True})
            ask_issues.append(_ev_to_dict(ev))
        elif ev.decision == "inform":
            inform_issues.append(_ev_to_dict(ev))

    # 6. 保存 session 配置
    self._save_session_preprocess_config(session_id, {
        "checked": True,
        "fixes": applied_fixes,
    })

    # 7. 发出 SSE 事件
    if auto_messages:
        status_callback("status", {"message": "已自动修复：" + "；".join(auto_messages)})

    if ask_issues or inform_issues:
        status_callback("preprocessing_issues", {
            "auto_applied": [_ev_to_dict(ev) for ev in evaluated if ev.decision == "auto"],
            "ask_issues":   ask_issues,
            "inform_issues": inform_issues,
        })

    return df if applied_fixes else None
```

**调用位置**：

```python
# src/main_workflow.py — _handle_data_query() 和 _handle_mixed_query() 入口处

patched_df = self._check_and_advise_preprocessing(
    file_path, query, session_id, status_callback
)
if patched_df is not None:
    self._ensure_data_engine().set_dataframe(patched_df)
```

---

## 前端契约

### SSE 事件结构（TypeScript）

```typescript
// frontend/types/index.ts

export type IssueType =
  | 'subtotal_rows' | 'unit_in_colname' | 'wide_table' | 'multi_header'
  | 'metadata_rows' | 'special_missing' | 'transposed'  | 'duplicate_cols'

export interface PreprocessIssue {
  issue_type:    IssueType
  user_message:  string          // LLM 生成，≤60字
  params:        Record<string, unknown>  // 已通过 params_schema 验证
  confidence:    number
}

export interface PreprocessingIssues {
  auto_applied:  PreprocessIssue[]   // 已应用，仅展示
  ask_issues:    PreprocessIssue[]   // 已临时应用，需确认
  inform_issues: PreprocessIssue[]   // 未应用，建议用户决定
}
```

### `applyPreprocessFix` API

```typescript
// frontend/lib/api.ts

export async function applyPreprocessFix(
  sessionId:  string,
  issueType:  IssueType,
  action:     'confirm' | 'revert' | 'apply',   // confirm=保留, revert=撤销, apply=应用inform建议
): Promise<void> {
  await request(`/api/sessions/${sessionId}/preprocess`, {
    method: 'PATCH',
    body:   JSON.stringify({ issue_type: issueType, action }),
  })
}
```

### `PreprocessingAdvisorCard` 组件结构

```
┌─ 数据质量检测结果 ─────────────────────────────────────┐
│                                                       │
│  ✓ 已自动修复（auto 档，只读）                         │
│    • 已删除第 8、23 行合计行                            │
│                                                       │
│  ─────────────────────────────────────────────────── │
│                                                       │
│  ⚠ 已按建议处理，请确认（ask 档）                       │
│    宽表：省份 | 年份 | 值（2021→2023 转为行）            │
│                        [✓ 确认]  [✕ 撤销]             │
│                                                       │
│  ─────────────────────────────────────────────────── │
│                                                       │
│  ℹ 建议处理，由您决定（inform 档）                      │
│    列名含单位"万元"，建议提取                           │
│                        [应用]    [跳过]               │
└───────────────────────────────────────────────────────┘
```

---

## 数据类型定义（Python）

```python
# 唯一的数据类：LLM 输出经验证后的 issue
@dataclass
class EvaluatedIssue:
    issue_type:   str
    decision:     Literal["auto", "ask", "inform", "skip"]
    confidence:   float
    user_message: str
    params:       dict   # 经 jsonschema + 列名存在性双重验证
```

---

## 关键文件改动

| 文件 | 改动 | 关键内容 |
|------|------|---------|
| `src/services/data_preprocessor.py` | 新增 ~220 行 | `PARAMS_SCHEMA` + `PREPROCESS_SYSTEM_PROMPT` + `PREPROCESS_SCHEMA` + `build_df_context` + `llm_diagnose_and_evaluate` + 8 fixers + `FIXER_REGISTRY` |
| `src/main_workflow.py` | 新增 ~60 行 + 2处调用 | `_check_and_advise_preprocessing()` |
| `src/api/routers/sessions.py` | 新增 ~25 行 | `PATCH /sessions/{id}/preprocess` |
| `src/api/schemas.py` | 新增 ~10 行 | `PreprocessPatchRequest` |
| `frontend/types/index.ts` | 新增 ~15 行 | `IssueType` + `PreprocessIssue` + `PreprocessingIssues` |
| `frontend/lib/api.ts` | 新增 ~10 行 | `applyPreprocessFix()` |
| `frontend/app/chat/page.tsx` | 新增 case | `preprocessing_issues` SSE 事件处理 |
| `frontend/components/chat/StreamingMessage.tsx` | 插入 1 处 | `<PreprocessingAdvisorCard>` |
| `frontend/components/chat/PreprocessingAdvisorCard.tsx` | 新建 ~160 行 | 三区域卡片 + 按钮交互 |

**v3 相比 v2 减少的代码量**：去掉 8 个规则检测器（~160行），改为 SYSTEM_PROMPT 中的自然语言描述。

**可复用现有代码**：
- `_melt_wide_table()` → `_fix_wide_table` 内部复用
- `status_callback` 机制不变

---

## 实施顺序

```
第一批（后端核心，~3h）：
  PARAMS_SCHEMA + EvaluatedIssue 数据类                     20min
  8 个 fixer 纯函数 + FIXER_REGISTRY                        1.5h
  build_df_context()                                        30min
  PREPROCESS_SYSTEM_PROMPT + PREPROCESS_SCHEMA              30min
  llm_diagnose_and_evaluate() + _validate_col_refs()        40min

第二批（Agent 集成，~1.5h）：
  _check_and_advise_preprocessing() + 两处调用              1h
  PATCH /sessions/{id}/preprocess 端点                      30min

第三批（前端，~2.5h）：
  types.ts + api.ts                                        20min
  preprocessing_issues SSE case + StreamingMessage 插入点  20min
  PreprocessingAdvisorCard 组件                            1.5h
```

---

## 验证方案

| 场景 | 输入 | 期望 |
|------|------|------|
| 合计行 auto | 含"合计"行 Excel + 任意查询 | LLM 识别 subtotal_rows，decision=auto，行被删，status 消息 |
| 宽表 ask | 年份列数据 + 趋势查询 | LLM 识别 wide_table，var_name="年份"，卡片出现，df 已临时 melt |
| 宽表撤销 | 上一步点"撤销" | PATCH revert，df 恢复原始列结构 |
| 列名单位 inform | "销售额（万元）"列 + 无明确指令 | LLM 识别 unit_in_colname，decision=inform，df 不变 |
| 幂等 | 同一 session 第二次查询 | preprocess_config.checked=True，直接跳过 LLM 调用 |
| LLM 幻觉列名 | LLM 输出 unit_in_colname mapping key 不在 df.columns | _validate_col_refs 抛 ValueError，该 issue skip，不崩溃 |
| LLM row_index 越界 | LLM 输出 row_indices=[999]，df 只有 50 行 | _validate_col_refs 抛 ValueError，该 issue skip |
| 多问题并发 | 同时含合计行 + 宽表 + 单位列 | LLM 输出 3 个 issues，分别按各自 decision 处理 |

---

