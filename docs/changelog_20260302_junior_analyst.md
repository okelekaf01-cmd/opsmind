# 变更记录：Junior Analyst 三大能力升级

**日期**：2026-03-02
**涉及文件**：`src/services/data_engine.py`、`src/services/data_preprocessor.py`、`src/agent.py`

---

## 背景

本次改动目标：让系统达到"初级分析师"水准，具体标准为：

> 用户上传一份有缺失值、列名含括号、有 200 个 SKU 的 Excel，系统能：
> 1. 自动清洗并告知用户做了哪些处理
> 2. 正确把 `"销售额（万元）"` 映射到 y 轴（而不是跳过）
> 3. 对 200 个 SKU 自动降级为 top 10 条形图（而不是崩溃）
> 4. 图表配置失败时，LLM 能看到失败原因并自动重试

---

## 改动一：图例列映射准确

**文件**：`src/services/data_engine.py`
**函数**：`_generate_chart_config()`

### 问题
- LLM 输出的列名与 DataFrame 实际列名有细微差异（如含括号、空格）时，验证失败后直接 skip，用户看不到任何提示
- 高基数分类列（如 1000 个 SKU）被 LLM 选为 bar 图 x 轴 → 渲染卡死
- 单次 LLM 调用失败即放弃，无重试

### 改动

**① 高基数列保护**（prompt 构建阶段）

在 `data_context` 末尾追加高基数列警告：

```python
high_card_cat = {col: int(df[col].nunique()) for col in categorical_cols if df[col].nunique() > 30}
if high_card_cat:
    # 在 prompt 中标注，LLM 看到后不会直接用作主分组轴
    data_context += f"\n\n⚠️ 高基数分类列（唯一值>30，禁止直接用作 bar/pie/grouped_bar 的主分组轴）: ..."
```

**② 模糊列名自动修正**（验证循环前置）

验证前先用 `difflib.get_close_matches(cutoff=0.7)` 修正列名，修正后再验证：

```python
import difflib

for field in req_fields:
    val = corrected_m.get(field)
    if isinstance(val, str) and field not in NON_COL_FIELDS and val not in all_cols:
        close = difflib.get_close_matches(val, list(all_cols), n=1, cutoff=0.7)
        if close:
            corrected_m[field] = close[0]   # 自愈，不报错
    elif isinstance(val, list):
        # 列表字段逐项修正
        new_list = [close[0] if (close := difflib.get_close_matches(item, list(all_cols), n=1, cutoff=0.7)) else item
                    for item in val if item in all_cols or ...]
```

**③ 验证失败重试**（验证循环后）

收集"字段验证失败"的图表，带错误原因重调一次 LLM（temperature=0，max_tokens=800），重试结果再次验证+模糊修正：

```python
retry_needed = {ct: reason for ct, m in validated_mappings.items()
                if "字段验证失败" in m.get("reason", "")}
if retry_needed:
    # 构建含错误原因的 retry_prompt，temperature=0 确定性输出
    retry_resp = client.chat.completions.create(..., temperature=0)
```

**④ `analyze()` 返回 `failed_charts`**

```python
failed_charts = [ct for ct, m in column_mappings.items() if m.get("status") == "skip"]
# 加入 analyze() 返回字典，供 Agent 感知并决定是否重试
```

---

## 改动二：脏数据处理闭环

**文件**：`src/services/data_preprocessor.py`、`src/services/data_engine.py`

### 问题
- 无异常值检测，极端值直接进图表导致坐标轴失真
- 清洗操作只写 log，LLM 写分析洞察时不知道数据被修改过
- `prepare()` 只返回 DataFrame，调用方拿不到"做了什么"的报告

### 改动

**① 新增 `_handle_outliers()` 方法**（`data_preprocessor.py`）

IQR 法检测数值列异常值，默认 cap 策略（截断到 [Q1-1.5×IQR, Q3+1.5×IQR]）：

```python
def _handle_outliers(self, df, strategy="cap") -> pd.DataFrame:
    for col in numeric_cols:
        q1, q3 = series.quantile(0.25), series.quantile(0.75)
        iqr = q3 - q1
        lower, upper = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        n_outliers = ((df[col] < lower) | (df[col] > upper)).sum()
        if strategy == "cap":
            df[col] = df[col].clip(lower=lower, upper=upper)
        # 记录写入 self._cleaning_report["outliers"]
```

**② `clean()` 追踪操作记录**（`data_preprocessor.py`）

`clean()` 运行后将操作写入 `self._cleaning_report["clean"]`：

```python
report = {
    "duplicates_dropped": int,
    "type_conversions": ["'列名' 转为数值型", ...],
    "missing_filled": ["'列名'(缺失率x%, 填充方式:均值)", ...],
    "columns_dropped": ["'列名'(缺失率x%)", ...],
    "shape_before": "100行×10列",
    "shape_after": "98行×9列",
}
```

