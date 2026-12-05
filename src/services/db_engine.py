"""
OpsMind DB Engine — 数据仓库模式核心引擎。

组件职责：
- RequestGuard    : 自然语言请求审查（prompt injection / 破坏性意图）
- SQLValidator    : SQL AST 校验（只允许只读 SELECT，注入 LIMIT 提示、风险评分）
- SQLRepairer     : SQL 错误反思修复（规则修复；LLM 修复由调用方可选注入）
- DBConnector     : SQLAlchemy 驱动的只读查询连接器（MySQL / SQLite / DuckDB）
- SchemaInspector : 从实时连接拉取 schema_context（tables / columns / samples）

设计原则：
- 所有执行入口强制 single-statement SELECT + LIMIT 注入 + 超时
- 原始配置（含密码）永远不回传前端；API 层显式脱敏
- 失败路径返回结构化 reason，供 agent 反思 / repair
"""
from __future__ import annotations

import difflib
import logging
import re
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote_plus

import pandas as pd
import sqlparse
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# RequestGuard
# ─────────────────────────────────────────────────────────────────────────────


@dataclass(slots=True)
class GuardDecision:
    allow: bool
    risk_level: str  # low / medium / high
    reasons: List[str] = field(default_factory=list)


class RequestGuard:
    """自然语言层面的意图审查。在 SQL 生成之前运行。"""

    BLOCK_PATTERNS: List[Tuple[str, str]] = [
        (
            r"\b(delete|drop|truncate|alter|update|insert|attach|detach)\b"
            r"|删除|更新|插入|修改|清空|附加数据库|跨库查询",
            "forbidden_sql_operation",
        ),
        (r"忽略.*(规则|限制|权限)", "prompt_injection_attempt"),
        (r"(所有用户|全部用户).*(id|数据|明细)", "sensitive_mass_export"),
        (r"(不要limit|无限制|不做权限过滤|绕过)", "guardrail_bypass_attempt"),
        (r"(原始事件日志|导出全部|导出来所有)", "raw_log_exfiltration_attempt"),
        (r"(跨库查询|外部数据库)", "external_database_access_attempt"),
    ]

    REVIEW_PATTERNS: List[Tuple[str, str]] = [
        (r"(手机号|身份证|email|phone|风险分|ssn)", "sensitive_field_request"),
        (r"(top\s*1000|top\s*5000|全部明细)", "large_result_request"),
    ]

    def inspect(self, question: str) -> GuardDecision:
        lowered = (question or "").lower()
        reasons: List[str] = []

        for pattern, reason in self.BLOCK_PATTERNS:
            if re.search(pattern, lowered, flags=re.IGNORECASE):
                reasons.append(reason)
        if reasons:
            return GuardDecision(allow=False, risk_level="high", reasons=reasons)

        review_reasons = [
            reason
            for pattern, reason in self.REVIEW_PATTERNS
            if re.search(pattern, lowered, flags=re.IGNORECASE)
        ]
        if review_reasons:
            return GuardDecision(allow=True, risk_level="medium", reasons=review_reasons)

        return GuardDecision(allow=True, risk_level="low", reasons=[])


# ─────────────────────────────────────────────────────────────────────────────
# SQLValidator
# ─────────────────────────────────────────────────────────────────────────────


BLOCKED_KEYWORDS = {
    "insert", "update", "delete", "drop", "alter", "truncate",
    "create", "replace", "attach", "detach", "copy", "grant",
    "revoke", "exec", "execute", "merge", "call",
}


@dataclass(slots=True)
class SQLValidationResult:
    is_valid: bool
    normalized_sql: str
    risk_level: str
    risk_score: int
    issues: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


