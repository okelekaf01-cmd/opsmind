"""
Evidence Pack — AI 回答可信凭证包。

写入接口（A 调用）：EvidencePack.create(...)
读取接口（router 调用）：EvidencePack.get_by_session() / EvidencePack.get_by_id()
埋点接口：EvidencePack.record_event(...)
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.utils.database import ChatDatabase
from src.utils.json_utils import json_safe_dumps

_db: Optional[ChatDatabase] = None


def _get_db() -> ChatDatabase:
    global _db
    if _db is None:
        _db = ChatDatabase()
    return _db


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class EvidencePack:
    """Evidence Pack 写入与读取。"""

    @staticmethod
    def create(
        session_id: str,
        message_id: str,
        user_id: str,
        verified: bool,
        execution_mode: str,
        tool_calls_log: list,
        artifacts: dict,
        model_version: str,
        error_info: Optional[dict] = None,
        data_fingerprint: Optional[str] = None,
        sql_lineage: Optional[dict] = None,
        database: Optional[ChatDatabase] = None,
    ) -> str:
        """写入一条 Evidence Pack，返回 pack_id。

        周期 4 — `sql_lineage`（可选）：SQL → 表/字段血缘，复用本表而非新建模块。
            结构示例：{"sql": "...", "referenced_tables": [...],
                      "join_path": {...}, "execution_mode": "db_query"}
        """
        pack_id = str(uuid.uuid4())
        db = database or _get_db()
        with db._connect() as conn:
            conn.execute(
                """
                INSERT INTO evidence_packs (
                    pack_id, session_id, message_id, user_id, created_at,
                    verified, execution_mode, tool_calls_log, artifacts,
                    model_version, data_fingerprint, error_info, sql_lineage
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pack_id,
                    session_id,
                    message_id,
                    user_id,
                    _now_iso(),
                    1 if verified else 0,
                    execution_mode,
                    json_safe_dumps(tool_calls_log, ensure_ascii=False),
                    json_safe_dumps(
                        artifacts if artifacts else {"charts": [], "tables": [], "downloads": []},
                        ensure_ascii=False,
                    ),
                    model_version or "",
                    data_fingerprint,
                    json_safe_dumps(error_info, ensure_ascii=False) if error_info else None,
                    json_safe_dumps(sql_lineage, ensure_ascii=False) if sql_lineage else None,
                ),
            )
            conn.execute(
                """
                INSERT INTO events (event_type, session_id, user_id, pack_id, metadata, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    "evidence_created",
                    session_id,
                    user_id,
                    pack_id,
                    json_safe_dumps(
                        {"verified": verified, "execution_mode": execution_mode},
                        ensure_ascii=False,
                    ),
                    _now_iso(),
                ),
            )
            conn.commit()
        return pack_id

    @staticmethod
    def get_by_session(
        session_id: str,
        *,
        user_id: str,
        database: Optional[ChatDatabase] = None,
    ) -> List[Dict[str, Any]]:
        db = database or _get_db()
        with db._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM evidence_packs
                WHERE session_id = ? AND user_id = ?
                ORDER BY created_at DESC
                """,
                (session_id, user_id),
            ).fetchall()
        return [_row_to_dict(r) for r in rows]

    @staticmethod
    def get_by_id(
        pack_id: str,
        *,
        user_id: str,
        database: Optional[ChatDatabase] = None,
    ) -> Optional[Dict[str, Any]]:
        db = database or _get_db()
        with db._connect() as conn:
            row = conn.execute(
                "SELECT * FROM evidence_packs WHERE pack_id = ? AND user_id = ?",
                (pack_id, user_id),
            ).fetchone()
        return _row_to_dict(row) if row else None

    @staticmethod
    def record_event(
        event_type: str,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        pack_id: Optional[str] = None,
        metadata: Optional[dict] = None,
        database: Optional[ChatDatabase] = None,
    ) -> None:
        """埋点：chat_start / chat_done / evidence_created / guardrail_blocked / export_clicked。"""
        db = database or _get_db()
        with db._connect() as conn:
            conn.execute(
                """
                INSERT INTO events (event_type, session_id, user_id, pack_id, metadata, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event_type,
                    session_id,
                    user_id,
                    pack_id,
                    json_safe_dumps(metadata or {}, ensure_ascii=False),
                    _now_iso(),
                ),
            )
            conn.commit()

    @staticmethod
    def list_events(
        event_type: Optional[str] = None,
        start: Optional[str] = None,
        end: Optional[str] = None,
        limit: int = 500,
        database: Optional[ChatDatabase] = None,
    ) -> List[Dict[str, Any]]:
        db = database or _get_db()
        clauses: List[str] = []
        params: List[Any] = []
        if event_type:
            clauses.append("event_type = ?")
            params.append(event_type)
        if start:
            clauses.append("created_at >= ?")
            params.append(start)
        if end:
            clauses.append("created_at <= ?")
            params.append(end)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(limit)
        with db._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM events {where} ORDER BY created_at DESC LIMIT ?",
                params,
            ).fetchall()
        return [dict(r) for r in rows]


def _row_to_dict(row) -> Dict[str, Any]:
    d = dict(row)
    d["verified"] = bool(d.get("verified"))
    for field in ("tool_calls_log", "artifacts", "error_info", "sql_lineage"):
        raw = d.get(field)
        if isinstance(raw, str):
            try:
                d[field] = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                pass
    return d
