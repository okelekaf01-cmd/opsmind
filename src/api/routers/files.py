"""
文件上传 & 图表静态资源路由
POST /api/files/upload
GET  /api/charts/{filename}
"""
import shutil
from pathlib import Path

import pandas as pd
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from src.api.deps import get_opsmind_core
from src.api.schemas import UploadResponse
from src.main_workflow import OpsMindCore

router = APIRouter()

UPLOAD_DIR = Path("./data/uploads")
CHARTS_DIR = Path("./data/exports/charts")
ALLOWED_EXTENSIONS = {".xlsx", ".xls", ".csv"}


@router.post("/files/upload", response_model=UploadResponse)
async def upload_file(
    file: UploadFile = File(...),
    session_id: str = Form(...),
    core: OpsMindCore = Depends(get_opsmind_core),
):
    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"不支持的文件类型: {ext}，仅支持 .xlsx/.xls/.csv")

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    # 文件名拼接 session_id 前缀，同一会话重复上传会覆盖旧文件
    safe_name = f"{session_id}_{file.filename}"
    file_path = UPLOAD_DIR / safe_name

    with open(file_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    try:
        df = pd.read_csv(file_path) if ext == ".csv" else pd.read_excel(file_path)
    except Exception as e:
        file_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=f"无法解析文件: {e}")

    core.set_uploaded_file(str(file_path), session_id)

    return UploadResponse(
        success=True,
        filename=file.filename,
        rows=len(df),
        columns=len(df.columns),
        preview=df.head(5).to_dict(orient="records"),
    )


@router.get("/charts/{filename}")
def get_chart(filename: str):
    # 防止目录穿越攻击
    if ".." in filename or "/" in filename or "\\" in filename:
        raise HTTPException(status_code=400, detail="非法文件名")

    file_path = CHARTS_DIR / filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="图表文件不存在")

    ext = file_path.suffix.lower()
    if ext == ".html":
        media_type = "text/html"
    elif ext == ".png":
        media_type = "image/png"
    else:
        raise HTTPException(status_code=400, detail="不支持的文件类型")

    return FileResponse(str(file_path), media_type=media_type)