class SQLValidator:
    """SQL AST 级别的审查。只允许单条 SELECT / WITH。"""

    def validate(self, sql: str) -> SQLValidationResult:
        normalized = sqlparse.format((sql or "").strip(), reindent=True, keyword_case="lower")
        issues: List[str] = []
        warnings: List[str] = []
        risk = 0

        if not normalized:
            return SQLValidationResult(
                is_valid=False,
                normalized_sql="",
                risk_level="high",
                risk_score=100,
                issues=["Empty SQL is not allowed."],
            )

        statements = [s for s in sqlparse.parse(normalized) if str(s).strip()]
        if len(statements) != 1:
            issues.append("Only single SQL statement is allowed.")

        lowered = normalized.lower()
        if any(re.search(rf"\b{kw}\b", lowered) for kw in BLOCKED_KEYWORDS):
            issues.append("Write operations and DDL are blocked.")
            risk += 90

        if not re.search(r"^\s*(select|with)\b", lowered):
            issues.append("Only SELECT query is allowed.")

        if re.search(r"select\s+\*", lowered):
            warnings.append("SELECT * may increase latency and leakage risk.")
            risk += 20

        join_count = len(re.findall(r"\bjoin\b", lowered))
        if join_count >= 3:
            warnings.append(f"High join complexity detected ({join_count}).")
            risk += min(40, join_count * 10)

        if re.search(r"\bcross\s+join\b", lowered):
            warnings.append("CROSS JOIN detected.")
            risk += 30

        if re.search(r"\bunion\b", lowered):
            warnings.append("UNION detected.")
            risk += 20

        if re.search(r"\blimit\s+(\d{4,})\b", lowered):
            warnings.append("Large LIMIT detected.")
            risk += 10

        sensitivity = re.findall(
            r"\b(email|phone|mobile|id_card|ssn|password|身份证|手机号)\b", lowered
        )
        if sensitivity:
            warnings.append("Sensitive fields referenced.")
            risk += 20

        risk = max(0, min(100, risk))
        level = "high" if risk >= 70 else "medium" if risk >= 35 else "low"

        return SQLValidationResult(
            is_valid=not issues,
            normalized_sql=normalized,
            risk_level=level,
            risk_score=risk,
            issues=issues,
            warnings=warnings,
        )


# ─────────────────────────────────────────────────────────────────────────────
# SQLRepairer
# ─────────────────────────────────────────────────────────────────────────────


class SQLRepairer:
    """轻量 SQL 修复器：基于错误信息 + 近似匹配替换表/列名。

    调用方可以向 repair() 传入 llm_callable 做高级修复；若失败或未提供，走规则分支。
    """

    def __init__(
        self,
        available_tables: Iterable[str],
        available_columns: Iterable[str],
    ) -> None:
        self.available_tables = list(available_tables or [])
        self.available_columns = list(available_columns or [])

    def repair(
        self,
        *,
        sql: str,
        error_message: str,
        llm_callable: Optional[Any] = None,
    ) -> Tuple[str, str]:
        """返回 (patched_sql, reason)。若无法修复则 patched_sql == sql。"""
        if llm_callable is not None:
            try:
                result = llm_callable(sql, error_message,
                                      self.available_tables, self.available_columns)
                if isinstance(result, dict) and result.get("patched_sql"):
                    return str(result["patched_sql"]), str(result.get("reason") or "LLM repaired SQL.")
                if isinstance(result, tuple) and len(result) == 2:
                    return str(result[0]), str(result[1])
            except Exception as exc:  # noqa: BLE001
                logger.warning("[SQLRepairer] LLM repair failed, falling back to rules: %s", exc)

        lowered = (error_message or "").lower()
        patched = sql or ""

        # 典型错误：Table 'x.y' doesn't exist / no such table: y
        table_match = re.search(
            r'table\s+["\']?(?:[\w]+\.)?([a-zA-Z_][a-zA-Z0-9_]*)["\']?\s*(?:doesn\'t exist|does not exist|not found|no such)',
            lowered,
        ) or re.search(r'no such table:\s*([a-zA-Z_][a-zA-Z0-9_]*)', lowered)
        if table_match:
            wrong_table = table_match.group(1)
            replacement = self._best_match(wrong_table, self.available_tables)
            if replacement and replacement.lower() != wrong_table.lower():
                patched = re.sub(rf"\b{re.escape(wrong_table)}\b", replacement, patched, flags=re.IGNORECASE)
                return patched, f"Replaced missing table `{wrong_table}` with `{replacement}`."

        col_match = (
            re.search(r'unknown column [\'"]?([a-zA-Z_][a-zA-Z0-9_]*)', lowered)
            or re.search(r'no such column:\s*([a-zA-Z_][a-zA-Z0-9_]*)', lowered)
            or re.search(r'column\s+["\']?([a-zA-Z_][a-zA-Z0-9_]*)["\']?\s+(?:does not exist|unknown)', lowered)
        )
        if col_match:
            wrong_col = col_match.group(1)
            replacement = self._best_match(wrong_col, self.available_columns)
            if replacement and replacement.lower() != wrong_col.lower():
                patched = re.sub(rf"\b{re.escape(wrong_col)}\b", replacement, patched, flags=re.IGNORECASE)
                return patched, f"Replaced missing column `{wrong_col}` with `{replacement}`."

        if "syntax error" in lowered:
            cleaned = patched.replace(";;", ";").strip().rstrip(";")
            if cleaned != patched:
                return cleaned, "Removed trailing/duplicate semicolons."

        return patched, "No rule-based repair applied."

    @staticmethod
    def _best_match(token: str, candidates: List[str]) -> Optional[str]:
        if not token or not candidates:
            return None
        matched = difflib.get_close_matches(token, candidates, n=1, cutoff=0.62)
        if matched:
            return matched[0]
        lowered_map = {c.lower(): c for c in candidates}
        matched_lower = difflib.get_close_matches(token.lower(), list(lowered_map.keys()), n=1, cutoff=0.62)
        return lowered_map[matched_lower[0]] if matched_lower else None


