"""结果合理性校验 ResultSanityChecker —— 周期 4 落地。

PRD 周期 4 任务："结果合理性校验"——行数 / 聚合值范围 / 与知识库口径一致性。

本期实现 3 条通用规则（基于 SQL 文本 + 行数 + KB join_path，不需要重新执行查询）：
  1. **result_empty**       聚合查询返回 0 行 → 通常是过滤过严，severity=warn（不触发自修复）
  2. **join_inflation_suspected**
                           SQL 含聚合函数（SUM/COUNT/AVG/MIN/MAX）
                           且 KB 提供的 join_path 含 1:N / N:N 边
                           且 SQL 未使用 DISTINCT
                           → severity=warn，**触发一轮自修复**（用户决策 1）
  3. **missing_filter_hint** query 提到时间词（上月/本季/last week 等）
                            但 SQL 无 WHERE 时间字段
                            → severity=info，**只提示不修复**（用户决策 2）

未来可扩展（推到周期 5 或 ExperienceStore-aware 升级）：
  - 与 KB 已知口径一致性（如某指标历史范围 0~100，新结果跑出 5000）
  - 聚合值合理性（金额 < 0 / 比例 > 100% 等业务领域规则）

约束（PRD 反过拟合）：
  - 所有规则基于通用形态（SQL 关键字 / cardinality / 时间词），**不假设具体表名 / 业务域**
  - 只读不写，不调用 LLM、不动数据库
"""
from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Issue kind / severity 常量
# ─────────────────────────────────────────────────────────────────────────────


KIND_RESULT_EMPTY = "result_empty"
KIND_JOIN_INFLATION = "join_inflation_suspected"
KIND_MISSING_FILTER = "missing_filter_hint"
# PRD 4.29 阶段 D · Sub-D4：ResultSanityChecker 角色升级——
# "自然语言总结的事实主张是否被 result_df 支持"也是 sanity 的一种
KIND_GROUNDING_UNVERIFIED = "grounding_unverified"

SEV_INFO = "info"
SEV_WARN = "warn"
SEV_ERROR = "error"


@dataclass
class SanityIssue:
    kind: str
    severity: str
    description: str
    suggested_action: str = ""
    metric: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SanityReport:
    issues: List[SanityIssue] = field(default_factory=list)

    @property
    def has_repair_trigger(self) -> bool:
        """仅 join_inflation_suspected (severity=warn) 触发自修复。

        其他 issue 仅作为提示返回给 Agent / 前端。
        """
        return any(
            i.kind == KIND_JOIN_INFLATION and i.severity == SEV_WARN
            for i in self.issues
        )

    def trigger_issue(self) -> Optional[SanityIssue]:
        """返回第一个可触发自修复的 issue，目前仅 join_inflation。"""
        for i in self.issues:
            if i.kind == KIND_JOIN_INFLATION and i.severity == SEV_WARN:
                return i
        return None

    def to_dict_list(self) -> List[Dict[str, Any]]:
        return [i.to_dict() for i in self.issues]


# ─────────────────────────────────────────────────────────────────────────────
# 通用模式（regex）
# ─────────────────────────────────────────────────────────────────────────────


# 聚合函数（用户约束：仅当 SQL 含这些 + 1:N/N:N 才触发膨胀修复）
_AGGREGATION_PATTERN = re.compile(
    r"\b(sum|count|avg|min|max|stddev|variance|median)\s*\(",
    re.IGNORECASE,
)

# DISTINCT 关键字（含 SUM(DISTINCT x) / COUNT(DISTINCT x) 形式）
_DISTINCT_PATTERN = re.compile(r"\bdistinct\b", re.IGNORECASE)

# GROUP BY
_GROUPBY_PATTERN = re.compile(r"\bgroup\s+by\b", re.IGNORECASE)

# query 中暗示时间范围的关键词（中英文）
_TIME_QUERY_KEYWORDS = re.compile(
    r"上月|本月|今年|去年|本季|上季|本周|上周|"
    r"过去[0-9]*[天周月年]|最近[0-9]*[天周月年]|"
    r"昨天|今天|前天|"
    r"recent|last\s+(?:week|month|year|quarter|day)|"
    r"this\s+(?:week|month|year|quarter|day)|"
    r"yesterday|today|q[1-4]\b",
    re.IGNORECASE,
)

