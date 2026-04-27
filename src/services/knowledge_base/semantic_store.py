"""语义层 SemanticStore —— 周期 2 落地实现。

职责：
  - 每张表：业务含义、数据粒度、更新频率、主键、业务键、分布摘要
  - 每个字段：业务含义、枚举集、典型取值、口径说明
  - 支持 Agent 按表名/自然语言检索

实现：
  - 持久化：SQLite 单文件 `data/dataspaces/{space_id}.kb.sqlite3`，两表
    `tables_semantic` / `columns_semantic`
  - 向量检索：Chroma PersistentClient，collection `kb_tables_{space_id}`，
    DefaultEmbeddingFunction（本地 ONNX，无外网依赖）
  - 批量构建：`build_from_ingest_report()` 按 batch 并发调 LLM
    * 每 prompt 塞 batch_size 张表（表级 + 该表所有字段一次返回 JSON）
    * 失败以 batch 为粒度重试 1 次后 fallback 到 profile-only
    * `force_rebuild=False` 时已存在高置信度记录跳过

约束：
  - 严禁读取 DATA_DICTIONARY 类文件
  - 输入仅限 IngestReport（profile 派生）+ LLM 语义推断
  - 不假设具体数据集 / 表名 / 业务域
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, Iterator, List, Optional

if TYPE_CHECKING:  # 避免运行时循环导入
    from src.services.dataset_ingestor import IngestReport, TableProfile

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Dataclasses（与周期 1 骨架保持兼容，字段不变）
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class ColumnSemantic:
    name: str
    dtype: str = ""
    business_meaning: str = ""
    enum_values: List[Any] = field(default_factory=list)
    typical_distribution: Dict[str, Any] = field(default_factory=dict)
    is_primary_candidate: bool = False
    is_foreign_key_candidate: bool = False
    comment: str = ""


@dataclass
class TableSemantic:
    name: str
    business_meaning: str = ""
    grain: str = ""
    update_frequency: str = ""
    primary_keys: List[str] = field(default_factory=list)
    business_keys: List[str] = field(default_factory=list)
    row_count: int = 0
    columns: List[ColumnSemantic] = field(default_factory=list)
    source_confidence: float = 0.0


# ─────────────────────────────────────────────────────────────────────────────
# 存储常量
# ─────────────────────────────────────────────────────────────────────────────


_DEFAULT_KB_ROOT = Path("data/dataspaces")

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS tables_semantic (
    name              TEXT PRIMARY KEY,
    business_meaning  TEXT NOT NULL DEFAULT '',
    grain             TEXT NOT NULL DEFAULT '',
    update_frequency  TEXT NOT NULL DEFAULT '',
    primary_keys      TEXT NOT NULL DEFAULT '[]',
    business_keys     TEXT NOT NULL DEFAULT '[]',
    row_count         INTEGER NOT NULL DEFAULT 0,
    source_confidence REAL NOT NULL DEFAULT 0.0,
    updated_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS columns_semantic (
    table_name                TEXT NOT NULL,
    column_name               TEXT NOT NULL,
    dtype                     TEXT NOT NULL DEFAULT '',
    business_meaning          TEXT NOT NULL DEFAULT '',
    enum_values               TEXT NOT NULL DEFAULT '[]',
    typical_distribution      TEXT NOT NULL DEFAULT '{}',
    is_primary_candidate      INTEGER NOT NULL DEFAULT 0,
    is_foreign_key_candidate  INTEGER NOT NULL DEFAULT 0,
    comment                   TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (table_name, column_name)
);
"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ─────────────────────────────────────────────────────────────────────────────
# SemanticStore
# ─────────────────────────────────────────────────────────────────────────────


class SemanticStore:
    """语义层存储 + 检索。每个 DataSpace 一份独立 SQLite + Chroma 命名空间。

    线程安全：SQLite 写入 + Chroma collection 写入均加锁。
    """

    # Chroma collection 命名前缀，与 chroma_engine.py 的 system/enterprise 物理隔离
    _CHROMA_COLLECTION_PREFIX = "kb_tables_"

    def __init__(
        self,
        space_id: str,
        *,
        kb_root: Optional[Path | str] = None,
        chroma_persist_path: Optional[str | Path] = None,
        enable_vector: bool = True,
    ) -> None:
        if not space_id or not str(space_id).strip():
            raise ValueError("SemanticStore 需要 space_id")
        self.space_id = str(space_id).strip()

        root = Path(kb_root) if kb_root else _DEFAULT_KB_ROOT
        root.mkdir(parents=True, exist_ok=True)
        self.kb_root = root
        self.sqlite_path = root / f"{self.space_id}.kb.sqlite3"
        self.chroma_persist_path = (
            str(Path(chroma_persist_path)) if chroma_persist_path
            else str((root / f"{self.space_id}.kb_chroma").resolve())
        )
        self._enable_vector = enable_vector
        self._lock = threading.Lock()
        self._chroma_collection: Any = None  # None=未初始化, False=禁用, 其他=collection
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
                "[SemanticStore:%s] Chroma init failed (%s) — fallback to keyword search",
                self.space_id, exc,
            )
            self._chroma_collection = False
        return self._chroma_collection

    # ── 写入 ────────────────────────────────────────────────────────────────

    def upsert_table(self, semantic: TableSemantic) -> None:
        """写入一张表的语义（含字段），同时刷新向量索引。"""
        if not semantic or not semantic.name:
            raise ValueError("TableSemantic.name 必填")
        now = _now_iso()
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO tables_semantic "
                "(name, business_meaning, grain, update_frequency, primary_keys, "
                " business_keys, row_count, source_confidence, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    semantic.name, semantic.business_meaning or "",
                    semantic.grain or "", semantic.update_frequency or "",
                    json.dumps(semantic.primary_keys or [], ensure_ascii=False),
                    json.dumps(semantic.business_keys or [], ensure_ascii=False),
                    int(semantic.row_count or 0),
                    float(semantic.source_confidence or 0.0),
                    now,
                ),
            )
            # 字段：先清空当前表的字段，再批量插入；避免老字段残留
            c.execute("DELETE FROM columns_semantic WHERE table_name = ?", (semantic.name,))
            for col in semantic.columns or []:
                self._upsert_column_inner(c, semantic.name, col)

        coll = self._get_chroma()
        if coll and coll is not False:
            try:
                coll.upsert(
                    ids=[semantic.name],
                    documents=[self._table_summary_text(semantic)],
                    metadatas=[{
                        "name": semantic.name,
                        "grain": semantic.grain or "",
                        "row_count": int(semantic.row_count or 0),
                        "source_confidence": float(semantic.source_confidence or 0.0),
                    }],
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "[SemanticStore:%s] chroma upsert %s failed: %s",
                    self.space_id, semantic.name, exc,
                )

    def upsert_column(self, table: str, semantic: ColumnSemantic) -> None:
        with self._lock, self._conn() as c:
            self._upsert_column_inner(c, table, semantic)

    @staticmethod
    def _upsert_column_inner(c: sqlite3.Connection, table: str, col: ColumnSemantic) -> None:
        c.execute(
            "INSERT OR REPLACE INTO columns_semantic "
            "(table_name, column_name, dtype, business_meaning, enum_values, "
            " typical_distribution, is_primary_candidate, is_foreign_key_candidate, comment) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                table, col.name, col.dtype or "", col.business_meaning or "",
                json.dumps(col.enum_values or [], ensure_ascii=False, default=str),
                json.dumps(col.typical_distribution or {}, ensure_ascii=False, default=str),
                int(bool(col.is_primary_candidate)),
                int(bool(col.is_foreign_key_candidate)),
                col.comment or "",
            ),
        )

    # ── 查询 ────────────────────────────────────────────────────────────────

    def get_table(self, table: str) -> Optional[TableSemantic]:
        with self._lock, self._conn() as c:
            row = c.execute(
                "SELECT * FROM tables_semantic WHERE name = ?", (table,),
            ).fetchone()
            if not row:
                return None
            cols = c.execute(
                "SELECT * FROM columns_semantic WHERE table_name = ? ORDER BY column_name",
                (table,),
            ).fetchall()
        return self._row_to_table(row, cols)

    def list_tables(self) -> List[str]:
        with self._lock, self._conn() as c:
            rows = c.execute("SELECT name FROM tables_semantic ORDER BY name").fetchall()
        return [r["name"] for r in rows]

    def search_tables(self, query: str, top_k: int = 5) -> List[TableSemantic]:
        """自然语言语义检索，返回按相关性排序的 TableSemantic。

        优先走 Chroma 向量检索；不可用时降级关键词匹配。
        """
        if not query or not query.strip():
            return []
        top_k = max(1, int(top_k))

        coll = self._get_chroma()
        if coll and coll is not False:
            try:
                res = coll.query(query_texts=[query], n_results=min(top_k * 2, 50))
                ids = (res.get("ids") or [[]])[0]
                out: List[TableSemantic] = []
                for tid in ids:
                    ts = self.get_table(tid)
                    if ts:
                        out.append(ts)
                    if len(out) >= top_k:
                        break
                if out:
                    return out
                # 命中为空时也走关键词兜底
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "[SemanticStore:%s] chroma query failed (%s) — fallback to keyword",
                    self.space_id, exc,
                )

        return self._keyword_search(query, top_k)

    def _keyword_search(self, query: str, top_k: int) -> List[TableSemantic]:
        q = query.lower().strip()
        if not q:
            return []
        scored: List[tuple[int, TableSemantic]] = []
        for name in self.list_tables():
            ts = self.get_table(name)
            if not ts:
                continue
            score = 0
            if q in name.lower():
                score += 5
            if q in (ts.business_meaning or "").lower():
                score += 3
            if q in (ts.grain or "").lower():
                score += 2
            for col in ts.columns:
                if q in col.name.lower():
                    score += 2
                if q in (col.business_meaning or "").lower():
                    score += 1
            if score > 0:
                scored.append((score, ts))
        scored.sort(key=lambda x: -x[0])
        return [t for _, t in scored[:top_k]]

    @staticmethod
    def _row_to_table(row: sqlite3.Row, col_rows: List[sqlite3.Row]) -> TableSemantic:
        return TableSemantic(
            name=row["name"],
            business_meaning=row["business_meaning"] or "",
            grain=row["grain"] or "",
            update_frequency=row["update_frequency"] or "",
            primary_keys=json.loads(row["primary_keys"] or "[]"),
            business_keys=json.loads(row["business_keys"] or "[]"),
            row_count=int(row["row_count"] or 0),
            source_confidence=float(row["source_confidence"] or 0.0),
            columns=[
                ColumnSemantic(
                    name=cr["column_name"],
                    dtype=cr["dtype"] or "",
                    business_meaning=cr["business_meaning"] or "",
                    enum_values=json.loads(cr["enum_values"] or "[]"),
                    typical_distribution=json.loads(cr["typical_distribution"] or "{}"),
                    is_primary_candidate=bool(cr["is_primary_candidate"]),
                    is_foreign_key_candidate=bool(cr["is_foreign_key_candidate"]),
                    comment=cr["comment"] or "",
                )
                for cr in col_rows
            ],
        )

    @staticmethod
    def _table_summary_text(s: TableSemantic) -> str:
        """生成喂给向量索引的摘要文本——表级 + 前 10 个字段简介。"""
        cols_brief = "; ".join(
            f"{c.name}({c.dtype}):{c.business_meaning or '-'}"
            for c in (s.columns or [])[:10]
        )
        return (
            f"表 {s.name} | 含义: {s.business_meaning or '未知'} | "
            f"粒度: {s.grain or '未知'} | "
            f"主键: {','.join(s.primary_keys) or '无'} | "
            f"业务键: {','.join(s.business_keys) or '无'} | "
            f"列(前10): {cols_brief or '无'}"
        )

    # ── 批量构建 ────────────────────────────────────────────────────────────

    def build_from_ingest_report(
        self,
        report: "IngestReport",
        *,
        llm_callable: Optional[Callable[[str], str]] = None,
        batch_size: int = 8,
        max_workers: int = 4,
        force_rebuild: bool = False,
    ) -> Dict[str, Any]:
        """读 IngestReport.tables，批量 LLM 推断语义并入库。

        Args:
          llm_callable: `(prompt: str) -> str` 形式；返回 JSON 字符串。
                        None 时只做 profile-only 兜底入库（confidence=0.3）。
          batch_size:   单次 LLM 调用塞几张表（默认 8）
          max_workers:  并发 batch 数（默认 4）
          force_rebuild: True 时无视已有记录全部重建

        Returns:
          {"total": N, "built": M, "skipped": K, "failed_count": F, "failed_tables": [...]}
        """
        if report is None:
            raise ValueError("report 不能为空")
        all_tables: List["TableProfile"] = list(report.tables or [])
        if not all_tables:
            return {"total": 0, "built": 0, "skipped": 0, "failed_count": 0, "failed_tables": []}

        existing: set[str] = set()
        if not force_rebuild:
            with self._lock, self._conn() as c:
                rows = c.execute(
                    "SELECT name FROM tables_semantic WHERE source_confidence > 0.5",
                ).fetchall()
            existing = {r["name"] for r in rows}

        targets = [t for t in all_tables if t.table not in existing]
        if not targets:
            return {
                "total": len(all_tables),
                "built": 0,
                "skipped": len(all_tables),
                "failed_count": 0,
                "failed_tables": [],
            }

        # 无 LLM：直接 profile-only 全量入库，单线程，无网络风险
        if llm_callable is None:
            built = 0
            for prof in targets:
                self.upsert_table(self._profile_to_semantic(prof, confidence=0.3))
                built += 1
            return {
                "total": len(all_tables),
                "built": built,
                "skipped": len(existing),
                "failed_count": 0,
                "failed_tables": [],
            }

        # 分 batch + 并发
        batch_size = max(1, int(batch_size))
        max_workers = max(1, int(max_workers))
        batches: List[List["TableProfile"]] = [
            targets[i: i + batch_size] for i in range(0, len(targets), batch_size)
        ]

        success = 0
        failed: List[str] = []
        with ThreadPoolExecutor(max_workers=max_workers) as ex:
            future_map = {
                ex.submit(self._build_batch_with_retry, batch, llm_callable): batch
                for batch in batches
            }
            for fut in as_completed(future_map):
                batch = future_map[fut]
                try:
                    n_ok, fail_names = fut.result()
                    success += n_ok
                    failed.extend(fail_names)
                except Exception as exc:  # noqa: BLE001
                    logger.error(
                        "[SemanticStore:%s] batch crashed (%s); fallback profile-only",
                        self.space_id, exc,
                    )
                    for prof in batch:
                        try:
                            self.upsert_table(self._profile_to_semantic(prof, confidence=0.3))
                        except Exception as inner:  # noqa: BLE001
                            logger.error(
                                "[SemanticStore:%s] fallback %s also failed: %s",
                                self.space_id, prof.table, inner,
                            )
                            failed.append(prof.table)
                    # crashed 这批的表名也记一下（即便 fallback 写入成功，置信度低）
                    failed.extend([prof.table for prof in batch])

        return {
            "total": len(all_tables),
            "built": success,
            "skipped": len(existing),
            "failed_count": len(failed),
            "failed_tables": failed,
        }

    def _build_batch_with_retry(
        self,
        batch: List["TableProfile"],
        llm_callable: Callable[[str], str],
    ) -> tuple[int, List[str]]:
        """单 batch 带 1 次重试 + profile-only 兜底。返回 (成功数, 失败表名列表)。"""
        last_err: Optional[Exception] = None
        for attempt in range(2):
            try:
                inferred = self._infer_batch_via_llm(batch, llm_callable)
                for prof in batch:
                    inf = inferred.get(prof.table) or {}
                    semantic = self._merge_profile_with_inference(
                        prof, inf, confidence=0.85,
                    )
                    self.upsert_table(semantic)
                return len(batch), []
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                logger.warning(
                    "[SemanticStore:%s] batch %s attempt %d failed: %s",
                    self.space_id, [p.table for p in batch], attempt + 1, exc,
                )
        # 兜底：profile-only
        logger.warning(
            "[SemanticStore:%s] batch %s fallback profile-only after retries (last err=%s)",
            self.space_id, [p.table for p in batch], last_err,
        )
        for prof in batch:
            self.upsert_table(self._profile_to_semantic(prof, confidence=0.3))
        return 0, [prof.table for prof in batch]

    # ── 内部：profile → semantic / LLM 调用 / JSON 解析 ─────────────────────

    @staticmethod
    def _profile_to_semantic(
        prof: "TableProfile", *, confidence: float,
    ) -> TableSemantic:
        cols = [
            ColumnSemantic(
                name=c.name,
                dtype=c.dtype,
                business_meaning="",
                enum_values=[],
                typical_distribution={
                    "null_pct": c.null_pct,
                    "unique_pct": c.unique_pct,
                    "distinct_count": c.distinct_count,
                    "sample_values": list(c.sample_values or []),
                },
                is_primary_candidate=(c.name in (prof.pk_candidates or [])),
                is_foreign_key_candidate=False,
            )
            for c in (prof.columns or [])
        ]
        # profile-only fallback: 优先单列 PK；无则取第一组复合 PK
        derived_pks: List[str] = list(prof.pk_candidates or [])
        if not derived_pks:
            comp = getattr(prof, "composite_pk_candidates", None) or []
            if comp:
                derived_pks = list(comp[0])
        return TableSemantic(
            name=prof.table,
            business_meaning="",
            grain="",
            update_frequency="",
            primary_keys=derived_pks,
            business_keys=[],
            row_count=int(prof.row_count or 0),
            columns=cols,
            source_confidence=float(confidence),
        )

    @staticmethod
    def _merge_profile_with_inference(
        prof: "TableProfile",
        inferred: Dict[str, Any],
        *,
        confidence: float,
    ) -> TableSemantic:
        ts = SemanticStore._profile_to_semantic(prof, confidence=confidence)
        if not isinstance(inferred, dict):
            return ts
        valid_cols = {c.name for c in ts.columns}

        ts.business_meaning = str(inferred.get("business_meaning") or "").strip()
        ts.grain = str(inferred.get("grain") or "").strip()
        ts.update_frequency = str(inferred.get("update_frequency") or "").strip()

        # LLM 挑选过的 PK（合并 single 与复合 PK 候选后由 LLM 选）
        # 用 LLM 结果覆盖 profile 派生 PK，剔除假阳性
        llm_pks = inferred.get("primary_keys")
        if isinstance(llm_pks, list):
            chosen = [str(k) for k in llm_pks if str(k) in valid_cols]
            if chosen:
                ts.primary_keys = chosen
                # 同步 ColumnSemantic.is_primary_candidate 标记
                pk_set = set(chosen)
                for col in ts.columns:
                    col.is_primary_candidate = (col.name in pk_set)

        bk = inferred.get("business_keys")
        if isinstance(bk, list):
            ts.business_keys = [str(k) for k in bk if str(k) in valid_cols]

        col_inf = inferred.get("columns") or {}
        if isinstance(col_inf, dict):
            for col in ts.columns:
                ci = col_inf.get(col.name)
                if not isinstance(ci, dict):
                    continue
                col.business_meaning = str(ci.get("business_meaning") or "").strip()
                ev = ci.get("enum_values")
                if isinstance(ev, list):
                    col.enum_values = [v for v in ev[:20]]  # 截断防爆
        return ts

    def _infer_batch_via_llm(
        self,
        batch: List["TableProfile"],
        llm_callable: Callable[[str], str],
    ) -> Dict[str, Dict[str, Any]]:
        prompt = self._build_batch_prompt(batch)
        raw = llm_callable(prompt)
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError("LLM 返回空响应")
        return self._parse_llm_json(raw)

    @staticmethod
    def _build_batch_prompt(batch: List["TableProfile"]) -> str:
        items: List[Dict[str, Any]] = []
        for prof in batch:
            cols_brief: List[Dict[str, Any]] = []
            for c in (prof.columns or []):
                cols_brief.append({
                    "name": c.name,
                    "dtype": c.dtype,
                    "null_pct": c.null_pct,
                    "unique_pct": c.unique_pct,
                    "distinct_count": c.distinct_count,
                    "samples": list(c.sample_values or [])[:5],
                })
            items.append({
                "table": prof.table,
                "row_count": prof.row_count,
                "pk_candidates": list(prof.pk_candidates or []),
                # 复合 PK 候选（dataset_ingestor 周期 2 末新增），用于 LLM 推断粒度
                "composite_pk_candidates": list(getattr(prof, "composite_pk_candidates", []) or []),
                "columns": cols_brief,
            })
        return (
            "你是数仓元数据分析师。下面给出若干张表的 profile（列名、类型、null/unique 比例、采样值、PK 候选与复合 PK 候选）。"
            "请基于通用数仓模式（事实表/维表/桥表/事件流/快照）做语义推断。\n"
            "**严禁**假设具体业务领域名词（电商/SaaS/金融）；只基于结构特征做通用判断。\n\n"
            "请为输入中**每张**表输出推断结果，整体返回一个 JSON 对象，"
            "顶层 key=表名，value 结构如下：\n"
            '{\n'
            '  "business_meaning": "一句话<30字描述这张表存什么",\n'
            '  "grain": "tenant|user|event|snapshot|transaction|dimension|bridge|unknown 之一",\n'
            '  "update_frequency": "realtime|daily|weekly|monthly|snapshot|unknown 之一",\n'
            '  "primary_keys": ["真实主键列名"],\n'
            '  "business_keys": ["业务键列名"],\n'
            '  "columns": {\n'
            '    "<列名>": {"business_meaning": "...", "enum_values": ["..."]}\n'
            "  }\n"
            "}\n\n"
            "硬约束：\n"
            "- primary_keys：从 pk_candidates / composite_pk_candidates 中**挑选语义最合理的一组**\n"
            "  * 单列 PK 候选可能含 created_at/name 等假阳性，要剔除；只留确实是业务标识符的列（如 *_id）\n"
            "  * 复合 PK 候选若与表语义吻合（如 (tenant_id, snapshot_date)），优先用复合\n"
            "  * 所有列名必须真实出现在 columns 输入里\n"
            "- business_keys 列表中的每个值必须出现在该表的 columns 输入中；可与 primary_keys 重叠\n"
            "- enum_values 仅当列疑似枚举（distinct_count<=20 且非数值ID列）才填，否则给空数组\n"
            "- 所有不确定的字段一律给空字符串/空数组，禁止编造业务名词\n\n"
            "输入数据：\n"
            + json.dumps(items, ensure_ascii=False, indent=2, default=str)
            + "\n\n"
            "只返回 JSON 对象本身，不要任何 markdown 包裹或解释文字。"
        )

    @staticmethod
    def _parse_llm_json(raw: str) -> Dict[str, Dict[str, Any]]:
        text = raw.strip()
        # 去 markdown ```json``` 包裹
        if text.startswith("```"):
            lines = [ln for ln in text.splitlines() if not ln.strip().startswith("```")]
            text = "\n".join(lines).strip()
        # 取最外层 { ... }
        l_idx = text.find("{")
        r_idx = text.rfind("}")
        if l_idx < 0 or r_idx <= l_idx:
            raise ValueError(f"LLM 响应未找到 JSON 对象: {text[:120]}...")
        snippet = text[l_idx: r_idx + 1]
        data = json.loads(snippet)
        if not isinstance(data, dict):
            raise ValueError("LLM 响应顶层不是 JSON 对象")
        return data
