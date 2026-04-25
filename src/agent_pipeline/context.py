"""AgentContext —— 阶段化流水线共享上下文（Pydantic v2）。

PRD 第 223 行字段示意 + 两个工程化补充字段：
  - `dataspace_id` ：阶段函数据此找到对应 DuckDB / 知识库
  - `trace_id`     ：与 AgentTrace 关联（周期 4 落地，提前留位避免 refactor）

约定（重要，所有填实现的人都必须遵守）：
  - 阶段函数返回**修改后的同一个 ctx 实例**，不构造新对象。
  - 字段语义：每个 list 都是"按时间顺序追加"的轨迹，不是覆盖。
    例如 `sql_drafts[-1]` 是当前阶段最后产出的 SQL；`repair_history[-1]`
    是最近一次自修复结果；以此类推。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class AgentContext(BaseModel):
    """Pipeline 共享上下文。各阶段读写以下字段。

    工程注意：
      - mutable 默认值通过 `Field(default_factory=...)` 防止跨实例共享
      - `arbitrary_types_allowed=True` 留给后续阶段塞 DataFrame / DBConnector
    """

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid")

    # ── 基础上下文 ───────────────────────────────────────────────────────────
    query: str = Field(..., description="用户原始自然语言问题")
    dataspace_id: str = Field(..., description="阶段函数据此定位 DuckDB 与知识库")
    trace_id: str = Field(..., description="与 AgentTrace 关联，周期 4 落地")

    # ── 阶段产物（按时间追加） ───────────────────────────────────────────────
    kb_refs: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="KB 检索阶段产物：表/列/经验案例引用，每项含 type/id/content/score",
    )
    join_path: Optional[Dict[str, Any]] = Field(
        default=None,
        description="关联发现阶段产物：选定的 JoinPath（边序列 + 风险标注）",
    )
    sql_drafts: List[str] = Field(
        default_factory=list,
        description="SQL 生成阶段产物：每次草稿/修复后的 SQL；最新一条在末尾",
    )
    execution_results: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="执行阶段产物：每次执行的结果摘要（rows/cols/elapsed/error）",
    )
    repair_history: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="自修复轨迹：每项含 error_class/strategy/before_sql/after_sql/reason",
    )
    artifacts: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="最终产物：图表 / 表格 / 报告等 Artifact 元数据列表",
    )

    # ── 工程辅助字段 ────────────────────────────────────────────────────────
    stage_budgets: Dict[str, int] = Field(
        default_factory=dict,
        description="阶段级预算（已消耗迭代数）；防死循环按阶段独立计数",
    )
    errors: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="阶段失败原因聚合，便于失败归因到具体阶段（PRD 用户故事 26）",
    )
