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
import os
from copy import deepcopy
from dataclasses import dataclass
from typing import Literal
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from jsonschema import ValidationError, validate
from src.utils.llm_timeouts import LLM_TIMEOUT_SECONDS, extract_json_text
from src.utils.model_config import ModelRole, get_model, get_timeout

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

SPECIAL_MISSING_MARKERS = {
    "—", "－", "n/a", "暂无", "无", "空", "/", "--", "na",
}
UNIT_TOKENS = (
    "万元", "亿元", "元", "%", "人", "次", "天", "小时",
    "岁", "kg", "g", "吨", "cm", "m", "km", "件", "单", "家",
)
TOTAL_ROW_KEYWORDS = ("合计", "小计", "总计", "total", "subtotal")
METADATA_HINT_KEYWORDS = ("数据来源", "统计口径", "备注", "说明", "单位", "制表", "填报")
PREPROCESS_RULE_CONFIDENCE_THRESHOLD = 0.30
SUBTOTAL_KEYWORDS = {"合计", "小计", "总计", "汇总", "Total", "Subtotal"}


class IssueType:
    WIDE_TABLE = "wide_table"
    SUBTOTAL_ROWS = "subtotal_rows"
    UNIT_IN_COLNAME = "unit_in_colname"
    MULTI_HEADER = "multi_header"
    METADATA_ROWS = "metadata_rows"
    SPECIAL_MISSING = "special_missing"
    TRANSPOSED = "transposed"
    DUPLICATE_COLS = "duplicate_cols"


@dataclass
class DataIssue:
    issue_type: str
    description: str
    severity: str
    auto_fix_params: Dict[str, Any]
    affected_scope: str
    rule_confidence: float


@dataclass
class EvaluatedIssue:
    issue_type: str
    decision: Literal["auto", "ask", "inform", "skip"]
    confidence: float
    user_message: str
    params: Dict[str, Any]

    def to_payload(self) -> Dict[str, Any]:
        return {
            "issue_type": self.issue_type,
            "user_message": self.user_message,
            "params": deepcopy(self.params),
            "confidence": self.confidence,
        }


PARAMS_SCHEMA: Dict[str, Dict[str, Any]] = {
    IssueType.SUBTOTAL_ROWS: {
        "type": "object",
        "additionalProperties": False,
        "required": ["row_indices"],
        "properties": {
            "row_indices": {
                "type": "array",
                "items": {"type": "integer", "minimum": 0},
                "minItems": 1,
            },
        },
    },
    IssueType.UNIT_IN_COLNAME: {
        "type": "object",
        "additionalProperties": False,
        "required": ["mapping"],
        "properties": {
            "mapping": {
                "type": "object",
                "minProperties": 1,
                "additionalProperties": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["clean_name", "unit"],
                    "properties": {
                        "clean_name": {"type": "string", "minLength": 1},
                        "unit": {"type": "string", "minLength": 1},
                    },
                },
            },
        },
    },
    IssueType.WIDE_TABLE: {
        "type": "object",
        "additionalProperties": False,
        "required": ["id_vars", "value_vars", "var_name", "value_name"],
        "properties": {
            "id_vars": {
                "type": "array",
                "items": {"type": "string", "minLength": 1},
                "minItems": 1,
            },
            "value_vars": {
                "type": "array",
                "items": {"type": "string", "minLength": 1},
                "minItems": 2,
            },
            "var_name": {"type": "string", "minLength": 1},
            "value_name": {"type": "string", "minLength": 1},
        },
    },
    IssueType.MULTI_HEADER: {
        "type": "object",
        "additionalProperties": False,
        "required": ["groups"],
        "properties": {
            "groups": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["header", "sub_cols"],
                    "properties": {
                        "header": {"type": "string", "minLength": 1},
                        "sub_cols": {
                            "type": "array",
                            "items": {"type": "string", "minLength": 1},
                            "minItems": 1,
                        },
                    },
                },
            },
        },
    },
    IssueType.METADATA_ROWS: {
        "type": "object",
        "additionalProperties": False,
        "required": ["header_row"],
        "properties": {
            "header_row": {"type": "integer", "minimum": 0, "maximum": 10},
        },
    },
    IssueType.SPECIAL_MISSING: {
        "type": "object",
        "additionalProperties": False,
        "required": ["columns"],
        "properties": {
            "columns": {
                "type": "object",
                "minProperties": 1,
                "additionalProperties": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["markers"],
                    "properties": {
                        "markers": {
                            "type": "array",
                            "items": {"type": "string", "minLength": 1},
                            "minItems": 1,
                        },
                    },
                },
            },
        },
    },
    IssueType.TRANSPOSED: {
        "type": "object",
        "additionalProperties": False,
        "required": ["index_col"],
        "properties": {
            "index_col": {"type": "string", "minLength": 1},
        },
    },
    IssueType.DUPLICATE_COLS: {
        "type": "object",
        "additionalProperties": False,
        "required": [],
        "properties": {},
    },
}

PREPROCESS_RESPONSE_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "required": ["issues"],
    "additionalProperties": False,
    "properties": {
        "issues": {
            "type": "array",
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
                    "confidence": {
                        "type": "number",
                        "minimum": 0.0,
                        "maximum": 1.0,
                    },
                    "user_message": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 80,
                    },
                    "params": {
                        "type": "object",
                    },
                },
            },
        },
    },
}

