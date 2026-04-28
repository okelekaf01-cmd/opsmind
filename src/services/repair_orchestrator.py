"""SQL 错误自修复编排 —— 周期 3 落地。

职责：
  - 接收一条执行失败的 SQL + 错误信息
  - 错误分类（首版只覆盖通用形态）：
    * syntax            : 语法错误（缺括号 / 多分号 / 关键字拼错）
    * table_not_found   : 表名不存在
    * column_not_found  : 列名不存在
    * other             : 上述未匹配（仍允许 LLM 修复尝试）
  - 一轮自修复：
    1. 先调 SQLRepairer.repair() 走规则修复（difflib 相似匹配）
    2. 规则修复无变化或仍失败 → 调 LLM repair callable，prompt 注入 KB 证据
    3. 重新执行修复后的 SQL；成功则返回结果，失败则返回原错误 + 修复轨迹
  - 修复轨迹结构化记录，挂在 result.repair_history 里供前端展示

设计约束（PRD 周期 3）：
  - 只做"一轮自修复"，不做无限重试（防爆 + 可观测）
  - 错误分类基于通用模式（regex），不假设具体表名 / 业务域
  - LLM repair callable 由调用方注入；注入失败时降级到规则修复
  - 不修改 db_engine.py / SQLRepairer / SQLValidator 现有签名
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional

from src.services.db_engine import DBConnector, QueryResult, SQLRepairer

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# 错误分类常量
# ─────────────────────────────────────────────────────────────────────────────


CATEGORY_SYNTAX = "syntax"
CATEGORY_TABLE_NOT_FOUND = "table_not_found"
CATEGORY_COLUMN_NOT_FOUND = "column_not_found"
CATEGORY_OTHER = "other"

# 周期 4 新增 —— sanity-driven 修复分类（不来自 DB 错误，由 ResultSanityChecker 触发）
CATEGORY_RESULT_EMPTY = "result_empty"
CATEGORY_JOIN_INFLATION = "join_inflation"
CATEGORY_MISSING_FILTER = "missing_filter"

# 用户决策 1：JOIN 膨胀修复硬上限 1 次（叠加 ReAct 防死循环）
MAX_SANITY_REPAIR_ROUNDS = 1

_TABLE_NOT_FOUND_PATTERNS: List[re.Pattern] = [
    re.compile(r"no such table", re.IGNORECASE),
    re.compile(r"table[^\n]*does(?:n'?t| not) exist", re.IGNORECASE),
    re.compile(r"table[^\n]*not found", re.IGNORECASE),
    re.compile(r"relation [^\s]+ does not exist", re.IGNORECASE),
    re.compile(r"could not find table", re.IGNORECASE),
    re.compile(r"undefined table", re.IGNORECASE),
    re.compile(r"catalog error.*table", re.IGNORECASE),
]

_COLUMN_NOT_FOUND_PATTERNS: List[re.Pattern] = [
    re.compile(r"no such column", re.IGNORECASE),
    re.compile(r"unknown column", re.IGNORECASE),
    re.compile(r"column[^\n]*does(?:n'?t| not) exist", re.IGNORECASE),
    re.compile(r"column[^\n]*not found", re.IGNORECASE),
    re.compile(r"undefined column", re.IGNORECASE),
    re.compile(r"binder error.*column", re.IGNORECASE),
    re.compile(r"referenced column [^\s]+ not found", re.IGNORECASE),
]

_SYNTAX_PATTERNS: List[re.Pattern] = [
    re.compile(r"syntax error", re.IGNORECASE),
    re.compile(r"parser error", re.IGNORECASE),
    re.compile(r"unexpected token", re.IGNORECASE),
    re.compile(r"unterminated", re.IGNORECASE),
]


def classify_error(error_message: str) -> str:
    """根据错误文本分类。返回 CATEGORY_* 之一。"""
    if not error_message:
        return CATEGORY_OTHER
    text = error_message.strip()
    # 列错误优先于表错误：DuckDB / PG 在 column not found 文本里也常包含 "table"
    for pat in _COLUMN_NOT_FOUND_PATTERNS:
        if pat.search(text):
            return CATEGORY_COLUMN_NOT_FOUND
    for pat in _TABLE_NOT_FOUND_PATTERNS:
        if pat.search(text):
            return CATEGORY_TABLE_NOT_FOUND
    for pat in _SYNTAX_PATTERNS:
        if pat.search(text):
            return CATEGORY_SYNTAX
    return CATEGORY_OTHER


# ─────────────────────────────────────────────────────────────────────────────
# 修复轨迹
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class RepairStep:
    stage: str              # "classify" | "rule_repair" | "llm_repair" | "retry_execute"
    success: bool
    reason: str = ""
    before_sql: Optional[str] = None
    after_sql: Optional[str] = None
    elapsed_ms: int = 0
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class RepairOutcome:
    """编排结果。

    success=True 时表示**修复后的执行**成功，调用方应用 final_result（QueryResult）。
    success=False 时调用方继续返回原错误，但可在前端展示 history 让用户看到尝试过的修复。
    """
    success: bool
    category: str
    final_sql: Optional[str] = None
    final_result: Optional[QueryResult] = None
    history: List[RepairStep] = field(default_factory=list)

    def to_history_dicts(self) -> List[Dict[str, Any]]:
        return [s.to_dict() for s in self.history]


# ─────────────────────────────────────────────────────────────────────────────
# RepairOrchestrator
# ─────────────────────────────────────────────────────────────────────────────


# LLM repair callable 协议：
#   输入：sql, error_message, error_category, available_tables, available_columns,
#         kb_context（可选 dict）
#   输出：{"patched_sql": str, "reason": str} 或 None
LLMRepairCallable = Callable[..., Optional[Dict[str, str]]]


class RepairOrchestrator:
    """SQL 自修复编排器（一轮）。

    用法：
        orch = RepairOrchestrator(
            connector=connector,
            available_tables=tables,
            available_columns=columns,
            llm_callable=my_llm_repair_fn,  # 可选
            kb_context_provider=lambda sql: {...},  # 可选
        )
        outcome = orch.repair_and_retry(sql=failed_sql, error_message=err, limit=1000)
    """

    def __init__(
        self,
        *,
        connector: DBConnector,
        available_tables: Optional[List[str]] = None,
        available_columns: Optional[List[str]] = None,
        llm_callable: Optional[LLMRepairCallable] = None,
        kb_context_provider: Optional[Callable[[str], Dict[str, Any]]] = None,
    ) -> None:
        self.connector = connector
        self.available_tables = list(available_tables or [])
        self.available_columns = list(available_columns or [])
        self.llm_callable = llm_callable
        self.kb_context_provider = kb_context_provider

    def repair_and_retry(
        self,
        *,
        sql: str,
        error_message: str,
        limit: Optional[int] = None,
        forced_category: Optional[str] = None,
        skip_rule_repair: bool = False,
    ) -> RepairOutcome:
        """对失败 SQL 做一轮自修复 + 重新执行。

        Args:
          sql:             需要修复的 SQL
          error_message:   错误信息（执行错误文本 / sanity issue 描述均可）
          limit:           重新执行时的 LIMIT
          forced_category: 周期 4 新增——sanity 触发场景直接传入 category，
                           跳过基于 error_message 的 regex 分类
          skip_rule_repair: 周期 4 新增——sanity 触发场景跳过规则修复（这些不是
                           表/列拼写错误，规则层无能为力，直接走 LLM 修复）

        规则：
          - 规则修复有变化 → 直接重试一次
          - 规则修复无变化 → 调 LLM 修复（若可用）→ 重试一次
          - 任何阶段抛异常都不终止流程，记录 step.success=False 后继续下一阶段
          - 全程任何阶段失败都不抛出，返回 success=False 的 RepairOutcome
          - 修复轮次硬上限 1 次（含本次重试，与 ReAct 三层防死循环叠加）
        """
        history: List[RepairStep] = []

        # ── step 1: classify ───────────────────────────────────────────────
        t0 = time.monotonic()
        if forced_category:
            category = forced_category
            classify_reason = f"forced category={category} (caller-injected)"
        else:
            category = classify_error(error_message)
            classify_reason = f"category={category}"
        history.append(RepairStep(
            stage="classify",
            success=True,
            reason=classify_reason,
            elapsed_ms=int((time.monotonic() - t0) * 1000),
        ))

        # ── step 2: rule_repair（永远先试规则；周期 4 sanity 场景跳过） ───────
        rule_patched_sql = sql
        rule_reason = ""
        if skip_rule_repair:
            history.append(RepairStep(
                stage="rule_repair",
                success=False,
                reason="skipped (sanity-driven repair, no lexical fix possible)",
                before_sql=sql,
                elapsed_ms=0,
            ))
        else:
            try:
                t0 = time.monotonic()
                repairer = SQLRepairer(
                    available_tables=self.available_tables,
                    available_columns=self.available_columns,
                )
                rule_patched_sql, rule_reason = repairer.repair(
                    sql=sql,
                    error_message=error_message,
                    llm_callable=None,  # 这一步明确只走规则
                )
                rule_changed = (rule_patched_sql.strip() != (sql or "").strip())
                history.append(RepairStep(
                    stage="rule_repair",
                    success=rule_changed,
                    reason=rule_reason,
                    before_sql=sql,
                    after_sql=rule_patched_sql if rule_changed else None,
                    elapsed_ms=int((time.monotonic() - t0) * 1000),
                ))
            except Exception as exc:  # noqa: BLE001
                logger.warning("[RepairOrchestrator] rule_repair raised: %s", exc, exc_info=True)
                history.append(RepairStep(
                    stage="rule_repair",
                    success=False,
                    reason=f"rule_repair raised: {exc}",
                    before_sql=sql,
                ))
                rule_patched_sql = sql

        candidate_sql = rule_patched_sql

        # ── step 3: 若规则没改动 SQL，尝试 LLM 修复 ─────────────────────────
        if (candidate_sql.strip() == (sql or "").strip()) and self.llm_callable:
            try:
                t0 = time.monotonic()
                kb_context = {}
                if self.kb_context_provider:
                    try:
                        kb_context = self.kb_context_provider(sql) or {}
                    except Exception as ctx_exc:  # noqa: BLE001
                        logger.warning(
                            "[RepairOrchestrator] kb_context_provider failed: %s",
                            ctx_exc, exc_info=True,
                        )
                        kb_context = {}

                llm_result = self.llm_callable(
                    sql=sql,
                    error_message=error_message,
                    error_category=category,
                    available_tables=self.available_tables,
                    available_columns=self.available_columns,
                    kb_context=kb_context,
                )
                llm_patched: Optional[str] = None
                llm_reason = ""
                if isinstance(llm_result, dict):
                    llm_patched = (llm_result.get("patched_sql") or "").strip() or None
                    llm_reason = str(llm_result.get("reason") or "")

                if llm_patched and llm_patched != (sql or "").strip():
                    candidate_sql = llm_patched
                    history.append(RepairStep(
                        stage="llm_repair",
                        success=True,
                        reason=llm_reason or "LLM patched SQL",
                        before_sql=sql,
                        after_sql=llm_patched,
                        elapsed_ms=int((time.monotonic() - t0) * 1000),
                        extra={"kb_context_used": bool(kb_context)},
                    ))
                else:
                    history.append(RepairStep(
                        stage="llm_repair",
                        success=False,
                        reason=llm_reason or "LLM 未给出有效 patched_sql",
                        before_sql=sql,
                        elapsed_ms=int((time.monotonic() - t0) * 1000),
                        extra={"kb_context_used": bool(kb_context)},
                    ))
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "[RepairOrchestrator] llm_repair raised: %s", exc, exc_info=True,
                )
                history.append(RepairStep(
                    stage="llm_repair",
                    success=False,
                    reason=f"llm_repair raised: {exc}",
                    before_sql=sql,
                ))

        # 修复无变化 → 直接判失败，不浪费一次 DB 执行
        if candidate_sql.strip() == (sql or "").strip():
            return RepairOutcome(
                success=False,
                category=category,
                final_sql=None,
                final_result=None,
                history=history,
            )

        # ── step 4: retry_execute ──────────────────────────────────────────
        try:
            t0 = time.monotonic()
            retry_result = self.connector.execute_sql(candidate_sql, limit=limit)
            history.append(RepairStep(
                stage="retry_execute",
                success=bool(retry_result.success),
                reason=(
                    f"row_count={retry_result.row_count}"
                    if retry_result.success
                    else (retry_result.error or "retry execution failed")
                ),
                before_sql=sql,
                after_sql=candidate_sql,
                elapsed_ms=int((time.monotonic() - t0) * 1000),
            ))
            return RepairOutcome(
                success=bool(retry_result.success),
                category=category,
                final_sql=candidate_sql,
                final_result=retry_result if retry_result.success else None,
                history=history,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "[RepairOrchestrator] retry_execute raised: %s", exc, exc_info=True,
            )
            history.append(RepairStep(
                stage="retry_execute",
                success=False,
                reason=f"retry_execute raised: {exc}",
                before_sql=sql,
                after_sql=candidate_sql,
            ))
            return RepairOutcome(
                success=False,
                category=category,
                final_sql=None,
                final_result=None,
                history=history,
            )


__all__ = [
    "CATEGORY_SYNTAX",
    "CATEGORY_TABLE_NOT_FOUND",
    "CATEGORY_COLUMN_NOT_FOUND",
    "CATEGORY_OTHER",
    "CATEGORY_RESULT_EMPTY",
    "CATEGORY_JOIN_INFLATION",
    "CATEGORY_MISSING_FILTER",
    "MAX_SANITY_REPAIR_ROUNDS",
    "classify_error",
    "RepairStep",
    "RepairOutcome",
    "RepairOrchestrator",
    "LLMRepairCallable",
]
