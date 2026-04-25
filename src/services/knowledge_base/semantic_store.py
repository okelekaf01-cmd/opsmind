"""语义层接口骨架（周期 1 脚手架，周期 2 实现）。

职责（周期 2 落地）：
  - 每张表：业务含义、数据粒度（租户/用户/事件/快照）、更新频率、主键、业务键、分布摘要
  - 每个字段：业务含义、枚举集、典型取值、口径说明
  - 支持 Agent 按表名/自然语言检索，按字段语义交叉查询
  - 来源仅限 DuckDB + import_report.json + LLM 语义推断，禁止读 DATA_DICTIONARY
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class ColumnSemantic:
    name: str
    dtype: str = ""
    business_meaning: str = ""
    enum_values: List[Any] = field(default_factory=list)
    typical_distribution: Dict[str, Any] = field(default_factory=dict)
    is_primary_candidate: bool = False
    is_foreign_key_candidate: bool = False
    comment: str = ""


@dataclass
class TableSemantic:
    name: str
    business_meaning: str = ""
    grain: str = ""  # e.g. "tenant" / "user" / "event" / "snapshot"
    update_frequency: str = ""
    primary_keys: List[str] = field(default_factory=list)
    business_keys: List[str] = field(default_factory=list)
    row_count: int = 0
    columns: List[ColumnSemantic] = field(default_factory=list)
    source_confidence: float = 0.0  # [0, 1] —— 自动推断的置信度


class SemanticStore:
    """语义层存储与检索接口。

    周期 2 计划实现方式（非约束，可调整）：
      - 持久化：SQLite / DuckDB meta table + Chroma 语义向量（表摘要 + 字段摘要）
      - 构建：LLM 从 Ingestor 的 TableProfile 批量推断 business_meaning / grain
      - 检索：按名精确 / 按自然语言向量召回 top_k
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        raise NotImplementedError(
            "SemanticStore 将在周期 2 落地；当前仅为接口骨架。"
        )

    # ── 写入 ────────────────────────────────────────────────────────────────

    def upsert_table(self, semantic: TableSemantic) -> None:
        raise NotImplementedError

    def upsert_column(self, table: str, semantic: ColumnSemantic) -> None:
        raise NotImplementedError

    # ── 查询 ────────────────────────────────────────────────────────────────

    def get_table(self, table: str) -> Optional[TableSemantic]:
        raise NotImplementedError

    def list_tables(self) -> List[str]:
        raise NotImplementedError

    def search_tables(self, query: str, top_k: int = 5) -> List[TableSemantic]:
        """自然语言语义检索，返回按相关性排序的 TableSemantic。"""
        raise NotImplementedError