# WHERE 子句
_WHERE_PATTERN = re.compile(r"\bwhere\b", re.IGNORECASE)

# 时间字段命名模式（与 quality_profile 的 _TIME_COL_PATTERN 一致）
_TIME_COL_PATTERN = re.compile(
    r"_at\b|_time\b|_date\b|^date_|^time_|"
    r"_timestamp\b|_dt\b|^dt_|"
    r"created|updated|deleted|registered|joined|expired|started|ended",
    re.IGNORECASE,
)


def _sql_has_aggregation(sql: str) -> bool:
    """SQL 是否含聚合函数或 GROUP BY。任一即视为聚合查询。"""
    if not sql:
        return False
    return bool(_AGGREGATION_PATTERN.search(sql) or _GROUPBY_PATTERN.search(sql))


def _sql_has_distinct(sql: str) -> bool:
    return bool(sql) and bool(_DISTINCT_PATTERN.search(sql))


def _sql_has_time_filter(sql: str) -> bool:
    """粗略判断 SQL 是否在 WHERE 子句中引用了时间字段。

    实现方式：找到第一个 WHERE 之后到 GROUP BY / ORDER BY / LIMIT 之间的片段，
    如果该片段包含时间字段命名模式，视为有时间过滤。
    """
    if not sql:
        return False
    text = sql.lower()
    where_match = re.search(r"\bwhere\b", text)
    if not where_match:
        return False
    end_pos = len(text)
    for kw in (r"\bgroup\s+by\b", r"\border\s+by\b", r"\blimit\b", r"\bhaving\b"):
        m = re.search(kw, text[where_match.end():])
        if m:
            end_pos = min(end_pos, where_match.end() + m.start())
    where_block = text[where_match.end():end_pos]
    return bool(_TIME_COL_PATTERN.search(where_block))


def _path_cardinalities(join_path: Optional[Dict[str, Any]]) -> List[str]:
    """从 KB find_join_paths 输出（dict）里抽取所有 cardinality 字符串。"""
    if not isinstance(join_path, dict):
        return []
    out: List[str] = []
    expected = join_path.get("expected_cardinality")
    if isinstance(expected, str):
        out.append(expected)
    for edge in join_path.get("edges") or []:
        if isinstance(edge, dict):
            c = edge.get("cardinality")
            if isinstance(c, str):
                out.append(c)
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Checker
# ─────────────────────────────────────────────────────────────────────────────


