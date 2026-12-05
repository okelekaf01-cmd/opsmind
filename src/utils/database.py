"""
对话历史数据库管理模块
使用 SQLite 存储用户、会话、聊天记录和知识库文档元数据
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from src.utils.json_utils import json_safe_dumps

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.now().isoformat()


def _json_dumps(value: Any) -> str:
    return json_safe_dumps(value, ensure_ascii=False)


def _json_loads(value: Optional[str], default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default


@dataclass
class Session:
    session_id: str
    title: str
    created_at: str
    updated_at: str
    file_path: Optional[str] = None
    context_summary: Optional[str] = None
    metadata: Optional[str] = None
    is_active: int = 1
    user_id: Optional[str] = None
    project_id: Optional[str] = None


@dataclass
class Message:
    id: Optional[int]
    session_id: str
    role: str
    content: str
    timestamp: str
    intent: Optional[str] = None
    metadata: Optional[str] = None


@dataclass
class User:
    id: str
    email: str
    password_hash: str
    display_name: str
    is_active: int
    is_admin: int
    auth_provider: str
    auth_provider_id: Optional[str]
    created_at: str
    last_login_at: Optional[str]
    preferences: Optional[str] = None


class ChatDatabase:
    """对话数据库管理类。"""

    def __init__(self, db_path: str = "./data/opsmind.db"):
        self.db_path = db_path
        self._ensure_db_exists()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _ensure_column(
        self,
        cursor: sqlite3.Cursor,
        table: str,
        column: str,
        definition: str,
    ) -> None:
        columns = {
            row["name"] if isinstance(row, sqlite3.Row) else row[1]
            for row in cursor.execute(f"PRAGMA table_info({table})").fetchall()
        }
        if column not in columns:
            cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def _ensure_db_exists(self) -> None:
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

        with self._connect() as conn:
            cursor = conn.cursor()

            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    file_path TEXT,
                    context_summary TEXT,
                    metadata TEXT,
                    is_active INTEGER DEFAULT 1,
                    user_id TEXT
                )
                """
            )

            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS chat_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    intent TEXT,
                    metadata TEXT,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (session_id) REFERENCES sessions(session_id)
                )
                """
            )

            self._ensure_column(cursor, "sessions", "file_path", "TEXT")
            self._ensure_column(cursor, "sessions", "context_summary", "TEXT")
            self._ensure_column(cursor, "sessions", "metadata", "TEXT")
            self._ensure_column(cursor, "sessions", "is_active", "INTEGER DEFAULT 1")
            self._ensure_column(cursor, "sessions", "user_id", "TEXT")
            # 数据库模式：file（默认，上传 Excel/CSV） / db（连接数据仓库）
            self._ensure_column(cursor, "sessions", "session_mode", "TEXT DEFAULT 'file'")
            self._ensure_column(cursor, "sessions", "db_config", "TEXT")
            self._ensure_column(cursor, "sessions", "project_id", "TEXT")

            self._ensure_column(cursor, "chat_messages", "session_id", "TEXT")
            self._ensure_column(cursor, "chat_messages", "intent", "TEXT")
            self._ensure_column(cursor, "chat_messages", "metadata", "TEXT")
            self._ensure_column(
                cursor,
                "chat_messages",
                "created_at",
                "DATETIME DEFAULT CURRENT_TIMESTAMP",
            )

            self._migrate_orphan_messages(cursor)
            self._ensure_users_table(cursor)
            self._ensure_kb_documents_table(cursor)
            self._ensure_app_settings_table(cursor)
            self._ensure_evidence_packs_table(cursor)
            self._ensure_events_table(cursor)
            self._ensure_dataspace_tasks_table(cursor)
            self._ensure_data_projects_table(cursor)

            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_messages_session
                ON chat_messages(session_id)
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_sessions_updated
                ON sessions(updated_at DESC)
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_sessions_user_updated
                ON sessions(user_id, updated_at DESC)
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_sessions_project_updated
                ON sessions(project_id, updated_at DESC)
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_users_email
                ON users(email)
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_kb_documents_visibility
                ON kb_documents(collection_type, uploaded_by, updated_at DESC)
                """
            )
            conn.commit()

    def _ensure_users_table(self, cursor: sqlite3.Cursor) -> None:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                display_name TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                is_admin INTEGER NOT NULL DEFAULT 0,
                auth_provider TEXT NOT NULL DEFAULT 'local',
                auth_provider_id TEXT,
                created_at TEXT NOT NULL,
                last_login_at TEXT,
                preferences TEXT
            )
            """
        )
        self._ensure_column(cursor, "users", "display_name", "TEXT DEFAULT ''")
        self._ensure_column(cursor, "users", "is_active", "INTEGER NOT NULL DEFAULT 1")
        self._ensure_column(cursor, "users", "is_admin", "INTEGER NOT NULL DEFAULT 0")
        self._ensure_column(cursor, "users", "auth_provider", "TEXT NOT NULL DEFAULT 'local'")
        self._ensure_column(cursor, "users", "auth_provider_id", "TEXT")
        self._ensure_column(cursor, "users", "created_at", "TEXT")
        self._ensure_column(cursor, "users", "last_login_at", "TEXT")
        self._ensure_column(cursor, "users", "preferences", "TEXT")
        self._ensure_column(cursor, "users", "email_verify_token", "TEXT")

    def _ensure_kb_documents_table(self, cursor: sqlite3.Cursor) -> None:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS kb_documents (
                id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                display_name TEXT NOT NULL,
                collection_type TEXT NOT NULL DEFAULT 'enterprise',
                category TEXT,
                tags TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'processing',
                chunk_count INTEGER NOT NULL DEFAULT 0,
                uploaded_by TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                error_message TEXT,
                size_bytes INTEGER,
                stored_path TEXT
            )
            """
        )
        self._ensure_column(cursor, "kb_documents", "display_name", "TEXT")
        self._ensure_column(cursor, "kb_documents", "collection_type", "TEXT NOT NULL DEFAULT 'enterprise'")
        self._ensure_column(cursor, "kb_documents", "category", "TEXT")
        self._ensure_column(cursor, "kb_documents", "tags", "TEXT NOT NULL DEFAULT '[]'")
        self._ensure_column(cursor, "kb_documents", "status", "TEXT NOT NULL DEFAULT 'processing'")
        self._ensure_column(cursor, "kb_documents", "chunk_count", "INTEGER NOT NULL DEFAULT 0")
        self._ensure_column(cursor, "kb_documents", "uploaded_by", "TEXT")
        self._ensure_column(cursor, "kb_documents", "created_at", "TEXT")
        self._ensure_column(cursor, "kb_documents", "updated_at", "TEXT")
        self._ensure_column(cursor, "kb_documents", "error_message", "TEXT")
        self._ensure_column(cursor, "kb_documents", "size_bytes", "INTEGER")
        self._ensure_column(cursor, "kb_documents", "stored_path", "TEXT")

    def _ensure_app_settings_table(self, cursor: sqlite3.Cursor) -> None:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                updated_by TEXT
            )
            """
        )

    def _ensure_evidence_packs_table(self, cursor: sqlite3.Cursor) -> None:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS evidence_packs (
                pack_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                message_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                verified INTEGER NOT NULL DEFAULT 0,
                execution_mode TEXT NOT NULL,
                tool_calls_log TEXT NOT NULL DEFAULT '[]',
                artifacts TEXT NOT NULL DEFAULT '{"charts":[],"tables":[],"downloads":[]}',
                model_version TEXT NOT NULL DEFAULT '',
                data_fingerprint TEXT,
                error_info TEXT,
                sql_lineage TEXT,
                FOREIGN KEY (session_id) REFERENCES sessions(session_id)
            )
            """
        )
        # 周期 4 — Lineage 字段（PRD 红线："不新建表"，仅扩展字段）
        # 形如：{"sql": "...", "referenced_tables": [...], "join_path": {...}, "execution_mode": "..."}
        self._ensure_column(cursor, "evidence_packs", "sql_lineage", "TEXT")
        cursor.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_ep_session_created
            ON evidence_packs(session_id, created_at DESC)
            """
        )
        cursor.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_ep_message
            ON evidence_packs(message_id)
            """
        )

    def _ensure_events_table(self, cursor: sqlite3.Cursor) -> None:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                session_id TEXT,
                user_id TEXT,
                pack_id TEXT,
                metadata TEXT DEFAULT '{}',
                created_at TEXT NOT NULL
            )
            """
        )
        cursor.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_events_type_created
            ON events(event_type, created_at DESC)
            """
        )
        cursor.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_events_session
            ON events(session_id, created_at DESC)
            """
        )

    def _ensure_dataspace_tasks_table(self, cursor: sqlite3.Cursor) -> None:
        """DataSpace 异步任务追踪表（任务方案 v3 T2.1）。

        status 取值：
          pending          —— 任务已入库未启动
          ingesting        —— DatasetIngestor 正在跑
          building_kb      —— ingest 完成，正在 build_kb_for_dataspace
          done             —— 全部成功
          ingest_failed    —— ingest 阶段失败
          build_kb_failed  —— ingest 成功但 build_kb 失败
          cleanup_failed   —— 清理临时上传目录时失败（罕见，提示位）
        """
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS dataspace_tasks (
                task_id          TEXT PRIMARY KEY,
                space_id         TEXT NOT NULL,
                status           TEXT NOT NULL,
                started_at       TEXT NOT NULL,
                finished_at      TEXT,
                error            TEXT,
                ingest_summary   TEXT,
                kb_summary       TEXT,
                created_at       TEXT NOT NULL
            )
            """
        )
        cursor.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_dataspace_tasks_space_started
            ON dataspace_tasks(space_id, started_at DESC)
            """
        )

    def _ensure_data_projects_table(self, cursor: sqlite3.Cursor) -> None:
        """Project-first source metadata; external credentials are encrypted."""
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS data_projects (
                project_id TEXT PRIMARY KEY,
                owner_user_id TEXT NOT NULL,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                source_kind TEXT,
                dataspace_id TEXT,
                db_config_encrypted TEXT,
                table_count INTEGER,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                CHECK (source_kind IS NULL OR source_kind IN ('database', 'dataspace'))
            )
            """
        )
        cursor.execute(
            """CREATE UNIQUE INDEX IF NOT EXISTS uq_data_projects_owner_name
            ON data_projects(owner_user_id, name) WHERE is_active = 1"""
        )
        cursor.execute(
            """CREATE INDEX IF NOT EXISTS idx_data_projects_owner_updated
            ON data_projects(owner_user_id, updated_at DESC)"""
        )

    # ── DataSpace 任务 CRUD（任务方案 v3 T2.1） ──────────────────────────

    def create_dataspace_task(
        self,
        task_id: str,
        space_id: str,
        *,
        status: str = "pending",
    ) -> None:
        now = datetime.now().isoformat()
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO dataspace_tasks
                (task_id, space_id, status, started_at, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (task_id, space_id, status, now, now),
            )
            conn.commit()

    def update_dataspace_task(
        self,
        task_id: str,
        **kwargs: Any,
    ) -> bool:
        """允许更新 status/finished_at/error/ingest_summary/kb_summary。"""
        allowed = {"status", "finished_at", "error", "ingest_summary", "kb_summary"}
        sets: List[str] = []
        params: List[Any] = []
        for k, v in kwargs.items():
            if k not in allowed:
                continue
            sets.append(f"{k} = ?")
            params.append(v)
        if not sets:
            return False
        params.append(task_id)
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                f"UPDATE dataspace_tasks SET {', '.join(sets)} WHERE task_id = ?",
                params,
            )
            conn.commit()
            return cursor.rowcount > 0

    def get_dataspace_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM dataspace_tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
        return dict(row) if row else None

    def get_latest_task_for_space(self, space_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM dataspace_tasks
                WHERE space_id = ?
                ORDER BY started_at DESC
                LIMIT 1
                """,
                (space_id,),
            ).fetchone()
        return dict(row) if row else None

    def _migrate_orphan_messages(self, cursor: sqlite3.Cursor) -> None:
        row = cursor.execute(
            """
            SELECT COUNT(*) AS count
            FROM chat_messages
            WHERE session_id IS NULL OR session_id = ''
            """
        ).fetchone()
        orphan_count = int((row["count"] if row else 0) or 0)
        if orphan_count <= 0:
            return

        default_session = self._get_or_create_default_session_internal(cursor)
        cursor.execute(
            """
            UPDATE chat_messages
            SET session_id = ?
            WHERE session_id IS NULL OR session_id = ''
            """,
            (default_session,),
        )
        logger.info("迁移了 %s 条消息到默认会话 %s", orphan_count, default_session)

    def _create_default_session_internal(
        self,
        cursor: sqlite3.Cursor,
        user_id: Optional[str] = None,
        title: str = "默认会话",
    ) -> str:
        session_id = str(uuid.uuid4())[:8]
        now = _now_iso()
        cursor.execute(
            """
            INSERT INTO sessions (session_id, title, created_at, updated_at, user_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            (session_id, title, now, now, user_id),
        )
        return session_id

    def _get_or_create_default_session_internal(
        self,
        cursor: sqlite3.Cursor,
        user_id: Optional[str] = None,
    ) -> str:
        if user_id is None:
            row = cursor.execute(
                """
                SELECT session_id
                FROM sessions
                WHERE is_active = 1
                ORDER BY updated_at DESC
                LIMIT 1
                """
            ).fetchone()
        else:
            row = cursor.execute(
                """
                SELECT session_id
                FROM sessions
                WHERE is_active = 1 AND user_id = ?
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (user_id,),
            ).fetchone()
        if row:
            return str(row["session_id"])
        return self._create_default_session_internal(cursor, user_id=user_id)

    def _row_to_session(self, row: sqlite3.Row) -> Dict[str, Any]:
        keys = set(row.keys())
        return {
            "session_id": row["session_id"],
            "title": row["title"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "file_path": row["file_path"],
            "context_summary": row["context_summary"],
            "metadata": _json_loads(row["metadata"], None),
            "is_active": bool(row["is_active"]),
            "user_id": row["user_id"],
            "session_mode": (row["session_mode"] if "session_mode" in keys else None) or "file",
            "db_config": _json_loads(row["db_config"], None) if "db_config" in keys else None,
            "project_id": row["project_id"] if "project_id" in keys else None,
        }

    def _row_to_user(self, row: sqlite3.Row) -> Dict[str, Any]:
        keys = {desc[0] for desc in row.description} if hasattr(row, "description") else set(row.keys())
        return {
            "id": row["id"],
            "email": row["email"],
            "password_hash": row["password_hash"],
            "display_name": row["display_name"],
            "is_active": bool(row["is_active"]),
            "is_admin": bool(row["is_admin"]),
            "auth_provider": row["auth_provider"],
            "auth_provider_id": row["auth_provider_id"],
            "created_at": row["created_at"],
            "last_login_at": row["last_login_at"],
            "preferences": _json_loads(row["preferences"], {}),
            "email_verify_token": row["email_verify_token"] if "email_verify_token" in keys else None,
        }

    def _row_to_kb_document(self, row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "filename": row["filename"],
            "display_name": row["display_name"],
            "collection_type": row["collection_type"],
            "category": row["category"],
            "tags": _json_loads(row["tags"], []),
            "status": row["status"],
            "chunk_count": int(row["chunk_count"] or 0),
            "uploaded_by": row["uploaded_by"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "error_message": row["error_message"],
            "size_bytes": row["size_bytes"],
            "stored_path": row["stored_path"],
        }

    # ── 用户管理 ──────────────────────────────────────────────────────────

    def count_users(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS count FROM users").fetchone()
        return int((row["count"] if row else 0) or 0)

    def create_user(
        self,
        *,
        email: str,
        password_hash: str,
        display_name: str,
        is_active: bool = True,
        is_admin: bool = False,
        auth_provider: str = "local",
        auth_provider_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        user_id = str(uuid.uuid4())
        now = _now_iso()
        normalized_email = email.strip().lower()
        normalized_display_name = display_name.strip() or normalized_email.split("@")[0]
        with self._connect() as conn:
            try:
                conn.execute(
                    """
                    INSERT INTO users (
                        id, email, password_hash, display_name, is_active, is_admin,
                        auth_provider, auth_provider_id, created_at, last_login_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                    """,
                    (
                        user_id,
                        normalized_email,
                        password_hash,
                        normalized_display_name,
                        1 if is_active else 0,
                        1 if is_admin else 0,
                        auth_provider,
                        auth_provider_id,
                        now,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                if "unique" in str(exc).lower():
                    raise ValueError("邮箱已被注册") from exc
                raise
            conn.commit()
        return self.get_user(user_id)  # type: ignore[return-value]

    def ensure_default_admin(
        self,
        *,
        email: str,
        password_hash: str,
        display_name: str = "管理员",
        claim_orphan_sessions: bool = True,
    ) -> Dict[str, Any]:
        email = email.strip().lower()
        existing = self.get_user_by_email(email)
        if existing:
            return existing

        if self.count_users() > 0:
            user = self.create_user(
                email=email,
                password_hash=password_hash,
                display_name=display_name,
                is_active=True,
                is_admin=True,
            )
            if claim_orphan_sessions:
                self.assign_orphan_sessions(user["id"])
            return user

        user = self.create_user(
            email=email,
            password_hash=password_hash,
            display_name=display_name,
            is_active=True,
            is_admin=True,
        )
        if claim_orphan_sessions:
            self.assign_orphan_sessions(user["id"])
        return user

    def assign_orphan_sessions(self, user_id: str) -> int:
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                UPDATE sessions
                SET user_id = ?
                WHERE user_id IS NULL
                """,
                (user_id,),
            )
            affected = cursor.rowcount
            conn.commit()
        return int(affected or 0)

    def get_user(self, user_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_user(row)

    def get_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE email = ?",
                (email.strip().lower(),),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_user(row)

    def get_user_by_verify_token(self, token: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE email_verify_token = ?",
                (token,),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_user(row)

    def get_user_by_auth_provider(self, provider: str, provider_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE auth_provider = ? AND auth_provider_id = ?",
                (provider, provider_id),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_user(row)

    def list_users(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM users
                ORDER BY created_at DESC, email ASC
                """
            ).fetchall()
        return [self._row_to_user(row) for row in rows]

    def update_user(self, user_id: str, **kwargs: Any) -> bool:
        allowed_fields = {
            "email",
            "display_name",
            "password_hash",
            "is_active",
            "is_admin",
            "auth_provider",
            "auth_provider_id",
            "last_login_at",
            "preferences",
            "email_verify_token",
        }
        updates: Dict[str, Any] = {}
        for key, value in kwargs.items():
            if key not in allowed_fields:
                continue
            if key in {"is_active", "is_admin"} and value is not None:
                value = 1 if bool(value) else 0
            if key == "preferences" and isinstance(value, dict):
                value = _json_dumps(value)
            updates[key] = value
        if not updates:
            return False

        set_clause = ", ".join(f"{key} = ?" for key in updates.keys())
        values = list(updates.values()) + [user_id]
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                f"UPDATE users SET {set_clause} WHERE id = ?",
                values,
            )
            affected = cursor.rowcount
            conn.commit()
        return bool(affected)

    def mark_user_login(self, user_id: str) -> bool:
        return self.update_user(user_id, last_login_at=_now_iso())

    def get_user_preferences(self, user_id: str) -> Dict[str, Any]:
        user = self.get_user(user_id)
        if not user:
            return {}
        return dict(user.get("preferences") or {})

    def update_user_preferences(self, user_id: str, preferences: Dict[str, Any]) -> bool:
        current = self.get_user_preferences(user_id)
        current.update(dict(preferences or {}))
        return self.update_user(user_id, preferences=current)

    def get_app_settings(self) -> Dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT key, value FROM app_settings"
            ).fetchall()
        settings: Dict[str, Any] = {}
        for row in rows:
            settings[str(row["key"])] = _json_loads(row["value"], row["value"])
        return settings

    def get_app_setting(self, key: str, default: Any = None) -> Any:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM app_settings WHERE key = ?",
                (key,),
            ).fetchone()
        if row is None:
            return default
        return _json_loads(row["value"], default)

    def upsert_app_settings(self, settings: Dict[str, Any], updated_by: Optional[str] = None) -> None:
        now = _now_iso()
        with self._connect() as conn:
            for key, value in dict(settings or {}).items():
                conn.execute(
                    """
                    INSERT INTO app_settings (key, value, updated_at, updated_by)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET
                        value = excluded.value,
                        updated_at = excluded.updated_at,
                        updated_by = excluded.updated_by
                    """,
                    (str(key), _json_dumps(value), now, updated_by),
                )
            conn.commit()

    # ── Data Project 管理 ──────────────────────────────────────────────────

    @staticmethod
    def _row_to_data_project(row: sqlite3.Row) -> Dict[str, Any]:
        return {key: (bool(row[key]) if key == "is_active" else row[key]) for key in row.keys()}

    def create_data_project(self, *, owner_user_id: str, name: str, description: str = "") -> Dict[str, Any]:
        project_id = uuid.uuid4().hex
        now = _now_iso()
        try:
            with self._connect() as conn:
                conn.execute(
                    """INSERT INTO data_projects
                    (project_id, owner_user_id, name, description, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)""",
                    (project_id, owner_user_id, name.strip(), description or "", now, now),
                )
                conn.commit()
        except sqlite3.IntegrityError as exc:
            raise ValueError("同名数据项目已存在") from exc
        project = self.get_data_project(project_id, owner_user_id=owner_user_id)
        assert project is not None
        return project

    def get_data_project(self, project_id: str, *, owner_user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            query = "SELECT * FROM data_projects WHERE project_id = ? AND is_active = 1"
            params: List[Any] = [project_id]
            if owner_user_id is not None:
                query += " AND owner_user_id = ?"
                params.append(owner_user_id)
            row = conn.execute(query, params).fetchone()
        return self._row_to_data_project(row) if row else None

    def list_data_projects(self, *, owner_user_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT * FROM data_projects WHERE owner_user_id = ? AND is_active = 1
                ORDER BY updated_at DESC LIMIT ?""", (owner_user_id, limit)
            ).fetchall()
        return [self._row_to_data_project(row) for row in rows]

    def count_active_projects_for_dataspace(self, dataspace_id: str, *, owner_user_id: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                """SELECT COUNT(*) AS count FROM data_projects
                WHERE dataspace_id = ? AND owner_user_id = ? AND source_kind = 'dataspace'
                  AND is_active = 1""",
                (dataspace_id, owner_user_id),
            ).fetchone()
        return int(row["count"] if row else 0)

    def update_data_project(self, project_id: str, *, owner_user_id: str, **kwargs: Any) -> bool:
        allowed = {"name", "description", "source_kind", "dataspace_id", "db_config_encrypted", "table_count"}
        updates = {key: value for key, value in kwargs.items() if key in allowed}
        if not updates:
            return False
        updates["updated_at"] = _now_iso()
        try:
            with self._connect() as conn:
                cursor = conn.execute(
                    f"UPDATE data_projects SET {', '.join(f'{key} = ?' for key in updates)} "
                    "WHERE project_id = ? AND owner_user_id = ? AND is_active = 1",
                    [*updates.values(), project_id, owner_user_id],
                )
                conn.commit()
                return bool(cursor.rowcount)
        except sqlite3.IntegrityError as exc:
            raise ValueError("同名数据项目已存在") from exc

    def archive_data_project(self, project_id: str, *, owner_user_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                """UPDATE data_projects SET is_active = 0, updated_at = ?
                WHERE project_id = ? AND owner_user_id = ? AND is_active = 1""",
                (_now_iso(), project_id, owner_user_id),
            )
            conn.commit()
            return bool(cursor.rowcount)

    def count_active_sessions_for_project(self, project_id: str, *, owner_user_id: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                """SELECT COUNT(*) AS count FROM sessions
                WHERE project_id = ? AND user_id = ? AND is_active = 1""",
                (project_id, owner_user_id),
            ).fetchone()
        return int(row["count"] if row else 0)

    def list_project_sessions(self, project_id: str, *, owner_user_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT * FROM sessions WHERE project_id = ? AND user_id = ? AND is_active = 1
                ORDER BY updated_at DESC LIMIT ?""", (project_id, owner_user_id, limit)
            ).fetchall()
        return [self._row_to_session(row) for row in rows]

    # ── 会话管理 ──────────────────────────────────────────────────────────

    def create_session(self, title: Optional[str] = None, user_id: Optional[str] = None, project_id: Optional[str] = None) -> str:
        session_id = str(uuid.uuid4())[:8]
        now = _now_iso()
        if title is None:
            title = f"新会话 {datetime.now().strftime('%m-%d %H:%M')}"

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sessions (session_id, title, created_at, updated_at, user_id, project_id)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (session_id, title, now, now, user_id, project_id),
            )
            conn.commit()

        logger.info("创建新会话: %s - %s", session_id, title)
        return session_id

    def get_session(self, session_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            if user_id is None:
                row = conn.execute(
                    "SELECT * FROM sessions WHERE session_id = ? AND is_active = 1",
                    (session_id,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM sessions WHERE session_id = ? AND user_id = ? AND is_active = 1",
                    (session_id, user_id),
                ).fetchone()
        if row is None:
            return None
        return self._row_to_session(row)

    def list_sessions(self, limit: int = 50, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            if user_id is None:
                rows = conn.execute(
                    """
                    SELECT * FROM sessions
                    WHERE is_active = 1
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM sessions
                    WHERE is_active = 1 AND user_id = ?
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    (user_id, limit),
                ).fetchall()
        return [self._row_to_session(row) for row in rows]

    def update_session(self, session_id: str, user_id: Optional[str] = None, **kwargs: Any) -> bool:
        allowed_fields = [
            "title", "file_path", "context_summary", "metadata", "user_id",
            "session_mode", "db_config", "project_id",
        ]
        updates: Dict[str, Any] = {}
        for key, value in kwargs.items():
            if key in allowed_fields:
                if key == "metadata" and isinstance(value, dict):
                    value = _json_dumps(value)
                elif key == "db_config" and isinstance(value, dict):
                    value = _json_dumps(value)
                updates[key] = value

        if not updates:
            return False

        updates["updated_at"] = _now_iso()
        set_clause = ", ".join(f"{key} = ?" for key in updates.keys())
        values = list(updates.values())
        if user_id is None:
            query = f"UPDATE sessions SET {set_clause} WHERE session_id = ? AND is_active = 1"
            values.append(session_id)
        else:
            query = (
                f"UPDATE sessions SET {set_clause} "
                "WHERE session_id = ? AND user_id = ? AND is_active = 1"
            )
            values.extend([session_id, user_id])

        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(query, values)
            affected = cursor.rowcount
            conn.commit()
        return bool(affected)

    def delete_session(self, session_id: str, user_id: Optional[str] = None) -> bool:
        with self._connect() as conn:
            cursor = conn.cursor()
            if user_id is None:
                cursor.execute(
                    """
                    UPDATE sessions
                    SET is_active = 0, updated_at = ?
                    WHERE session_id = ? AND is_active = 1
                    """,
                    (_now_iso(), session_id),
                )
            else:
                cursor.execute(
                    """
                    UPDATE sessions
                    SET is_active = 0, updated_at = ?
                    WHERE session_id = ? AND user_id = ? AND is_active = 1
                    """,
                    (_now_iso(), session_id, user_id),
                )
            affected = cursor.rowcount
            conn.commit()

        logger.info("删除会话: %s", session_id)
        return bool(affected)

    # ── 消息管理 ──────────────────────────────────────────────────────────

    def add_message(
        self,
        role: str,
        content: str,
        timestamp: str,
        intent: Optional[str] = None,
        session_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> int:
        if session_id is None:
            session_id = self._get_or_create_default_session()

        metadata_str = _json_dumps(metadata) if metadata else None
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO chat_messages
                (session_id, role, content, timestamp, intent, metadata)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (session_id, role, content, timestamp, intent, metadata_str),
            )
            message_id = int(cursor.lastrowid)
            cursor.execute(
                """
                UPDATE sessions
                SET updated_at = ?
                WHERE session_id = ?
                """,
                (_now_iso(), session_id),
            )
            conn.commit()
        return message_id

    def deliver_collaboration(self, session_id, user_id, turn_id, question, response, blocks):
        """Recoverable message projection: retry delivery without repeating work."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM sessions WHERE session_id=? AND user_id=? AND is_active=1",
                            (session_id,user_id)).fetchone() is None:
                raise ValueError("会话不存在")
            for role,content in (("user",question),("assistant",response)):
                if conn.execute("SELECT 1 FROM chat_messages WHERE session_id=? AND role=? "
                    "AND json_extract(metadata,'$.collaboration_turn_id')=?",(session_id,role,turn_id)).fetchone():
                    continue
                metadata={"collaboration_version":1,"collaboration_turn_id":turn_id}
                if role=="assistant":
                    metadata["response_blocks"]=blocks
                conn.execute("INSERT INTO chat_messages(session_id,role,content,timestamp,metadata) VALUES(?,?,?,?,?)",
                             (session_id,role,content,_now_iso(),_json_dumps(metadata)))
            conn.execute("UPDATE sessions SET updated_at=? WHERE session_id=?",(_now_iso(),session_id))
            conn.commit()

    def get_messages(self, session_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, session_id, role, content, timestamp, intent, metadata
                FROM chat_messages
                WHERE session_id = ?
                ORDER BY id ASC
                LIMIT ?
                """,
                (session_id, limit),
            ).fetchall()
        messages: List[Dict[str, Any]] = []
        for row in rows:
            messages.append(
                {
                    "id": row["id"],
                    "session_id": row["session_id"],
                    "role": row["role"],
                    "content": row["content"],
                    "timestamp": row["timestamp"],
                    "intent": row["intent"],
                    "metadata": _json_loads(row["metadata"], None),
                }
            )
        return messages

    def get_all_messages(self, session_id: Optional[str] = None) -> List[Dict[str, Any]]:
        if session_id is None:
            session_id = self._get_or_create_default_session()
        return self.get_messages(session_id)

    def clear_session_messages(self, session_id: str, user_id: Optional[str] = None) -> bool:
        if user_id is not None and self.get_session(session_id, user_id=user_id) is None:
            return False

        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "DELETE FROM chat_messages WHERE session_id = ?",
                (session_id,),
            )
            cursor.execute(
                """
                UPDATE sessions
                SET updated_at = ?, context_summary = NULL
                WHERE session_id = ?
                """,
                (_now_iso(), session_id),
            )
            conn.commit()
        logger.info("清空会话消息: %s", session_id)
        return True

    def clear_all_messages(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM chat_messages")
            conn.commit()

    def get_message_count(self, session_id: Optional[str] = None, user_id: Optional[str] = None) -> int:
        with self._connect() as conn:
            if session_id:
                if user_id is not None and self.get_session(session_id, user_id=user_id) is None:
                    return 0
                row = conn.execute(
                    "SELECT COUNT(*) AS count FROM chat_messages WHERE session_id = ?",
                    (session_id,),
                ).fetchone()
            elif user_id is not None:
                row = conn.execute(
                    """
                    SELECT COUNT(*) AS count
                    FROM chat_messages
                    WHERE session_id IN (
                        SELECT session_id FROM sessions WHERE user_id = ? AND is_active = 1
                    )
                    """,
                    (user_id,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) AS count FROM chat_messages"
                ).fetchone()
        return int((row["count"] if row else 0) or 0)

    def get_recent_messages(self, session_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT role, content, intent
                FROM chat_messages
                WHERE session_id = ? AND role IN ('user', 'assistant')
                ORDER BY id DESC
                LIMIT ?
                """,
                (session_id, limit),
            ).fetchall()
        messages: List[Dict[str, Any]] = []
        for row in reversed(rows):
            messages.append(
                {
                    "role": row["role"],
                    "content": row["content"],
                    "intent": row["intent"],
                }
            )
        return messages

    def update_context_summary(self, session_id: str, summary: str, user_id: Optional[str] = None) -> bool:
        return self.update_session(session_id, user_id=user_id, context_summary=summary)

    def get_context_summary(self, session_id: str, user_id: Optional[str] = None) -> Optional[str]:
        session = self.get_session(session_id, user_id=user_id)
        if session:
            return session.get("context_summary")
        return None

    def _get_or_create_default_session(self, user_id: Optional[str] = None) -> str:
        with self._connect() as conn:
            session_id = self._get_or_create_default_session_internal(conn.cursor(), user_id=user_id)
            conn.commit()
        return session_id

    def migrate_from_old_format(self) -> None:
        with self._connect() as conn:
            self._migrate_orphan_messages(conn.cursor())
            conn.commit()

    # ── 知识库文档管理 ────────────────────────────────────────────────────

    def create_kb_document(
        self,
        *,
        doc_id: Optional[str] = None,
        filename: str,
        display_name: Optional[str] = None,
        collection_type: str = "enterprise",
        category: Optional[str] = None,
        tags: Optional[Iterable[str]] = None,
        status: str = "processing",
        chunk_count: int = 0,
        uploaded_by: Optional[str] = None,
        error_message: Optional[str] = None,
        size_bytes: Optional[int] = None,
        stored_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        doc_id = doc_id or str(uuid.uuid4())
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO kb_documents (
                    id, filename, display_name, collection_type, category, tags, status,
                    chunk_count, uploaded_by, created_at, updated_at, error_message, size_bytes, stored_path
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    doc_id,
                    filename,
                    display_name or filename,
                    collection_type,
                    category,
                    _json_dumps(list(tags or [])),
                    status,
                    int(chunk_count or 0),
                    uploaded_by,
                    now,
                    now,
                    error_message,
                    size_bytes,
                    stored_path,
                ),
            )
            conn.commit()
        return self.get_kb_document(doc_id)  # type: ignore[return-value]

    def get_kb_document(self, doc_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM kb_documents WHERE id = ?",
                (doc_id,),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_kb_document(row)

    def get_kb_document_by_filename(
        self,
        filename: str,
        *,
        collection_type: str = "enterprise",
        uploaded_by: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            if uploaded_by is None:
                row = conn.execute(
                    """
                    SELECT * FROM kb_documents
                    WHERE filename = ? AND collection_type = ? AND uploaded_by IS NULL
                    ORDER BY updated_at DESC
                    LIMIT 1
                    """,
                    (filename, collection_type),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT * FROM kb_documents
                    WHERE filename = ? AND collection_type = ? AND uploaded_by = ?
                    ORDER BY updated_at DESC
                    LIMIT 1
                    """,
                    (filename, collection_type, uploaded_by),
                ).fetchone()
        if row is None:
            return None
        return self._row_to_kb_document(row)

    def update_kb_document(self, doc_id: str, **kwargs: Any) -> bool:
        allowed_fields = {
            "filename",
            "display_name",
            "collection_type",
            "category",
            "tags",
            "status",
            "chunk_count",
            "uploaded_by",
            "error_message",
            "size_bytes",
            "stored_path",
        }
        updates: Dict[str, Any] = {}
        for key, value in kwargs.items():
            if key not in allowed_fields:
                continue
            if key == "tags" and value is not None:
                value = _json_dumps(list(value))
            updates[key] = value
        if not updates:
            return False
        updates["updated_at"] = _now_iso()
        set_clause = ", ".join(f"{key} = ?" for key in updates.keys())
        values = list(updates.values()) + [doc_id]
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                f"UPDATE kb_documents SET {set_clause} WHERE id = ?",
                values,
            )
            affected = cursor.rowcount
            conn.commit()
        return bool(affected)

    def delete_kb_document(self, doc_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM kb_documents WHERE id = ?", (doc_id,))
            affected = cursor.rowcount
            conn.commit()
        return bool(affected)

    def list_kb_documents(
        self,
        *,
        search: str = "",
        offset: int = 0,
        limit: int = 20,
        category: Optional[str] = None,
        tag: Optional[str] = None,
        status: Optional[str] = None,
        collection_type: Optional[str] = None,
        viewer_user_id: Optional[str] = None,
        include_all: bool = False,
    ) -> Dict[str, Any]:
        conditions: List[str] = ["1 = 1"]
        params: List[Any] = []

        if collection_type:
            conditions.append("collection_type = ?")
            params.append(collection_type)

        if status:
            conditions.append("status = ?")
            params.append(status)

        if category:
            conditions.append("category = ?")
            params.append(category)

        if viewer_user_id and not include_all:
            conditions.append("(collection_type = 'system' OR uploaded_by = ?)")
            params.append(viewer_user_id)

        query = f"""
            SELECT * FROM kb_documents
            WHERE {' AND '.join(conditions)}
            ORDER BY updated_at DESC
        """
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()

        documents = [self._row_to_kb_document(row) for row in rows]
        normalized_search = search.strip().lower()
        if normalized_search:
            documents = [
                doc
                for doc in documents
                if normalized_search in doc["filename"].lower()
                or normalized_search in doc["display_name"].lower()
            ]
        if tag:
            documents = [
                doc for doc in documents
                if tag in (doc.get("tags") or [])
            ]

        safe_offset = max(0, offset)
        safe_limit = max(1, min(limit, 100))
        sliced = documents[safe_offset:safe_offset + safe_limit]
        return {
            "documents": sliced,
            "total_documents": len(documents),
            "offset": safe_offset,
            "limit": safe_limit,
            "has_more": safe_offset + safe_limit < len(documents),
            "total_chunks": sum(int(doc.get("chunk_count") or 0) for doc in documents),
        }

    def get_kb_categories(
        self,
        *,
        viewer_user_id: Optional[str] = None,
        include_all: bool = False,
    ) -> List[str]:
        listing = self.list_kb_documents(
            search="",
            offset=0,
            limit=10000,
            viewer_user_id=viewer_user_id,
            include_all=include_all,
        )
        categories = {
            str(doc["category"]).strip()
            for doc in listing["documents"]
            if doc.get("category")
        }
        return sorted(categories)
