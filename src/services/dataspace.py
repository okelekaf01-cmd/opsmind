"""DataSpace —— 物理隔离边界，绑定一个数据库实例。

PRD 关键定位：
  - DataSpace 在 `OpsMindCore.Session` 之上：多个 Session 可共享同一个 DataSpace
    （PRD 129 行 / 264 行 / 270 行）
  - DataSpace 与 DuckDB 文件**一对一**：`data/dataspaces/{space_id}.duckdb`（PRD 219 行）
  - 跨 DataSpace 默认不互通；混合分析限定在同一 DataSpace 内（PRD 271 行）

存储布局：
  - 元数据：`data/dataspaces/_registry.sqlite3` 单表 `dataspaces`
  - 数据库文件：`data/dataspaces/{space_id}.duckdb`（由 `DatasetIngestor` 生成）
  - 导入报告：`data/dataspaces/{space_id}.import_report.json`

约束：
  - 本模块**不假设具体数据集**——DataSpace 是通用容器，CloudWork / 电商 / 金融
    任何数据集都通过同一接口创建。
  - 不读/不引用任何 DATA_DICTIONARY 类资源。`DatasetIngestor` 自带的守卫已足够。
  - 周期 1 末：模块独立可用，方法已实现。后续 `OpsMindCore` 接入留给下一周期，
    避免本次改动扩散到 main_workflow.py。
"""
from __future__ import annotations

import logging
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# 数据结构
# ─────────────────────────────────────────────────────────────────────────────


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class DataSpace:
    id: str
    name: str
    description: str = ""
    db_path: str = ""
    db_dialect: str = "duckdb"  # 为后续切 PG 留位
    owner_user_id: Optional[str] = None
    created_at: str = field(default_factory=_now_iso)
    last_active_at: str = field(default_factory=_now_iso)
    ingest_report_path: Optional[str] = None  # 周期 2 知识库构建会读这个文件

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ─────────────────────────────────────────────────────────────────────────────
# Registry（SQLite 元数据）
# ─────────────────────────────────────────────────────────────────────────────


