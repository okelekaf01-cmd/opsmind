"""
知识库文档管理路由

兼容旧接口：
- POST   /api/kb/upload
- GET    /api/kb/documents?q=&offset=&limit=
- DELETE /api/kb/documents/{filename}

新增能力：
- POST   /api/kb/documents
- PATCH  /api/kb/documents/{doc_id}
- GET    /api/kb/documents/{doc_id}/chunks
- GET    /api/kb/categories
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, UploadFile

from src.api.dependencies import get_current_user
from src.api.deps import get_opsmind_core
from src.main_workflow import KB_DOCS_DIR, OpsMindCore
from src.services.kb_ingestor import KBIngestor

router = APIRouter()

KB_ALLOWED_EXTENSIONS = {".txt", ".md", ".pdf", ".docx"}


def _get_kb_service(core: OpsMindCore) -> KBIngestor:
    return KBIngestor(core._ensure_kb_engine(), docs_dir=str(KB_DOCS_DIR))


def _normalize_document_payload(document: Dict[str, Any]) -> Dict[str, Any]:
    payload = dict(document or {})
    if "doc_id" in payload and "id" not in payload:
        payload["id"] = payload.pop("doc_id")
    return payload


def _sync_document_record(core: OpsMindCore, document: Dict[str, Any]) -> Dict[str, Any]:
    normalized = _normalize_document_payload(document)
    db = core.context_manager.db
    doc_id = normalized["id"]
    existing = db.get_kb_document(doc_id)
    payload = {
        "filename": normalized["filename"],
        "display_name": normalized.get("display_name") or normalized["filename"],
        "collection_type": normalized.get("collection_type") or "enterprise",
        "category": normalized.get("category"),
        "tags": normalized.get("tags") or [],
        "status": normalized.get("status") or "ready",
        "chunk_count": int(normalized.get("chunk_count") or 0),
        "uploaded_by": normalized.get("uploaded_by") or None,
        "error_message": normalized.get("error_message"),
        "size_bytes": normalized.get("size_bytes"),
        "stored_path": str(KB_DOCS_DIR / normalized["filename"]),
    }
    if existing:
        db.update_kb_document(doc_id, **payload)
        record = db.get_kb_document(doc_id)
    else:
        record = db.create_kb_document(doc_id=doc_id, **payload)
    return _normalize_document_payload(record or normalized)


def _can_read_document(document: Dict[str, Any], current_user: Dict[str, Any]) -> bool:
    collection_type = str(document.get("collection_type") or "enterprise")
    if collection_type == "system":
        return True
    return str(document.get("uploaded_by") or "") == str(current_user["id"])


def _can_write_document(document: Dict[str, Any], current_user: Dict[str, Any]) -> bool:
    collection_type = str(document.get("collection_type") or "enterprise")
    if collection_type == "system":
        return bool(current_user.get("is_admin"))
    return str(document.get("uploaded_by") or "") == str(current_user["id"])


def _resolve_document_or_404(core: OpsMindCore, identifier: str) -> Dict[str, Any]:
    document = _get_kb_service(core).get_document(identifier)
    if not document:
        raise HTTPException(status_code=404, detail="知识库文档不存在")
    return _normalize_document_payload(document)


def _validate_upload_file(file: UploadFile) -> str:
    if not file.filename:
        raise HTTPException(status_code=400, detail="文件名不能为空")

    original_name = Path(file.filename).name
    ext = Path(original_name).suffix.lower()
    if ext not in KB_ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件类型: {ext}，仅支持 .txt/.md/.pdf/.docx",
        )
    return original_name


def _persist_upload(file: UploadFile, filename: str) -> Path:
    KB_DOCS_DIR.mkdir(parents=True, exist_ok=True)
    file_path = KB_DOCS_DIR / filename
    with open(file_path, "wb") as output:
        shutil.copyfileobj(file.file, output)
    return file_path


def _looks_like_legacy_filename(identifier: str) -> bool:
    safe_name = Path(identifier).name
    return safe_name == identifier and Path(safe_name).suffix.lower() in KB_ALLOWED_EXTENSIONS


@router.post("/kb/upload")
async def upload_knowledge_document(
    file: UploadFile = File(...),
    display_name: Optional[str] = Form(None),
    category: Optional[str] = Form(None),
    tags: Optional[str] = Form(None),
    collection_type: str = Form("enterprise"),
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    original_name = _validate_upload_file(file)
    file_path = _persist_upload(file, original_name)

    if collection_type == "system" and not current_user.get("is_admin"):
        raise HTTPException(status_code=403, detail="仅管理员可上传系统内置知识库文档")

    use_legacy_path = not any([display_name, category, tags]) and collection_type == "enterprise"

    try:
        if use_legacy_path:
            result = core.ingest_knowledge_document(str(file_path), source_name=original_name)
            core.context_manager.db.create_kb_document(
                filename=original_name,
                display_name=display_name or original_name,
                collection_type=collection_type,
                category=category,
                tags=[],
                status="ready",
                chunk_count=int(result.get("chunks_added") or 0),
                uploaded_by=current_user["id"],
                size_bytes=file_path.stat().st_size,
                stored_path=str(file_path),
            )
        else:
            result = _get_kb_service(core).ingest_document(
                str(file_path),
                source_name=original_name,
                display_name=display_name,
                category=category,
                tags=tags,
                collection_type=collection_type,
                uploaded_by=current_user["id"],
            )
    except Exception as exc:
        file_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=f"知识库入库失败: {exc}") from exc

    if result.get("document"):
        result["document"] = _sync_document_record(core, result["document"])
        result["document_id"] = result["document"]["id"]
        result["status"] = result["document"].get("status")
    return result


@router.post("/kb/documents")
async def create_knowledge_document(
    file: UploadFile = File(...),
    display_name: Optional[str] = Form(None),
    category: Optional[str] = Form(None),
    tags: Optional[str] = Form(None),
    collection_type: str = Form("enterprise"),
    status: str = Form("ready"),
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    original_name = _validate_upload_file(file)
    file_path = _persist_upload(file, original_name)

    if collection_type == "system" and not current_user.get("is_admin"):
        raise HTTPException(status_code=403, detail="仅管理员可上传系统内置知识库文档")

    try:
        result = _get_kb_service(core).ingest_document(
            str(file_path),
            source_name=original_name,
            display_name=display_name,
            category=category,
            tags=tags,
            collection_type=collection_type,
            status=status,
            uploaded_by=current_user["id"],
        )
    except Exception as exc:
        file_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=f"知识库入库失败: {exc}") from exc

    if result.get("document"):
        result["document"] = _sync_document_record(core, result["document"])
        result["document_id"] = result["document"]["id"]
        result["status"] = result["document"].get("status")
    return result


@router.get("/kb/documents")
def list_knowledge_documents(
    q: str = Query("", description="按文件名搜索"),
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    category: str = Query("", description="按分类过滤"),
    tags: str = Query("", description="按标签过滤，逗号分隔"),
    status: str = Query("", description="按状态过滤"),
    collection_type: str = Query("", description="按 collection_type 过滤"),
    detailed: bool = Query(False, description="返回 richer metadata 结构"),
    include_missing: bool = Query(True, description="是否包含文件已缺失但向量仍存在的文档"),
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    existing_listing = core.context_manager.db.list_kb_documents(
        search="",
        offset=0,
        limit=1,
        viewer_user_id=current_user["id"],
        include_all=False,
    )
    if existing_listing["total_documents"] == 0:
        service_listing = _get_kb_service(core).list_documents(search="", filters={}, offset=0, limit=500)
        for document in service_listing["documents"]:
            normalized = _normalize_document_payload(document)
            if _can_read_document(normalized, current_user):
                _sync_document_record(core, normalized)

    use_legacy_path = (
        not any([category, tags, status, collection_type, detailed])
        and include_missing is True
    )

    if use_legacy_path:
        listing = core.list_knowledge_documents(search=q, offset=offset, limit=limit)
        listing["total_chunks"] = core._ensure_kb_engine().get_stats().get("document_chunks", 0)
        return listing

    del include_missing
    tag_filter = next(
        (part.strip() for part in tags.split(",") if part.strip()),
        None,
    )
    listing = core.context_manager.db.list_kb_documents(
        search=q,
        offset=offset,
        limit=limit,
        category=category or None,
        tag=tag_filter,
        status=status or None,
        collection_type=collection_type or None,
        viewer_user_id=current_user["id"],
        include_all=False,
    )
    listing["documents"] = [_normalize_document_payload(document) for document in listing["documents"]]
    return listing


@router.get("/kb/categories")
def list_knowledge_categories(
    status: str = Query("", description="按状态过滤"),
    collection_type: str = Query("", description="按 collection_type 过滤"),
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    listing = core.context_manager.db.list_kb_documents(
        search="",
        offset=0,
        limit=10000,
        status=status or None,
        collection_type=collection_type or None,
        viewer_user_id=current_user["id"],
        include_all=False,
    )
    categories = sorted(
        {
            str(document["category"]).strip()
            for document in listing["documents"]
            if document.get("category")
        }
    )
    return {"categories": categories}


@router.get("/kb/documents/{doc_id}/chunks")
def list_knowledge_document_chunks(
    doc_id: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    include_content: bool = Query(True),
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    document = _resolve_document_or_404(core, doc_id)
    if not _can_read_document(document, current_user):
        raise HTTPException(status_code=403, detail="无权查看该知识库文档")
    try:
        result = _get_kb_service(core).list_document_chunks(
            doc_id,
            offset=offset,
            limit=limit,
            include_content=include_content,
        )
        result["document"] = _sync_document_record(core, result["document"])
        return result
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/kb/documents/{doc_id}")
def update_knowledge_document(
    doc_id: str,
    payload: Dict[str, Any] = Body(..., description="支持 display_name/category/tags/status/collection_type/extra_metadata"),
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    document = _resolve_document_or_404(core, doc_id)
    if not _can_write_document(document, current_user):
        raise HTTPException(status_code=403, detail="无权修改该知识库文档")
    try:
        result = _get_kb_service(core).update_document(doc_id, payload)
        if result.get("document"):
            result["document"] = _sync_document_record(core, result["document"])
        return result
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/kb/documents/{filename}")
def delete_knowledge_document(
    filename: str,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    if _looks_like_legacy_filename(filename):
        safe_name = Path(filename).name
        if safe_name != filename:
            raise HTTPException(status_code=400, detail="非法文件名")
        return core.delete_knowledge_document(safe_name)

    try:
        document = _resolve_document_or_404(core, filename)
        if not _can_write_document(document, current_user):
            raise HTTPException(status_code=403, detail="无权删除该知识库文档")
        result = _get_kb_service(core).delete_document(filename)
        core.context_manager.db.delete_kb_document(document["id"])
        result["document_id"] = document["id"]
        return result
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
