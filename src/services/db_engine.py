"""
数据库直连执行层。

提供：
- session 级连接缓存（懒加载 + TTL/LRU 清理）
- 只读 SQL 校验与执行
- schema 获取
- 查询结果导出与前端预览负载构建
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional
from urllib.parse import quote_plus

import pandas as pd
import sqlparse
from sqlalchemy import create_engine, inspect as sqlalchemy_inspect, text
from sqlalchemy.engine import Engine

from src.utils.encryption import decrypt

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DB_QUERY_EXPORT_DIR = PROJECT_ROOT / "data" / "exports" / "db_queries"
CHARTS_DIR = PROJECT_ROOT / "data" / "exports" / "charts"

DB_QUERY_EXPORT_THRESHOLD = 200
DB_QUERY_MAX_ROWS = 5000
DB_QUERY_TIMEOUT_SEC = 30
DB_CACHE_TTL_SEC = 15 * 60
DB_CACHE_MAX_ENGINES = 8
DB_SCHEMA_DEFAULT_TABLE_LIMIT = 30
ALLOWED_STMT_TYPES = {"SELECT"}

_LIMIT_CLAUSE_RE = re.compile(r"\blimit\s+\d+\b", re.IGNORECASE | re.DOTALL)


def _json_safe_value(value: Any) -> Any:
    if pd.isna(value):
        return None
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:
            pass
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _sanitize_preview_rows(df: pd.DataFrame, limit: int = 10) -> List[Dict[str, Any]]:
    preview = df.head(limit).copy()
    preview.columns = preview.columns.astype(str)
    rows: List[Dict[str, Any]] = []
    for raw in preview.to_dict(orient="records"):
        rows.append({str(key): _json_safe_value(value) for key, value in raw.items()})
    return rows


def sanitize_connection_info(conn_config: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not isinstance(conn_config, dict):
        return None
    return {
        "name": conn_config.get("name"),
        "db_type": conn_config.get("db_type"),
        "host": conn_config.get("host"),
        "port": conn_config.get("port"),
        "database": conn_config.get("database"),
        "username": conn_config.get("username"),
    }


def validate_sql(sql: str) -> str:
    normalized = str(sql or "").strip().rstrip(";")
    if not normalized:
        raise ValueError("SQL 不能为空")

    statements = [stmt for stmt in sqlparse.parse(normalized) if str(stmt).strip()]
    if len(statements) != 1:
        raise ValueError("不允许多条语句，请拆分为单独查询")

    statement = statements[0]
    stmt_type = statement.get_type()
    upper_sql = normalized.upper()
    if stmt_type not in ALLOWED_STMT_TYPES and not upper_sql.startswith("WITH "):
        raise PermissionError(
            f"禁止执行 {stmt_type} 语句，本系统只允许 SELECT 查询"
        )

    return normalized


def _apply_safe_limit(sql: str, max_rows: int) -> str:
    if _LIMIT_CLAUSE_RE.search(sql):
        return sql
    return f"{sql}\nLIMIT {int(max_rows)}"


class DBEngine:
    def __init__(
        self,
        *,
        export_dir: Path | str = DB_QUERY_EXPORT_DIR,
        charts_dir: Path | str = CHARTS_DIR,
        cache_ttl_sec: int = DB_CACHE_TTL_SEC,
        max_cached_engines: int = DB_CACHE_MAX_ENGINES,
        allowed_sqlite_roots: Optional[Iterable[Path | str]] = None,
    ) -> None:
        self.export_dir = Path(export_dir)
        self.charts_dir = Path(charts_dir)
        self.cache_ttl_sec = cache_ttl_sec
        self.max_cached_engines = max_cached_engines
        self.allowed_sqlite_roots = [
            Path(root).resolve()
            for root in (allowed_sqlite_roots or (PROJECT_ROOT, PROJECT_ROOT / "data"))
        ]
        self._engines: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()

    def _validate_sqlite_path(self, raw_path: str) -> Path:
        candidate = Path(str(raw_path or "")).expanduser()
        if not candidate.is_absolute():
            candidate = (PROJECT_ROOT / candidate).resolve()
        else:
            candidate = candidate.resolve()

        if not candidate.exists() or not candidate.is_file():
            raise ValueError("SQLite 文件不存在或不是普通文件")

        if not any(candidate.is_relative_to(root) for root in self.allowed_sqlite_roots):
            roots_text = "、".join(str(root) for root in self.allowed_sqlite_roots)
            raise PermissionError(
                f"SQLite 路径不在允许范围内，当前仅允许访问：{roots_text}"
            )

        return candidate

    def _build_connection_url(self, conn_config: Dict[str, Any]) -> tuple[str, Dict[str, Any]]:
        db_type = str(conn_config.get("db_type") or "").strip().lower()
        if db_type == "sqlite":
            sqlite_path = self._validate_sqlite_path(str(conn_config.get("host") or ""))
            return f"sqlite:///{sqlite_path}", {"connect_args": {"check_same_thread": False}}

        if db_type == "mysql":
            password_enc = conn_config.get("password_enc")
            if not password_enc:
                raise ValueError("MySQL 连接缺少加密后的密码")

            password = decrypt(str(password_enc))
            host = str(conn_config.get("host") or "").strip()
            port = int(conn_config.get("port") or 3306)
            database = str(conn_config.get("database") or "").strip()
            username = str(conn_config.get("username") or "").strip()
            if not all([host, database, username]):
                raise ValueError("MySQL 连接缺少 host/database/username")
            url = (
                "mysql+pymysql://"
                f"{quote_plus(username)}:{quote_plus(password)}@{host}:{port}/{quote_plus(database)}"
            )
            return url, {
                "pool_pre_ping": True,
                "pool_size": 2,
                "max_overflow": 0,
                "pool_recycle": 1800,
            }

        raise ValueError(f"不支持的数据库类型: {db_type}")

    def _create_engine(self, conn_config: Dict[str, Any]) -> Engine:
        url, kwargs = self._build_connection_url(conn_config)
        return create_engine(url, **kwargs)

    def cleanup_idle_engines(self) -> None:
        now = time.monotonic()
        with self._lock:
            expired = [
                session_id
                for session_id, cached in self._engines.items()
                if now - float(cached.get("last_used", 0)) > self.cache_ttl_sec
            ]
            for session_id in expired:
                cached = self._engines.pop(session_id, None)
                if cached and cached.get("engine") is not None:
                    try:
                        cached["engine"].dispose()
                    except Exception:
                        logger.debug("释放过期数据库连接失败", exc_info=True)

            if len(self._engines) <= self.max_cached_engines:
                return

            overflow = sorted(
                self._engines.items(),
                key=lambda item: float(item[1].get("last_used", 0)),
            )[: max(0, len(self._engines) - self.max_cached_engines)]
            for session_id, cached in overflow:
                self._engines.pop(session_id, None)
                if cached.get("engine") is not None:
                    try:
                        cached["engine"].dispose()
                    except Exception:
                        logger.debug("释放超限数据库连接失败", exc_info=True)

    def get_engine(self, session_id: str, conn_config: Dict[str, Any]) -> Engine:
        self.cleanup_idle_engines()
        with self._lock:
            cached = self._engines.get(session_id)
            if cached and cached.get("engine") is not None:
                cached["last_used"] = time.monotonic()
                return cached["engine"]

            engine = self._create_engine(conn_config)
            self._engines[session_id] = {
                "engine": engine,
                "last_used": time.monotonic(),
            }
            return engine

    def test_connection(self, conn_config: Dict[str, Any]) -> Dict[str, Any]:
        started_at = time.monotonic()
        engine = self._create_engine(conn_config)
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return {
                "success": True,
                "latency_ms": int((time.monotonic() - started_at) * 1000),
                "error": None,
            }
        except Exception as exc:
            return {
                "success": False,
                "latency_ms": None,
                "error": str(exc),
            }
        finally:
            try:
                engine.dispose()
            except Exception:
                logger.debug("临时测试连接释放失败", exc_info=True)

    def release_session(self, session_id: str) -> None:
        with self._lock:
            cached = self._engines.pop(session_id, None)
        if cached and cached.get("engine") is not None:
            try:
                cached["engine"].dispose()
            except Exception:
                logger.debug("释放数据库连接失败", exc_info=True)

    def get_schema(
        self,
        session_id: str,
        conn_config: Dict[str, Any],
        *,
        max_tables: int = DB_SCHEMA_DEFAULT_TABLE_LIMIT,
        table_names: Optional[List[str]] = None,
        keyword: Optional[str] = None,
    ) -> Dict[str, Any]:
        engine = self.get_engine(session_id, conn_config)
        inspector = sqlalchemy_inspect(engine)
        all_tables = inspector.get_table_names()

        if table_names:
            selected = [name for name in all_tables if name in table_names]
        elif keyword:
            lowered = keyword.strip().lower()
            selected = [name for name in all_tables if lowered in name.lower()]
        else:
            selected = list(all_tables)

        total_selected = len(selected)
        selected = selected[: max_tables]

        schema: Dict[str, Any] = {}
        for table in selected:
            columns = inspector.get_columns(table)
            schema[table] = [
                {
                    "name": str(column.get("name")),
                    "type": str(column.get("type")),
                    "nullable": bool(column.get("nullable", True)),
                }
                for column in columns
            ]

        return {
            "tables": schema,
            "total_tables": len(all_tables),
            "matched_tables": total_selected,
            "returned_tables": len(selected),
            "truncated": total_selected > len(selected),
            "available_tables": all_tables[: min(len(all_tables), 200)],
        }

    def execute_safe_sql(
        self,
        sql: str,
        *,
        session_id: str,
        conn_config: Dict[str, Any],
        max_rows: int = DB_QUERY_MAX_ROWS,
    ) -> Dict[str, Any]:
        validated_sql = validate_sql(sql)
        bounded_sql = _apply_safe_limit(validated_sql, max_rows)
        engine = self.get_engine(session_id, conn_config)

        with engine.connect() as conn:
            result = conn.execute(
                text(bounded_sql).execution_options(timeout=DB_QUERY_TIMEOUT_SEC)
            )
            rows = result.fetchmany(max_rows + 1)
            columns = list(result.keys())

        was_truncated = len(rows) > max_rows
        if was_truncated:
            rows = rows[:max_rows]
        df = pd.DataFrame(rows, columns=columns)
        return {
            "dataframe": df,
            "sql": bounded_sql,
            "requested_sql": validated_sql,
            "rows": len(df),
            "columns": [str(column) for column in df.columns.tolist()],
            "truncated": was_truncated,
        }

    def handle_query_result(
        self,
        df: pd.DataFrame,
        *,
        session_id: str,
        sql: str,
        status_callback: Optional[Callable[[str, Dict[str, Any]], None]],
        attach_file: Callable[[str, str], None],
    ) -> Dict[str, Any]:
        self.export_dir.mkdir(parents=True, exist_ok=True)
        self.charts_dir.mkdir(parents=True, exist_ok=True)

        rows = len(df)
        timestamp = int(time.time())
        xlsx_name = f"db_{session_id}_{timestamp}.xlsx"
        xlsx_path = self.export_dir / xlsx_name
        df.to_excel(xlsx_path, index=False)
        attach_file(str(xlsx_path), session_id)

        preview_rows = _sanitize_preview_rows(df, limit=10)
        table_items: List[Dict[str, Any]] = []
        mode = "inline" if rows <= DB_QUERY_EXPORT_THRESHOLD else "exported"

        if mode == "inline":
            html_name = f"db_preview_{session_id}_{timestamp}.html"
            html_path = self.charts_dir / html_name
            df.to_html(html_path, border=0, classes="tbl", justify="left", index=False)
            table_items.append({
                "filename": html_name,
                "url": f"/api/charts/{html_name}",
                "table_type": "db_query",
                "ref": "db_query",
            })

        payload = {
            "mode": mode,
            "filename": xlsx_name,
            "file_path": str(xlsx_path),
            "total_rows": rows,
            "columns": [str(column) for column in df.columns.tolist()],
            "preview_rows": preview_rows,
            "message": (
                f"查询返回 {rows} 行，已加载为当前会话的数据集，可继续分析。"
                if mode == "inline"
                else f"查询返回 {rows} 行，已导出为 {xlsx_name} 并加载为当前会话的数据集。"
            ),
            "sql": sql,
            "table_items": table_items,
        }

        if status_callback is not None:
            status_callback("db_query_export", payload)

        return payload
