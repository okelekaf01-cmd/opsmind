"""DataSpace 数据上传与 KB 构建产品入口（任务方案 v3 T1 + T2）。

端点：
  POST   /api/dataspaces                                 创建空 DataSpace
  GET    /api/dataspaces                                 列出当前用户全部
  GET    /api/dataspaces/{id}                            详情 + IngestReport 摘要
  PATCH  /api/dataspaces/{id}                            重命名 / 改描述
  DELETE /api/dataspaces/{id}?drop_db=true|false         删除（可选删 DuckDB 文件）
  POST   /api/dataspaces/{id}/ingest                     上传 CSV 包 + 异步链 ingest+build_kb
  GET    /api/dataspaces/{id}/ingest_status?task_id=...  轮询任务状态
  POST   /api/dataspaces/{id}/build_kb                   可选：失败重试，强制重建 KB

设计约束（任务方案 v3 反过设计红线）：
  - 严禁新增 schema/list/describe/SQL 端点：复用 db-connection 路由 + db_engine
  - DataSpace 仅是 db_config(dialect=duckdb, file=...) 的产生器
  - 严禁修改 dataspace.py / dataset_ingestor.py / knowledge_base/ / db_engine.py
  - 严禁引入 Celery/Redis 等新依赖：异步走 FastAPI BackgroundTasks
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import threading
import time
import uuid
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
)

from src.api.dependencies import get_current_user
from src.api.deps import get_opsmind_core
from src.api.schemas import (
    DataSpaceBuildKBResponse,
    DataSpaceCreateRequest,
    DataSpaceDeleteResponse,
    DataSpaceDetailResponse,
    DataSpaceFKSummary,
    DataSpaceIngestResponse,
    DataSpaceIngestSummary,
    DataSpaceInfo,
    DataSpaceListResponse,
    DataSpaceTableSummary,
    DataSpaceTaskInfo,
    DataSpaceUpdateRequest,
)
from src.main_workflow import OpsMindCore
from src.services.dataset_ingestor import DatasetIngestor, write_report_json
from src.services.dataspace import DataSpace, DataSpaceRegistry
from src.services.knowledge_base import build_kb_for_dataspace

logger = logging.getLogger(__name__)

router = APIRouter()


# ─────────────────────────────────────────────────────────────────────────────
# 上传/异步任务相关常量（先用 module 默认；guardrails.json 覆盖留给后续 polish）
# ─────────────────────────────────────────────────────────────────────────────

_UPLOAD_ROOT = Path("./data/dataspaces/_uploads")
_REGISTRY_SINGLETON: Optional[DataSpaceRegistry] = None
_REGISTRY_LOCK = threading.Lock()

_MAX_SINGLE_FILE_BYTES = 200 * 1024 * 1024     # 单文件 200 MB
_MAX_BATCH_TOTAL_BYTES = 1024 * 1024 * 1024    # 单批总计 1 GB
_MAX_BATCH_FILE_COUNT = 200                    # 单批最多 200 个 CSV

_ALLOWED_CSV_EXT = ".csv"
_ALLOWED_ARCHIVE_EXTS = (".zip",)

# ── 分块上传常量 ──────────────────────────────────────────────────────────────
_CHUNK_DIR_ROOT = Path("./data/dataspaces/_chunks")
_MAX_CHUNK_BYTES = 10 * 1024 * 1024            # 每块 10 MB
_MAX_CHUNKED_FILE_BYTES = 2 * 1024 * 1024 * 1024  # 单文件上限 2 GB
_CHUNK_TTL_SECONDS = 86400                     # 孤儿分块保留 24 h


def _registry() -> DataSpaceRegistry:
    global _REGISTRY_SINGLETON
    if _REGISTRY_SINGLETON is None:
        with _REGISTRY_LOCK:
            if _REGISTRY_SINGLETON is None:
                _REGISTRY_SINGLETON = DataSpaceRegistry()
    return _REGISTRY_SINGLETON


# ─────────────────────────────────────────────────────────────────────────────
# 内部 helper
# ─────────────────────────────────────────────────────────────────────────────


def _validate_csv_filename(name: str) -> str:
    """复用 files.py 的同名守卫思路：不允许路径分隔符或 .. 穿越。"""
    if not name:
        raise HTTPException(status_code=400, detail="文件名不能为空")
    safe = Path(name).name
    if safe != name or ".." in name or "/" in name or "\\" in name:
        raise HTTPException(status_code=400, detail=f"非法文件名: {name}")
    if not safe.lower().endswith(_ALLOWED_CSV_EXT):
        raise HTTPException(
            status_code=400,
            detail=f"仅支持 .csv 文件: {safe}",
        )
    return safe


def _validate_archive_filename(name: str) -> str:
    if not name:
        raise HTTPException(status_code=400, detail="archive 文件名不能为空")
    safe = Path(name).name
    if safe != name or ".." in name or "/" in name or "\\" in name:
        raise HTTPException(status_code=400, detail=f"非法 archive 文件名: {name}")
    ext = Path(safe).suffix.lower()
    if ext not in _ALLOWED_ARCHIVE_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"archive 仅支持 .zip: {safe}",
        )
    return safe


def _space_or_404(space_id: str, user_id: str) -> DataSpace:
    space = _registry().get(space_id)
    if space is None:
        raise HTTPException(status_code=404, detail="DataSpace 不存在")
    if space.owner_user_id and space.owner_user_id != user_id:
        # 跨用户访问统一 404，避免泄露存在性
        raise HTTPException(status_code=404, detail="DataSpace 不存在")
    return space


def _build_info(space: DataSpace, *, latest_task: Optional[Dict[str, Any]] = None) -> DataSpaceInfo:
    payload = space.to_dict()
    if latest_task:
        payload["last_task_id"] = latest_task.get("task_id")
        payload["last_task_status"] = latest_task.get("status")
        payload["last_task_finished_at"] = latest_task.get("finished_at")
        payload["last_task_error"] = latest_task.get("error")
    return DataSpaceInfo(**payload)


def _read_ingest_summary(space: DataSpace) -> Optional[DataSpaceIngestSummary]:
    if not space.ingest_report_path:
        return None
    p = Path(space.ingest_report_path)
    if not p.exists():
        return None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        logger.warning("[dataspaces] 读 ingest_report 失败: %s", exc)
        return None

    tables_payload = raw.get("tables") or []
    tables: List[DataSpaceTableSummary] = []
    total_rows = 0
    for t in tables_payload:
        if not isinstance(t, dict):
            continue
        row_count = int(t.get("row_count") or 0)
        total_rows += row_count
        tables.append(DataSpaceTableSummary(
            table=str(t.get("table") or ""),
            row_count=row_count,
            column_count=len(t.get("columns") or []),
            pk_candidates=list(t.get("pk_candidates") or []),
            composite_pk_candidates=[
                list(c) for c in (t.get("composite_pk_candidates") or [])
                if isinstance(c, list)
            ],
        ))

    fks_payload = raw.get("fk_candidates") or []
    fks: List[DataSpaceFKSummary] = []
    for fk in fks_payload[:200]:  # 上限保护，避免 1000+ FK 时响应过大
        if not isinstance(fk, dict):
            continue
        fks.append(DataSpaceFKSummary(
            from_table=str(fk.get("from_table") or ""),
            from_col=str(fk.get("from_col") or ""),
            to_table=str(fk.get("to_table") or ""),
            to_col=str(fk.get("to_col") or ""),
            overlap_pct=fk.get("overlap_pct"),
        ))

    return DataSpaceIngestSummary(
        table_count=len(tables),
        fk_candidate_count=len(raw.get("fk_candidates") or []),
        skipped_file_count=len(raw.get("skipped_files") or []),
        total_row_count=total_rows,
        tables=tables,
        fk_candidates=fks,
    )


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ─────────────────────────────────────────────────────────────────────────────
# 异步链：ingest + build_kb 串行（BackgroundTasks 调度）
# ─────────────────────────────────────────────────────────────────────────────


def _run_ingest_chain(
    task_id: str,
    space_id: str,
    owner_user_id: Optional[str],
    csv_dir: Path,
    db_path_str: str,
    report_path_str: str,
    db_handle: Any = None,
    table_name_overrides: Optional[Dict[str, str]] = None,
) -> None:
    """串行跑 ingest → build_kb；失败时不写 attach + 清脏。

    本函数运行在 FastAPI BackgroundTasks 线程池内，不能直接抛 HTTPException。
    所有异常都转成 dataspace_tasks.status = '*_failed'。

    db_handle 由 endpoint 注入（保证测试 monkeypatch 能正确路由到测试 db）。
    """
    if db_handle is None:
        from src.api.deps import get_opsmind_core as _get_core  # 延迟 import
        db_handle = _get_core().context_manager.db
    db = db_handle
    reg = _registry()

    try:
        db.update_dataspace_task(task_id, status="ingesting")
    except Exception:  # noqa: BLE001
        logger.error("[ingest_chain:%s] 任务表更新失败", task_id, exc_info=True)
        return

    db_path = Path(db_path_str)
    report_path = Path(report_path_str)

    # 先 invalidate 任何已缓存的 DBConnector（attach-dataspace 后的连接），
    # 避免 DuckDB "Can't open a connection to same database file with a
    # different configuration" —— DatasetIngestor 用裸 duckdb.connect
    # 与 db_engine 缓存的 readonly-hook 连接配置不兼容。
    try:
        from src.services.db_engine import invalidate_connector
        invalidate_connector({"dialect": "duckdb", "file": str(db_path)})
    except Exception:  # noqa: BLE001
        logger.debug("[ingest_chain:%s] invalidate_connector pre-ingest failed",
                     task_id, exc_info=True)

    # ── step 1: ingest ──────────────────────────────────────────────────
    try:
        ing = DatasetIngestor(csv_dir=csv_dir, db_path=db_path)
        report = ing.ingest_all(table_name_overrides=table_name_overrides or {})
        write_report_json(report, report_path)
        reg.attach_ingest_report(space_id, str(report_path))
        ingest_summary = {
            "table_count": len(report.tables),
            "fk_candidate_count": len(report.fk_candidates),
            "skipped_file_count": len(report.skipped_files),
        }
        db.update_dataspace_task(
            task_id,
            status="building_kb",
            ingest_summary=json.dumps(ingest_summary, ensure_ascii=False),
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("[ingest_chain:%s] ingest 失败", task_id)
        # 清脏：删可能写出一半的 .duckdb，不写 attach
        try:
            if db_path.exists():
                db_path.unlink()
        except Exception:  # noqa: BLE001
            pass
        db.update_dataspace_task(
            task_id,
            status="ingest_failed",
            finished_at=_now_iso(),
            error=str(exc)[:1000],
        )
        _cleanup_upload_batch(csv_dir, task_id)
        return

    # ── step 2: build_kb ────────────────────────────────────────────────
    try:
        space = reg.get(space_id)
        if space is None:
            raise RuntimeError(f"DataSpace {space_id} 在 build_kb 阶段消失")
        # NOTE(cycle 2 fix): llm_callable=None 走 profile-only 兜底；
        # 接通 ModelRole.STRUCT_JSON 在单独任务里做。
        # KB 文件与 DuckDB 落在同目录，保证测试隔离与生产路径一致
        kb_summary = build_kb_for_dataspace(
            space,
            ingest_report_path=str(report_path),
            llm_callable=None,
            kb_root=str(Path(space.db_path).parent),
        )
        db.update_dataspace_task(
            task_id,
            status="done",
            finished_at=_now_iso(),
            kb_summary=json.dumps(kb_summary, ensure_ascii=False),
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("[ingest_chain:%s] build_kb 失败", task_id)
        db.update_dataspace_task(
            task_id,
            status="build_kb_failed",
            finished_at=_now_iso(),
            error=str(exc)[:1000],
        )

    _cleanup_upload_batch(csv_dir, task_id)


def _run_build_kb_only(
    task_id: str, space_id: str, db_handle: Any = None,
) -> None:
    """可选：仅重建 KB（ingest 已完成、KB 失败重试用）。"""
    if db_handle is None:
        from src.api.deps import get_opsmind_core as _get_core
        db_handle = _get_core().context_manager.db
    db = db_handle
    reg = _registry()

    try:
        db.update_dataspace_task(task_id, status="building_kb")
        space = reg.get(space_id)
        if space is None or not space.ingest_report_path:
            raise RuntimeError("DataSpace 未关联 IngestReport，无法重建 KB")
        kb_summary = build_kb_for_dataspace(
            space,
            ingest_report_path=space.ingest_report_path,
            llm_callable=None,
            force_rebuild=True,
            kb_root=str(Path(space.db_path).parent),
        )
        db.update_dataspace_task(
            task_id,
            status="done",
            finished_at=_now_iso(),
            kb_summary=json.dumps(kb_summary, ensure_ascii=False),
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("[build_kb_only:%s] 失败", task_id)
        db.update_dataspace_task(
            task_id,
            status="build_kb_failed",
            finished_at=_now_iso(),
            error=str(exc)[:1000],
        )


def _cleanup_upload_batch(csv_dir: Path, task_id: str) -> None:
    try:
        if csv_dir.exists() and csv_dir.is_dir():
            shutil.rmtree(csv_dir)
    except Exception:  # noqa: BLE001
        logger.warning("[ingest_chain:%s] 清理上传目录失败 %s", task_id, csv_dir, exc_info=True)


def _cleanup_stale_chunks() -> None:
    """删除超过 TTL 的未完成分块上传目录（孤儿清理）。"""
    if not _CHUNK_DIR_ROOT.exists():
        return
    cutoff = time.time() - _CHUNK_TTL_SECONDS
    for space_dir in _CHUNK_DIR_ROOT.iterdir():
        if not space_dir.is_dir():
            continue
        for upload_dir in space_dir.iterdir():
            if not upload_dir.is_dir():
                continue
            try:
                if upload_dir.stat().st_mtime < cutoff:
                    shutil.rmtree(upload_dir, ignore_errors=True)
            except Exception:  # noqa: BLE001
                pass


# ─────────────────────────────────────────────────────────────────────────────
# 端点：DataSpace CRUD
# ─────────────────────────────────────────────────────────────────────────────


@router.post("/dataspaces", response_model=DataSpaceInfo)
def create_dataspace(
    body: DataSpaceCreateRequest,
    current_user=Depends(get_current_user),
):
    try:
        space = _registry().create(
            name=body.name.strip(),
            description=(body.description or "").strip(),
            owner_user_id=current_user["id"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _build_info(space)


@router.get("/dataspaces", response_model=DataSpaceListResponse)
def list_dataspaces(
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    spaces = _registry().list(owner_user_id=current_user["id"])
    db = core.context_manager.db
    items: List[DataSpaceInfo] = []
    for s in spaces:
        items.append(_build_info(
            s, latest_task=db.get_latest_task_for_space(s.id),
        ))
    return DataSpaceListResponse(dataspaces=items)


@router.get("/dataspaces/{space_id}", response_model=DataSpaceDetailResponse)
def get_dataspace(
    space_id: str,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    space = _space_or_404(space_id, current_user["id"])
    latest_task = core.context_manager.db.get_latest_task_for_space(space.id)
    info = _build_info(space, latest_task=latest_task)
    summary = _read_ingest_summary(space)
    # F4: 脱敏 db_path，只返回文件名避免泄露服务器物理路径
    info_dict = info.model_dump()
    if info_dict.get("db_path"):
        info_dict["db_path"] = Path(info_dict["db_path"]).name
    return DataSpaceDetailResponse(**info_dict, ingest_summary=summary)


@router.patch("/dataspaces/{space_id}", response_model=DataSpaceInfo)
def update_dataspace(
    space_id: str,
    body: DataSpaceUpdateRequest,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    _space_or_404(space_id, current_user["id"])
    try:
        updated = _registry().update(
            space_id,
            name=body.name,
            description=body.description,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _build_info(
        updated,
        latest_task=core.context_manager.db.get_latest_task_for_space(updated.id),
    )


@router.delete("/dataspaces/{space_id}", response_model=DataSpaceDeleteResponse)
def delete_dataspace(
    space_id: str,
    drop_db: bool = Query(False, description="True 时连同 DuckDB 物理文件删除"),
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    _space_or_404(space_id, current_user["id"])
    reference_count = core.context_manager.db.count_active_projects_for_dataspace(
        space_id,
        owner_user_id=current_user["id"],
    )
    if reference_count:
        raise HTTPException(
            status_code=409,
            detail=f"DataSpace 正被 {reference_count} 个数据项目使用，请先更换或解绑项目数据源",
        )
    ok = _registry().delete(space_id, drop_db_file=drop_db)
    if not ok:
        raise HTTPException(status_code=404, detail="DataSpace 不存在")
    return DataSpaceDeleteResponse(
        success=True, space_id=space_id, db_file_dropped=drop_db,
    )


# ─────────────────────────────────────────────────────────────────────────────
# 端点：上传 + 异步链 ingest+build_kb
# ─────────────────────────────────────────────────────────────────────────────


@router.post("/dataspaces/{space_id}/ingest", response_model=DataSpaceIngestResponse)
async def ingest_dataspace(
    space_id: str,
    background_tasks: BackgroundTasks,
    files: List[UploadFile] = File(default_factory=list),
    archive: Optional[UploadFile] = File(default=None),
    table_name_overrides_json: Optional[str] = Form(default=None),
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    """上传若干 CSV（或一个 .zip）→ 串行跑 ingest + build_kb。

    table_name_overrides_json: JSON 字符串，格式 {"文件stem": "目标表名"}，可选。
    """
    _table_name_overrides: Dict[str, str] = {}
    if table_name_overrides_json:
        try:
            raw = json.loads(table_name_overrides_json)
            if isinstance(raw, dict):
                _table_name_overrides = {str(k): str(v) for k, v in raw.items() if k and v}
        except Exception:  # noqa: BLE001
            pass  # 解析失败时忽略 overrides，使用默认逻辑
    space = _space_or_404(space_id, current_user["id"])

    if not files and archive is None:
        raise HTTPException(status_code=400, detail="必须上传 files 或 archive 之一")
    if files and archive is not None:
        raise HTTPException(status_code=400, detail="files 与 archive 互斥，二选一")

    # 落盘到 batch 目录
    _UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    batch_id = uuid.uuid4().hex
    batch_dir = _UPLOAD_ROOT / space_id / batch_id
    batch_dir.mkdir(parents=True, exist_ok=True)

    accepted: List[str] = []
    total_bytes = 0

    try:
        if archive is not None:
            archive_name = _validate_archive_filename(archive.filename or "")
            archive_path = batch_dir / archive_name
            total_bytes += await _save_upload(
                archive, archive_path, _MAX_SINGLE_FILE_BYTES,
            )
            extracted = _extract_zip_csvs(archive_path, batch_dir)
            archive_path.unlink(missing_ok=True)
            if not extracted:
                raise HTTPException(
                    status_code=400,
                    detail="zip 内未发现 .csv 文件（须扁平结构）",
                )
            if len(extracted) > _MAX_BATCH_FILE_COUNT:
                raise HTTPException(
                    status_code=400,
                    detail=f"zip 内 CSV 数量 {len(extracted)} 超过上限 {_MAX_BATCH_FILE_COUNT}",
                )
            accepted = [p.name for p in extracted]
            total_bytes = sum(p.stat().st_size for p in extracted)
            if total_bytes > _MAX_BATCH_TOTAL_BYTES:
                raise HTTPException(
                    status_code=400,
                    detail=f"zip 解压总大小 {total_bytes} 超过上限 {_MAX_BATCH_TOTAL_BYTES}",
                )
        else:
            if len(files) > _MAX_BATCH_FILE_COUNT:
                raise HTTPException(
                    status_code=400,
                    detail=f"上传文件数 {len(files)} 超过上限 {_MAX_BATCH_FILE_COUNT}",
                )
            for f in files:
                safe_name = _validate_csv_filename(f.filename or "")
                target = batch_dir / safe_name
                size = await _save_upload(f, target, _MAX_SINGLE_FILE_BYTES)
                total_bytes += size
                if total_bytes > _MAX_BATCH_TOTAL_BYTES:
                    raise HTTPException(
                        status_code=400,
                        detail=f"上传总大小超过上限 {_MAX_BATCH_TOTAL_BYTES}",
                    )
                accepted.append(safe_name)

        if not accepted:
            raise HTTPException(status_code=400, detail="没有可处理的 CSV 文件")
    except HTTPException:
        # 上传阶段失败：立即清掉 batch 目录，不留脏
        shutil.rmtree(batch_dir, ignore_errors=True)
        raise
    except Exception as exc:  # noqa: BLE001
        shutil.rmtree(batch_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=f"上传失败: {exc}") from exc

    # 创建任务 + 排队 background
    task_id = uuid.uuid4().hex
    db = core.context_manager.db
    db.create_dataspace_task(task_id, space_id, status="pending")

    report_path = Path(space.db_path).parent / f"{space_id}.import_report.json"
    background_tasks.add_task(
        _run_ingest_chain,
        task_id=task_id,
        space_id=space_id,
        owner_user_id=current_user["id"],
        csv_dir=batch_dir,
        db_path_str=space.db_path,
        report_path_str=str(report_path),
        db_handle=db,
        table_name_overrides=_table_name_overrides,
    )

    return DataSpaceIngestResponse(
        task_id=task_id,
        space_id=space_id,
        status="pending",
        accepted_files=accepted,
    )


@router.post("/dataspaces/{space_id}/upload/chunk")
async def upload_chunk(
    space_id: str,
    upload_id: str = Form(...),
    chunk_index: int = Form(...),
    total_chunks: int = Form(...),
    filename: str = Form(...),
    chunk: UploadFile = File(...),
    current_user=Depends(get_current_user),
):
    """接收单个分块。chunk_index 从 0 开始，total_chunks 为总块数。"""
    _space_or_404(space_id, current_user["id"])

    if not re.fullmatch(r"[0-9a-f]{32}", upload_id):
        raise HTTPException(status_code=400, detail="无效的 upload_id")
    if total_chunks < 1 or total_chunks > 2000:
        raise HTTPException(status_code=400, detail="total_chunks 超出合理范围 [1, 2000]")
    if chunk_index < 0 or chunk_index >= total_chunks:
        raise HTTPException(status_code=400, detail=f"chunk_index {chunk_index} 超出范围 [0, {total_chunks})")

    safe_filename = _validate_csv_filename(filename)
    chunk_dir = _CHUNK_DIR_ROOT / space_id / upload_id
    chunk_dir.mkdir(parents=True, exist_ok=True)

    if chunk_index == 0:
        meta_path = chunk_dir / "meta.json"
        meta_path.write_text(
            json.dumps({"filename": safe_filename, "total_chunks": total_chunks, "created_at": time.time()}),
            encoding="utf-8",
        )

    chunk_path = chunk_dir / f"chunk_{chunk_index:05d}"
    await _save_upload(chunk, chunk_path, _MAX_CHUNK_BYTES)

    return {"upload_id": upload_id, "received": chunk_index, "total": total_chunks}


@router.post("/dataspaces/{space_id}/upload/finalize", response_model=DataSpaceIngestResponse)
async def finalize_chunked_upload(
    space_id: str,
    background_tasks: BackgroundTasks,
    upload_ids_json: str = Form(...),
    table_name_overrides_json: Optional[str] = Form(default=None),
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    """所有分块上传完毕后调用，拼装文件并触发 ingest 链。

    upload_ids_json 格式：[{"upload_id": "...", "filename": "..."}]
    """
    space = _space_or_404(space_id, current_user["id"])

    try:
        uploads_raw = json.loads(upload_ids_json)
        if not isinstance(uploads_raw, list) or not uploads_raw:
            raise ValueError("upload_ids_json 必须是非空数组")
        uploads: List[Dict[str, str]] = []
        for item in uploads_raw:
            if not isinstance(item, dict):
                raise ValueError("每个元素必须是对象")
            uid = str(item.get("upload_id") or "")
            fname = str(item.get("filename") or "")
            if not re.fullmatch(r"[0-9a-f]{32}", uid):
                raise ValueError(f"无效的 upload_id: {uid}")
            safe_fname = _validate_csv_filename(fname)
            uploads.append({"upload_id": uid, "filename": safe_fname})
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"upload_ids_json 解析失败: {exc}") from exc

    _table_name_overrides: Dict[str, str] = {}
    if table_name_overrides_json:
        try:
            raw = json.loads(table_name_overrides_json)
            if isinstance(raw, dict):
                _table_name_overrides = {str(k): str(v) for k, v in raw.items() if k and v}
        except Exception:  # noqa: BLE001
            pass

    _UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    batch_id = uuid.uuid4().hex
    batch_dir = _UPLOAD_ROOT / space_id / batch_id
    batch_dir.mkdir(parents=True, exist_ok=True)

    accepted: List[str] = []

    try:
        total_assembled_bytes = 0
        for upload in uploads:
            uid = upload["upload_id"]
            fname = upload["filename"]
            chunk_dir = _CHUNK_DIR_ROOT / space_id / uid

            if not chunk_dir.exists():
                raise HTTPException(status_code=404, detail=f"upload_id {uid} 不存在或已过期")

            meta_path = chunk_dir / "meta.json"
            if not meta_path.exists():
                raise HTTPException(status_code=400, detail=f"upload_id {uid} 元数据缺失")

            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            total_chunks = int(meta["total_chunks"])

            missing = [i for i in range(total_chunks) if not (chunk_dir / f"chunk_{i:05d}").exists()]
            if missing:
                raise HTTPException(
                    status_code=400,
                    detail=f"文件 {fname} 分块不完整，缺少 {len(missing)} 块（首个: {missing[0]}）",
                )

            file_bytes = sum((chunk_dir / f"chunk_{i:05d}").stat().st_size for i in range(total_chunks))
            total_assembled_bytes += file_bytes
            if total_assembled_bytes > _MAX_CHUNKED_FILE_BYTES:
                raise HTTPException(
                    status_code=400,
                    detail=f"上传总大小超过 {_MAX_CHUNKED_FILE_BYTES} 字节上限",
                )

            assembled_path = batch_dir / fname
            with assembled_path.open("wb") as out:
                for i in range(total_chunks):
                    with (chunk_dir / f"chunk_{i:05d}").open("rb") as inp:
                        shutil.copyfileobj(inp, out, length=4 * 1024 * 1024)

            shutil.rmtree(chunk_dir, ignore_errors=True)
            accepted.append(fname)

    except HTTPException:
        shutil.rmtree(batch_dir, ignore_errors=True)
        raise
    except Exception as exc:
        shutil.rmtree(batch_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=f"分块拼装失败: {exc}") from exc

    _cleanup_stale_chunks()

    task_id = uuid.uuid4().hex
    db = core.context_manager.db
    db.create_dataspace_task(task_id, space_id, status="pending")

    report_path = Path(space.db_path).parent / f"{space_id}.import_report.json"
    background_tasks.add_task(
        _run_ingest_chain,
        task_id=task_id,
        space_id=space_id,
        owner_user_id=current_user["id"],
        csv_dir=batch_dir,
        db_path_str=space.db_path,
        report_path_str=str(report_path),
        db_handle=db,
        table_name_overrides=_table_name_overrides,
    )

    return DataSpaceIngestResponse(
        task_id=task_id,
        space_id=space_id,
        status="pending",
        accepted_files=accepted,
    )


@router.get("/dataspaces/{space_id}/ingest_status", response_model=DataSpaceTaskInfo)
def get_ingest_status(
    space_id: str,
    task_id: str = Query(...),
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    _space_or_404(space_id, current_user["id"])
    row = core.context_manager.db.get_dataspace_task(task_id)
    if row is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if row.get("space_id") != space_id:
        raise HTTPException(status_code=404, detail="任务不属于该 DataSpace")
    return DataSpaceTaskInfo(
        task_id=row["task_id"],
        space_id=row["space_id"],
        status=row["status"],
        started_at=row["started_at"],
        finished_at=row.get("finished_at"),
        error=row.get("error"),
        ingest_summary=_safe_json_loads(row.get("ingest_summary")),
        kb_summary=_safe_json_loads(row.get("kb_summary")),
    )


@router.post("/dataspaces/{space_id}/build_kb", response_model=DataSpaceBuildKBResponse)
def rebuild_kb(
    space_id: str,
    background_tasks: BackgroundTasks,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    """可选入口：在 ingest 完成后强制重建 KB（KB 失败重试用，非默认链路）。"""
    space = _space_or_404(space_id, current_user["id"])
    if not space.ingest_report_path:
        raise HTTPException(status_code=400, detail="DataSpace 尚未完成 ingest，无法重建 KB")

    task_id = uuid.uuid4().hex
    db = core.context_manager.db
    db.create_dataspace_task(task_id, space_id, status="pending")
    background_tasks.add_task(
        _run_build_kb_only, task_id=task_id, space_id=space_id, db_handle=db,
    )
    return DataSpaceBuildKBResponse(
        task_id=task_id, space_id=space_id, status="pending",
    )


# ─────────────────────────────────────────────────────────────────────────────
# 知识图谱可视化端点
# ─────────────────────────────────────────────────────────────────────────────


@router.get("/dataspaces/{space_id}/graph")
def get_relation_graph(
    space_id: str,
    current_user=Depends(get_current_user),
):
    """返回 DataSpace 的表关系图谱数据，供前端 ECharts 渲染交互式 ER 图。

    返回格式：{nodes: [{id, name, category, symbolSize}], edges: [{source, target, label, value}]}
    category 按表名前缀自动推断业务域，symbolSize 按参与的 JOIN 边数加权。
    """
    space = _space_or_404(space_id, current_user["id"])

    graph_path = Path(space.db_path).parent / f"{space_id}.relation_graph.json"
    if not graph_path.exists():
        return {"nodes": [], "edges": []}

    try:
        data = json.loads(graph_path.read_text(encoding="utf-8"))
    except Exception:
        return {"nodes": [], "edges": []}

    edges_raw = data.get("edges") or []

    # ── 收集所有节点（表名） ──────────────────────────────────────────────
    tables: Dict[str, Dict[str, Any]] = {}  # name → {category, degree}
    for e in edges_raw:
        ft = e.get("from_table", "")
        tt = e.get("to_table", "")
        if ft:
            tables.setdefault(ft, {"category": _table_category(ft), "degree": 0})
            tables[ft]["degree"] += 1
        if tt:
            tables.setdefault(tt, {"category": _table_category(tt), "degree": 0})
            tables[tt]["degree"] += 1

    # 尝试从 ingest report 补充未出现边的表（孤立的单表）
    if space.ingest_report_path:
        try:
            report = json.loads(Path(space.ingest_report_path).read_text(encoding="utf-8"))
            for t in (report.get("tables") or []):
                name = t.get("table", "")
                if name and name not in tables:
                    tables[name] = {"category": _table_category(name), "degree": 0}
        except Exception:
            pass

    category_ids: Dict[str, int] = {}
    nodes: List[Dict[str, Any]] = []
    for name, info in tables.items():
        cat = info["category"]
        if cat not in category_ids:
            category_ids[cat] = len(category_ids)
        nodes.append({
            "id": name,
            "name": name,
            "category": category_ids[cat],
            "symbolSize": max(18, min(50, 18 + info["degree"] * 6)),
        })

    edges: List[Dict[str, Any]] = []
    cardinality_style: Dict[str, Dict[str, str]] = {
        "1:1":  {"color": "#54A24B", "dash": "solid"},
        "1:N":  {"color": "#4C78A8", "dash": "solid"},
        "N:1":  {"color": "#4C78A8", "dash": "solid"},
        "N:N":  {"color": "#E45756", "dash": "dashed"},
    }
    for e in edges_raw:
        card = e.get("cardinality", "N:1")
        style = cardinality_style.get(card, {"color": "#999", "dash": "solid"})
        edges.append({
            "source": e.get("from_table", ""),
            "target": e.get("to_table", ""),
            "label": f"{e.get('from_col', '')} → {e.get('to_col', '')}",
            "value": e.get("confidence", 0.5),
            "lineStyle": {
                "color": style["color"],
                "type": style["dash"],
                "width": 1.2 + e.get("confidence", 0.5) * 1.6,
            },
        })

    logger.info("[dataspaces:%s] graph endpoint: nodes=%d edges=%d categories=%d",
                space_id, len(nodes), len(edges), len(category_ids))
    return {
        "nodes": nodes,
        "edges": edges,
        "categories": [{"name": c} for c in sorted(category_ids, key=lambda c: category_ids[c])],
    }


def _table_category(table_name: str) -> str:
    """根据表名前缀推断业务域分类。"""
    t = table_name.lower()
    if t.startswith("dim_"):
        return "维度表"
    if t.startswith("fact_"):
        return "事实表"
    if any(t.startswith(p) for p in ("stg_", "tmp_", "temp_")):
        return "临时/中间表"
    if any(k in t for k in ("user", "account", "member")):
        return "用户"
    if any(k in t for k in ("tenant", "org", "workspace", "team")):
        return "租户与组织"
    if any(k in t for k in ("sub", "pay", "bill", "invoice", "plan", "price")):
        return "付费与订阅"
    if any(k in t for k in ("event", "action", "log", "session", "usage", "activity")):
        return "产品使用行为"
    if any(k in t for k in ("content", "doc", "file", "page", "message", "chat", "comment")):
        return "协作与内容"
    if any(k in t for k in ("ticket", "support", "help", "cs_")):
        return "客户支持"
    if any(k in t for k in ("experiment", "ab_test", "growth", "survey", "nps", "feedback")):
        return "增长与实验"
    if any(k in t for k in ("ai", "ml", "model", "recommend", "predict")):
        return "AI 与调查"
    return "其他"


# ─────────────────────────────────────────────────────────────────────────────
# 内部工具
# ─────────────────────────────────────────────────────────────────────────────


async def _save_upload(
    upload: UploadFile, target: Path, max_bytes: int,
) -> int:
    """流式落盘，超过 max_bytes 立即拒。返回写入字节数。"""
    written = 0
    chunk_size = 1024 * 1024
    with target.open("wb") as f:
        while True:
            chunk = await upload.read(chunk_size)
            if not chunk:
                break
            written += len(chunk)
            if written > max_bytes:
                f.close()
                target.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=400,
                    detail=f"单文件 {target.name} 超过 {max_bytes} 字节",
                )
            f.write(chunk)
    return written


def _extract_zip_csvs(archive_path: Path, target_dir: Path) -> List[Path]:
    """解压 zip，仅保留扁平 .csv 文件。zip slip 防护：拒绝任何 .. / 绝对路径。"""
    extracted: List[Path] = []
    with zipfile.ZipFile(archive_path, "r") as zf:
        for member in zf.infolist():
            name = member.filename
            if member.is_dir():
                continue
            # zip slip 防护
            if name.startswith("/") or ".." in name.split("/") or ".." in name.split("\\"):
                raise HTTPException(status_code=400, detail=f"zip 含非法路径: {name}")
            base = Path(name).name
            if not base.lower().endswith(_ALLOWED_CSV_EXT):
                continue
            # 拒绝 zip 内有目录嵌套的 csv（v3 要求扁平）
            if "/" in name or "\\" in name:
                raise HTTPException(
                    status_code=400,
                    detail=f"zip 必须扁平，发现嵌套路径: {name}",
                )
            try:
                _validate_csv_filename(base)
            except HTTPException:
                raise
            out_path = target_dir / base
            with zf.open(member, "r") as src, out_path.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            extracted.append(out_path)
    return extracted


def _safe_json_loads(text: Optional[str]) -> Optional[Dict[str, Any]]:
    if not text:
        return None
    try:
        v = json.loads(text)
        return v if isinstance(v, dict) else None
    except Exception:  # noqa: BLE001
        return None