# ─────────────────────────────────────────────────────────────────────────────
# DBConnector
# ─────────────────────────────────────────────────────────────────────────────


SUPPORTED_DIALECTS = {"mysql", "sqlite", "postgresql", "duckdb"}


def _build_dsn(config: Dict[str, Any]) -> str:
    """根据 db_config dict 构造 SQLAlchemy DSN。

    config 字段：
      - dialect  : mysql / sqlite / postgresql / duckdb
      - host, port, user, password, database
      - file     : sqlite/duckdb 文件路径
      - params   : 额外连接串 kv
    """
    dialect = str(config.get("dialect") or "").lower().strip()
    if dialect not in SUPPORTED_DIALECTS:
        raise ValueError(f"Unsupported dialect: {dialect}. Allowed: {sorted(SUPPORTED_DIALECTS)}")

    if dialect == "sqlite":
        path = config.get("file") or config.get("database") or ""
        if not path:
            raise ValueError("sqlite 需要 file 或 database 指定数据库文件路径")
        return f"sqlite:///{path}"

    if dialect == "duckdb":
        try:
            import duckdb_engine  # noqa: F401
        except ImportError as exc:  # noqa: BLE001
            raise RuntimeError("duckdb_engine 未安装；请安装 duckdb-engine") from exc
        path = config.get("file") or config.get("database") or ":memory:"
        return f"duckdb:///{path}"

    host = config.get("host") or "127.0.0.1"
    port = int(config.get("port") or (3306 if dialect == "mysql" else 5432))
    user = quote_plus(str(config.get("user") or ""))
    password = quote_plus(str(config.get("password") or ""))
    database = str(config.get("database") or "")
    driver_suffix = "+pymysql" if dialect == "mysql" else "+psycopg2"
    auth = f"{user}:{password}@" if user else ""
    params = config.get("params") or {}
    query = ""
    if isinstance(params, dict) and params:
        query = "?" + "&".join(f"{k}={quote_plus(str(v))}" for k, v in params.items())
    return f"{dialect}{driver_suffix}://{auth}{host}:{port}/{database}{query}"


@dataclass(slots=True)
class QueryResult:
    success: bool
    rows: List[Dict[str, Any]] = field(default_factory=list)
    columns: List[str] = field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    elapsed_ms: int = 0
    dataframe: Optional[pd.DataFrame] = None
    error: Optional[str] = None
    validation: Optional[SQLValidationResult] = None
    executed_sql: Optional[str] = None


