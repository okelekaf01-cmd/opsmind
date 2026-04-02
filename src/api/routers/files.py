"""
文件上传 & 图表静态资源路由
POST /api/files/upload
GET  /api/charts/{filename}
"""
import re
import shutil
import traceback
from pathlib import Path

import pandas as pd
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from src.api.dependencies import get_current_user
from src.api.deps import get_opsmind_core
from src.api.schemas import StructureInfo, UploadResponse
from src.main_workflow import OpsMindCore
from src.services.data_preprocessor import DataPreprocessor

router = APIRouter()

UPLOAD_DIR = Path("./data/uploads")
CHARTS_DIR = Path("./data/exports/charts")
ALLOWED_EXTENSIONS = {".xlsx", ".xls", ".csv"}


@router.post("/files/upload", response_model=UploadResponse)
async def upload_file(
    file: UploadFile = File(...),
    session_id: str = Form(...),
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="文件名不能为空")
    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"不支持的文件类型: {ext}，仅支持 .xlsx/.xls/.csv")

    if not re.fullmatch(
        r"(?:[0-9a-f]{8}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
        session_id,
        re.IGNORECASE,
    ):
        raise HTTPException(status_code=400, detail="无效的 session_id")

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    # 文件名拼接 session_id 前缀，同一会话重复上传会覆盖旧文件
    safe_filename = Path(file.filename).name  # 去掉任何路径前缀
    safe_name = f"{session_id}_{safe_filename}"
    file_path = UPLOAD_DIR / safe_name

    with open(file_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    try:
        df = pd.read_csv(file_path) if ext == ".csv" else pd.read_excel(file_path)
    except Exception as e:
        file_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=f"无法解析文件: {e}")

    try:
        core.set_uploaded_file(str(file_path), session_id, user_id=current_user["id"])
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"set_uploaded_file 失败: {traceback.format_exc()}")

    try:
        preview_df = df.head(5).fillna("")
        preview_df.columns = preview_df.columns.astype(str)
        preview = preview_df.to_dict(orient="records")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"preview 生成失败: {e}")

    # 宽表结构检测
    structure: StructureInfo | None = None
    try:
        preprocessor = DataPreprocessor()
        raw = preprocessor.detect_structure(df)
        structure = StructureInfo(
            needs_attention=raw["needs_attention"],
            format=raw["format"],
            year_cols=[str(c) for c in raw.get("year_cols", [])],
            text_cols=[str(c) for c in raw.get("text_cols", [])],
            nan_cols=[str(c) for c in raw.get("nan_cols", [])],
            unnamed_cols=[str(c) for c in raw.get("unnamed_cols", [])],
            inferred_names={str(k): str(v) for k, v in raw.get("inferred_names", {}).items()},
            suggested_config=raw.get("suggested_config"),
        )
    except Exception:
        pass  # 检测失败不影响上传成功

    return UploadResponse(
        success=True,
        filename=file.filename or "unknown",
        rows=len(df),
        columns=len(df.columns),
        preview=preview,
        structure=structure,
    )


@router.get("/files/{session_id}/info", response_model=UploadResponse)
def get_file_info(
    session_id: str,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    """刷新页面后恢复文件状态：读取会话已关联文件的基本元数据。"""
    file_path_str = core.get_uploaded_file(session_id, user_id=current_user["id"])
    if not file_path_str:
        raise HTTPException(status_code=404, detail="该会话没有关联文件")

    file_path = Path(file_path_str)
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="文件已不存在")

    ext = file_path.suffix.lower()
    try:
        df = pd.read_csv(file_path) if ext == ".csv" else pd.read_excel(file_path)
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"无法解析文件: {e}")

    # 文件名格式为 {session_id}_{原始文件名}，去掉前缀还原
    raw_name = file_path.name
    prefix = f"{session_id}_"
    original_name = raw_name[len(prefix):] if raw_name.startswith(prefix) else raw_name

    preview_df = df.head(5).fillna("")
    preview_df.columns = preview_df.columns.astype(str)

    return UploadResponse(
        success=True,
        filename=original_name,
        rows=len(df),
        columns=len(df.columns),
        preview=preview_df.to_dict(orient="records"),
        structure=None,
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