PREPROCESS_SYSTEM_PROMPT = """你是数据预处理专家。分析用户数据集，识别以下8类问题并给出修复参数。

─── 问题类型与 params 格式 ───

1. subtotal_rows — 数据中混入合计/小计/汇总行
   识别：某行第一列或任意列出现"合计"/"小计"/"总计"/"汇总"/"Total"/"Subtotal"
   params: {"row_indices": [7, 22]}

2. unit_in_colname — 列名含单位（如"销售额（万元）"）
   识别：列名包含括号内的单位词（万元/亿元/%/人/次/kg 等）
   params: {"mapping": {"销售额（万元）": {"clean_name": "销售额", "unit": "万元"}}}
   注意：mapping 的 key 必须是 all_columns 中存在的列名

3. wide_table — 宽表：时间/分类维度被展开为列名
   识别：多个列名是年份(2020/2021)、季度(Q1/Q2)、月份或其他分类枚举值
   params: {"id_vars": ["省份"], "value_vars": ["2021","2022","2023"], "var_name": "年份", "value_name": "销售额"}
   注意：id_vars + value_vars 必须来自 all_columns

4. multi_header — 多级表头：Excel 合并单元格导致 Unnamed 列
   识别：all_columns 中出现"Unnamed: N"模式，且其前一个命名列是父级标题
   params: {"groups": [{"header": "销售指标", "sub_cols": ["Unnamed: 1", "Unnamed: 2"]}]}

5. metadata_rows — 前几行是说明文字，真实列名被偏移
   识别：head_rows 的前几行中，大部分列值为空或为说明性字符串
   params: {"header_row": 2}

6. special_missing — 特殊缺失值标记未被识别为 NaN
   识别：str_col_samples 中出现 "—"/"－"/"N/A"/"n/a"/"暂无"/"无"/"*"
   params: {"columns": {"备注": {"markers": ["—", "暂无"]}}}

7. transposed — 行列颠倒：指标名在第一列，不同样本在列方向
   识别：列数远多于行数（cols > rows × 3），且第一列内容是指标名而非样本ID
   params: {"index_col": "指标名"}

8. duplicate_cols — 列名重复
   识别：all_columns 去重后数量少于原始数量
   params: {}

─── 决策标准 ───
- auto：问题确定，修复无歧义（合计行/重复列/特殊缺失值）
- ask：大概率正确但涉及结构变换，需用户确认（宽表/转置）
- inform：有多种解读，展示建议让用户决定（列名单位/多级表头）
- skip：判断为误报或与当前查询无关

─── 注意事项 ───
- row_indices 必须从上下文中的 _row_idx 字段读取（0-based）
- 列名类参数必须来自 all_columns 中的真实列名
- 同一数据集可能同时存在多个问题，全部输出

─── JSON 输出格式 ───
严格只输出如下结构的 JSON 对象，不要附加任何解释文字：
{
  "issues": [
    {
      "issue_type": "subtotal_rows",
      "decision": "auto",
      "confidence": 0.95,
      "user_message": "检测到第7行是合计行",
      "params": {"row_indices": [7]}
    }
  ]
}
如果没有发现任何问题，输出 {"issues": []}"""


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

    def build_df_context(self, df: pd.DataFrame) -> Dict[str, Any]:
        """构造供 LLM 识别预处理问题的最小上下文。"""
        safe_df = df.copy()
        safe_df.columns = [str(col) for col in safe_df.columns]

        head_rows = (
            safe_df.head(3)
            .reset_index()
            .rename(columns={"index": "_row_idx"})
            .to_dict(orient="records")
        )

        tail_rows = []
        if len(safe_df) > 3:
            tail_rows = (
                safe_df.tail(2)
                .reset_index()
                .rename(columns={"index": "_row_idx"})
                .to_dict(orient="records")
            )

        keyword_rows: List[Dict[str, Any]] = []
        for row_index, row in safe_df.iterrows():
            normalized_values = {
                str(col): row[col]
                for col in safe_df.columns
            }
            if any(str(value).strip() in SUBTOTAL_KEYWORDS for value in row.tolist()):
                keyword_rows.append({
                    "_row_idx": int(row_index),
                    **normalized_values,
                })

        str_col_samples = {
            str(col): [str(value) for value in safe_df[col].dropna().astype(str).unique()[:15]]
            for col in safe_df.select_dtypes(include="object").columns
            if safe_df[col].dropna().nunique() > 0
        }

        return {
            "shape": f"{len(safe_df)} rows × {len(safe_df.columns)} cols",
            "all_columns": [str(col) for col in safe_df.columns],
            "dtypes": {str(col): str(dtype) for col, dtype in safe_df.dtypes.items()},
            "head_rows": head_rows,
            "tail_rows": tail_rows,
            "keyword_rows": keyword_rows,
            "str_col_samples": str_col_samples,
            "null_counts": {
                str(col): int(count)
                for col, count in safe_df.isnull().sum().items()
                if int(count) > 0
            },
        }

    def llm_diagnose_and_evaluate(
        self,
        df: pd.DataFrame,
        query: str,
    ) -> List[EvaluatedIssue]:
        """
        通过单次 LLM 调用识别预处理问题，并用 schema + 引用校验兜底。
        """
        if self.client is None or not str(query or "").strip():
            return []

        df_context = self.build_df_context(df)
        raw_payload = self._request_preprocess_payload(query, df_context)
        if not raw_payload:
            return []

        issues = raw_payload.get("issues", [])
        if not isinstance(issues, list):
            return []

        evaluated: List[EvaluatedIssue] = []
        for item in issues:
            if not isinstance(item, dict):
                continue

            issue_type = str(item.get("issue_type") or "").strip()
            decision = self._normalize_issue_decision(item.get("decision"))
            confidence = self._safe_float(item.get("confidence"))
            user_message = self._normalize_user_message(item.get("user_message"))
            params = deepcopy(item.get("params") or {})

            if issue_type not in PARAMS_SCHEMA:
                continue

            try:
                validate(instance=params, schema=PARAMS_SCHEMA[issue_type])
                self._validate_issue_params(df, issue_type, params)
                self._validate_issue_dry_run(df, issue_type, params)
            except (ValidationError, ValueError) as exc:
                logger.warning("[preprocess] 跳过无效 issue %s: %s", issue_type, exc)
                continue

            evaluated.append(
                EvaluatedIssue(
                    issue_type=issue_type,
                    decision=decision,
                    confidence=confidence,
                    user_message=user_message,
                    params=params,
                )
            )

        return self._deduplicate_evaluated_issues(evaluated)

    def _request_preprocess_payload(
        self,
        query: str,
        df_context: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        user_content = json.dumps(
            {
                "query": query,
                "dataset": df_context,
            },
            ensure_ascii=False,
            default=str,
        )
        request_kwargs = {
            "model": get_model(ModelRole.STRUCT_JSON),
            "messages": [
                {"role": "system", "content": PREPROCESS_SYSTEM_PROMPT},
                {"role": "user", "content": user_content},
            ],
            "temperature": 0.1,
            "timeout": LLM_TIMEOUT_SECONDS,
            "max_tokens": 900,
        }

        content = ""
        max_retries = 2
        for attempt in range(1 + max_retries):
            try:
                response = self.client.chat.completions.create(
                    **request_kwargs,
                    response_format={"type": "json_object"},
                )
                content = response.choices[0].message.content or ""
                if content.strip():
                    break
                if attempt < max_retries:
                    logger.warning("[preprocess] JSON mode 返回空 content，重试 %d/%d", attempt + 1, max_retries)
            except Exception as exc:
                if attempt < max_retries:
                    logger.warning("[preprocess] json_object 调用失败，重试 %d/%d: %s", attempt + 1, max_retries, exc)
                else:
                    logger.warning("[preprocess] json_object 调用失败，回退纯 JSON 解析: %s", exc)
                    try:
                        response = self.client.chat.completions.create(**request_kwargs)
                        content = response.choices[0].message.content or ""
                    except Exception as inner_exc:
                        logger.warning("[preprocess] 预处理 LLM 调用失败: %s", inner_exc)
                        return None

        parsed = self._extract_json_payload(content)
        if not isinstance(parsed, dict):
            return None

        try:
            validate(instance=parsed, schema=PREPROCESS_RESPONSE_SCHEMA)
        except ValidationError as exc:
            logger.warning("[preprocess] LLM 返回结构不合法: %s", exc)
            return None

        return parsed

    def _extract_json_payload(self, raw: Any) -> Optional[Dict[str, Any]]:
        if isinstance(raw, dict):
            return raw

        text = str(raw or "").strip()
        if not text:
            return None

        candidates = [text]
        object_match = re.search(r"\{.*\}", text, re.DOTALL)
        if object_match:
            candidates.append(object_match.group())

        for candidate in candidates:
            try:
                parsed = json.loads(candidate)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                return parsed
        return None

    def _normalize_issue_decision(self, value: Any) -> str:
        normalized = str(value or "").strip().lower()
        if normalized in {"auto", "ask", "inform", "skip"}:
            return normalized
        return "skip"

    def _normalize_user_message(self, value: Any) -> str:
        text = re.sub(r"\s+", " ", str(value or "").strip())
        if not text:
            return "检测到数据结构问题，建议在分析前确认处理方式。"
        if len(text) > 80:
            return text[:79] + "…"
        return text

    def _validate_issue_params(
        self,
        df: pd.DataFrame,
        issue_type: str,
        params: Dict[str, Any],
    ) -> None:
        existing_columns = {str(col) for col in df.columns}

        if issue_type == IssueType.WIDE_TABLE:
            id_vars = [str(col) for col in params.get("id_vars", [])]
            value_vars = [str(col) for col in params.get("value_vars", [])]
            for column in id_vars + value_vars:
                if column not in existing_columns:
                    raise ValueError(f"wide_table 引用了不存在的列: {column}")
            if set(id_vars) & set(value_vars):
                raise ValueError("wide_table 的 id_vars 与 value_vars 不能重叠")

        elif issue_type == IssueType.UNIT_IN_COLNAME:
            for column in (params.get("mapping") or {}).keys():
                if str(column) not in existing_columns:
                    raise ValueError(f"unit_in_colname 引用了不存在的列: {column}")

        elif issue_type == IssueType.MULTI_HEADER:
            for group in params.get("groups", []):
                for column in group.get("sub_cols", []):
                    if str(column) not in existing_columns:
                        raise ValueError(f"multi_header 引用了不存在的列: {column}")

        elif issue_type == IssueType.METADATA_ROWS:
            header_row = int(params.get("header_row"))
            if header_row >= len(df):
                raise ValueError(f"metadata_rows header_row 越界: {header_row}")

        elif issue_type == IssueType.SPECIAL_MISSING:
            for column in (params.get("columns") or {}).keys():
                if str(column) not in existing_columns:
                    raise ValueError(f"special_missing 引用了不存在的列: {column}")

        elif issue_type == IssueType.TRANSPOSED:
            if str(params.get("index_col")) not in existing_columns:
                raise ValueError("transposed.index_col 不存在")

        elif issue_type == IssueType.SUBTOTAL_ROWS:
            max_index = len(df) - 1
            for row_index in params.get("row_indices", []):
                if int(row_index) < 0 or int(row_index) > max_index:
                    raise ValueError(f"subtotal_rows row_index 越界: {row_index}")

    def _validate_issue_dry_run(
        self,
        df: pd.DataFrame,
        issue_type: str,
        params: Dict[str, Any],
    ) -> None:
        trial_df = self.execute_fix(df.copy(), issue_type, params)
        if not isinstance(trial_df, pd.DataFrame):
            raise ValueError("fix 执行结果不是 DataFrame")
        if trial_df.empty and not df.empty:
            raise ValueError("fix 执行后数据为空")
        duplicate_count = pd.Index([str(col) for col in trial_df.columns]).duplicated().sum()
        if duplicate_count > 0:
            raise ValueError("fix 执行后仍存在重复列名")

    def _deduplicate_evaluated_issues(
        self,
        issues: List[EvaluatedIssue],
    ) -> List[EvaluatedIssue]:
        deduped: Dict[str, EvaluatedIssue] = {}
        priority = {"auto": 4, "ask": 3, "inform": 2, "skip": 1}
        for issue in issues:
            current = deduped.get(issue.issue_type)
            if current is None:
                deduped[issue.issue_type] = issue
                continue
            current_priority = priority.get(current.decision, 0)
            next_priority = priority.get(issue.decision, 0)
            if next_priority > current_priority or issue.confidence > current.confidence:
                deduped[issue.issue_type] = issue
        return list(deduped.values())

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

    def _handle_outliers(
        self,
        df: pd.DataFrame,
        strategy: str = "cap",
        enabled: bool = False,
    ) -> pd.DataFrame:
        """
        IQR 法检测异常值。

        PRD 4.29 阶段 C · Sub-C1：默认 enabled=False，**只检测不修改值**。
        - enabled=False（默认）：仅扫描并把检测结果写入 cleaning_report["outliers_detected"]，
          DataFrame 原样返回；解决 P2 — SG=62 被静默改写为 59.12 的根因。
        - enabled=True：保留旧行为（截断 / 删除），cleaning_report["outliers"] 仍记操作摘要。

        总开关：环境变量 OPSMIND_OUTLIER_HANDLING_ENABLED=1 全局打开；
        或外部调用者显式传 enabled=True。

        Args:
            df: 已经过 clean() 的 DataFrame
            strategy: "cap" 截断到 [Q1-1.5×IQR, Q3+1.5×IQR]（默认）
                      "drop" 删除含异常值的行
            enabled: 是否真正修改值；False 时 detection-only

        副作用：
            - enabled=False → cleaning_report["outliers_detected"]
            - enabled=True  → cleaning_report["outliers"]
        """
        # 全局开关：环境变量 > 函数参数；只要任一为 True 就启用值变换
        env_flag = os.getenv("OPSMIND_OUTLIER_HANDLING_ENABLED", "").strip().lower()
        env_enabled = env_flag in {"1", "true", "yes", "on"}
        do_modify = bool(enabled) or env_enabled

        # detection-only 不复制 df（节省内存），只读扫描
        if not do_modify:
            detected: List[Dict[str, Any]] = []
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
                detected.append({
                    "column": col,
                    "n_outliers": n_outliers,
                    "lower_bound": float(lower),
                    "upper_bound": float(upper),
                    "iqr": float(iqr),
                })
            self._cleaning_report["outliers_detected"] = detected
            # 起步阶段保留 outliers 字段为空 list，向后兼容老调用方
            self._cleaning_report.setdefault("outliers", [])
            if detected:
                logger.info(
                    "[异常值·检测模式] 共发现 %d 列存在异常值（值未修改，仅记录到 cleaning_report.outliers_detected）",
                    len(detected),
                )
            return df

        # ── 以下为旧行为分支（enabled=True 时才执行） ────────────────────────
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
                model=get_model(ModelRole.STRUCT_JSON),
                messages=[
                    {
                        "role": "system",
                        "content": "你是一个数据工程师，只返回 JSON 格式的衍生属性建议。",
                    },
                    {"role": "user", "content": prompt},
                ],
                temperature=0.2,
                timeout=get_timeout(ModelRole.STRUCT_JSON),
                max_tokens=800,
                response_format={"type": "json_object"},
            )
            raw = extract_json_text(response.choices[0].message.content.strip())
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
        converted_var = pd.to_numeric(df[var_name], errors="coerce")
        if converted_var.notna().all():
            df[var_name] = converted_var
        df = df.dropna(subset=[value_name])
        return df

    def _apply_structure_config(
        self,
        df: pd.DataFrame,
        config: Dict[str, Any],
        report: Optional[Dict[str, Any]] = None,
    ) -> Tuple[pd.DataFrame, Dict[str, Any]]:
        """执行表头校正 / drop_cols / melt 等结构级修复。"""
        df = df.copy()
        df.columns = [str(c) for c in df.columns]
        report = report or {"action": "none", "details": []}

        header_row = config.get("header_row")
        if isinstance(header_row, int) and 0 <= header_row < len(df):
            new_cols = [
                str(v).strip() if pd.notna(v) and str(v).strip() else f"Col_{i}"
                for i, v in enumerate(df.iloc[header_row])
            ]
            df = df.iloc[header_row + 1:].reset_index(drop=True)
            df.columns = new_cols
            report["details"].append(
                f"重设表头: 使用第 {header_row + 1} 行作为列名（跳过前 {header_row + 1} 行）"
            )

        drop_cols = [str(c) for c in config.get("drop_cols", []) if str(c) in df.columns]
        if drop_cols:
            df = df.drop(columns=drop_cols)
            report["details"].append(f"删除指定列: {drop_cols}")

        action = config.get("action", "none")
        if action == "melt":
            df = self._melt_wide_table(df, config)
            report["action"] = "melt"
            report["details"].append(f"宽表转长表完成: {len(df)}行×{len(df.columns)}列")
        else:
            report["action"] = "none"

        return df, report

    def detect_all_issues(self, df: pd.DataFrame) -> List[DataIssue]:
        """统一运行所有规则检测器，仅返回置信度足够的问题。"""
        detectors = (
            self._detect_metadata_rows,
            self._detect_duplicate_cols,
            self._detect_unit_in_colname,
            self._detect_special_missing,
            self._detect_subtotal_rows,
            self._detect_multi_header,
            self._detect_transposed,
            self._detect_wide_table,
        )

        issues: List[DataIssue] = []
        for detector in detectors:
            try:
                issue = detector(df)
            except Exception as exc:
                logger.warning(f"[preprocess] {detector.__name__} 检测失败: {exc}")
                continue
            if issue and issue.rule_confidence >= PREPROCESS_RULE_CONFIDENCE_THRESHOLD:
                issues.append(issue)
        return issues

    def llm_evaluate_issues(
        self,
        df: pd.DataFrame,
        query: str,
        issues: List[DataIssue],
    ) -> List[Dict[str, Any]]:
        """
        单次 LLM 评估所有预处理问题，输出决策后的前端 / session 可序列化结构。
        若无 client 或解析失败，则回退到规则决策。
        """
        if not issues:
            return []

        llm_items: List[Dict[str, Any]] = []
        if self.client is not None and query:
            try:
                issue_payload = [
                    {
                        "issue_type": issue.issue_type,
                        "description": issue.description,
                        "severity": issue.severity,
                        "affected_scope": issue.affected_scope,
                        "rule_confidence": issue.rule_confidence,
                    }
                    for issue in issues
                ]
                response = self.client.chat.completions.create(
                    model=get_model(ModelRole.STRUCT_JSON),
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                "你是数据清洗专家。请结合用户查询意图，评估每个数据质量问题是否需要处理。"
                                "只输出 JSON 数组，不要附加解释。"
                                "数组长度必须与输入问题数量一致。"
                                "每项字段：issue_type、decision(auto/ask/inform/skip)、"
                                "confidence(0-1)、reason、suggestion。"
                            ),
                        },
                        {
                            "role": "user",
                            "content": json.dumps(
                                {
                                    "query": query,
                                    "data_shape": f"{len(df)}行×{len(df.columns)}列",
                                    "columns": [str(col) for col in df.columns[:30]],
                                    "issues": issue_payload,
                                },
                                ensure_ascii=False,
                            ),
                        },
                    ],
                    temperature=0.1,
                    timeout=get_timeout(ModelRole.STRUCT_JSON),
                    max_tokens=700,
                    response_format={"type": "json_object"},
                )
                raw = extract_json_text((response.choices[0].message.content or "").strip())
                match = re.search(r"\[.*\]", raw, re.DOTALL)
                if match:
                    parsed = json.loads(match.group())
                    if isinstance(parsed, list):
                        llm_items = [item for item in parsed if isinstance(item, dict)]
            except Exception as exc:
                logger.warning(f"[preprocess] issues LLM 评估失败，使用规则兜底: {exc}")

        evaluated: List[Dict[str, Any]] = []
        for index, issue in enumerate(issues):
            llm_item = llm_items[index] if index < len(llm_items) else {}
            llm_confidence = self._safe_float(llm_item.get("confidence"))
            decision = self._coerce_issue_decision(
                issue,
                llm_item.get("decision"),
                llm_confidence,
            )
            suggestion = (
                str(llm_item.get("suggestion") or "").strip()
                or self._default_issue_suggestion(issue.issue_type, issue.auto_fix_params, decision)
            )
            evaluated.append({
                "type": issue.issue_type,
                "summary": self._issue_summary(issue.issue_type, issue.auto_fix_params),
                "description": issue.description,
                "affected_scope": issue.affected_scope,
                "severity": issue.severity,
                "decision": decision,
                "suggestion_text": suggestion,
                "columns_explanation": self._issue_columns_explanation(issue.issue_type, issue.auto_fix_params),
                "fix_params": deepcopy(issue.auto_fix_params),
                "llm_confidence": llm_confidence,
                "rule_confidence": round(float(issue.rule_confidence), 3),
                "reason": str(llm_item.get("reason") or "").strip(),
            })
        return evaluated

    def llm_validate_trial_fix_result(
        self,
        query: str,
        original_df: pd.DataFrame,
        trial_df: pd.DataFrame,
        issues: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        在系统试做一版预处理后，让 LLM 判断是否足够可靠，可以直接继续分析。

        返回:
            {
              "decision": "accept" | "ask_user",
              "confidence": float,
              "reason": str,
            }
        """
        if not issues:
            return {"decision": "accept", "confidence": 1.0, "reason": "无待复核问题"}

        if self.client is None:
            return {
                "decision": "ask_user",
                "confidence": 0.0,
                "reason": "当前环境无法复核试做结果，建议交由用户确认。",
            }

        original_preview = original_df.head(5).fillna("").to_dict(orient="records")
        trial_preview = trial_df.head(5).fillna("").to_dict(orient="records")
        payload = {
            "query": query,
            "issues": [
                {
                    "type": issue.get("type"),
                    "summary": issue.get("summary"),
                    "suggestion_text": issue.get("suggestion_text"),
                }
                for issue in issues
            ],
            "original": {
                "shape": f"{len(original_df)}行×{len(original_df.columns)}列",
                "columns": [str(col) for col in original_df.columns[:20]],
                "preview": original_preview,
            },
            "trial": {
                "shape": f"{len(trial_df)}行×{len(trial_df.columns)}列",
                "columns": [str(col) for col in trial_df.columns[:20]],
                "preview": trial_preview,
            },
        }

        try:
            response = self.client.chat.completions.create(
                model=get_model(ModelRole.STRUCT_JSON),
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "你是数据预处理复核助手。系统已经先试做了一版数据整理。"
                            "请判断这版结果是否足够可靠，可以直接继续分析而不打扰用户。"
                            "如果结果看起来已经合理、字段语义清晰、与用户问题匹配，就返回 accept；"
                            "如果仍然存在明显歧义，或你不能确定是否正确，就返回 ask_user。"
                            "confidence 表示你对这版推荐结果已经正确可用的把握程度。"
                            "如果 decision=accept，confidence 通常应 >= 0.75；"
                            "如果 decision=ask_user，confidence 不应高于 0.7。"
                            "reason 请使用简洁自然中文。"
                            "只输出 JSON：{\"decision\":\"accept|ask_user\",\"confidence\":0-1,\"reason\":\"...\"}"
                        ),
                    },
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False, default=str)},
                ],
                temperature=0.1,
                timeout=get_timeout(ModelRole.STRUCT_JSON),
                max_tokens=500,
                response_format={"type": "json_object"},
            )
            raw = extract_json_text((response.choices[0].message.content or "").strip())
            match = re.search(r"\{.*\}", raw, re.DOTALL)
            if match:
                parsed = json.loads(match.group())
                if isinstance(parsed, dict):
                    decision = str(parsed.get("decision") or "").strip().lower()
                    if decision in {"accept", "ask_user"}:
                        return {
                            "decision": decision,
                            "confidence": self._safe_float(parsed.get("confidence")),
                            "reason": str(parsed.get("reason") or "").strip(),
                        }
        except Exception as exc:
            logger.warning(f"[preprocess] 试做结果复核失败，回退 ask_user: {exc}")

        return {
            "decision": "ask_user",
            "confidence": 0.0,
            "reason": "试做结果暂时无法稳定判断，建议交由用户确认。",
        }

    def _detect_wide_table(self, df: pd.DataFrame) -> Optional[DataIssue]:
        structure = self.detect_structure(df)
        suggested = structure.get("suggested_config")
        confidence = float(structure.get("confidence", 0.0) or 0.0)
        if not suggested or confidence < 0.4:
            return None

        time_cols = suggested.get("value_vars", [])
        format_label = "年份列" if structure.get("format") == "wide_year" else "时间列"
        return DataIssue(
            issue_type=IssueType.WIDE_TABLE,
            description=f"检测到宽表结构，{format_label}作为列名展开：{time_cols}",
            severity="critical",
            auto_fix_params=deepcopy(suggested),
            affected_scope="若不转成长表，趋势、同比、时间对比类分析会失真。",
            rule_confidence=round(confidence, 3),
        )

    def _detect_subtotal_rows(self, df: pd.DataFrame) -> Optional[DataIssue]:
        object_cols = df.select_dtypes(include=["object", "category"]).columns.tolist()
        if not object_cols:
            return None

        row_indices: List[int] = []
        matched_keywords: List[str] = []
        for idx, row in df[object_cols].iterrows():
            row_texts = [str(v).strip() for v in row.tolist() if pd.notna(v) and str(v).strip()]
            if not row_texts:
                continue
            row_blob = " | ".join(row_texts).lower()
            hit = next((kw for kw in TOTAL_ROW_KEYWORDS if kw.lower() in row_blob), None)
            if hit:
                row_indices.append(int(idx))
                matched_keywords.append(hit)

        if not row_indices:
            return None

        unique_keywords = sorted(set(matched_keywords))
        confidence = 0.95 if len(row_indices) <= max(3, len(df) // 10) else 0.8
        return DataIssue(
            issue_type=IssueType.SUBTOTAL_ROWS,
            description=f"检测到合计/小计行：第 {self._format_display_rows(row_indices)} 行，关键词 {unique_keywords}",
            severity="critical",
            auto_fix_params={
                "row_indices": row_indices,
                "keyword_found": unique_keywords[0] if unique_keywords else "合计",
            },
            affected_scope="这些汇总行会被重复计入统计，直接影响总额、均值和图表聚合结果。",
            rule_confidence=round(confidence, 3),
        )

    def _detect_unit_in_colname(self, df: pd.DataFrame) -> Optional[DataIssue]:
        mapping: Dict[str, Dict[str, str]] = {}

        for raw_col in map(str, df.columns):
            col = raw_col.strip()
            match = re.match(r"^(?P<name>.+?)[（(](?P<unit>[^)）]{1,12})[)）]$", col)
            if match:
                unit = match.group("unit").strip()
                clean_name = match.group("name").strip()
                if clean_name and unit:
                    mapping[raw_col] = {"clean_name": clean_name, "unit": unit}
                    continue

            for token in UNIT_TOKENS:
                if col.endswith(f"/{token}") or col.endswith(f"／{token}"):
                    clean_name = re.sub(rf"[/／]{re.escape(token)}$", "", col).strip()
                    if clean_name:
                        mapping[raw_col] = {"clean_name": clean_name, "unit": token}
                    break

        if not mapping:
            return None

        confidence = 0.85 if any("（" in key or "(" in key for key in mapping) else 0.65
        return DataIssue(
            issue_type=IssueType.UNIT_IN_COLNAME,
            description=f"列名疑似包含单位信息：{list(mapping.keys())}",
            severity="minor",
            auto_fix_params={"mapping": mapping},
            affected_scope="列名过长且单位难以复用，图表轴标签和洞察表述会显得不稳定。",
            rule_confidence=round(confidence, 3),
        )

    def _detect_multi_header(self, df: pd.DataFrame) -> Optional[DataIssue]:
        unnamed_cols = [str(col) for col in df.columns if str(col).startswith("Unnamed:")]
        if not unnamed_cols:
            return None

        unnamed_ratio = len(unnamed_cols) / max(len(df.columns), 1)
        groups: List[Dict[str, Any]] = []
        current_header: Optional[str] = None
        current_group: List[str] = []

        for raw_col in map(str, df.columns):
            if raw_col.startswith("Unnamed:"):
                if current_header is not None:
                    current_group.append(raw_col)
                continue

            if current_group and current_header is not None:
                groups.append({"header": current_header, "sub_cols": current_group[:]})
            current_header = raw_col
            current_group = []

        if current_group and current_header is not None:
            groups.append({"header": current_header, "sub_cols": current_group[:]})

        groups = [group for group in groups if group["sub_cols"]]
        if unnamed_ratio <= 0.30 or not groups:
            return None

        confidence = min(0.9, 0.5 + unnamed_ratio)
        return DataIssue(
            issue_type=IssueType.MULTI_HEADER,
            description=f"存在多级表头/合并单元格痕迹，分组：{groups}",
            severity="moderate",
            auto_fix_params={"groups": groups},
            affected_scope="列名语义可能断裂，导致列映射和图表字段选择不稳定。",
            rule_confidence=round(confidence, 3),
        )

    def _detect_metadata_rows(self, df: pd.DataFrame) -> Optional[DataIssue]:
        structure = self.detect_structure(df)
        suggested_header_row = structure.get("suggested_header_row")
        if suggested_header_row is not None:
            return DataIssue(
                issue_type=IssueType.METADATA_ROWS,
                description=f"检测到表头偏移，建议使用第 {suggested_header_row + 1} 行作为列名。",
                severity="critical",
                auto_fix_params={
                    "header_row": int(suggested_header_row),
                    "skip_rows": list(range(int(suggested_header_row) + 1)),
                },
                affected_scope="当前列名疑似来自说明文字或空白行，后续所有字段识别都会受影响。",
                rule_confidence=0.85,
            )

        suspicious_columns = sum(
            1 for col in map(str, df.columns)
            if col.startswith("Unnamed:") or not col.strip() or col.strip().isdigit()
        )
        suspicious_ratio = suspicious_columns / max(len(df.columns), 1)
        best_row: Optional[int] = None
        best_score = 0.0

        for idx in range(min(3, len(df))):
            row = df.iloc[idx]
            raw_values = [v for v in row.tolist() if pd.notna(v) and str(v).strip()]
            values = [str(v).strip() for v in raw_values]
            if not values:
                continue
            string_ratio = sum(1 for value in raw_values if isinstance(value, str)) / len(raw_values)
            unique_ratio = len(set(values)) / max(len(values), 1)
            metadata_hits = sum(
                1 for value in values if any(keyword in value for keyword in METADATA_HINT_KEYWORDS)
            )
            score = (0.45 * string_ratio) + (0.35 * unique_ratio) + (0.2 if metadata_hits == 0 else 0.0)
            if score > best_score:
                best_score = score
                best_row = idx

        if best_row is None or suspicious_ratio < 0.25 or best_score < 0.55:
            return None

        return DataIssue(
            issue_type=IssueType.METADATA_ROWS,
            description=f"前几行疑似说明/元数据行，建议使用第 {best_row + 1} 行作为列名。",
            severity="critical",
            auto_fix_params={"header_row": best_row, "skip_rows": list(range(best_row + 1))},
            affected_scope="列名可能错位，数据字段会被整体误读。",
            rule_confidence=round(min(0.8, 0.45 + suspicious_ratio / 2 + best_score / 3), 3),
        )

    def _detect_special_missing(self, df: pd.DataFrame) -> Optional[DataIssue]:
        columns: Dict[str, Dict[str, Any]] = {}
        normalized_markers = {marker.lower(): marker for marker in SPECIAL_MISSING_MARKERS}

        for col in df.select_dtypes(include=["object", "category"]).columns:
            matches: Dict[str, int] = {}
            for value in df[col].dropna().tolist():
                text = str(value).strip()
                if not text:
                    continue
                marker = normalized_markers.get(text.lower())
                if marker:
                    matches[marker] = matches.get(marker, 0) + 1
            if matches:
                columns[str(col)] = {
                    "markers": sorted(matches.keys()),
                    "count": int(sum(matches.values())),
                }

        if not columns:
            return None

        total_count = sum(info["count"] for info in columns.values())
        confidence = 0.8 if total_count >= 3 else 0.65
        return DataIssue(
            issue_type=IssueType.SPECIAL_MISSING,
            description=f"检测到特殊缺失值标记：{columns}",
            severity="moderate",
            auto_fix_params={"columns": columns},
            affected_scope="这些值看起来像有效文本，但实际上是缺失，会影响缺失率和聚合结果。",
            rule_confidence=round(confidence, 3),
        )

    def _detect_transposed(self, df: pd.DataFrame) -> Optional[DataIssue]:
        rows, cols = df.shape
        if rows == 0 or cols < 6 or cols <= rows * 3:
            return None

        first_col = str(df.columns[0])
        first_series = df.iloc[:, 0].dropna().astype(str)
        unique_ratio = first_series.nunique(dropna=True) / max(len(first_series), 1)
        header_like_count = sum(
            1 for col in map(str, df.columns[1:])
            if col.strip().isdigit() or self._DATE_STR_PATTERN.match(col.strip())
        )
        if unique_ratio < 0.8 or header_like_count < max(2, (cols - 1) // 4):
            return None

        return DataIssue(
            issue_type=IssueType.TRANSPOSED,
            description=f"列数远大于行数，且首列 '{first_col}' 疑似指标列，表格可能发生转置。",
            severity="critical",
            auto_fix_params={"first_col_as_index": first_col},
            affected_scope="如果不转置，指标会被当成普通值，几乎无法完成正确分析。",
            rule_confidence=0.8,
        )

    def _detect_duplicate_cols(self, df: pd.DataFrame) -> Optional[DataIssue]:
        seen: Dict[str, int] = {}
        duplicates: Dict[str, int] = {}
        for col in map(str, df.columns):
            seen[col] = seen.get(col, 0) + 1
            if seen[col] > 1:
                duplicates[col] = seen[col]

        if not duplicates:
            return None

        return DataIssue(
            issue_type=IssueType.DUPLICATE_COLS,
            description=f"检测到重复列名：{duplicates}",
            severity="critical",
            auto_fix_params={"duplicates": duplicates},
            affected_scope="重复列名会让图表映射和列选择结果不稳定，容易引用错列。",
            rule_confidence=0.95,
        )

    def apply_preprocess_fixes(
        self,
        df: pd.DataFrame,
        preprocess_config: Optional[Dict[str, Any]],
    ) -> Tuple[pd.DataFrame, Dict[str, Any]]:
        """按固定顺序应用 session 级预处理修复。"""
        fixes = self._collect_runtime_fixes(preprocess_config)
        report: Dict[str, Any] = {
            "applied": [],
            "skipped": [],
            "unit_metadata": {},
        }
        if not fixes:
            return df.copy(), report

        priority = {
            IssueType.METADATA_ROWS: 10,
            IssueType.DUPLICATE_COLS: 20,
            IssueType.MULTI_HEADER: 30,
            IssueType.SPECIAL_MISSING: 40,
            IssueType.UNIT_IN_COLNAME: 50,
            IssueType.TRANSPOSED: 60,
            IssueType.SUBTOTAL_ROWS: 70,
            IssueType.WIDE_TABLE: 80,
        }
        row_offset = 0
        current_df = df.copy()
        current_df.columns = [str(c) for c in current_df.columns]

        for fix in sorted(fixes, key=lambda item: priority.get(item.get("issue_type", ""), 999)):
            issue_type = fix.get("issue_type")
            params = deepcopy(fix.get("params") or {})
            try:
                self._validate_issue_params(current_df, issue_type, params)

                if issue_type == IssueType.METADATA_ROWS:
                    header_row = params.get("header_row")
                    if isinstance(header_row, int) and header_row >= 0:
                        row_offset += header_row + 1
                    current_df = self.execute_fix(current_df, issue_type, params)

                elif issue_type == IssueType.DUPLICATE_COLS:
                    current_df = self.execute_fix(current_df, issue_type, params)

                elif issue_type == IssueType.MULTI_HEADER:
                    current_df = self.execute_fix(current_df, issue_type, params)

                elif issue_type == IssueType.SPECIAL_MISSING:
                    current_df = self.execute_fix(current_df, issue_type, params)

                elif issue_type == IssueType.UNIT_IN_COLNAME:
                    current_df, unit_metadata = self._fix_unit_in_colname(current_df, params)
                    report["unit_metadata"].update(unit_metadata)

                elif issue_type == IssueType.TRANSPOSED:
                    current_df = self.execute_fix(current_df, issue_type, params)

                elif issue_type == IssueType.SUBTOTAL_ROWS:
                    shifted_indices = [
                        idx - row_offset
                        for idx in params.get("row_indices", [])
                        if isinstance(idx, int) and (idx - row_offset) >= 0
                    ]
                    current_df = self.execute_fix(
                        current_df,
                        issue_type,
                        {**params, "row_indices": shifted_indices},
                    )

                elif issue_type == IssueType.WIDE_TABLE:
                    current_df = self.execute_fix(current_df, issue_type, params)

                else:
                    report["skipped"].append({"issue_type": issue_type, "reason": "unknown_issue_type"})
                    continue

                report["applied"].append(
                    {"issue_type": issue_type, "summary": self._issue_summary(issue_type, params)}
                )
            except Exception as exc:
                report["skipped"].append({"issue_type": issue_type, "reason": str(exc)})
                logger.warning(f"[preprocess] 应用修复失败 {issue_type}: {exc}")

        return current_df, report

    def _collect_runtime_fixes(self, preprocess_config: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not preprocess_config:
            return []

        fixes: List[Dict[str, Any]] = []
        for raw_fix in preprocess_config.get("fixes", []) or []:
            normalized = self._normalize_runtime_fix(raw_fix)
            if normalized is not None:
                fixes.append(normalized)
        return fixes

    def _normalize_runtime_fix(self, raw_fix: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(raw_fix, dict):
            return None

        issue_type = raw_fix.get("issue_type") or raw_fix.get("type")
        if not issue_type:
            return None

        params = deepcopy(raw_fix.get("params"))
        if params is None:
            params = {
                key: deepcopy(value)
                for key, value in raw_fix.items()
                if key not in {"type", "issue_type", "decision", "confidence", "user_message"}
            }
        if not isinstance(params, dict):
            return None

        return {
            "issue_type": str(issue_type),
            "params": params,
        }

    def _coerce_issue_decision(
        self,
        issue: DataIssue,
        llm_decision: Any,
        llm_confidence: float,
    ) -> str:
        normalized = str(llm_decision or "").strip().lower()
        allowed = {"auto", "ask", "inform", "skip"}
        default_map = {
            IssueType.WIDE_TABLE: "ask" if issue.rule_confidence >= 0.55 else "inform",
            IssueType.SUBTOTAL_ROWS: "auto" if issue.rule_confidence >= 0.75 else "ask",
            IssueType.UNIT_IN_COLNAME: "inform",
            IssueType.MULTI_HEADER: "ask" if issue.rule_confidence >= 0.6 else "inform",
            IssueType.METADATA_ROWS: "ask" if issue.rule_confidence >= 0.6 else "inform",
            IssueType.SPECIAL_MISSING: "auto" if issue.rule_confidence >= 0.75 else "inform",
            IssueType.TRANSPOSED: "ask" if issue.rule_confidence >= 0.7 else "inform",
            IssueType.DUPLICATE_COLS: "auto" if issue.rule_confidence >= 0.75 else "ask",
        }
        default_decision = default_map.get(issue.issue_type, "inform")

        if normalized not in allowed:
            return default_decision

        if issue.issue_type in {IssueType.SUBTOTAL_ROWS, IssueType.DUPLICATE_COLS} and issue.rule_confidence >= 0.9:
            return "auto"

        if llm_confidence >= 0.45:
            return normalized

        return default_decision

    def _default_issue_suggestion(
        self,
        issue_type: str,
        fix_params: Dict[str, Any],
        decision: str,
    ) -> str:
        if issue_type == IssueType.WIDE_TABLE:
            return "检测到时间列作为表头，已按长表方式处理，可用于趋势分析。"
        if issue_type == IssueType.SUBTOTAL_ROWS:
            return f"检测到汇总行，建议删除以避免重复统计。当前决策：{decision}。"
        if issue_type == IssueType.UNIT_IN_COLNAME:
            return "列名里带单位，建议提取单位信息并保留简洁字段名。"
        if issue_type == IssueType.MULTI_HEADER:
            return "检测到多级表头痕迹，建议先整理列名再分析。"
        if issue_type == IssueType.METADATA_ROWS:
            return "前几行看起来像说明文字，建议重设表头后再分析。"
        if issue_type == IssueType.SPECIAL_MISSING:
            return "检测到特殊缺失值标记，建议统一替换为缺失值。"
        if issue_type == IssueType.TRANSPOSED:
            return "表格可能发生了行列颠倒，建议转置后再分析。"
        if issue_type == IssueType.DUPLICATE_COLS:
            return "检测到重复列名，建议重命名后再做字段映射。"
        return "建议先修复该问题后再继续分析。"

    def _issue_summary(self, issue_type: str, fix_params: Dict[str, Any]) -> str:
        if issue_type == IssueType.WIDE_TABLE:
            cols = fix_params.get("value_vars", [])[:4]
            return f"宽表格式检测（时间列：{', '.join(map(str, cols))})"
        if issue_type == IssueType.SUBTOTAL_ROWS:
            rows = fix_params.get("row_indices", [])
            return f"已删除第 {self._format_display_rows(rows)} 行合计/小计行"
        if issue_type == IssueType.UNIT_IN_COLNAME:
            cols = list((fix_params.get("mapping") or {}).keys())[:3]
            return f"列名含单位：{', '.join(map(str, cols))}"
        if issue_type == IssueType.MULTI_HEADER:
            groups = fix_params.get("groups", [])
            return f"多级表头检测（{len(groups)} 组列需要整理）"
        if issue_type == IssueType.METADATA_ROWS:
            header_row = fix_params.get("header_row", 0)
            return f"表头偏移检测（建议使用第 {int(header_row) + 1} 行作为列名）"
        if issue_type == IssueType.SPECIAL_MISSING:
            cols = list((fix_params.get("columns") or {}).keys())[:3]
            return f"特殊缺失值标记：{', '.join(map(str, cols))}"
        if issue_type == IssueType.TRANSPOSED:
            return "表格已按转置结构整理"
        if issue_type == IssueType.DUPLICATE_COLS:
            cols = list((fix_params.get("duplicates") or {}).keys())[:3]
            return f"重复列名已重命名：{', '.join(map(str, cols))}" if cols else "重复列名已自动重命名"
        return issue_type

    def _issue_columns_explanation(self, issue_type: str, fix_params: Dict[str, Any]) -> Optional[str]:
        if issue_type != IssueType.WIDE_TABLE:
            return None

        id_vars = list(map(str, fix_params.get("id_vars", [])))
        value_vars = list(map(str, fix_params.get("value_vars", [])))
        var_name = fix_params.get("var_name", "时间")
        value_name = fix_params.get("value_name", "值")
        if not id_vars or not value_vars:
            return None

        return (
            f"{'、'.join(id_vars)} 保持为维度；"
            f"{'、'.join(value_vars)} 转为行字段，结果列为："
            f"{' | '.join(id_vars + [str(var_name), str(value_name)])}"
        )

    def _format_display_rows(self, row_indices: List[int]) -> str:
        return "、".join(str(int(idx) + 1) for idx in row_indices[:8])

    def _safe_float(self, value: Any) -> float:
        try:
            return round(float(value), 3)
        except (TypeError, ValueError):
            return 0.0

    def normalize_validation_confidence(self, decision: str, confidence: Any) -> float:
        value = self._safe_float(confidence)
        if decision == "accept":
            return max(0.75, min(value or 0.85, 0.99))
        if decision == "ask_user":
            return min(value, 0.68) if value > 0 else 0.55
        return value

    def normalize_validation_reason(self, reason: Any) -> str:
        text = str(reason or "").strip()
        if not text:
            return ""

        cjk_count = sum(1 for char in text if "\u4e00" <= char <= "\u9fff")
        ascii_letters = sum(1 for char in text if char.isascii() and char.isalpha())
        if ascii_letters > cjk_count * 2:
            return ""
        return text

    def _fix_subtotal_rows(self, df: pd.DataFrame, params: Dict[str, Any]) -> pd.DataFrame:
        row_indices = [idx for idx in params.get("row_indices", []) if idx in df.index]
        if not row_indices:
            return df
        return df.drop(index=row_indices).reset_index(drop=True)

    def _fix_unit_in_colname(
        self,
        df: pd.DataFrame,
        params: Dict[str, Any],
    ) -> Tuple[pd.DataFrame, Dict[str, str]]:
        mapping = params.get("mapping") or {}
        rename_map = {
            raw_name: info["clean_name"]
            for raw_name, info in mapping.items()
            if raw_name in df.columns and info.get("clean_name")
        }
        unit_metadata = {
            info["clean_name"]: info["unit"]
            for raw_name, info in mapping.items()
            if raw_name in df.columns and info.get("clean_name") and info.get("unit")
        }
        if rename_map:
            df = df.rename(columns=rename_map)
        return df, unit_metadata

    def _fix_multi_header(self, df: pd.DataFrame, params: Dict[str, Any]) -> pd.DataFrame:
        rename_map: Dict[str, str] = {}
        for group in params.get("groups", []):
            header = str(group.get("header", "")).strip()
            for index, col in enumerate(group.get("sub_cols", []), start=1):
                if col in df.columns and header:
                    rename_map[col] = f"{header}_{index}"
        if rename_map:
            df = df.rename(columns=rename_map)
        return df

    def _fix_special_missing(self, df: pd.DataFrame, params: Dict[str, Any]) -> pd.DataFrame:
        for col, info in (params.get("columns") or {}).items():
            if col not in df.columns:
                continue
            markers = info.get("markers", [])
            if not markers:
                continue
            df[col] = df[col].replace(markers, pd.NA)
        return df

    def _fix_transposed(self, df: pd.DataFrame, params: Dict[str, Any]) -> pd.DataFrame:
        index_col = params.get("index_col") or params.get("first_col_as_index")
        if index_col not in df.columns:
            return df
        df = df.set_index(index_col).T.reset_index()
        if "index" in df.columns and index_col not in df.columns:
            df = df.rename(columns={"index": str(index_col)})
        df.columns.name = None
        return df

    def _fix_duplicate_cols(self, df: pd.DataFrame, params: Dict[str, Any]) -> pd.DataFrame:
        seen: Dict[str, int] = {}
        new_cols: List[str] = []
        for raw_col in map(str, df.columns):
            count = seen.get(raw_col, 0)
            if count == 0:
                new_cols.append(raw_col)
            else:
                new_cols.append(f"{raw_col}_{count}")
            seen[raw_col] = count + 1
        df.columns = new_cols
        return df

    def execute_fix(
        self,
        df: pd.DataFrame,
        issue_type: str,
        params: Dict[str, Any],
    ) -> pd.DataFrame:
        if issue_type == IssueType.SUBTOTAL_ROWS:
            return self._fix_subtotal_rows(df, params)
        if issue_type == IssueType.UNIT_IN_COLNAME:
            fixed_df, _ = self._fix_unit_in_colname(df, params)
            return fixed_df
        if issue_type == IssueType.WIDE_TABLE:
            fixed_df, _ = self._apply_structure_config(
                df,
                {
                    "action": "melt",
                    "id_vars": params.get("id_vars", []),
                    "value_vars": params.get("value_vars", []),
                    "var_name": params.get("var_name", "时间"),
                    "value_name": params.get("value_name", "值"),
                    "drop_cols": params.get("drop_cols", []),
                },
            )
            return fixed_df
        if issue_type == IssueType.MULTI_HEADER:
            return self._fix_multi_header(df, params)
        if issue_type == IssueType.METADATA_ROWS:
            fixed_df, _ = self._apply_structure_config(
                df,
                {
                    "header_row": params.get("header_row"),
                    "drop_cols": params.get("drop_cols", []),
                },
            )
            return fixed_df
        if issue_type == IssueType.SPECIAL_MISSING:
            return self._fix_special_missing(df, params)
        if issue_type == IssueType.TRANSPOSED:
            return self._fix_transposed(df, params)
        if issue_type == IssueType.DUPLICATE_COLS:
            return self._fix_duplicate_cols(df, params)
        raise ValueError(f"未注册的 issue_type: {issue_type}")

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

        try:
            return self._apply_structure_config(df, config, report=report)
        except Exception as e:
            report["details"].append(f"结构归一化失败: {e}")
            logger.warning(f"[normalize] 失败: {e}")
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
        preprocess_config: Optional[Dict[str, Any]] = None,
    ) -> tuple:
        """
        一站式预处理：normalize → clean → outlier处理 → suggest_derived（可选） → generate_derived。

        Args:
            df: 原始 DataFrame（load_data 的直接输出）
            query: 用户查询意图，用于 LLM 衍生建议（可为 None）
            use_llm_suggestions: 是否启用 LLM 衍生建议（默认 True，需要 client）
            table_config: 用户确认的宽表转换配置（来自 UI），None 表示自动无损清理
            preprocess_config: session 级预处理修复配置（仅 fixes 会真正参与分析）

        Returns:
            (df_cleaned, cleaning_report) 元组：
                df_cleaned   - 预处理后的 DataFrame（副本，不影响原始数据）
                cleaning_report - 记录了本次预处理所有操作的报告字典
        """
        self._cleaning_report = {}

        # 步骤 0：应用 session 级预处理修复（表头偏移、合计行、特殊缺失值等）
        df, issue_fix_report = self.apply_preprocess_fixes(df, preprocess_config)
        self._cleaning_report["issue_fixes"] = issue_fix_report

        # 步骤 1：结构归一化（宽表→长表等，保留旧 table_config 兼容）
        df, norm_report = self.normalize(df, table_config)
        self._cleaning_report["normalize"] = norm_report

        # 步骤 2：基础清洗（去重、类型修正、缺失值处理）
        df = self.clean(df)

        # 步骤 3：异常值检测（PRD 4.29 阶段 C · Sub-C1 默认 detection-only，
        #   不修改值，避免对聚合结果误改写如 SG 企业数=62 → 59.12）
        # 总开关：OPSMIND_OUTLIER_HANDLING_ENABLED=1 可恢复旧行为
        df = self._handle_outliers(df, strategy="cap", enabled=False)

        # 步骤 4：LLM 衍生属性建议
        suggestions: List[Dict] = []
        if use_llm_suggestions and self.client is not None and query:
            try:
                suggestions = self.suggest_derived(df, query)
                self._cleaning_report["llm_suggestions_applied"] = len(suggestions)
            except Exception as e:
                logger.warning(f"[预处理] LLM 衍生建议失败，跳过: {e}")

        # 步骤 5：生成衍生属性（自动规则 + LLM建议）
        df = self.generate_derived(df, suggestions=suggestions)

        return df, dict(self._cleaning_report)