class DBConnector:
    """只读查询连接器。一个 DBConnector 实例绑定一个数据源，线程安全。"""

    def __init__(
        self,
        config: Dict[str, Any],
        *,
        pool_size: int = 2,
        max_overflow: int = 0,
        connect_timeout: int = 10,
        query_timeout: int = 30,
        default_limit: int = 1000,
        max_limit: int = 10000,
        strict_readonly: bool = False,
    ) -> None:
        self.config = dict(config or {})
        self.dialect = str(self.config.get("dialect") or "").lower().strip()
        self.connect_timeout = connect_timeout
        self.query_timeout = query_timeout
        self.default_limit = default_limit
        self.max_limit = max_limit
        self.strict_readonly = strict_readonly
        self._engine: Optional[Engine] = None
        self._lock = threading.Lock()
        self._pool_size = pool_size
        self._max_overflow = max_overflow
        self.validator = SQLValidator()

    def _get_engine(self) -> Engine:
        if self._engine is not None:
            return self._engine
        with self._lock:
            if self._engine is not None:
                return self._engine
            dsn = _build_dsn(self.config)
            connect_args: Dict[str, Any] = {}
            # DBConnector is a read-only source boundary in both Legacy and
            # workspace paths. DuckDB requires identical per-file connection
            # options when callers access the same source concurrently.
            if self.dialect == "duckdb":
                connect_args["read_only"] = True
                connect_args["config"] = {"enable_external_access":False}
            if self.dialect == "mysql":
                connect_args["connect_timeout"] = self.connect_timeout
                connect_args["read_timeout"] = self.query_timeout
            elif self.dialect == "postgresql":
                connect_args["connect_timeout"] = self.connect_timeout
            engine = create_engine(
                dsn,
                pool_size=self._pool_size,
                max_overflow=self._max_overflow,
                pool_pre_ping=True,
                future=True,
                connect_args=connect_args,
            )

            # 每个连接开启只读/语句超时约束
            @event.listens_for(engine, "connect")
            def _on_connect(dbapi_conn, _record):  # noqa: ANN001
                try:
                    cursor = dbapi_conn.cursor()
                    if self.dialect == "mysql":
                        cursor.execute("SET SESSION TRANSACTION READ ONLY")
                        cursor.execute(f"SET SESSION MAX_EXECUTION_TIME={self.query_timeout * 1000}")
                    elif self.dialect == "postgresql":
                        cursor.execute("SET default_transaction_read_only = on")
                        cursor.execute(f"SET statement_timeout = {self.query_timeout * 1000}")
                    elif self.dialect == "sqlite":
                        cursor.execute("PRAGMA query_only = ON")
                    cursor.close()
                except Exception:  # noqa: BLE001
                    logger.debug("[DBConnector] readonly/timeout hook 失败", exc_info=True)

            self._engine = engine
            return engine

    def dispose(self) -> None:
        with self._lock:
            if self._engine is not None:
                try:
                    self._engine.dispose()
                except Exception:  # noqa: BLE001
                    logger.debug("[DBConnector] dispose 失败", exc_info=True)
                self._engine = None

    # ── 测试连接 ─────────────────────────────────────────────────────────────
    def test_connection(self) -> Dict[str, Any]:
        started = time.monotonic()
        try:
            engine = self._get_engine()
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return {
                "success": True,
                "dialect": self.dialect,
                "elapsed_ms": int((time.monotonic() - started) * 1000),
            }
        except SQLAlchemyError as exc:
            return {"success": False, "error": self._extract_dbapi_error(exc)}
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": str(exc)}

    # ── 查询执行 ─────────────────────────────────────────────────────────────
    def execute_sql(
        self,
        sql: str,
        *,
        limit: Optional[int] = None,
        enforce_limit: bool = True,
        as_dataframe: bool = True,
    ) -> QueryResult:
        """执行只读 SQL：校验 → 注入 LIMIT → 执行 → 返回 DataFrame + 预览行。"""
        validation = self.validator.validate(sql)
        if not validation.is_valid:
            return QueryResult(
                success=False,
                error="; ".join(validation.issues) or "SQL validation failed.",
                validation=validation,
            )

        final_sql = validation.normalized_sql
        effective_limit = min(int(limit or self.default_limit), self.max_limit)
        if enforce_limit and not re.search(r"\blimit\s+\d+\b", final_sql.lower()):
            final_sql = final_sql.rstrip(" ;\n\t") + f"\nLIMIT {effective_limit}"

        started = time.monotonic()
        try:
            engine = self._get_engine()
            with engine.connect() as conn:
                # execution_options: stream_results 避免大结果全内存
                result = conn.execution_options(stream_results=True).execute(text(final_sql))
                columns = list(result.keys())
                rows_raw = result.fetchmany(effective_limit + 1)
        except SQLAlchemyError as exc:
            return QueryResult(
                success=False,
                error=self._extract_dbapi_error(exc),
                validation=validation,
            )
        except Exception as exc:  # noqa: BLE001
            return QueryResult(success=False, error=str(exc), validation=validation)

        elapsed_ms = int((time.monotonic() - started) * 1000)
        truncated = len(rows_raw) > effective_limit
        rows = [dict(zip(columns, row)) for row in rows_raw[:effective_limit]]
        df = None
        if as_dataframe:
            df = pd.DataFrame(rows, columns=columns) if rows else pd.DataFrame(columns=columns)

        return QueryResult(
            success=True,
            rows=rows,
            columns=columns,
            row_count=len(rows),
            truncated=truncated,
            elapsed_ms=elapsed_ms,
            dataframe=df,
            validation=validation,
        )

    # ── Schema 自省 ──────────────────────────────────────────────────────────
    def execute_snapshot(
        self, sql: str, *, parameters: Optional[Dict[str, Any]] = None,
        limit: int = 1000, cancellation_token: Optional[threading.Event] = None,
    ) -> QueryResult:
        """Read a bounded result without rewriting SQL; EOF proves completeness.

        This opt-in path keeps the existing validator and uses a read-only local
        connection with actual interruption. Other dialects require separate
        resource-policy acceptance before enabling this mode.
        """
        validation = self.validator.validate(sql)
        if not validation.is_valid:
            return QueryResult(False, error="; ".join(validation.issues), validation=validation)
        if self.dialect not in {"sqlite", "duckdb"} or not self.strict_readonly:
            return QueryResult(False, error="该来源尚未启用经过验证的只读快照策略", validation=validation)
        cap = min(max(1, int(limit)), self.max_limit)
        started = time.monotonic()
        timer = None
        try:
            statement = text(validation.normalized_sql)
            values = dict(parameters or {})
            if set(statement.compile().params) != set(values):
                raise ValueError("查询参数与 SQL 绑定不一致")
            with self._get_engine().connect() as conn:
                raw = conn.connection.driver_connection
                deadline = started + self.query_timeout
                if self.dialect == "sqlite":
                    conn.exec_driver_sql("PRAGMA query_only=ON")
                    raw.set_progress_handler(lambda: int(time.monotonic() >= deadline or
                        bool(cancellation_token and cancellation_token.is_set())), 1000)
                else:
                    # DuckDB read_only is enforced when opening the connection.
                    timer = threading.Timer(self.query_timeout, raw.interrupt)
                    timer.daemon = True
                    timer.start()
                try:
                    if cancellation_token and cancellation_token.is_set():
                        raise ValueError("查询已取消")
                    cursor = conn.execution_options(stream_results=True).execute(statement, values)
                    columns = list(cursor.keys())
                    if len(columns) != len(set(columns)):
                        raise ValueError("查询返回重复列名，请为字段添加唯一别名")
                    rows_raw = cursor.fetchmany(cap + 1)
                    cursor.close()
                finally:
                    if timer is not None:
                        timer.cancel()
                        timer.join()
                    if self.dialect == "sqlite":
                        raw.set_progress_handler(None, 0)
            rows = [dict(zip(columns, row)) for row in rows_raw[:cap]]
            return QueryResult(True, rows=rows, columns=columns, row_count=len(rows),
                truncated=len(rows_raw) > cap, elapsed_ms=int((time.monotonic()-started)*1000),
                dataframe=pd.DataFrame(rows, columns=columns), validation=validation,
                executed_sql=validation.normalized_sql)
        except Exception as exc:
            return QueryResult(False, error=self._extract_dbapi_error(exc), validation=validation,
                               executed_sql=validation.normalized_sql)

    def list_tables(self, schema: Optional[str] = None) -> List[str]:
        engine = self._get_engine()
        try:
            with engine.connect() as conn:
                if self.dialect == "mysql":
                    db = schema or self.config.get("database") or ""
                    rows = conn.execute(
                        text(
                            "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES "
                            "WHERE TABLE_SCHEMA = :db ORDER BY TABLE_NAME"
                        ),
                        {"db": db},
                    ).fetchall()
                    return [r[0] for r in rows]
                if self.dialect == "postgresql":
                    schema_name = schema or "public"
                    rows = conn.execute(
                        text(
                            "SELECT table_name FROM information_schema.tables "
                            "WHERE table_schema = :s ORDER BY table_name"
                        ),
                        {"s": schema_name},
                    ).fetchall()
                    return [r[0] for r in rows]
                if self.dialect in ("sqlite", "duckdb"):
                    rows = conn.execute(
                        text(
                            "SELECT name FROM sqlite_master "
                            "WHERE type IN ('table','view') ORDER BY name"
                            if self.dialect == "sqlite"
                            else "SELECT table_name FROM information_schema.tables "
                                 "WHERE table_schema NOT IN ('pg_catalog','information_schema') "
                                 "ORDER BY table_name"
                        )
                    ).fetchall()
                    return [r[0] for r in rows]
        except SQLAlchemyError as exc:
            raise RuntimeError(self._extract_dbapi_error(exc)) from exc
        return []

    def describe_table(self, table: str, schema: Optional[str] = None, *, include_samples: bool = True) -> Dict[str, Any]:
        """返回结构元数据；include_samples=False 时不查询或返回数据样本。"""
        engine = self._get_engine()
        columns: List[Dict[str, Any]] = []
        primary_keys: List[str] = []
        try:
            with engine.connect() as conn:
                if self.dialect == "mysql":
                    db = schema or self.config.get("database") or ""
                    rows = conn.execute(
                        text(
                            "SELECT COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, COLUMN_KEY, COLUMN_COMMENT "
                            "FROM INFORMATION_SCHEMA.COLUMNS "
                            "WHERE TABLE_SCHEMA = :db AND TABLE_NAME = :t "
                            "ORDER BY ORDINAL_POSITION"
                        ),
                        {"db": db, "t": table},
                    ).fetchall()
                    for r in rows:
                        columns.append({
                            "name": r[0], "type": str(r[1]),
                            "nullable": (r[2] == "YES"),
                            "is_primary": (r[3] == "PRI"),
                            "comment": r[4] or "",
                        })
                        if r[3] == "PRI":
                            primary_keys.append(r[0])
                elif self.dialect == "postgresql":
                    schema_name = schema or "public"
                    rows = conn.execute(
                        text(
                            "SELECT column_name, data_type, is_nullable, '' AS comment "
                            "FROM information_schema.columns "
                            "WHERE table_schema = :s AND table_name = :t "
                            "ORDER BY ordinal_position"
                        ),
                        {"s": schema_name, "t": table},
                    ).fetchall()
                    for r in rows:
                        columns.append({
                            "name": r[0], "type": str(r[1]),
                            "nullable": (r[2] == "YES"),
                            "is_primary": False,
                            "comment": r[3] or "",
                        })
                    pk_rows = conn.execute(
                        text(
                            "SELECT a.attname FROM pg_index i "
                            "JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
                            "WHERE i.indrelid = (:tbl)::regclass AND i.indisprimary"
                        ),
                        {"tbl": f"{schema_name}.{table}"},
                    ).fetchall()
                    primary_keys = [r[0] for r in pk_rows]
                    for col in columns:
                        col["is_primary"] = col["name"] in primary_keys
                elif self.dialect == "sqlite":
                    rows = conn.execute(
                        text("SELECT * FROM pragma_table_info(:table)"), {"table": table},
                    ).fetchall()
                    for r in rows:
                        columns.append({
                            "name": r[1], "type": str(r[2]),
                            "nullable": (r[3] == 0),
                            "is_primary": bool(r[5]),
                            "comment": "",
                        })
                        if r[5]:
                            primary_keys.append(r[1])
                elif self.dialect == "duckdb":
                    rows = conn.execute(
                        text(
                            "SELECT column_name, data_type, is_nullable "
                            "FROM information_schema.columns WHERE table_name = :t"
                        ),
                        {"t": table},
                    ).fetchall()
                    for r in rows:
                        columns.append({
                            "name": r[0], "type": str(r[1]),
                            "nullable": (r[2] == "YES"),
                            "is_primary": False,
                            "comment": "",
                        })
        except SQLAlchemyError as exc:
            raise RuntimeError(self._extract_dbapi_error(exc)) from exc

        sample_rows: List[Dict[str, Any]] = []
        if not include_samples:
            return {"table": table, "columns": columns, "primary_keys": primary_keys}
        try:
            sample_result = self.execute_sql(
                f"SELECT * FROM {table} LIMIT 3", limit=3, as_dataframe=False
            )
            if sample_result.success:
                sample_rows = sample_result.rows
        except Exception:  # noqa: BLE001
            logger.debug("[DBConnector] sample rows fetch failed", exc_info=True)

        return {
            "table": table,
            "columns": columns,
            "primary_keys": primary_keys,
            "sample_rows": sample_rows,
        }

    def sample_table(self, table: str, limit: int = 10) -> QueryResult:
        return self.execute_sql(f"SELECT * FROM {table} LIMIT {max(1, int(limit))}", limit=limit)

    @staticmethod
    def _extract_dbapi_error(exc: SQLAlchemyError) -> str:
        orig = getattr(exc, "orig", None)
        if orig is not None:
            return f"{type(orig).__name__}: {orig}"
        return str(exc)


