"""数据质量档案接口骨架（周期 1 脚手架，周期 2 实现）。

职责（周期 2 落地）：
  - 自动检测并记录数据质量问题：
    * NULL 占比异常 / NULL 语义歧义
    * 字段类型不一致（如 role 是 INT 又是字符串）
    * 枚举值脏数据（大小写/拼写不一致）
    * 时间字段异常（unix 秒 vs ISO / 未来时间 / 明显穿越）
    * 口径冲突（多张表对同一业务概念用不同计算方式）
    * 非唯一 PK、一对多 JOIN 膨胀等陷阱
  - 为自修复模块提供结构化错误线索
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


IssueSeverity = str  # "info" | "warn" | "error"
IssueKind = str      # "null_ratio" | "type_mismatch" | "enum_dirty" | "time_anomaly" | "caliber_conflict" | "pk_not_unique" | "other"


@dataclass
class QualityIssue:
    table: str
    column: Optional[str]
    kind: IssueKind
    severity: IssueSeverity
    description: str
    sample_values: List[Any] = field(default_factory=list)
    metric: Dict[str, Any] = field(default_factory=dict)  # 如 {"null_pct": 0.43}
    suggested_action: str = ""


class QualityProfile:
    """数据质量档案存储与查询。

    周期 2 计划实现方式（非约束）：
      - 持久化：SQLite / JSON（按 table+column+kind 复合主键去重）
      - 构建：Ingestor profiling 结果 + 专项探测器（枚举一致性 / 时间合法性 / PK 唯一性）
      - 输出：可供自修复模块按 IssueKind 索引
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        raise NotImplementedError(
            "QualityProfile 将在周期 2 落地；当前仅为接口骨架。"
        )

    # ── 写入 ────────────────────────────────────────────────────────────────

    def record(self, issue: QualityIssue) -> None:
        raise NotImplementedError

    def bulk_record(self, issues: List[QualityIssue]) -> None:
        raise NotImplementedError

    # ── 查询 ────────────────────────────────────────────────────────────────

    def issues_of(
        self,
        table: Optional[str] = None,
        column: Optional[str] = None,
        kind: Optional[IssueKind] = None,
        severity: Optional[IssueSeverity] = None,
    ) -> List[QualityIssue]:
        raise NotImplementedError

    def summary(self) -> Dict[str, Any]:
        """总览统计：按 kind / severity 分桶计数。"""
        raise NotImplementedError
