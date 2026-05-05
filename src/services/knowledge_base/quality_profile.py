"""数据质量档案 QualityProfile —— 周期 2 落地实现。

本期实现的探测器（基于 IngestReport，不需要额外 SQL 扫描）：
  - null_ratio       : null_pct 超过阈值
  - pk_not_unique    : 声明的主键候选 unique_pct < 1.0
  - type_mismatch    : 列名后缀提示数值/布尔但 dtype 不匹配
  - time_anomaly     : 列名提示时间但 dtype 非时间类

推到周期 4 的探测器（需 SQL 全量扫描，IngestReport 5 条 sample 不够）：
  - enum_dirty       : 枚举值脏数据（大小写/前后空格不一致）
  - caliber_conflict : 多张表对同一业务概念用不同算法

实现：
  - 持久化：SQLite 单表 quality_issues，复合主键 (table, column, kind)
  - 输入：IngestReport（已含每列 null_pct / unique_pct / dtype / sample）
  - 输出：可按 table / column / kind / severity 索引

约束：
  - 探测规则全部基于"列名后缀模式 + dtype 关键词"等通用形态
  - 不假设具体表名 / 业务域
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Iterator, List, Optional

if TYPE_CHECKING:
    from src.services.dataset_ingestor import IngestReport

logger = logging.getLogger(__name__)


IssueSeverity = str  # "info" | "warn" | "error"
IssueKind = str      # see KIND_* constants below


@dataclass
class QualityIssue:
    table: str
    column: Optional[str]
    kind: IssueKind
    severity: IssueSeverity
    description: str
    sample_values: List[Any] = field(default_factory=list)
    metric: Dict[str, Any] = field(default_factory=dict)
    suggested_action: str = ""


# ─────────────────────────────────────────────────────────────────────────────
# 常量 + 检测规则模式
# ─────────────────────────────────────────────────────────────────────────────


KIND_NULL_RATIO = "null_ratio"
KIND_PK_NOT_UNIQUE = "pk_not_unique"
KIND_TYPE_MISMATCH = "type_mismatch"
KIND_TIME_ANOMALY = "time_anomaly"
KIND_OUTLIER = "outlier"  # PRD 4.29 阶段 C · Sub-C2：ingest 阶段 IQR 异常值检测

SEV_INFO = "info"
SEV_WARN = "warn"
SEV_ERROR = "error"

_NULL_WARN_THRESHOLD = 0.30
_NULL_ERROR_THRESHOLD = 0.70

# 列名 → 期望 dtype 关键词模式（值是 dtype 字符串中应当包含的子串集合，匹配任一即通过）
_COL_NAME_PATTERN_TO_EXPECTED_DTYPES: List[tuple[re.Pattern, set[str], str]] = [
    # (pattern, allowed_dtype_keywords_uppercase, hint)
    (re.compile(r"(?i)^(is_|has_|enabled|disabled|deleted|active|verified|flag$|_flag$)"),
     {"BOOL", "TINYINT", "BIT", "SMALLINT"},
     "列名暗示布尔但 dtype 非布尔"),
    (re.compile(r"(?i)(_count$|_qty$|_quantity$|_num$|_total$|_amount$|_price$|_score$)"),
     {"INT", "BIGINT", "DOUBLE", "FLOAT", "DECIMAL", "NUMERIC", "REAL"},
     "列名暗示数值但 dtype 非数值"),
    (re.compile(r"(?i)(_id$)"),
     {"INT", "BIGINT", "VARCHAR", "TEXT", "STRING", "UUID", "CHAR"},
     "列名暗示 ID 但 dtype 非常见 ID 类型（建议确认）"),
]

# 列名 → 时间字段模式（匹配则期望 dtype 是时间类）
_TIME_COL_PATTERN = re.compile(
    r"(?i)("
    r"_at$|_time$|_date$|^date_|^time_|"
    r"_timestamp$|_dt$|^dt_|"
    r"created$|updated$|deleted$|registered$|joined$|expired$|started$|ended$"
    r")"
)
_TIME_DTYPE_KEYWORDS = {"TIMESTAMP", "DATE", "TIME", "DATETIME", "INTERVAL"}
_NUMERIC_DTYPE_KEYWORDS = {"INT", "BIGINT", "DOUBLE", "FLOAT", "DECIMAL", "NUMERIC", "REAL"}


_DEFAULT_KB_ROOT = Path("data/dataspaces")

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS quality_issues (
    table_name        TEXT NOT NULL,
    column_name       TEXT NOT NULL DEFAULT '',
    kind              TEXT NOT NULL,
    severity          TEXT NOT NULL DEFAULT 'info',
    description       TEXT NOT NULL DEFAULT '',
    sample_values     TEXT NOT NULL DEFAULT '[]',
    metric            TEXT NOT NULL DEFAULT '{}',
    suggested_action  TEXT NOT NULL DEFAULT '',
    updated_at        TEXT NOT NULL,
    PRIMARY KEY (table_name, column_name, kind)
);
CREATE INDEX IF NOT EXISTS idx_qi_table ON quality_issues(table_name);
CREATE INDEX IF NOT EXISTS idx_qi_kind ON quality_issues(kind);
CREATE INDEX IF NOT EXISTS idx_qi_severity ON quality_issues(severity);
"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ─────────────────────────────────────────────────────────────────────────────
# QualityProfile
# ─────────────────────────────────────────────────────────────────────────────


class QualityProfile:
    """数据质量档案存储 + 通用规则探测器。

    线程安全：所有写入操作加锁。
    """

    def __init__(
        self,
        space_id: str,
        *,
        kb_root: Optional[Path | str] = None,
    ) -> None:
        if not space_id or not str(space_id).strip():
            raise ValueError("QualityProfile 需要 space_id")
        self.space_id = str(space_id).strip()
        root = Path(kb_root) if kb_root else _DEFAULT_KB_ROOT
        root.mkdir(parents=True, exist_ok=True)
        self.kb_root = root
        # 与 SemanticStore 共用同一个 .kb.sqlite3 文件，避免多文件分散
        self.sqlite_path = root / f"{self.space_id}.kb.sqlite3"
        self._lock = threading.Lock()
        self._init_schema()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        c = sqlite3.connect(str(self.sqlite_path), isolation_level=None)
        c.row_factory = sqlite3.Row
        try:
            yield c
        finally:
            c.close()

    def _init_schema(self) -> None:
        with self._lock, self._conn() as c:
            c.executescript(_SCHEMA_SQL)

    # ── 写入 ────────────────────────────────────────────────────────────────

    def record(self, issue: QualityIssue) -> None:
        if not issue or not issue.table or not issue.kind:
            raise ValueError("QualityIssue 必须有 table 和 kind")
        now = _now_iso()
        with self._lock, self._conn() as c:
            self._insert(c, issue, now)

    def bulk_record(self, issues: List[QualityIssue]) -> None:
        if not issues:
            return
        now = _now_iso()
        with self._lock, self._conn() as c:
            for issue in issues:
                if not issue or not issue.table or not issue.kind:
                    continue
                self._insert(c, issue, now)

    @staticmethod
    def _insert(c: sqlite3.Connection, issue: QualityIssue, now: str) -> None:
        c.execute(
            "INSERT OR REPLACE INTO quality_issues "
            "(table_name, column_name, kind, severity, description, sample_values, "
            " metric, suggested_action, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                issue.table,
                issue.column or "",  # 表级 issue 用空字符串占位以满足复合主键
                issue.kind,
                issue.severity or SEV_INFO,
                issue.description or "",
                json.dumps(issue.sample_values or [], ensure_ascii=False, default=str),
                json.dumps(issue.metric or {}, ensure_ascii=False, default=str),
                issue.suggested_action or "",
                now,
            ),
        )

    def clear(self, *, table: Optional[str] = None) -> None:
        with self._lock, self._conn() as c:
            if table:
                c.execute("DELETE FROM quality_issues WHERE table_name = ?", (table,))
            else:
                c.execute("DELETE FROM quality_issues")

    # ── 查询 ────────────────────────────────────────────────────────────────

    def issues_of(
        self,
        table: Optional[str] = None,
        column: Optional[str] = None,
        kind: Optional[IssueKind] = None,
        severity: Optional[IssueSeverity] = None,
    ) -> List[QualityIssue]:
        clauses: List[str] = []
        params: List[Any] = []
        if table:
            clauses.append("table_name = ?")
            params.append(table)
        if column:
            clauses.append("column_name = ?")
            params.append(column)
        if kind:
            clauses.append("kind = ?")
            params.append(kind)
        if severity:
            clauses.append("severity = ?")
            params.append(severity)
        sql = "SELECT * FROM quality_issues"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY table_name, column_name, kind"
        with self._lock, self._conn() as c:
            rows = c.execute(sql, params).fetchall()
        return [self._row_to_issue(r) for r in rows]

    @staticmethod
    def _row_to_issue(r: sqlite3.Row) -> QualityIssue:
        col = r["column_name"]
        return QualityIssue(
            table=r["table_name"],
            column=col if col else None,  # 空字符串还原成 None 表示表级 issue
            kind=r["kind"],
            severity=r["severity"] or SEV_INFO,
            description=r["description"] or "",
            sample_values=json.loads(r["sample_values"] or "[]"),
            metric=json.loads(r["metric"] or "{}"),
            suggested_action=r["suggested_action"] or "",
        )

    def summary(self) -> Dict[str, Any]:
        with self._lock, self._conn() as c:
            by_kind = {
                r["kind"]: r["n"]
                for r in c.execute(
                    "SELECT kind, COUNT(*) AS n FROM quality_issues GROUP BY kind",
                ).fetchall()
            }
            by_sev = {
                r["severity"]: r["n"]
                for r in c.execute(
                    "SELECT severity, COUNT(*) AS n FROM quality_issues GROUP BY severity",
                ).fetchall()
            }
            total = c.execute("SELECT COUNT(*) AS n FROM quality_issues").fetchone()["n"]
        return {"total": total, "by_kind": by_kind, "by_severity": by_sev}

    # ── 通用探测器入口 ──────────────────────────────────────────────────────

    def build_from_ingest_report(
        self,
        report: "IngestReport",
        *,
        replace: bool = True,
    ) -> Dict[str, Any]:
        """跑完所有"基于 profile"的通用探测规则，结果落库。

        Args:
          replace: True 时先清空（限本 DataSpace）再写入；False 则增量 upsert
        """
        if report is None:
            raise ValueError("report 不能为空")

        if replace:
            self.clear()

        issues: List[QualityIssue] = []
        for table_prof in report.tables or []:
            issues.extend(self._detect_pk_not_unique(table_prof))
            row_count = int(getattr(table_prof, "row_count", 0) or 0)
            for col in table_prof.columns or []:
                issues.extend(self._detect_null_ratio(table_prof.table, col))
                issues.extend(self._detect_type_mismatch(table_prof.table, col))
                issues.extend(self._detect_time_anomaly(table_prof.table, col))
                issues.extend(self._detect_outlier(table_prof.table, col, row_count))

        self.bulk_record(issues)

        # 汇总
        by_kind: Dict[str, int] = {}
        by_sev: Dict[str, int] = {}
        for it in issues:
            by_kind[it.kind] = by_kind.get(it.kind, 0) + 1
            by_sev[it.severity] = by_sev.get(it.severity, 0) + 1
        return {
            "total_issues": len(issues),
            "by_kind": by_kind,
            "by_severity": by_sev,
        }

    # ── 探测器实现（每个返回 0+ 条 issue） ─────────────────────────────────

    @staticmethod
    def _detect_null_ratio(table: str, col: Any) -> List[QualityIssue]:
        try:
            null_pct = float(col.null_pct)
        except (TypeError, ValueError):
            return []
        if null_pct < _NULL_WARN_THRESHOLD:
            return []
        sev = SEV_ERROR if null_pct >= _NULL_ERROR_THRESHOLD else SEV_WARN
        action = (
            "考虑列是否本来允许 NULL；若不应允许，需向上游核对采集逻辑或填充策略"
            if sev == SEV_WARN
            else "缺失率过高，分析时建议先过滤或显式区分 NULL 行"
        )
        return [QualityIssue(
            table=table, column=col.name,
            kind=KIND_NULL_RATIO, severity=sev,
            description=f"NULL 占比 {null_pct:.1%} 超过 {_NULL_WARN_THRESHOLD:.0%} 阈值",
            sample_values=list(col.sample_values or []),
            metric={"null_pct": null_pct, "threshold_warn": _NULL_WARN_THRESHOLD,
                    "threshold_error": _NULL_ERROR_THRESHOLD},
            suggested_action=action,
        )]

    @staticmethod
    def _detect_pk_not_unique(table_prof: Any) -> List[QualityIssue]:
        """主键候选若 unique_pct < 1.0，视为非唯一（兜底，理论上 ingestor 已过滤）。"""
        out: List[QualityIssue] = []
        col_unique = {c.name: float(c.unique_pct or 0.0) for c in (table_prof.columns or [])}
        for pk in (table_prof.pk_candidates or []):
            up = col_unique.get(pk, 0.0)
            if up < 0.999:
                out.append(QualityIssue(
                    table=table_prof.table, column=pk,
                    kind=KIND_PK_NOT_UNIQUE, severity=SEV_ERROR,
                    description=f"主键候选 {pk} 的唯一率 {up:.4f} < 1.0",
                    metric={"unique_pct": up},
                    suggested_action="该列不能用作主键；需要联合主键或换列",
                ))
        return out

    @staticmethod
    def _detect_type_mismatch(table: str, col: Any) -> List[QualityIssue]:
        dtype_upper = (col.dtype or "").upper()
        for pattern, allowed_keywords, hint in _COL_NAME_PATTERN_TO_EXPECTED_DTYPES:
            if pattern.search(col.name):
                if not any(kw in dtype_upper for kw in allowed_keywords):
                    return [QualityIssue(
                        table=table, column=col.name,
                        kind=KIND_TYPE_MISMATCH, severity=SEV_WARN,
                        description=f"{hint}；当前 dtype={col.dtype}",
                        sample_values=list(col.sample_values or []),
                        metric={"actual_dtype": col.dtype, "expected_keywords": sorted(allowed_keywords)},
                        suggested_action="确认数据采集环节是否落入了字符串；分析前可显式 CAST",
                    )]
                return []
        return []

    @staticmethod
    def _detect_outlier(table: str, col: Any, row_count: int) -> List[QualityIssue]:
        """PRD 4.29 阶段 C · Sub-C2：消费 ColumnProfile.outlier_* 字段，落 KB issue。

        - 不修改任何值；只把 ingestor 在数仓 raw 表上检测到的 IQR 异常值数量 / 边界
          以 issue 形式记录，方便下游显式查询"排除异常值版本"
        - 严重度按异常占比分档：>=5% warn；其余 info
        """
        try:
            n = int(getattr(col, "outlier_count", 0) or 0)
        except (TypeError, ValueError):
            return []
        if n <= 0 or row_count <= 0:
            return []
        ratio = n / row_count if row_count else 0.0
        sev = SEV_WARN if ratio >= 0.05 else SEV_INFO
        lower = getattr(col, "outlier_lower_bound", None)
        upper = getattr(col, "outlier_upper_bound", None)
        return [QualityIssue(
            table=table, column=col.name,
            kind=KIND_OUTLIER, severity=sev,
            description=(
                f"IQR 法识别 {n} 个异常值（占比 {ratio:.1%}），"
                f"边界 [{lower}, {upper}]；ingest 阶段未修改原值"
            ),
            sample_values=list(col.sample_values or []),
            metric={
                "outlier_count": n,
                "outlier_ratio": round(ratio, 4),
                "lower_bound": lower,
                "upper_bound": upper,
                "row_count": row_count,
            },
            suggested_action=(
                "如分析需要排除异常值，请在 SQL 中显式过滤 "
                f"(WHERE {col.name} BETWEEN {lower} AND {upper})；"
                "系统不会自动改写原值，避免聚合结果被静默篡改"
            ),
        )]

    @staticmethod
    def _detect_time_anomaly(table: str, col: Any) -> List[QualityIssue]:
        if not _TIME_COL_PATTERN.search(col.name):
            return []
        dtype_upper = (col.dtype or "").upper()
        is_time = any(kw in dtype_upper for kw in _TIME_DTYPE_KEYWORDS)
        is_numeric = any(kw in dtype_upper for kw in _NUMERIC_DTYPE_KEYWORDS)

        if is_time:
            return []  # 时间列就是时间类型，正常
        if is_numeric:
            # 数值类型存时间通常是 unix 秒/毫秒，不算严重错误，但需告知
            return [QualityIssue(
                table=table, column=col.name,
                kind=KIND_TIME_ANOMALY, severity=SEV_INFO,
                description=f"时间列 {col.name} 以数值类型({col.dtype})存储，疑似 unix 时间戳",
                sample_values=list(col.sample_values or []),
                metric={"actual_dtype": col.dtype, "kind_hint": "unix_epoch"},
                suggested_action="分析时记得 to_timestamp(col) 或除以 1000 转毫秒",
            )]
        # 字符串等其他类型存时间 → 警告
        return [QualityIssue(
            table=table, column=col.name,
            kind=KIND_TIME_ANOMALY, severity=SEV_WARN,
            description=f"时间列 {col.name} 以非时间类型({col.dtype})存储",
            sample_values=list(col.sample_values or []),
            metric={"actual_dtype": col.dtype},
            suggested_action="确认采集格式（ISO 字符串？自定义格式？）；分析前需 CAST 或 strptime",
        )]
