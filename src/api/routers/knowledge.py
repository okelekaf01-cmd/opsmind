"""
知识库文档管理路由
POST   /api/kb/upload
GET    /api/kb/documents?q=&offset=&limit=
DELETE /api/kb/documents/{filename}
"""
import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile

from src.api.deps import get_opsmind_core
from src.api.schemas import (
    DeleteKnowledgeDocumentResponse,
    KnowledgeDocumentInfo,
    KnowledgeDocumentListResponse,
    KnowledgeUploadResponse,
)
from src.main_workflow import KB_DOCS_DIR, OpsMindCore

router = APIRouter()

KB_ALLOWED_EXTENSIONS = {".txt", ".md", ".pdf", ".docx"}


@router.post("/kb/upload", response_model=KnowledgeUploadResponse)
async def upload_knowledge_document(
    file: UploadFile = File(...),
    core: OpsMindCore = Depends(get_opsmind_core),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="文件名不能为空")

    original_name = Path(file.filename).name
    ext = Path(original_name).suffix.lower()
    if ext not in KB_ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"不支持的文件类型: {ext}，仅支持 .txt/.md/.pdf/.docx")

    KB_DOCS_DIR.mkdir(parents=True, exist_ok=True)
    file_path = KB_DOCS_DIR / original_name
    with open(file_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    try:
        result = core.ingest_knowledge_document(str(file_path), source_name=original_name)
    except Exception as e:
        file_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=f"知识库入库失败: {e}")

    return KnowledgeUploadResponse(**result)


@router.get("/kb/documents", response_model=KnowledgeDocumentListResponse)
def list_knowledge_documents(
    q: str = Query("", description="按文件名搜索"),
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    core: OpsMindCore = Depends(get_opsmind_core),
):
    listing = core.list_knowledge_documents(search=q, offset=offset, limit=limit)
    documents = [KnowledgeDocumentInfo(**doc) for doc in listing["documents"]]
    total_chunks = core._ensure_kb_engine().get_stats().get("document_chunks", 0)
    return KnowledgeDocumentListResponse(
        documents=documents,
        total_chunks=total_chunks,
        total_documents=listing["total_documents"],
        offset=listing["offset"],
        limit=listing["limit"],
        has_more=listing["has_more"],
    )


@router.delete("/kb/documents/{filename}", response_model=DeleteKnowledgeDocumentResponse)
def delete_knowledge_document(
    filename: str,
    core: OpsMindCore = Depends(get_opsmind_core),
):
    safe_name = Path(filename).name
    if safe_name != filename:
        raise HTTPException(status_code=400, detail="非法文件名")

    result = core.delete_knowledge_document(safe_name)
    return DeleteKnowledgeDocumentResponse(**result)
