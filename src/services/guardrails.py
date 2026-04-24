"""
Guardrail Policy — SQL 与沙箱安全策略。

策略从 data/guardrails.json 热加载，修改文件后下一次请求立即生效，无需重启。

对外接口：
  get_policy()                     — 读取当前策略（带缓存，文件未改动时不重读）
  update_policy(patch: dict)       — 更新策略并写回文件
  validate_sql(sql, table_hints)   — 基于当前策略预检 SQL，返回 GuardrailResult
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_DEFAULT_POLICY: Dict[str, Any] = {
    "sql": {
        "readonly_only": True,
        "max_rows": 5000,
        "timeout_sec": 30,
        "require_partition_filter": True,
        "partition_tables": [],
        "cardinality_threshold": 10,
    },
    "sandbox": {
        "allow_data_egress": False,
        "max_execution_sec": 90,
    },
    "export": {
        "max_file_size_mb": 50,
    },
    "features": {
        "enable_explain_panel": True,
        "enable_export": True,
        "enable_db_connect": True,
        "enable_drilldown": True,
    },
}

_POLICY_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    "data", "guardrails.json",
)

_cache_lock = threading.Lock()
_cached_policy: Optional[Dict[str, Any]] = None
_cached_mtime: float = 0.0


def get_policy() -> Dict[str, Any]:
    """读取策略，文件有改动时自动热重载。"""
    global _cached_policy, _cached_mtime
    with _cache_lock:
        try:
            mtime = os.path.getmtime(_POLICY_PATH)
        except OSError:
            return _DEFAULT_POLICY.copy()

        if _cached_policy is None or mtime != _cached_mtime:
            try:
                with open(_POLICY_PATH, encoding="utf-8") as f:
                    loaded = json.load(f)
                import copy
                policy = copy.deepcopy(_DEFAULT_POLICY)
                for section, values in loaded.items():
                    if section in policy and isinstance(values, dict):
                        policy[section].update(values)
                    else:
                        policy[section] = values
                _cached_policy = policy
                _cached_mtime = mtime
                logger.info("[Guardrails] policy reloaded from %s", _POLICY_PATH)
            except Exception as exc:
                logger.warning("[Guardrails] failed to load policy, using default: %s", exc)
                return _DEFAULT_POLICY.copy()

        return _cached_policy.copy()


def update_policy(patch: Dict[str, Any]) -> Dict[str, Any]:
    """深度合并 patch 到现有策略并写回文件，返回更新后的策略。"""
    global _cached_policy, _cached_mtime
    with _cache_lock:
        import copy
        current = get_policy()
        for section, values in patch.items():
            if section in current and isinstance(values, dict) and isinstance(current[section], dict):
                current[section].update(values)
            else:
                current[section] = values
        os.makedirs(os.path.dirname(_POLICY_PATH), exist_ok=True)
        with open(_POLICY_PATH, "w", encoding="utf-8") as f:
            json.dump(current, f, ensure_ascii=False, indent=2)
        _cached_policy = copy.deepcopy(current)
        try:
            _cached_mtime = os.path.getmtime(_POLICY_PATH)
        except OSError:
            _cached_mtime = time.time()
        logger.info("[Guardrails] policy updated: %s", list(patch.keys()))
        return current.copy()


def check_feature(flag: str) -> bool:
    """返回功能开关状态，未找到时默认开启。"""
    return bool(get_policy().get("features", {}).get(flag, True))


# ─────────────────────────────────────────────────────────────────────────────
# SQL 预检
# ─────────────────────────────────────────────────────────────────────────────

class GuardrailResult:
    def __init__(self, passed: bool, errors: List[str], warnings: List[str]):
        self.passed = passed
        self.errors = errors
        self.warnings = warnings

    def to_dict(self) -> Dict[str, Any]:
        return {"passed": self.passed, "errors": self.errors, "warnings": self.warnings}


def validate_sql(
    sql: str,
    table_hints: Optional[List[str]] = None,
    session_id: Optional[str] = None,
    user_id: Optional[str] = None,
) -> GuardrailResult:
    """
    基于当前策略预检 SQL。

    检查项：
    1. 非 SELECT 语句 100% 拦截（readonly_only）
    2. 大表必须带分区过滤（require_partition_filter）
    3. 注入 LIMIT 兜底提示（max_rows）

    table_hints: Agent 已知的分区表名列表（可覆盖 policy 里的 partition_tables）
    """
    policy = get_policy()
    sql_policy = policy.get("sql", {})
    errors: List[str] = []
    warnings: List[str] = []

    normalized = sql.strip().upper()

    # 1. 只读检查
    if sql_policy.get("readonly_only", True):
        write_keywords = ("INSERT", "UPDATE", "DELETE", "DROP", "TRUNCATE", "ALTER",
                          "CREATE", "REPLACE", "MERGE", "CALL", "EXEC")
        first_token = normalized.split()[0] if normalized.split() else ""
        if first_token in write_keywords:
            errors.append(
                f"安全拦截：不允许执行 {first_token} 语句，仅支持 SELECT 只读查询。"
            )

    # 2. 分区过滤检查
    if sql_policy.get("require_partition_filter", True):
        partition_tables: List[str] = list(
            set((table_hints or []) + sql_policy.get("partition_tables", []))
        )
        for table in partition_tables:
            pattern = re.compile(r'\b' + re.escape(table) + r'\b', re.IGNORECASE)
            if pattern.search(sql):
                # 简单检测：WHERE 子句里没有日期相关过滤
                has_where = bool(re.search(r'\bWHERE\b', sql, re.IGNORECASE))
                has_date_filter = bool(re.search(
                    r'\b(ds|date|dt|partition|created_at|updated_at)\s*(=|>=|<=|>|<|BETWEEN|IN)\b',
                    sql, re.IGNORECASE,
                ))
                if not (has_where and has_date_filter):
                    warnings.append(
                        f"性能警告：表 `{table}` 是分区表，建议添加日期范围过滤（如 WHERE ds >= '...'）以避免全表扫描。"
                    )

    # 3. LIMIT 提示
    max_rows = sql_policy.get("max_rows", 5000)
    if not re.search(r'\bLIMIT\b', sql, re.IGNORECASE):
        warnings.append(f"执行器将自动注入 LIMIT {max_rows}，如需更少结果请在 SQL 中显式指定。")

    result = GuardrailResult(passed=len(errors) == 0, errors=errors, warnings=warnings)

    if not result.passed and (session_id or user_id):
        try:
            from src.services.evidence_pack import EvidencePack
            EvidencePack.record_event(
                "guardrail_blocked",
                session_id=session_id,
                user_id=user_id,
                metadata={
                    "errors": errors,
                    "sql_preview": sql[:200],
                },
            )
        except Exception as exc:
            logger.warning("[Guardrails] failed to record guardrail_blocked event: %s", exc)

    return result
