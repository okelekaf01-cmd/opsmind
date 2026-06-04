"""
文件上传、图表预览与导出下载路由。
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
from src.utils.chat_assets import resolve_charts_dir

router = APIRouter()

UPLOAD_DIR = Path("./data/uploads")
ALLOWED_EXTENSIONS = {".xlsx", ".xls", ".csv"}
PREVIEWABLE_ASSET_EXTENSIONS = {".html", ".png", ".svg"}
DOWNLOADABLE_ASSET_EXTENSIONS = {".html", ".png", ".svg", ".xlsx", ".xls", ".csv"}


def _validate_asset_filename(filename: str) -> str:
    safe_name = Path(filename).name
    if (
        not safe_name
        or safe_name != filename
        or ".." in filename
        or "/" in filename
        or "\\" in filename
    ):
        raise HTTPException(status_code=400, detail="非法文件名")
    return safe_name


def _resolve_asset_path(filename: str, charts_path: str) -> Path:
    safe_name = _validate_asset_filename(filename)
    return resolve_charts_dir(charts_path) / safe_name


def _media_type_for_asset(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".html":
        return "text/html"
    if ext == ".png":
        return "image/png"
    if ext == ".svg":
        return "image/svg+xml"
    if ext == ".xlsx":
        return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    if ext == ".xls":
        return "application/vnd.ms-excel"
    if ext == ".csv":
        return "text/csv"
    return "application/octet-stream"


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
    safe_filename = Path(file.filename).name
    safe_name = f"{session_id}_{safe_filename}"
    file_path = UPLOAD_DIR / safe_name

    with open(file_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    try:
        df = pd.read_csv(file_path) if ext == ".csv" else pd.read_excel(file_path)
    except Exception as exc:
        file_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=f"无法解析文件: {exc}")

    try:
        core.set_uploaded_file(str(file_path), session_id, user_id=current_user["id"])
    except Exception:
        raise HTTPException(status_code=500, detail=f"set_uploaded_file 失败: {traceback.format_exc()}")

    # 新链路：把数据落到 session workspace，让 inspect_data / run_python / declare_chart 可见
    try:
        from src.services import workspace_manager
        workspace_manager.adopt_upload(session_id, file_path)
    except Exception as _ws_exc:  # workspace 落地失败不阻塞主上传流程
        import logging as _logging
        _logging.getLogger(__name__).warning(
            "[upload] workspace adopt 失败 (session=%s): %s", session_id, _ws_exc,
        )

    try:
        preview_df = df.head(5).fillna("")
        preview_df.columns = preview_df.columns.astype(str)
        preview = preview_df.to_dict(orient="records")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"preview 生成失败: {exc}")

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
        pass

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
    file_path_str = core.get_uploaded_file(session_id, user_id=current_user["id"])
    if not file_path_str:
        raise HTTPException(status_code=404, detail="该会话没有关联文件")

    file_path = Path(file_path_str)
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="文件已不存在")

    ext = file_path.suffix.lower()
    try:
        df = pd.read_csv(file_path) if ext == ".csv" else pd.read_excel(file_path)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"无法解析文件: {exc}")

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
def get_chart(
    filename: str,
    core: OpsMindCore = Depends(get_opsmind_core),
):
    file_path = _resolve_asset_path(filename, core.charts_path)
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="图表文件不存在")

    if file_path.suffix.lower() not in PREVIEWABLE_ASSET_EXTENSIONS:
        raise HTTPException(status_code=400, detail="不支持的文件类型")

    return FileResponse(str(file_path), media_type=_media_type_for_asset(file_path))


@router.get("/downloads/{filename}")
def download_asset(
    filename: str,
    core: OpsMindCore = Depends(get_opsmind_core),
):
    file_path = _resolve_asset_path(filename, core.charts_path)
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="导出文件不存在")

    if file_path.suffix.lower() not in DOWNLOADABLE_ASSET_EXTENSIONS:
        raise HTTPException(status_code=400, detail="不支持的导出文件类型")

    return FileResponse(
        str(file_path),
        media_type=_media_type_for_asset(file_path),
        filename=file_path.name,
        headers={"Content-Disposition": f'attachment; filename="{file_path.name}"'},
    )