_DEFAULT_ROOT = Path("data/dataspaces")
_REGISTRY_FILENAME = "_registry.sqlite3"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS dataspaces (
    id                  TEXT PRIMARY KEY,
    name                TEXT NOT NULL,
    description         TEXT NOT NULL DEFAULT '',
    db_path             TEXT NOT NULL,
    db_dialect          TEXT NOT NULL DEFAULT 'duckdb',
    owner_user_id       TEXT,
    created_at          TEXT NOT NULL,
    last_active_at      TEXT NOT NULL,
    ingest_report_path  TEXT
);
CREATE INDEX IF NOT EXISTS idx_dataspaces_owner ON dataspaces(owner_user_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_dataspaces_owner_name
    ON dataspaces(IFNULL(owner_user_id, ''), name);
"""


class DataSpaceRegistry:
    """SQLite 持久化的 DataSpace 注册表。线程安全。

    典型用法：
        reg = DataSpaceRegistry()  # 默认 data/dataspaces/_registry.sqlite3
        space = reg.create(name="cloudwork-trial", description="赛题验证场景")
        # space.db_path 即 DuckDB 落盘路径，传给 DatasetIngestor
        reg.attach_ingest_report(space.id, "/path/to/import_report.json")
    """

    def __init__(self, root: Optional[Path | str] = None) -> None:
        self.root = Path(root) if root else _DEFAULT_ROOT
        self.root.mkdir(parents=True, exist_ok=True)
        self.registry_path = self.root / _REGISTRY_FILENAME
        self._lock = threading.Lock()
        self._init_schema()

    # ── 内部 ────────────────────────────────────────────────────────────────

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.registry_path), isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._conn() as conn:
            conn.executescript(_SCHEMA)

    @staticmethod
    def _row_to_dataspace(row: sqlite3.Row) -> DataSpace:
        return DataSpace(
            id=row["id"],
            name=row["name"],
            description=row["description"] or "",
            db_path=row["db_path"],
            db_dialect=row["db_dialect"] or "duckdb",
            owner_user_id=row["owner_user_id"],
            created_at=row["created_at"],
            last_active_at=row["last_active_at"],
            ingest_report_path=row["ingest_report_path"],
        )

    def _resolve_db_path(self, space_id: str) -> str:
        return str((self.root / f"{space_id}.duckdb").resolve())

    # ── 写入 ────────────────────────────────────────────────────────────────

    def create(
        self,
        *,
        name: str,
        description: str = "",
        owner_user_id: Optional[str] = None,
        db_dialect: str = "duckdb",
        db_path: Optional[str] = None,
    ) -> DataSpace:
        """创建新的 DataSpace 并持久化元数据。

        - `db_path` 默认 `data/dataspaces/{space_id}.duckdb`；可显式指定以兼容外部 DB。
        - 同一 owner 下 name 唯一（owner_user_id NULL 视作"全局空间"，name 仍唯一）。
        """
        if not name or not name.strip():
            raise ValueError("DataSpace name 不能为空")
        space_id = uuid.uuid4().hex
        resolved_db = db_path or self._resolve_db_path(space_id)
        now = _now_iso()
        space = DataSpace(
            id=space_id,
            name=name.strip(),
            description=description or "",
            db_path=resolved_db,
            db_dialect=db_dialect,
            owner_user_id=owner_user_id,
            created_at=now,
            last_active_at=now,
            ingest_report_path=None,
        )
        with self._lock, self._conn() as conn:
            try:
                conn.execute(
                    "INSERT INTO dataspaces "
                    "(id, name, description, db_path, db_dialect, owner_user_id, "
                    " created_at, last_active_at, ingest_report_path) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        space.id, space.name, space.description, space.db_path,
                        space.db_dialect, space.owner_user_id, space.created_at,
                        space.last_active_at, space.ingest_report_path,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(
                    f"DataSpace name 冲突 (owner={owner_user_id!r}, name={name!r}): {exc}"
                ) from exc
        logger.info("[DataSpace] created id=%s name=%s db=%s", space.id, space.name, space.db_path)
        return space

    def touch(self, space_id: str) -> None:
        """更新 last_active_at 为当前时间。"""
        with self._lock, self._conn() as conn:
            conn.execute(
                "UPDATE dataspaces SET last_active_at = ? WHERE id = ?",
                (_now_iso(), space_id),
            )

    def attach_ingest_report(self, space_id: str, report_path: str) -> None:
        """绑定导入报告路径。供周期 2 知识库构建查找。"""
        with self._lock, self._conn() as conn:
            cur = conn.execute(
                "UPDATE dataspaces SET ingest_report_path = ?, last_active_at = ? WHERE id = ?",
                (str(report_path), _now_iso(), space_id),
            )
            if cur.rowcount == 0:
                raise KeyError(f"DataSpace not found: {space_id}")

    def update(
        self,
        space_id: str,
        *,
        name: Optional[str] = None,
        description: Optional[str] = None,
    ) -> DataSpace:
        """轻量字段更新；db_path / dialect / owner 不在此处可改（涉及数据搬迁）。"""
        if name is None and description is None:
            existing = self.get(space_id)
            if existing is None:
                raise KeyError(f"DataSpace not found: {space_id}")
            return existing
        sets: List[str] = []
        params: List[Any] = []
        if name is not None:
            sets.append("name = ?")
            params.append(name.strip())
        if description is not None:
            sets.append("description = ?")
            params.append(description)
        sets.append("last_active_at = ?")
        params.append(_now_iso())
        params.append(space_id)
        with self._lock, self._conn() as conn:
            cur = conn.execute(
                f"UPDATE dataspaces SET {', '.join(sets)} WHERE id = ?",
                params,
            )
            if cur.rowcount == 0:
                raise KeyError(f"DataSpace not found: {space_id}")
        result = self.get(space_id)
        assert result is not None  # 上面已校验存在
        return result

    def delete(self, space_id: str, *, drop_db_file: bool = False) -> bool:
        """删除元数据；可选连同 DuckDB 物理文件一并清掉。"""
        space = self.get(space_id)
        if space is None:
            return False
        with self._lock, self._conn() as conn:
            conn.execute("DELETE FROM dataspaces WHERE id = ?", (space_id,))
        if drop_db_file and space.db_path:
            try:
                p = Path(space.db_path)
                if p.exists() and p.is_file():
                    p.unlink()
                    logger.info("[DataSpace] dropped db file %s", p)
            except Exception as exc:  # noqa: BLE001
                logger.warning("[DataSpace] failed to drop db file %s: %s", space.db_path, exc)
        return True

    # ── 查询 ────────────────────────────────────────────────────────────────

    def get(self, space_id: str) -> Optional[DataSpace]:
        with self._lock, self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM dataspaces WHERE id = ?", (space_id,),
            ).fetchone()
        return self._row_to_dataspace(row) if row else None

    def get_by_name(self, name: str, owner_user_id: Optional[str] = None) -> Optional[DataSpace]:
        with self._lock, self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM dataspaces "
                "WHERE name = ? AND IFNULL(owner_user_id, '') = IFNULL(?, '')",
                (name.strip(), owner_user_id),
            ).fetchone()
        return self._row_to_dataspace(row) if row else None

    def list(self, owner_user_id: Optional[str] = None) -> List[DataSpace]:
        """列出某 owner 名下所有空间；owner_user_id=None 表示全局空间。
        如需"全部用户的全部空间"，传 list_all=True 至 list_all() 方法。"""
        with self._lock, self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM dataspaces "
                "WHERE IFNULL(owner_user_id, '') = IFNULL(?, '') "
                "ORDER BY last_active_at DESC",
                (owner_user_id,),
            ).fetchall()
        return [self._row_to_dataspace(r) for r in rows]

    def list_all(self) -> List[DataSpace]:
        with self._lock, self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM dataspaces ORDER BY last_active_at DESC",
            ).fetchall()
        return [self._row_to_dataspace(r) for r in rows]
