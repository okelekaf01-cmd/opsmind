# 变更记录：分析洞察落地——LLM 核查图表映射 + 读取真实数据

**日期**：2026-03-02
**涉及文件**：`src/services/data_engine.py`

---

## 问题背景

在此次改动之前，`_generate_chart_analysis()` 写分析时是"盲写"的——LLM 能看到的只有：

- 图表文件名（如 `bar_chart_20260302.png`）
- 原始 DataFrame 的行数、列名、统计量

LLM **看不到**：

| 看不到的内容 | 后果 |
|-------------|------|
| 每张图表的 x / y / 颜色分组用了哪列 | 无法判断图例选择是否回答了用户问题 |
| 哪些图表在渲染时 crash 了 | 分析里描述了一张用户根本看不到的图 |
| 表格里的真实数字 | 洞察全是"较高""有所增加"等模糊表述 |

结果：LLM 写出的"分析"本质上是根据统计量猜测的，与实际图表内容不一定匹配。

---

## 改动内容

### 改动 1：`generate_tables()` 同时返回 DataFrame

**文件**：`src/services/data_engine.py`，`generate_tables()` 方法

**原返回值**：`List[str]`（文件名列表）

**新返回值**：`(List[str], Dict[str, DataFrame])` 元组

```python
# 原：
tables = self.generate_tables(df, table_types, column_mappings=table_column_mappings)

# 改：
tables, table_dfs = self.generate_tables(df, table_types, column_mappings=table_column_mappings)
# table_dfs = {"groupby": DataFrame, "trend": DataFrame, ...}
```

每个成功生成的表格除了保存 Excel，还在内存中保留 DataFrame，供后续分析使用，**不重复计算**。

---

### 改动 2：`analyze()` 收集渲染错误并传递

**文件**：`src/services/data_engine.py`，`analyze()` 方法

新增收集 `render_errors`（Plotly 渲染时的异常），以及将 `column_mappings`、`render_errors`、`table_dfs` 一并传入分析函数：

```python
# 收集渲染错误
render_errors = chart_result_data.get("errors", [])

# 传入分析函数
result_text = self._generate_chart_analysis(
    query, df, chart_files, tables, data_summary,
    cleaning_report=cleaning_report,
    column_mappings=column_mappings,       # 图表列映射（x/y/color 等）
    render_errors=render_errors,           # 渲染阶段报错
    table_dfs=table_dfs,                   # 表格真实 DataFrame
)
```

---

### 改动 3：`_generate_chart_analysis()` 重写——真正有依据的分析

**文件**：`src/services/data_engine.py`，`_generate_chart_analysis()` 方法

新增三个参数：

| 参数 | 类型 | 作用 |
|------|------|------|
| `column_mappings` | `Dict` | 每张图表的列角色映射 |
| `render_errors` | `List[str]` | 渲染失败的错误列表 |
| `table_dfs` | `Dict[str, DataFrame]` | 每张表格的真实数据 |

#### Prompt 新增三个信息块

**① 图表列映射核查区**

LLM 能看到每张图表的实际配置，例如：

```
【图表列映射（请核查是否回答了用户问题）】
  [已生成] 条形图（bar）— X轴=部门, Y轴=销售额, 颜色分组=产品线, 聚合方式=sum
  [已生成] 折线图（line）— X轴=月份, Y轴=销售额
  [跳过] 饼图（pie）— 配置阶段失败: 缺少必填字段 'names_col'
  [渲染失败] histogram: column 'x' not found in DataFrame
```

**② 表格真实数据预览区**

LLM 能看到每张表格的前 5 行，例如：

```
【表格真实数据预览】
  分组汇总表（groupby，前5行）:
         销售额(sum)  数量(sum)  利润率(mean)
  部门
  华东       3200000      4520         0.32
  华北       2800000      3810         0.28
  华南       2100000      2940         0.35
  ...
```

**③ 数据清洗操作区**（延续上次改动）

已存在，无变化。

#### Prompt 指令重写

LLM 被要求完成两项任务：

```
任务A（自检）：核查图表列映射是否回答了用户的问题。
               若某图表的轴/分组选错了列，请直接指出。

任务B（分析）：基于表格的真实数据，给出有数字依据的洞察，
               而非泛泛描述。
```

输出结构固定为四节：

```
### 图表自检
对每张图表逐一判断映射是否正确；对跳过/失败的图表说明补救方案

### 数据洞察
3-5 条有具体数字支撑的发现（禁止使用"较高""有所增加"等模糊词）

### 数据质量说明
清洗/异常值处理对结论的影响

### 建议
1-3 条针对用户问题的业务建议
```

---

## 改动前后对比

### 改动前（盲写）

```
LLM 看到：
  【已生成的图表】
  - 条形图 - 展示分类数据对比 (bar_chart.png)
  - 折线图 - 展示数据趋势变化 (line_chart.png)

LLM 输出：
  "根据数据，各地区销售额存在差异，折线图显示整体呈上升趋势..."
  （无法确认是否真的画了销售额，也不知道趋势是哪段时间）
```

### 改动后（有依据）

```
LLM 看到：
  【图表列映射】
  [已生成] 条形图 — X轴=部门, Y轴=销售额, 聚合方式=sum
  [已生成] 折线图 — X轴=月份, Y轴=销售额

  【表格真实数据预览】
  分组汇总表（前5行）:
         销售额(sum)
  华东     3200000
  华北     2800000

LLM 输出：
  ### 图表自检
  - 条形图：X轴=部门、Y轴=销售额，与用户"各部门销售对比"问题直接对应，映射正确。
  - 折线图：X轴=月份，能展示时间趋势，符合需求。

  ### 数据洞察
  - 华东区销售额 320 万，占全国总额的 38%，是最大销售区域。
  - 华北区 280 万排名第二，与华东差距约 14%。
```

---

## 接口兼容性

| 变化点 | 说明 |
|--------|------|
| `generate_tables()` 返回值改为元组 | `analyze()` 已同步更新解包，其他调用方若直接调用需注意 |
| `_generate_chart_analysis()` 新增 3 个可选参数 | 向后兼容（均有默认值 `None`），不传时行为与原来一致 |
