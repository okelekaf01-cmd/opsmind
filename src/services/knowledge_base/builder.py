"""一站式知识库构建入口 —— 周期 2 落地。

用法：
    from src.services.dataspace import DataSpaceRegistry
    from src.services.knowledge_base.builder import build_kb_for_dataspace

    reg = DataSpaceRegistry()
    space = reg.get_by_name("cloudwork-trial")
    summary = build_kb_for_dataspace(
        space,
        space.ingest_report_path,
        llm_callable=my_llm,           # 可选：不传则只做 profile-only
        force_rebuild=False,
    )

不接入 main_workflow / OpsMindCore —— 周期 3 才接入。当前提供 CLI / 脚本 /
pytest 入口，配合 agent KB 工具 handler 即可走通"单表 NL → SQL → 图表"全链路。
"""
from __future__ import annotations

import json
import logging
from dataclasses import fields
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from src.services.dataset_ingestor import (
    ColumnProfile,
    FKCandidate,
    IngestReport,
    TableProfile,
)
from src.services.dataspace import DataSpace
from src.services.knowledge_base.quality_profile import QualityProfile
from src.services.knowledge_base.relation_graph import RelationGraph
from src.services.knowledge_base.semantic_store import SemanticStore

logger = logging.getLogger(__name__)


def load_ingest_report(report_path: str | Path) -> IngestReport:
    """从 JSON 文件还原 IngestReport（dataset_ingestor.write_report_json 的逆操作）。"""
    p = Path(report_path)
    if not p.exists():
        raise FileNotFoundError(f"IngestReport JSON not found: {p}")
    with p.open("r", encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, dict):
        raise ValueError(f"IngestReport JSON 顶层应为对象: {p}")

    tables: list[TableProfile] = []
    for t_raw in raw.get("tables") or []:
        cols = [
            ColumnProfile(**_only_known_fields(ColumnProfile, c_raw))
            for c_raw in (t_raw.get("columns") or [])
            if isinstance(c_raw, dict)
        ]
        t_init = _only_known_fields(TableProfile, t_raw)
        t_init["columns"] = cols
        tables.append(TableProfile(**t_init))

    fks = [
        FKCandidate(**_only_known_fields(FKCandidate, fk_raw))
        for fk_raw in (raw.get("fk_candidates") or [])
        if isinstance(fk_raw, dict)
    ]

    return IngestReport(
        db_path=str(raw.get("db_path") or ""),
        csv_dir=str(raw.get("csv_dir") or ""),
        tables=tables,
        fk_candidates=fks,
        skipped_files=list(raw.get("skipped_files") or []),
    )


def _only_known_fields(dc_cls: type, payload: Dict[str, Any]) -> Dict[str, Any]:
    """过滤掉 dataclass 不识别的 key，避免字段漂移导致 TypeError。"""
    known = {f.name for f in fields(dc_cls)}
    return {k: v for k, v in payload.items() if k in known}


def build_kb_for_dataspace(
    space: DataSpace,
    ingest_report_path: Optional[str | Path] = None,
    *,
    llm_callable: Optional[Callable[[str], str]] = None,
    overlap_threshold: float = 0.8,
    batch_size: int = 8,
    max_workers: int = 4,
    force_rebuild: bool = False,
    kb_root: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """一站式构建：SemanticStore + RelationGraph + QualityProfile。

    Args:
      space:                目标 DataSpace（必填）
      ingest_report_path:   IngestReport JSON 路径；None 时取 space.ingest_report_path
      llm_callable:         (prompt) -> json_str；None 时 SemanticStore 走 profile-only
      overlap_threshold:    RelationGraph 接受 FK 的最低 overlap_pct
      batch_size:           SemanticStore 单次 LLM 调用塞几张表
      max_workers:          SemanticStore LLM 并发批次数
      force_rebuild:        True 时无视已有记录全部重建
      kb_root:              KB 文件根目录（默认 data/dataspaces/）

    Returns:
      {"semantic": {...}, "relation": {...}, "quality": {...}, "ingest_report_path": str}
    """
    if space is None:
        raise ValueError("space 不能为空")

    report_path = ingest_report_path or space.ingest_report_path
    if not report_path:
        raise ValueError(
            f"未指定 IngestReport 路径；DataSpace {space.id} 的 ingest_report_path 也为空"
        )
    report = load_ingest_report(report_path)
    logger.info(
        "[KBBuilder] dataspace=%s report=%s tables=%d fk_candidates=%d",
        space.id, report_path, len(report.tables), len(report.fk_candidates),
    )

    semantic = SemanticStore(space.id, kb_root=kb_root)
    relation = RelationGraph(space.id, kb_root=kb_root)
    quality = QualityProfile(space.id, kb_root=kb_root)

    sem_summary = semantic.build_from_ingest_report(
        report,
        llm_callable=llm_callable,
        batch_size=batch_size,
        max_workers=max_workers,
        force_rebuild=force_rebuild,
    )
    rel_summary = relation.build_from_ingest_report(
        report,
        overlap_threshold=overlap_threshold,
        replace=True,
    )
    qual_summary = quality.build_from_ingest_report(
        report,
        replace=True,
    )

    out = {
        "dataspace_id": space.id,
        "dataspace_name": space.name,
        "ingest_report_path": str(report_path),
        "semantic": sem_summary,
        "relation": rel_summary,
        "quality": qual_summary,
    }
    logger.info("[KBBuilder] done dataspace=%s summary=%s", space.id, out)
    return out
