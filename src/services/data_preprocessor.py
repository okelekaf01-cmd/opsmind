"""
数据预处理模块

将用户上传的原始表格清洗为干净的结构化数据，并自动生成业务分析所需的衍生属性。

主要功能：
- diagnose()         : 数据质量诊断报告（缺失率、重复行、类型异常、高基数列）
- clean()            : 基础数据清洗（去重、缺失值填充/删除、类型推断修正）
- generate_derived() : 衍生属性自动生成（年龄段、时间维度展开、LLM建议分箱）
- suggest_derived()  : LLM 根据查询意图建议衍生属性
- prepare()          : 一站式预处理（clean + suggest_derived + generate_derived）
"""

import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from src.utils.llm_timeouts import LLM_TIMEOUT_SECONDS

logger = logging.getLogger(__name__)

# ─── 阈值配置 ──────────────────────────────────────────────────────────────────
MISSING_DROP_THRESHOLD = 0.30       # 缺失率 > 30% → 删除该列
MISSING_FILL_THRESHOLD = 0.05       # 缺失率 > 5% → 填充并警告
HIGH_CARDINALITY_RATIO = 0.90       # 唯一值/总行数 > 90%
HIGH_CARDINALITY_MIN_UNIQUE = 20    # 且唯一值 > 20 → 高基数分类列
NUMERIC_CONVERSION_THRESHOLD = 0.80 # 字符串 → 数值 转换成功率 ≥ 80% → 执行转换
DATETIME_CONVERSION_THRESHOLD = 0.80

# ─── 年龄分箱 ──────────────────────────────────────────────────────────────────
AGE_BINS = [0, 18, 35, 55, 70, np.inf]
AGE_LABELS = ["0-18岁", "18-35岁", "35-55岁", "55-70岁", "70岁以上"]
AGE_COL_KEYWORDS = ["年龄", "age", "岁数"]

# ─── 日期关键词（列名包含这些词时尝试转换为 datetime） ─────────────────────────
DATE_COL_KEYWORDS = [
    "日期", "时间", "date", "time", "创建", "更新",
    "注册", "入职", "离职", "出生", "birthday",
]

# ─── 时间维度映射 ──────────────────────────────────────────────────────────────
QUARTER_MAP = {
    1: "Q1", 2: "Q1", 3: "Q1",
    4: "Q2", 5: "Q2", 6: "Q2",
    7: "Q3", 8: "Q3", 9: "Q3",
    10: "Q4", 11: "Q4", 12: "Q4",
}
WEEKDAY_MAP = {
    0: "周一", 1: "周二", 2: "周三",
    3: "周四", 4: "周五", 5: "周六", 6: "周日",
}