class ResultSanityChecker:
    """对一条已成功执行的 SQL 结果做合理性校验。

    用法：
        checker = ResultSanityChecker()
        report = checker.check(
            sql=executed_sql,
            row_count=result.row_count,
            join_path=kb_join_path,        # 来自 RelationGraph.find_join_paths()[0].to_dict()
            original_query="上月各租户付费金额",
        )
        for issue in report.issues: ...
        if report.has_repair_trigger: ...
    """

    def check(
        self,
        *,
        sql: str,
        row_count: int,
        join_path: Optional[Dict[str, Any]] = None,
        original_query: str = "",
    ) -> SanityReport:
        issues: List[SanityIssue] = []
        sql = sql or ""
        is_aggregation = _sql_has_aggregation(sql)

        # ── Rule 1: result_empty ────────────────────────────────────────────
        if int(row_count or 0) == 0 and is_aggregation:
            issues.append(SanityIssue(
                kind=KIND_RESULT_EMPTY,
                severity=SEV_WARN,
                description="聚合查询结果为 0 行，过滤条件可能过严或目标范围内无数据",
                suggested_action="放宽 WHERE 条件 / 检查时间范围 / 与用户确认数据是否存在",
                metric={"row_count": 0, "is_aggregation": True},
            ))

        # ── Rule 2: join_inflation_suspected（用户决策 1：仅聚合 + 风险路径触发） ─
        if is_aggregation and not _sql_has_distinct(sql):
            cards = _path_cardinalities(join_path)
            risky_cards = [c for c in cards if c in ("1:N", "N:N")]
            if risky_cards:
                issues.append(SanityIssue(
                    kind=KIND_JOIN_INFLATION,
                    severity=SEV_WARN,
                    description=(
                        f"JOIN 路径包含 {risky_cards} 关系且 SQL 未 DISTINCT，"
                        "聚合（SUM/COUNT/AVG）可能因行膨胀而虚高"
                    ),
                    suggested_action=(
                        "在聚合函数前加 DISTINCT（如 COUNT(DISTINCT x)），"
                        "或用子查询先按主键预聚合再 JOIN"
                    ),
                    metric={
                        "cardinalities": cards,
                        "risky_cardinalities": risky_cards,
                        "has_distinct": False,
                    },
                ))

        # ── Rule 3: missing_filter_hint（用户决策 2：仅提示，不触发修复） ──────
        if original_query and _TIME_QUERY_KEYWORDS.search(original_query):
            if not _sql_has_time_filter(sql):
                issues.append(SanityIssue(
                    kind=KIND_MISSING_FILTER,
                    severity=SEV_INFO,
                    description=(
                        "用户问题暗示时间范围（如 上月 / 本季 / last week 等），"
                        "但 SQL 似乎未在 WHERE 中过滤时间字段；"
                        f"当前返回 {row_count} 行，可能是全量扫描"
                    ),
                    suggested_action=(
                        "在最终回复里向用户确认时间范围；"
                        "如需精确数据，请加 WHERE <time_col> BETWEEN ... 或 = ..."
                    ),
                    metric={"row_count": int(row_count or 0)},
                ))

        return SanityReport(issues=issues)

    # ── 后置体检（PRD 4.29 阶段 D · Sub-D4） ─────────────────────────────────

    def check_grounding(
        self,
        *,
        grounding: Optional[Dict[str, Any]],
    ) -> SanityReport:
        """把 GroundingVerifier 输出转译为 SanityReport，统一沉淀到 sanity 框架。

        - grounding 为 None / 空 dict → 返回空 report（跳过）
        - 起步只产出 1 条 issue 概括（含 miss_ratio 与 wild_unverified 数）
        - severity 分档：miss_ratio≥30% 或 wild_unverified≥2 → warn；其余 → info

        约束：本方法只是"翻译"，不重复跑 verifier；
        verifier 真正执行在 main_workflow._apply_grounding_verifier 中。
        """
        if not isinstance(grounding, dict) or not grounding:
            return SanityReport(issues=[])

        try:
            unverified = int(grounding.get("unverified") or 0)
            total = int(grounding.get("total_claims") or 0)
            wild_unverified_list = grounding.get("wild_numbers_unverified") or []
            wild_extracted_list = grounding.get("wild_numbers") or []
            miss_ratio = float(grounding.get("miss_ratio") or 0.0)
        except (TypeError, ValueError):
            return SanityReport(issues=[])

        wild_unverified = len(wild_unverified_list)
        if unverified == 0 and wild_unverified == 0:
            return SanityReport(issues=[])

        sev = SEV_WARN if (miss_ratio >= 0.30 or wild_unverified >= 2) else SEV_INFO

        issue = SanityIssue(
            kind=KIND_GROUNDING_UNVERIFIED,
            severity=sev,
            description=(
                f"事实卡未验证 {unverified}/{total} 条；"
                f"野生数字 {wild_unverified}/{len(wild_extracted_list)} 未在结果数据中找到 "
                f"(miss_ratio={miss_ratio:.2f})"
            ),
            suggested_action=(
                "检查 LLM 总结是否凭空写出了未在 result_df 中的具体数字；"
                "必要时启用 GroundingVerifier 的 should_regenerate 自动回炉接口"
            ),
            metric={
                "unverified": unverified,
                "total_claims": total,
                "wild_unverified": wild_unverified,
                "wild_extracted": len(wild_extracted_list),
                "miss_ratio": miss_ratio,
                "should_regenerate": bool(grounding.get("should_regenerate")),
            },
        )
        return SanityReport(issues=[issue])


__all__ = [
    "KIND_RESULT_EMPTY",
    "KIND_JOIN_INFLATION",
    "KIND_MISSING_FILTER",
    "KIND_GROUNDING_UNVERIFIED",
    "SEV_INFO",
    "SEV_WARN",
    "SEV_ERROR",
    "SanityIssue",
    "SanityReport",
    "ResultSanityChecker",
]
