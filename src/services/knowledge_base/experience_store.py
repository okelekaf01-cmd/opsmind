"""查询经验库 ExperienceStore —— 周期 4 落地实现。

职责：
  - 沉淀已成功的 (自然语言 query → SQL → 涉及表 + JOIN 路径) 经验
  - 记录每次成功分析的 SQL、踩过的坑（pitfalls）、规避方案
  - 用 (scenario, natural_query 归一化指纹) 去重，防止同一问题污染 few-shot 召回
  - 给周期 5 的"用户负反馈降权"留 hook：status="auto_verified" → demoted

实现：
  - 持久化：SQLite 单表 `experience_cases`，复用 `data/dataspaces/{space_id}.kb.sqlite3`
    与 SemanticStore / QualityProfile 同库（不再多文件分散）
  - 向量检索：Chroma PersistentClient，collection `kb_cases_{space_id}`，
    DefaultEmbeddingFunction（本地 ONNX，无外网依赖）
  - 自动入库防洪：`upsert(case, ttl_hours=12)` 在同 (scenario, fingerprint)
    且 12h 内有记录时跳过

约束（PRD 反过拟合 + 周期 4 用户决策）：
  - 不假设具体数据集 / 表名 / 业务域
  - 不读 DATA_DICTIONARY 类资源
  - 默认 status="auto_verified" 而非 "verified"——给周期 5 用户负反馈降权留位
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Status 常量
# ─────────────────────────────────────────────────────────────────────────────


CaseStatus = str  # "verified" | "auto_verified" | "failed" | "pending_review" | "demoted"

STATUS_AUTO_VERIFIED = "auto_verified"
STATUS_VERIFIED = "verified"
STATUS_FAILED = "failed"
STATUS_PENDING = "pending_review"
STATUS_DEMOTED = "demoted"


@dataclass
class ExperienceCase:
    case_id: str
    scenario: str                     # 如 "付费用户留存分析" / "data_query"
    natural_query: str
    sql: str
    tables_used: List[str] = field(default_factory=list)
    join_path: List[Dict[str, Any]] = field(default_factory=list)
    status: CaseStatus = STATUS_AUTO_VERIFIED
    pitfalls_observed: List[str] = field(default_factory=list)
    created_at: str = ""
    notes: str = ""


# ─────────────────────────────────────────────────────────────────────────────
# 存储常量
# ─────────────────────────────────────────────────────────────────────────────


_DEFAULT_KB_ROOT = Path("data/dataspaces")
_DEFAULT_DEDUP_TTL_HOURS = 12.0

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS experience_cases (
    case_id                     TEXT PRIMARY KEY,
    scenario                    TEXT NOT NULL,
    natural_query               TEXT NOT NULL,
    natural_query_fingerprint   TEXT NOT NULL,
    sql                         TEXT NOT NULL,
    tables_used                 TEXT NOT NULL DEFAULT '[]',
    join_path                   TEXT NOT NULL DEFAULT '[]',
    status                      TEXT NOT NULL DEFAULT 'auto_verified',
    pitfalls_observed           TEXT NOT NULL DEFAULT '[]',
    notes                       TEXT NOT NULL DEFAULT '',
    created_at                  TEXT NOT NULL,
    updated_at                  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ec_scenario ON experience_cases(scenario);
CREATE INDEX IF NOT EXISTS idx_ec_fingerprint ON experience_cases(natural_query_fingerprint);
CREATE INDEX IF NOT EXISTS idx_ec_status ON experience_cases(status);
CREATE INDEX IF NOT EXISTS idx_ec_updated ON experience_cases(updated_at DESC);
"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now().isoformat(timespec="seconds")


# ─────────────────────────────────────────────────────────────────────────────
# 指纹归一化（去重 key）
# ─────────────────────────────────────────────────────────────────────────────


_PUNCT_RE = re.compile(r"[\s　，。、；：！？,\.;:!\?\(\)\[\]\{\}<>\"'`~@#\$%\^&\*\-_=\+\|\\/]+")


def normalize_query_fingerprint(query: str) -> str:
    """对 natural_query 做归一化，输出 md5。

    规则（基于通用文本清理）：
      - lower
      - 中英文标点 + 空白全部压缩为单空格
      - 首尾 strip
      - md5 截断 16 位
    """
    if not query:
        return ""
    text = query.strip().lower()
    text = _PUNCT_RE.sub(" ", text).strip()
    if not text:
        return ""
    return hashlib.md5(text.encode("utf-8")).hexdigest()[:16]


# ─────────────────────────────────────────────────────────────────────────────
# ExperienceStore
# ─────────────────────────────────────────────────────────────────────────────


class ExperienceStore:
    """查询经验存储 + 检索。每个 DataSpace 一份独立 SQLite + Chroma 命名空间。

    线程安全：SQLite 写入 + Chroma collection 写入均加锁。
    """

    _CHROMA_COLLECTION_PREFIX = "kb_cases_"

    def __init__(
        self,
        space_id: str,
        *,
        kb_root: Optional[Path | str] = None,
        chroma_persist_path: Optional[str | Path] = None,
        enable_vector: bool = True,
        dedup_ttl_hours: float = _DEFAULT_DEDUP_TTL_HOURS,
    ) -> None:
        if not space_id or not str(space_id).strip():
            raise ValueError("ExperienceStore 需要 space_id")
        self.space_id = str(space_id).strip()

        root = Path(kb_root) if kb_root else _DEFAULT_KB_ROOT
        root.mkdir(parents=True, exist_ok=True)
        self.kb_root = root
        # 与 SemanticStore / QualityProfile 同库（PRD 周期 2 已确立）
        self.sqlite_path = root / f"{self.space_id}.kb.sqlite3"
        self.chroma_persist_path = (
            str(Path(chroma_persist_path)) if chroma_persist_path
            else str((root / f"{self.space_id}.kb_chroma").resolve())
        )
        self._enable_vector = enable_vector
        self._dedup_ttl = timedelta(hours=max(0.0, float(dedup_ttl_hours)))
        self._lock = threading.Lock()
        self._chroma_collection: Any = None
        self._init_schema()

    # ── 内部：连接 ──────────────────────────────────────────────────────────

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        c = sqlite3.connect(str(self.sqlite_path), isolation_level=None)
        c.row_factory = sqlite3.Row
        try:
            yield c
        finally:
            c.close()

    def _init_schema(self) -> None:
        with self._lock, self._conn() as c:
            c.executescript(_SCHEMA_SQL)

    # ── 内部：Chroma lazy ───────────────────────────────────────────────────

    def _get_chroma(self) -> Any:
        if self._chroma_collection is not None:
            return self._chroma_collection
        if not self._enable_vector:
            self._chroma_collection = False
            return False
        try:
            import chromadb
            from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

            Path(self.chroma_persist_path).mkdir(parents=True, exist_ok=True)
            client = chromadb.PersistentClient(path=self.chroma_persist_path)
            ef = DefaultEmbeddingFunction()
            name = f"{self._CHROMA_COLLECTION_PREFIX}{self.space_id}"
            try:
                self._chroma_collection = client.get_collection(
                    name=name, embedding_function=ef,
                )
            except Exception:
                self._chroma_collection = client.create_collection(
                    name=name,
                    embedding_function=ef,
                    metadata={"hnsw:space": "cosine"},
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "[ExperienceStore:%s] Chroma init failed (%s) — fallback to keyword",
                self.space_id, exc,
            )
            self._chroma_collection = False
        return self._chroma_collection

    # ── 写入 ────────────────────────────────────────────────────────────────

    def upsert(
        self,
        case: ExperienceCase,
        *,
        respect_dedup_ttl: bool = True,
    ) -> Dict[str, Any]:
        """写入一条经验案例。

        Args:
          respect_dedup_ttl: True 时若同 (scenario, fingerprint) 在 ttl 内已存在
                             则跳过本次写入（仅刷新 updated_at）

        Returns:
          {"action": "inserted" | "updated" | "deduplicated", "case_id": ...}
        """
        if not case or not case.case_id or not case.natural_query or not case.sql:
            raise ValueError("ExperienceCase 需要 case_id / natural_query / sql")
        if not case.scenario:
            case.scenario = "general"
        fp = normalize_query_fingerprint(case.natural_query)
        if not fp:
            raise ValueError("natural_query 归一化后为空，无法去重")

        now = _now()
        now_iso = now.isoformat(timespec="seconds")

        with self._lock, self._conn() as c:
            # dedup 检查
            row = c.execute(
                "SELECT case_id, updated_at FROM experience_cases "
                "WHERE scenario = ? AND natural_query_fingerprint = ? "
                "ORDER BY updated_at DESC LIMIT 1",
                (case.scenario, fp),
            ).fetchone()
            if row and respect_dedup_ttl:
                try:
                    last_updated = datetime.fromisoformat(row["updated_at"])
                    if last_updated.tzinfo is None:
                        last_updated = last_updated.replace(tzinfo=timezone.utc)
                except Exception:  # noqa: BLE001
                    last_updated = None
                if last_updated and (now - last_updated) < self._dedup_ttl:
                    # 仅刷新 updated_at，避免堆积同问题副本
                    c.execute(
                        "UPDATE experience_cases SET updated_at = ? WHERE case_id = ?",
                        (now_iso, row["case_id"]),
                    )
                    return {
                        "action": "deduplicated",
                        "case_id": row["case_id"],
                        "skipped_reason": (
                            f"同 fingerprint 在 {self._dedup_ttl.total_seconds()/3600:.1f}h "
                            "内已记录，已刷新 updated_at"
                        ),
                    }

            # insert / replace
            c.execute(
                "INSERT OR REPLACE INTO experience_cases "
                "(case_id, scenario, natural_query, natural_query_fingerprint, sql, "
                " tables_used, join_path, status, pitfalls_observed, notes, "
                " created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    case.case_id,
                    case.scenario,
                    case.natural_query,
                    fp,
                    case.sql,
                    json.dumps(case.tables_used or [], ensure_ascii=False),
                    json.dumps(case.join_path or [], ensure_ascii=False, default=str),
                    case.status or STATUS_AUTO_VERIFIED,
                    json.dumps(case.pitfalls_observed or [], ensure_ascii=False),
                    case.notes or "",
                    case.created_at or now_iso,
                    now_iso,
                ),
            )
            action = "updated" if row else "inserted"

        # Chroma 同步（失败不影响 SQLite 落盘）
        coll = self._get_chroma()
        if coll and coll is not False:
            try:
                coll.upsert(
                    ids=[case.case_id],
                    documents=[self._case_summary_text(case)],
                    metadatas=[{
                        "case_id": case.case_id,
                        "scenario": case.scenario,
                        "status": case.status or STATUS_AUTO_VERIFIED,
                        "fingerprint": fp,
                        "tables_used": ",".join(case.tables_used[:10]) if case.tables_used else "",
                    }],
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "[ExperienceStore:%s] chroma upsert %s failed: %s",
                    self.space_id, case.case_id, exc,
                )

        return {"action": action, "case_id": case.case_id}

    def mark_status(
        self,
        case_id: str,
        status: CaseStatus,
        *,
        notes: str = "",
    ) -> bool:
        """更新某 case 的 status。周期 5 的负反馈降权调用此方法标 demoted。"""
        if not case_id or not status:
            return False
        now_iso = _now_iso()
        with self._lock, self._conn() as c:
            cur = c.execute(
                "UPDATE experience_cases SET status = ?, updated_at = ?, "
                "notes = CASE WHEN ? = '' THEN notes ELSE ? END "
                "WHERE case_id = ?",
                (status, now_iso, notes, notes, case_id),
            )
            updated = cur.rowcount > 0

        # Chroma metadata 同步
        if updated:
            coll = self._get_chroma()
            if coll and coll is not False:
                try:
                    coll.update(
                        ids=[case_id],
                        metadatas=[{"status": status}],
                    )
                except Exception:  # noqa: BLE001
                    pass
        return updated

    # ── 检索 ────────────────────────────────────────────────────────────────

    def get(self, case_id: str) -> Optional[ExperienceCase]:
        with self._lock, self._conn() as c:
            row = c.execute(
                "SELECT * FROM experience_cases WHERE case_id = ?", (case_id,),
            ).fetchone()
        return self._row_to_case(row) if row else None

    def search(
        self,
        query: str,
        top_k: int = 5,
        *,
        include_demoted: bool = False,
    ) -> List[ExperienceCase]:
        """自然语言语义检索。优先 Chroma；不可用时降级关键词。

        默认排除 status="demoted" 的 case，避免负反馈过的经验再被召回。
        """
        if not query or not query.strip():
            return []
        top_k = max(1, int(top_k))

        coll = self._get_chroma()
        if coll and coll is not False:
            try:
                # 多取一些再二次过滤（status 在 SQLite 里 source-of-truth）
                res = coll.query(query_texts=[query], n_results=min(top_k * 3, 30))
                ids = (res.get("ids") or [[]])[0]
                out: List[ExperienceCase] = []
                for cid in ids:
                    case = self.get(cid)
                    if not case:
                        continue
                    if case.status == STATUS_DEMOTED and not include_demoted:
                        continue
                    out.append(case)
                    if len(out) >= top_k:
                        break
                if out:
                    return out
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "[ExperienceStore:%s] chroma query failed (%s) — fallback keyword",
                    self.space_id, exc,
                )
        return self._keyword_search(query, top_k, include_demoted=include_demoted)

    def list_by_scenario(
        self,
        scenario: str,
        *,
        include_demoted: bool = False,
        limit: int = 50,
    ) -> List[ExperienceCase]:
        clauses = ["scenario = ?"]
        params: List[Any] = [scenario]
        if not include_demoted:
            clauses.append("status != ?")
            params.append(STATUS_DEMOTED)
        params.append(int(limit))
        with self._lock, self._conn() as c:
            rows = c.execute(
                "SELECT * FROM experience_cases "
                f"WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC LIMIT ?",
                params,
            ).fetchall()
        return [self._row_to_case(r) for r in rows]

    def list_all(self, limit: int = 200) -> List[ExperienceCase]:
        with self._lock, self._conn() as c:
            rows = c.execute(
                "SELECT * FROM experience_cases ORDER BY updated_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [self._row_to_case(r) for r in rows]

    def _keyword_search(
        self,
        query: str,
        top_k: int,
        *,
        include_demoted: bool,
    ) -> List[ExperienceCase]:
        q = query.lower().strip()
        if not q:
            return []
        scored: List[tuple[int, ExperienceCase]] = []
        for case in self.list_all(limit=500):
            if case.status == STATUS_DEMOTED and not include_demoted:
                continue
            score = 0
            if q in (case.natural_query or "").lower():
                score += 5
            if q in (case.scenario or "").lower():
                score += 3
            if q in (case.sql or "").lower():
                score += 2
            for tbl in case.tables_used:
                if q in tbl.lower():
                    score += 1
            if score > 0:
                scored.append((score, case))
        scored.sort(key=lambda x: -x[0])
        return [c for _, c in scored[:top_k]]

    # ── 辅助 ────────────────────────────────────────────────────────────────

    @staticmethod
    def _row_to_case(row: sqlite3.Row) -> ExperienceCase:
        return ExperienceCase(
            case_id=row["case_id"],
            scenario=row["scenario"] or "general",
            natural_query=row["natural_query"] or "",
            sql=row["sql"] or "",
            tables_used=json.loads(row["tables_used"] or "[]"),
            join_path=json.loads(row["join_path"] or "[]"),
            status=row["status"] or STATUS_AUTO_VERIFIED,
            pitfalls_observed=json.loads(row["pitfalls_observed"] or "[]"),
            created_at=row["created_at"] or "",
            notes=row["notes"] or "",
        )

    @staticmethod
    def _case_summary_text(case: ExperienceCase) -> str:
        """生成喂给向量索引的摘要文本。"""
        tables = ", ".join(case.tables_used[:8]) if case.tables_used else "无"
        return (
            f"场景: {case.scenario} | 查询: {case.natural_query} | "
            f"涉及表: {tables} | 状态: {case.status}"
        )

    # ── 工厂便利方法 ────────────────────────────────────────────────────────

    @staticmethod
    def make_case_id() -> str:
        return uuid.uuid4().hex


__all__ = [
    "ExperienceCase",
    "ExperienceStore",
    "STATUS_AUTO_VERIFIED",
    "STATUS_VERIFIED",
    "STATUS_FAILED",
    "STATUS_PENDING",
    "STATUS_DEMOTED",
    "normalize_query_fingerprint",
]