class DataPreprocessor:
    """
    数据预处理器

    用法示例::

        preprocessor = DataPreprocessor(client=openai_client)

        # 诊断
        report = preprocessor.diagnose(df)
        print(report["summary"])

        # 一站式预处理（推荐）
        df_clean = preprocessor.prepare(df, query="分析各年龄段的消费金额分布")

    """

    def __init__(self, client=None):
        """
        Args:
            client: OpenAI-compatible 客户端（DeepSeek），用于 LLM 辅助功能，可为 None
        """
        self.client = client
        # 最近一次 prepare() 的清洗操作报告（实际执行了什么动作）
        self._cleaning_report: Dict[str, Any] = {}

    # ──────────────────────────────────────────────────────────────────────────
    # 1. 诊断
    # ──────────────────────────────────────────────────────────────────────────

    def diagnose(self, df: pd.DataFrame) -> Dict[str, Any]:
        """
        生成数据质量诊断报告。

        Returns:
            dict 包含::

                {
                    "missing_rates":        {col: float},   # 各列缺失率
                    "duplicate_rows":       int,            # 重复行数
                    "type_issues":          {col: str},     # 疑似类型异常的列
                    "constant_cols":        [str],          # 常量列（唯一值=1）
                    "high_cardinality_cols":[str],          # 高基数分类列
                    "summary":              str,            # 人类可读摘要
                }
        """
        n = len(df)
        if n == 0:
            return {
                "missing_rates": {},
                "duplicate_rows": 0,
                "type_issues": {},
                "constant_cols": [],
                "high_cardinality_cols": [],
                "summary": "空数据集，无法诊断",
            }

        # 缺失率
        missing_rates: Dict[str, float] = (df.isnull().sum() / n).to_dict()

        # 重复行
        duplicate_rows = int(df.duplicated().sum())

        # 类型异常：object 列但内容大多是数字
        type_issues: Dict[str, str] = {}
        for col in df.select_dtypes(include=["object"]).columns:
            sample = df[col].dropna().head(500)
            if len(sample) == 0:
                continue
            converted = pd.to_numeric(sample, errors="coerce")
            ratio = converted.notna().sum() / len(sample)
            if ratio >= NUMERIC_CONVERSION_THRESHOLD:
                type_issues[col] = f"疑似数值型（{ratio:.0%} 可转为数字）"

        # 常量列
        constant_cols = [
            col for col in df.columns
            if df[col].nunique(dropna=True) <= 1
        ]

        # 高基数分类列（如 ID、姓名）
        high_cardinality_cols = []
        for col in df.select_dtypes(include=["object", "category"]).columns:
            n_unique = df[col].nunique(dropna=True)
            if n_unique > HIGH_CARDINALITY_MIN_UNIQUE and (n_unique / n) > HIGH_CARDINALITY_RATIO:
                high_cardinality_cols.append(col)

        # 摘要
        issues = []
        cols_with_missing = [c for c, r in missing_rates.items() if r > 0]
        if cols_with_missing:
            issues.append(f"{len(cols_with_missing)} 列存在缺失值")
        if duplicate_rows > 0:
            issues.append(f"{duplicate_rows} 行重复数据")
        if type_issues:
            issues.append(f"{len(type_issues)} 列类型疑似有误（数值存为字符串）")
        if constant_cols:
            issues.append(f"{len(constant_cols)} 列为常量列（无变化）")
        if high_cardinality_cols:
            issues.append(f"{len(high_cardinality_cols)} 列基数过高（疑似 ID 列）")

        summary = (
            "数据质量良好，无明显问题"
            if not issues
            else "发现问题：" + "；".join(issues)
        )

        return {
            "missing_rates": missing_rates,
            "duplicate_rows": duplicate_rows,
            "type_issues": type_issues,
            "constant_cols": constant_cols,
            "high_cardinality_cols": high_cardinality_cols,
            "summary": summary,
        }

    # ──────────────────────────────────────────────────────────────────────────
    # 2. 基础清洗
    # ──────────────────────────────────────────────────────────────────────────

    def clean(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        执行基础数据清洗，返回清洗后的副本（不修改原始 DataFrame）。

        步骤：
        1. 列名标准化（去除首尾空格）
        2. 删除完全重复行
        3. 字符串列去除首尾空格
        4. 疑似数值型的字符串列 → float
        5. 疑似日期型的字符串列 → datetime（仅对列名含日期关键词的列）
        6. 缺失值处理：> 30% 删列，≤ 30% 填充均值/众数

        副作用：将操作摘要写入 self._cleaning_report["clean"]
        """
        df = df.copy()
        original_shape = df.shape
        report: Dict[str, Any] = {
            "duplicates_dropped": 0,
            "type_conversions": [],
            "missing_filled": [],
            "columns_dropped": [],
        }

        # 1. 列名标准化
        df.columns = [str(c).strip() for c in df.columns]

        # 2. 删除完全重复行
        before = len(df)
        df = df.drop_duplicates()
        dropped = before - len(df)
        report["duplicates_dropped"] = dropped
        if dropped > 0:
            logger.info(f"[清洗] 删除 {dropped} 行重复数据")

        # 3. 字符串列去除首尾空格
        for col in df.select_dtypes(include=["object"]).columns:
            df[col] = df[col].apply(
                lambda x: x.strip() if isinstance(x, str) else x
            )

        # 4. 字符串 → 数值 类型修正
        for col in df.select_dtypes(include=["object"]).columns:
            sample = df[col].dropna().head(500)
            if len(sample) == 0:
                continue
            converted = pd.to_numeric(sample, errors="coerce")
            ratio = converted.notna().sum() / len(sample)
            if ratio >= NUMERIC_CONVERSION_THRESHOLD:
                df[col] = pd.to_numeric(df[col], errors="coerce")
                report["type_conversions"].append(f"'{col}' 转为数值型")
                logger.info(f"[清洗] 列 '{col}' 类型修正为数值型")

        # 5. 字符串 → 日期 类型修正（仅针对列名含日期关键词的列）
        for col in df.select_dtypes(include=["object"]).columns:
            col_lower = col.lower()
            if not any(kw in col_lower for kw in DATE_COL_KEYWORDS):
                continue
            sample = df[col].dropna().head(200)
            if len(sample) == 0:
                continue
            converted = pd.to_datetime(sample, errors="coerce", infer_datetime_format=True)
            ratio = converted.notna().sum() / len(sample)
            if ratio >= DATETIME_CONVERSION_THRESHOLD:
                df[col] = pd.to_datetime(df[col], errors="coerce", infer_datetime_format=True)
                report["type_conversions"].append(f"'{col}' 转为日期型")
                logger.info(f"[清洗] 列 '{col}' 类型修正为日期型")

        # 6. 缺失值处理
        n = len(df)
        cols_to_drop = []
        for col in list(df.columns):
            if n == 0:
                break
            missing_rate = df[col].isnull().sum() / n
            if missing_rate == 0:
                continue

            if missing_rate > MISSING_DROP_THRESHOLD:
                cols_to_drop.append(col)
                report["columns_dropped"].append(f"'{col}'(缺失率{missing_rate:.1%})")
                logger.warning(
                    f"[清洗] 列 '{col}' 缺失率 {missing_rate:.1%} > "
                    f"{MISSING_DROP_THRESHOLD:.0%}，将被删除"
                )
            else:
                if pd.api.types.is_numeric_dtype(df[col]):
                    fill_val = df[col].mean()
                    df[col] = df[col].fillna(fill_val)
                    fill_method = f"均值({fill_val:.4g})"
                elif pd.api.types.is_datetime64_any_dtype(df[col]):
                    mode_vals = df[col].mode()
                    fill_val = mode_vals.iloc[0] if not mode_vals.empty else pd.NaT
                    df[col] = df[col].fillna(fill_val)
                    fill_method = "众数(日期)"
                else:
                    mode_vals = df[col].mode()
                    if not mode_vals.empty:
                        df[col] = df[col].fillna(mode_vals.iloc[0])
                    fill_method = f"众数('{mode_vals.iloc[0] if not mode_vals.empty else ''}'')"

                if missing_rate > MISSING_FILL_THRESHOLD:
                    report["missing_filled"].append(
                        f"'{col}'(缺失率{missing_rate:.1%}, 填充方式:{fill_method})"
                    )
                    logger.warning(
                        f"[清洗] 列 '{col}' 缺失率 {missing_rate:.1%}，已用填充值处理"
                    )

        if cols_to_drop:
            df = df.drop(columns=cols_to_drop)
            logger.info(f"[清洗] 删除高缺失列: {cols_to_drop}")

        report["shape_before"] = f"{original_shape[0]}行×{original_shape[1]}列"
        report["shape_after"] = f"{len(df)}行×{len(df.columns)}列"
        self._cleaning_report["clean"] = report

        logger.info(
            f"[清洗] 完成：{original_shape[0]}行×{original_shape[1]}列"
            f" → {len(df)}行×{len(df.columns)}列"
        )
        return df

    def _handle_outliers(self, df: pd.DataFrame, strategy: str = "cap") -> pd.DataFrame:
        """
        IQR 法检测并处理数值列中的异常值。

        Args:
            df: 已经过 clean() 的 DataFrame
            strategy: "cap" 将异常值截断到 [Q1-1.5×IQR, Q3+1.5×IQR]（默认）
                      "drop" 删除含异常值的行

        副作用：将操作摘要写入 self._cleaning_report["outliers"]
        """
        df = df.copy()
        outlier_report: List[str] = []
        numeric_cols = df.select_dtypes(include=["number"]).columns.tolist()

        for col in numeric_cols:
            series = df[col].dropna()
            if len(series) < 4:
                continue
            q1, q3 = series.quantile(0.25), series.quantile(0.75)
            iqr = q3 - q1
            if iqr == 0:
                continue
            lower, upper = q1 - 1.5 * iqr, q3 + 1.5 * iqr
            n_outliers = int(((df[col] < lower) | (df[col] > upper)).sum())
            if n_outliers == 0:
                continue

            if strategy == "cap":
                df[col] = df[col].clip(lower=lower, upper=upper)
                outlier_report.append(
                    f"'{col}': {n_outliers}个异常值已截断至 [{lower:.4g}, {upper:.4g}]"
                )
                logger.info(f"[异常值] 列 '{col}': {n_outliers} 个异常值截断至 [{lower:.4g}, {upper:.4g}]")
            elif strategy == "drop":
                mask = (df[col] >= lower) & (df[col] <= upper) | df[col].isna()
                df = df[mask]
                outlier_report.append(f"'{col}': 删除 {n_outliers} 行异常值")
                logger.info(f"[异常值] 列 '{col}': 删除 {n_outliers} 行异常值")

        self._cleaning_report["outliers"] = outlier_report
        return df

    # ──────────────────────────────────────────────────────────────────────────
    # 3. 衍生属性生成
    # ──────────────────────────────────────────────────────────────────────────

    def generate_derived(
        self,
        df: pd.DataFrame,
        suggestions: Optional[List[Dict]] = None,
    ) -> pd.DataFrame:
        """
        自动生成衍生属性，返回添加了新列的 DataFrame 副本。

        自动规则（无需配置）：
        - 列名含"年龄/age/岁数"的数值列 → 生成 ``{列名}_段`` 年龄分箱列
        - datetime 类型列 → 生成 ``{列名}_年``、``{列名}_月``、``{列名}_季度``、``{列名}_星期``

        可选规则（LLM 建议，通过 suggestions 参数传入）：
        - type="bin"     : 数值分箱 → 分类列
        - type="extract" : 正则提取字符串子串
        - type="calc"    : 两列四则运算生成新列

        Args:
            df: 输入 DataFrame（已经过 clean）
            suggestions: LLM 建议的衍生规则，由 suggest_derived() 返回
        """
        df = df.copy()

        # 3a. 年龄段分箱
        for col in df.columns:
            col_lower = col.lower()
            if any(kw in col_lower for kw in AGE_COL_KEYWORDS):
                if pd.api.types.is_numeric_dtype(df[col]):
                    new_col = f"{col}_段"
                    if new_col not in df.columns:
                        df[new_col] = pd.cut(
                            df[col],
                            bins=AGE_BINS,
                            labels=AGE_LABELS,
                            right=False,
                        )
                        logger.info(f"[衍生] 生成年龄段列 '{new_col}'（基于 '{col}'）")

        # 3b. 日期维度展开
        datetime_cols = df.select_dtypes(
            include=["datetime64[ns]", "datetime64[ns, UTC]"]
        ).columns.tolist()
        # 也处理 timezone-aware datetime
        for col in df.columns:
            if col in datetime_cols:
                continue
            if hasattr(df[col], "dt") and pd.api.types.is_datetime64_any_dtype(df[col]):
                datetime_cols.append(col)

        for col in datetime_cols:
            prefix = col
            if f"{prefix}_年" not in df.columns:
                df[f"{prefix}_年"] = df[col].dt.year.astype("Int64")
            if f"{prefix}_月" not in df.columns:
                df[f"{prefix}_月"] = df[col].dt.month.astype("Int64")
            if f"{prefix}_季度" not in df.columns:
                df[f"{prefix}_季度"] = df[col].dt.month.map(QUARTER_MAP)
            if f"{prefix}_星期" not in df.columns:
                df[f"{prefix}_星期"] = df[col].dt.dayofweek.map(WEEKDAY_MAP)
            logger.info(f"[衍生] 从日期列 '{col}' 展开：年、月、季度、星期")

        # 3c. 执行 LLM 建议的额外衍生规则
        if suggestions:
            df = self._apply_suggestions(df, suggestions)

        return df

    def _apply_suggestions(
        self, df: pd.DataFrame, suggestions: List[Dict]
    ) -> pd.DataFrame:
        """
        执行 LLM 返回的衍生规则列表。

        每条规则结构：

        bin::

            {"type": "bin", "source_col": "收入", "new_col": "收入层级",
             "bins": [0, 5000, 15000, 30000, 999999],
             "labels": ["低收入", "中低收入", "中高收入", "高收入"]}

        extract::

            {"type": "extract", "source_col": "地址", "new_col": "省份",
             "pattern": "^(.*?)省"}

        calc::

            {"type": "calc", "source_col": "收入", "new_col": "税后收入",
             "op": "*", "other_col": "税率"}
        """
        for rule in suggestions:
            try:
                rule_type = rule.get("type", "")
                new_col = rule.get("new_col", "")
                source_col = rule.get("source_col", "")

                if not new_col or not source_col:
                    continue
                if source_col not in df.columns:
                    logger.debug(f"[衍生] 源列 '{source_col}' 不存在，跳过规则: {rule}")
                    continue
                if new_col in df.columns:
                    logger.debug(f"[衍生] 列 '{new_col}' 已存在，跳过")
                    continue

                if rule_type == "bin":
                    bins = rule.get("bins")
                    labels = rule.get("labels")
                    if (
                        bins and labels
                        and len(labels) == len(bins) - 1
                        and pd.api.types.is_numeric_dtype(df[source_col])
                    ):
                        df[new_col] = pd.cut(
                            df[source_col], bins=bins, labels=labels, right=False
                        )
                        logger.info(
                            f"[衍生] LLM建议：对 '{source_col}' 分箱 → '{new_col}'"
                        )

                elif rule_type == "extract":
                    pattern = rule.get("pattern", "")
                    if pattern:
                        extracted = df[source_col].astype(str).str.extract(
                            f"({pattern})", expand=False
                        )
                        df[new_col] = extracted
                        logger.info(
                            f"[衍生] LLM建议：从 '{source_col}' 提取正则 → '{new_col}'"
                        )

                elif rule_type == "calc":
                    op = rule.get("op", "+")
                    other_col = rule.get("other_col", "")
                    if other_col and other_col in df.columns:
                        if op == "+":
                            df[new_col] = df[source_col] + df[other_col]
                        elif op == "-":
                            df[new_col] = df[source_col] - df[other_col]
                        elif op == "*":
                            df[new_col] = df[source_col] * df[other_col]
                        elif op == "/":
                            df[new_col] = df[source_col] / df[other_col].replace(0, np.nan)
                        logger.info(
                            f"[衍生] LLM建议：{source_col} {op} {other_col} → '{new_col}'"
                        )

            except Exception as e:
                logger.warning(f"[衍生] 规则执行失败 {rule}: {e}")

        return df

    # ──────────────────────────────────────────────────────────────────────────
    # 4. LLM 衍生属性建议
    # ──────────────────────────────────────────────────────────────────────────

    def suggest_derived(self, df: pd.DataFrame, query: str) -> List[Dict]:
        """
        让 LLM 根据数据结构和用户查询，建议应生成哪些衍生属性。

        Returns:
            衍生规则列表，可直接传入 generate_derived(suggestions=...) 使用。
            失败或无建议时返回空列表 []。
        """
        if self.client is None:
            return []

        # 构造列信息摘要（避免 prompt 过长）
        col_info_lines = []
        for col in df.columns:
            dtype = str(df[col].dtype)
            n_unique = df[col].nunique(dropna=True)
            sample_vals = df[col].dropna().head(5).tolist()
            col_info_lines.append(
                f"  - {col} [dtype:{dtype}, 唯一值:{n_unique}, 示例:{sample_vals}]"
            )
        col_info_str = "\n".join(col_info_lines)

        prompt = f"""你是一个数据工程师。请根据以下数据列信息和用户分析需求，建议需要生成哪些衍生属性。

【数据列信息】
{col_info_str}

【用户分析需求】
{query}

【规则】
- 只建议对本次分析有实质帮助、且源数据中不存在的衍生属性
- 若有年龄数值列，建议生成年龄段分箱
- 若有收入/金额/薪资等数值列，建议生成高中低分层
- 若有日期列且尚未展开，建议展开为年/月/季度（若分析需要）
- 不要建议与现有列完全重复的属性

请以 JSON 数组返回，每条规则包含：
- type: "bin" | "extract" | "calc"
- source_col: 现有列名
- new_col: 新列名（中文）
- 附加字段：
  - bin: bins (数值边界列表, 含首尾), labels (标签列表, 长度=len(bins)-1)
  - extract: pattern (正则表达式)
  - calc: op ("+"/"-"/"*"/"/" 之一), other_col (另一列名)

若没有有价值的建议，返回 []. 只返回 JSON，不要有任何解释文字。"""

        try:
            response = self.client.chat.completions.create(
                model="deepseek-chat",
                messages=[
                    {
                        "role": "system",
                        "content": "你是一个数据工程师，只返回 JSON 格式的衍生属性建议。",
                    },
                    {"role": "user", "content": prompt},
                ],
                temperature=0.2,
                timeout=LLM_TIMEOUT_SECONDS,
                max_tokens=800,
            )
            raw = response.choices[0].message.content.strip()
            # 提取第一个 JSON 数组
            match = re.search(r"\[.*?\]", raw, re.DOTALL)
            if match:
                suggestions = json.loads(match.group())
                if isinstance(suggestions, list):
                    logger.info(f"[LLM衍生建议] 收到 {len(suggestions)} 条建议")
                    return suggestions
        except Exception as e:
            logger.warning(f"[LLM衍生建议] 请求失败: {e}")

        return []

    # ──────────────────────────────────────────────────────────────────────────
    # 5. 宽表结构检测与归一化
    # ──────────────────────────────────────────────────────────────────────────

    # 30 省市关键词，用于推断 Unnamed 列语义
    _PROVINCE_KEYWORDS = [
        "北京", "天津", "上海", "重庆", "河北", "山西", "辽宁", "吉林", "黑龙江",
        "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南",
        "广东", "海南", "四川", "贵州", "云南", "陕西", "甘肃", "青海", "内蒙古",
        "广西", "西藏", "宁夏", "新疆",
    ]
    _DATE_STR_PATTERN = re.compile(
        r'^\d{4}[Qq]\d$|^[Qq]\d\s?\d{4}$|^[A-Za-z]{3}-?\d{4}$'
        r'|^\d{4}-\d{2}$|^\d{4}年\d{1,2}月$',
        re.IGNORECASE,
    )

    def detect_structure(self, df: pd.DataFrame) -> Dict[str, Any]:
        """
        轻量级宽表结构检测（无 LLM 调用）。

        Returns:
            {
                needs_attention: bool,
                confidence:      float (0–1),
                format:          "wide_year" | "wide_date" | "normal",
                year_cols:       [列名],
                date_str_cols:   [列名],
                text_cols:       [非时间文本列名],
                nan_cols:        [全 NaN 列名],
                unnamed_cols:    [Unnamed: N 列名],
                inferred_names:  {"Unnamed: 0": "省份"},
                suggested_config: {...} | None,
            }
        """
        n_cols = max(len(df.columns), 1)

        # 整数年份列（列名可直接转 int，且落在 [1900, 2100]）
        year_cols: List[str] = []
        for col in df.columns:
            try:
                v = int(col)
                if 1900 <= v <= 2100:
                    year_cols.append(str(col))
            except (ValueError, TypeError):
                pass

        # 日期字符串列名（"2023Q1" / "Jan-2023" 等）
        date_str_cols: List[str] = [
            str(col) for col in df.columns
            if self._DATE_STR_PATTERN.match(str(col).strip())
            and str(col) not in year_cols
        ]

        all_time_cols = year_cols + date_str_cols

        # 全 NaN 列
        nan_cols: List[str] = [str(col) for col in df.columns if df[col].isna().all()]

        # Unnamed 索引列（object dtype，列名以 "Unnamed:" 开头）
        unnamed_cols: List[str] = [
            str(col) for col in df.columns
            if str(col).startswith("Unnamed:") and df[col].dtype == object
        ]

        # 普通文本列（排除时间列、全 NaN 列、Unnamed 列）
        time_col_set = set(all_time_cols)
        nan_col_set  = set(nan_cols)
        text_cols: List[str] = [
            str(col) for col in df.columns
            if str(col) not in time_col_set
            and str(col) not in nan_col_set
            and not str(col).startswith("Unnamed:")
        ]

        # ── 置信度计算 ──────────────────────────────────────────────────────
        n_time = len(all_time_cols)
        n_text_obj = sum(
            1 for c in text_cols
            if str(c) in df.columns and df[c].dtype == object
        )
        confidence = 0.0
        if n_time >= 3:
            time_ratio = n_time / n_cols
            confidence += 0.5 if time_ratio > 0.7 else (0.3 if time_ratio > 0.4 else 0.1)
            if n_text_obj == 1:
                confidence += 0.3
            elif n_text_obj > 1:
                confidence += 0.1
            if len(df) < 200:
                confidence += 0.2
        confidence = min(confidence, 1.0)

        # ── 推断 Unnamed 列语义名 ─────────────────────────────────────────
        inferred_names: Dict[str, str] = {}
        for col in unnamed_cols:
            if col in df.columns:
                inferred_names[col] = self._infer_column_name(df[col])

        # ── 检测潜在的无效表头行（说明行/单位行位于真正列名之前）────────────
        # 判断依据：大多数列名是 "Unnamed: N"，而首行数据值看起来更像真正列名
        suggested_header_row: Optional[int] = None
        unnamed_ratio = sum(1 for c in df.columns if str(c).startswith("Unnamed:")) / n_cols
        if unnamed_ratio > 0.4 and len(df) > 0:
            row0_str_count = sum(
                1 for v in df.iloc[0]
                if isinstance(v, str) and v.strip() and not str(v).startswith("Unnamed:")
            )
            if row0_str_count / n_cols > 0.25:
                suggested_header_row = 0  # df.iloc[0] 应作为真正的列名

        # ── 构建建议配置 ──────────────────────────────────────────────────
        suggested_config: Optional[Dict] = None
        fmt = "wide_year" if year_cols else ("wide_date" if date_str_cols else "normal")

        if n_time >= 3:
            # id_vars 优先取 Unnamed 列，再取第一个 object 文本列
            id_var_candidates = unnamed_cols + [
                c for c in text_cols if c in df.columns and df[c].dtype == object
            ]
            id_var_raw = id_var_candidates[0] if id_var_candidates else str(df.columns[0])
            rename_id_var = inferred_names.get(id_var_raw, id_var_raw)

            suggested_config = {
                "action":        "melt",
                "id_vars":       [id_var_raw],
                "value_vars":    all_time_cols,
                "var_name":      "年份" if year_cols else "时间",
                "value_name":    "值",
                "rename_id_var": rename_id_var,
                "drop_cols":     nan_cols,
            }

        needs_attention = (
            confidence >= 0.4
            or bool(unnamed_cols)
            or bool(nan_cols)
            or suggested_header_row is not None
        )

        return {
            "needs_attention":     needs_attention,
            "confidence":          round(confidence, 3),
            "format":              fmt,
            "year_cols":           year_cols,
            "date_str_cols":       date_str_cols,
            "text_cols":           text_cols,
            "nan_cols":            nan_cols,
            "unnamed_cols":        unnamed_cols,
            "inferred_names":      inferred_names,
            "suggested_config":    suggested_config,
            "suggested_header_row": suggested_header_row,
        }

    def _infer_column_name(self, series: pd.Series) -> str:
        """根据列的值内容推断合适的中文语义名称。"""
        COMPANY_KEYWORDS  = ["公司", "企业", "集团", "有限", "股份"]
        PRODUCT_KEYWORDS  = ["产品", "品类", "商品", "型号", "规格"]
        DEPT_KEYWORDS     = ["部门", "部", "科", "组", "团队"]

        vals = series.dropna().astype(str).tolist()
        if not vals:
            return "类别"
        n = len(vals)

        def _hit_ratio(keywords):
            return sum(1 for v in vals if any(kw in v for kw in keywords)) / n

        if _hit_ratio(self._PROVINCE_KEYWORDS) > 0.3:
            return "省份"
        if _hit_ratio(COMPANY_KEYWORDS) > 0.3:
            return "公司"
        if _hit_ratio(PRODUCT_KEYWORDS) > 0.3:
            return "产品"
        if _hit_ratio(DEPT_KEYWORDS) > 0.3:
            return "部门"
        return "类别"

    def _melt_wide_table(self, df: pd.DataFrame, config: Dict) -> pd.DataFrame:
        """按照 config 将宽表 melt 为长表（drop_cols 由 normalize() 预先处理）。"""
        df = df.copy()

        # 1. 重命名 id_var
        id_vars_raw = config.get("id_vars", [])
        rename_id_var = config.get("rename_id_var")
        id_vars_final = list(id_vars_raw)
        if (id_vars_raw and rename_id_var
                and id_vars_raw[0] in df.columns
                and id_vars_raw[0] != rename_id_var):
            df = df.rename(columns={id_vars_raw[0]: rename_id_var})
            id_vars_final = [rename_id_var]

        # 3. 仅保留实际存在的 value_vars
        value_vars = [str(c) for c in config.get("value_vars", []) if str(c) in df.columns]
        var_name   = config.get("var_name", "年份")
        value_name = config.get("value_name", "值")

        df = df.melt(
            id_vars=id_vars_final,
            value_vars=value_vars,
            var_name=var_name,
            value_name=value_name,
        )
        df[var_name] = pd.to_numeric(df[var_name], errors="ignore")
        df = df.dropna(subset=[value_name])
        return df

    def normalize(self, df: pd.DataFrame,
                  config: Optional[Dict] = None) -> Tuple[pd.DataFrame, Dict]:
        """
        结构归一化 step 0。

        Args:
            df:     原始 DataFrame
            config: 用户确认的转换配置（来自 UI），None 表示自动无损清理

        Returns:
            (df_out, report) 元组，report 记录了操作内容。
        """
        df = df.copy()
        # 统一列名为字符串，避免 Excel 整数列名（2009/int64）与配置字符串不匹配
        df.columns = [str(c) for c in df.columns]
        report: Dict[str, Any] = {"action": "none", "details": []}

        if config is None:
            # 无用户配置：仅自动执行无损操作（删全 NaN 列、重命名 Unnamed）
            detection = self.detect_structure(df)

            nan_cols = [c for c in detection.get("nan_cols", []) if c in df.columns]
            if nan_cols:
                df = df.drop(columns=nan_cols)
                report["details"].append(f"自动删除全空列: {nan_cols}")

            inferred = detection.get("inferred_names", {})
            valid_rename = {k: v for k, v in inferred.items() if k in df.columns}
            if valid_rename:
                df = df.rename(columns=valid_rename)
                report["details"].append(f"自动重命名 Unnamed 列: {valid_rename}")

            report["action"] = "auto_clean"
            return df, report

        # 用户提供了配置
        action = config.get("action", "none")

        # ── A. 表头行校正（优先于列操作，列名变化会影响后续 drop/melt 步骤）──
        header_row = config.get("header_row")
        if isinstance(header_row, int) and 0 <= header_row < len(df):
            new_cols = [
                str(v).strip() if pd.notna(v) else f"Col_{i}"
                for i, v in enumerate(df.iloc[header_row])
            ]
            df = df.iloc[header_row + 1:].reset_index(drop=True)
            df.columns = new_cols
            report["details"].append(
                f"重设表头: 使用第 {header_row} 行作为列名（跳过前 {header_row + 1} 行）"
            )
            logger.info(f"[normalize] 表头校正: 行 {header_row} → 列名 {new_cols[:5]}...")

        # ── B. 删除 drop_cols（全 NaN 列等无用列）──
        drop_cols = [c for c in config.get("drop_cols", []) if c in df.columns]
        if drop_cols:
            df = df.drop(columns=drop_cols)
            report["details"].append(f"删除指定列: {drop_cols}")

        if action == "melt":
            try:
                df = self._melt_wide_table(df, config)
                report["action"] = "melt"
                report["details"].append(
                    f"宽表转长表完成: {len(df)}行×{len(df.columns)}列"
                )
                logger.info(f"[normalize] 宽表转长表: {len(df)}行×{len(df.columns)}列")
            except Exception as e:
                report["details"].append(f"宽表转换失败: {e}")
                logger.warning(f"[normalize] melt 失败: {e}")
        else:
            report["action"] = "none"

        return df, report

    # ──────────────────────────────────────────────────────────────────────────
    # 6. 一站式预处理
    # ──────────────────────────────────────────────────────────────────────────

    def prepare(
        self,
        df: pd.DataFrame,
        query: Optional[str] = None,
        use_llm_suggestions: bool = True,
        table_config: Optional[Dict] = None,
    ) -> tuple:
        """
        一站式预处理：normalize → clean → outlier处理 → suggest_derived（可选） → generate_derived。

        Args:
            df: 原始 DataFrame（load_data 的直接输出）
            query: 用户查询意图，用于 LLM 衍生建议（可为 None）
            use_llm_suggestions: 是否启用 LLM 衍生建议（默认 True，需要 client）
            table_config: 用户确认的宽表转换配置（来自 UI），None 表示自动无损清理

        Returns:
            (df_cleaned, cleaning_report) 元组：
                df_cleaned   - 预处理后的 DataFrame（副本，不影响原始数据）
                cleaning_report - 记录了本次预处理所有操作的报告字典
        """
        self._cleaning_report = {}

        # 步骤 0：结构归一化（宽表→长表等）
        df, norm_report = self.normalize(df, table_config)
        self._cleaning_report["normalize"] = norm_report

        # 步骤 1：基础清洗（去重、类型修正、缺失值处理）
        df = self.clean(df)

        # 步骤 2：异常值处理（IQR cap，不破坏数据分布）
        df = self._handle_outliers(df, strategy="cap")

        # 步骤 3：LLM 衍生属性建议
        suggestions: List[Dict] = []
        if use_llm_suggestions and self.client is not None and query:
            try:
                suggestions = self.suggest_derived(df, query)
                self._cleaning_report["llm_suggestions_applied"] = len(suggestions)
            except Exception as e:
                logger.warning(f"[预处理] LLM 衍生建议失败，跳过: {e}")

        # 步骤 4：生成衍生属性（自动规则 + LLM建议）
        df = self.generate_derived(df, suggestions=suggestions)

        return df, dict(self._cleaning_report)