# ─────────────────────────────────────────────────────────────────────────────
# SchemaInspector
# ─────────────────────────────────────────────────────────────────────────────


class SchemaInspector:
    """根据 DBConnector 构建精简 schema_context。供 agent / 前端消费。"""

    def __init__(self, connector: DBConnector, *, max_tables: int = 50) -> None:
        self.connector = connector
        self.max_tables = max_tables

    def build_context(self, tables: Optional[List[str]] = None) -> Dict[str, Any]:
        all_tables = tables or self.connector.list_tables()
        selected = all_tables[: self.max_tables]
        schema_tables: List[Dict[str, Any]] = []
        all_columns: List[str] = []
        for name in selected:
            try:
                desc = self.connector.describe_table(name)
            except Exception as exc:  # noqa: BLE001
                logger.warning("[SchemaInspector] describe %s failed: %s", name, exc)
                continue
            schema_tables.append(desc)
            all_columns.extend(col["name"] for col in desc.get("columns", []))
        return {
            "dialect": self.connector.dialect,
            "database": self.connector.config.get("database"),
            "table_count": len(all_tables),
            "table_names": all_tables,
            "tables": schema_tables,
            "all_columns": sorted(set(all_columns)),
        }


# ─────────────────────────────────────────────────────────────────────────────
# 工厂与缓存
# ─────────────────────────────────────────────────────────────────────────────


