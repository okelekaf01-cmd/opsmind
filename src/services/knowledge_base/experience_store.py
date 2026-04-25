"""查询经验库接口骨架（周期 1 脚手架，周期 2/3 实现）。

职责（后续落地）：
  - 沉淀已验证的分析模板：留存、付费转化、活跃度、支持响应等场景
  - 记录每次成功分析的 JOIN 路径、SQL 片段、踩过的坑与规避方案
  - 记录每次失败分析的根因归类，喂回自修复模块作为样本
  - 成为"每次成功/失败都在积累组织能力"的闭环基石（PRD 用户故事 23/24）
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


CaseStatus = str  # "verified" | "failed" | "pending_review"


@dataclass
class ExperienceCase:
    case_id: str
    scenario: str                     # 如 "付费用户留存分析"
    natural_query: str
    sql: str
    tables_used: List[str] = field(default_factory=list)
    join_path: List[Dict[str, Any]] = field(default_factory=list)  # [{from,to,cols,...}]
    status: CaseStatus = "pending_review"
    pitfalls_observed: List[str] = field(default_factory=list)
    created_at: str = ""
    notes: str = ""


class ExperienceStore:
    """查询经验存储与检索。

    周期 2/3 计划实现方式（非约束）：
      - 持久化：SQLite + Chroma（自然语言 query → case 召回）
      - 写入：Agent 每次执行完 SQL 且合理性校验通过后 auto-ingest
      - 检索：按 scenario / 关键词 / 自然语言语义，用于 few-shot 引导 SQL 生成
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        raise NotImplementedError(
            "ExperienceStore 将在周期 2/3 落地；当前仅为接口骨架。"
        )

    # ── 写入 ────────────────────────────────────────────────────────────────

    def upsert(self, case: ExperienceCase) -> None:
        raise NotImplementedError

    def mark_status(self, case_id: str, status: CaseStatus, *, notes: str = "") -> None:
        raise NotImplementedError

    # ── 检索 ────────────────────────────────────────────────────────────────

    def get(self, case_id: str) -> Optional[ExperienceCase]:
        raise NotImplementedError

    def search(self, query: str, top_k: int = 5) -> List[ExperienceCase]:
        raise NotImplementedError

    def list_by_scenario(self, scenario: str) -> List[ExperienceCase]:
        raise NotImplementedError
