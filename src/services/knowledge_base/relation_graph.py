"""关系图谱接口骨架（周期 1 脚手架，周期 2 实现）。

职责（周期 2 落地）：
  - 存储表间 JOIN 边：主外键 / 业务键 / 时间窗口
  - 关联类型标注：1:1 / 1:N / N:N
  - 给定分析目标，推荐最短/最安全 JOIN 路径
  - 高阶：识别粒度不匹配（如一对多 JOIN 后 SUM 导致的虚高）
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


JoinCardinality = str  # "1:1" | "1:N" | "N:1" | "N:N"
JoinKind = str         # "primary_foreign" | "business_key" | "time_window"


@dataclass
class JoinEdge:
    from_table: str
    from_col: str
    to_table: str
    to_col: str
    cardinality: JoinCardinality = "N:1"
    kind: JoinKind = "primary_foreign"
    confidence: float = 0.0      # 来自 FK 候选的 overlap_pct 或语义模型
    notes: str = ""


@dataclass
class JoinPath:
    """多跳 JOIN 路径，按顺序组合 JoinEdge。"""
    edges: List[JoinEdge] = field(default_factory=list)
    expected_cardinality: JoinCardinality = "N:1"
    risk_notes: List[str] = field(default_factory=list)


class RelationGraph:
    """关系图谱存储与路径推荐。

    周期 2 计划实现方式（非约束）：
      - 持久化：邻接表 JSON / SQLite
      - 构建：从 IngestReport.fk_candidates + LLM 补推时间窗口关联
      - 推荐：BFS/加权最短路径，尽量避免 N:N 中间节点
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        raise NotImplementedError(
            "RelationGraph 将在周期 2 落地；当前仅为接口骨架。"
        )

    # ── 图构建 ──────────────────────────────────────────────────────────────

    def add_edge(self, edge: JoinEdge) -> None:
        raise NotImplementedError

    def remove_edge(self, from_table: str, from_col: str, to_table: str, to_col: str) -> None:
        raise NotImplementedError

    # ── 图查询 ──────────────────────────────────────────────────────────────

    def edges_of(self, table: str) -> List[JoinEdge]:
        raise NotImplementedError

    def find_join_paths(
        self,
        tables: List[str],
        *,
        max_hops: int = 3,
    ) -> List[JoinPath]:
        """给定必须覆盖的表集合，返回若干候选 JOIN 路径。"""
        raise NotImplementedError

    def neighbors(self, table: str) -> List[str]:
        raise NotImplementedError