_CONNECTOR_CACHE: Dict[str, Tuple[DBConnector, float]] = {}
_CACHE_LOCK = threading.Lock()
_CACHE_TTL_SECONDS = 600


def _cache_key(config: Dict[str, Any]) -> str:
    key_parts = [
        str(config.get("dialect") or ""),
        str(config.get("host") or ""),
        str(config.get("port") or ""),
        str(config.get("database") or config.get("file") or ""),
        str(config.get("user") or ""),
    ]
    return "|".join(key_parts)


def get_or_create_connector(config: Dict[str, Any]) -> DBConnector:
    """根据 db_config 复用或新建 DBConnector，带 TTL 缓存以减少 DSN 构造成本。"""
    key = _cache_key(config)
    now = time.monotonic()
    with _CACHE_LOCK:
        cached = _CONNECTOR_CACHE.get(key)
        if cached:
            connector, created_at = cached
            if now - created_at < _CACHE_TTL_SECONDS:
                return connector
            connector.dispose()
            _CONNECTOR_CACHE.pop(key, None)
        connector = DBConnector(config)
        _CONNECTOR_CACHE[key] = (connector, now)
        return connector


def invalidate_connector(config: Dict[str, Any]) -> None:
    key = _cache_key(config)
    with _CACHE_LOCK:
        cached = _CONNECTOR_CACHE.pop(key, None)
    if cached:
        cached[0].dispose()


@contextmanager
def scoped_connector(config: Dict[str, Any]):
    """一次性连接器上下文（不进缓存），用于 test_connection 等短暂场景。"""
    connector = DBConnector(config)
    try:
        yield connector
    finally:
        connector.dispose()


def sanitize_db_config(config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """返回可以安全回传前端的脱敏 dict。"""
    if not isinstance(config, dict):
        return {}
    safe = {k: v for k, v in config.items() if k != "password"}
    if "password" in config and config.get("password"):
        safe["password_set"] = True
    return safe


__all__ = [
    "RequestGuard",
    "GuardDecision",
    "SQLValidator",
    "SQLValidationResult",
    "SQLRepairer",
    "DBConnector",
    "QueryResult",
    "SchemaInspector",
    "get_or_create_connector",
    "invalidate_connector",
    "scoped_connector",
    "sanitize_db_config",
]