**③ `prepare()` 返回元组**（`data_preprocessor.py`）

```python
# 原：return df
# 改：
return df, dict(self._cleaning_report)
```

调用顺序：`clean()` → `_handle_outliers()` → `suggest_derived()` → `generate_derived()`

**④ `analyze()` 解包并传递报告**（`data_engine.py`）

```python
# 原：df = self.preprocessor.prepare(df, query=query)
# 改：
df, cleaning_report = self.preprocessor.prepare(df, query=query)

# 传入分析 prompt
result_text = self._generate_chart_analysis(
    query, df, chart_files, tables, data_summary, cleaning_report=cleaning_report
)
```

**⑤ `_generate_chart_analysis()` 注入清洗摘要**（`data_engine.py`）

```python
# 清洗报告转成人类可读文本，追加到 analysis_prompt 中
cleaning_section = """
【数据清洗操作（分析时请提及）】
- 删除重复行: 2 行
- 缺失值填充: '销售额'(缺失率8%, 填充方式:均值)
- 异常值处理（IQR cap）: '销售额': 5个异常值已截断至 [...]
"""
```

`analyze()` 返回值新增 `cleaning_report` 字段。

---

## 改动三：ReAct 循环修复

**文件**：`src/agent.py`

### 问题
- `get_data_info` 结果截断到 1000 字符，LLM 拿不到完整列信息
- `analyze_data` 结果只有 status/insight，LLM 不知道哪些图表失败了、数据有什么问题
- System prompt 没有针对失败场景的处理指令

### 改动

**① `_handle_get_data_info()` 结构化输出**

移除字符截断，改为每列带诊断信息的结构化 JSON：

```json
{
  "success": true,
  "rows": 500,
  "columns": 12,
  "column_info": [
    {"name": "SKU", "dtype": "object", "missing_pct": 0.0, "unique_count": 350, "high_cardinality": true},
    {"name": "销售额（万元）", "dtype": "float64", "missing_pct": 8.2, "unique_count": 487, "high_cardinality": false}
  ],
  "sample": [...]
}
```

超宽表（列数 > 20）自动省略 sample 行。

**② `_handle_analyze_data()` 精简结构化输出**

```json
{
  "success": true,
  "data_shape": "500行×12列",
  "charts_generated": ["line", "bar"],
  "failed_charts": ["pie", "histogram"],
  "table_types": ["groupby", "trend"],
  "data_issues": "发现问题：3列存在缺失值；12行重复数据",
  "cleaning_done": ["删除12行重复", "填充2列缺失值", "处理1列异常值(IQR cap)"],
  "insight_summary": "销售额呈上升趋势…（完整洞察已保存）"
}
```

**③ System Prompt 加异常处理规则**

```
异常处理规则：
- 若 analyze_data 返回 success=false，向用户说明原因
- 若 failed_charts 非空，可再次调用 analyze_data，在 query 中注明"跳过X图，改用Y图"
- 若 get_data_info 中某列 high_cardinality=true，在 analyze_data 的 query 中提示"该列基数高，bar 图请加 top_n 限制"
- 工具调用失败时，向用户说明原因，不要重复调用相同参数的工具
```

---

## 改动文件汇总

| 文件 | 改动类型 | 关键变化 |
|------|---------|---------|
| `src/services/data_engine.py` | 修改 | 加 `import difflib`；`_generate_chart_config()` 高基数提示+模糊修正+重试；`analyze()` 新增 `failed_charts`/`cleaning_report` 返回字段；`_generate_chart_analysis()` 接受并注入 `cleaning_report` |
| `src/services/data_preprocessor.py` | 修改 | `__init__` 加 `_cleaning_report`；`clean()` 写操作报告；新增 `_handle_outliers()`；`prepare()` 返回 `(df, report)` 元组 |
| `src/agent.py` | 修改 | `_handle_get_data_info()` 结构化输出去截断；`_handle_analyze_data()` 返回 `failed_charts`/`cleaning_done`；`_build_system_prompt()` 加重试规则 |

---

## 接口兼容性说明

| 接口 | 变化 | 影响 |
|------|------|------|
| `DataPreprocessor.prepare()` | 返回值从 `DataFrame` 改为 `(DataFrame, dict)` | `data_engine.py` 内部已更新；若有其他调用方需解包 |
| `DataAnalysisEngine.analyze()` | 新增 `failed_charts`、`cleaning_report` 字段 | 向后兼容（新增字段，不删除原有字段） |
| `OpsMindAgent._handle_get_data_info()` | 内部方法，输出格式变化 | 仅影响 Agent 内部 LLM context，不影响外部调用 |
