"""
系统设置路由
PATCH /api/settings/charts-path  ← 更新图表保存路径
"""
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

from src.api.deps import get_opsmind_core
from src.api.schemas import ChartsPathRequest, ChartsPathResponse
from src.main_workflow import OpsMindCore

router = APIRouter()


@router.patch("/settings/charts-path", response_model=ChartsPathResponse)
def update_charts_path(
    body: ChartsPathRequest,
    core: OpsMindCore = Depends(get_opsmind_core),
):
    """
    更新图表保存路径。

    安全校验：
    - 路径中不允许出现 '..' 组件，防止目录穿越
    - 路径必须是有效字符串（非空）
    """
    raw = body.path.strip()
    if not raw:
        raise HTTPException(status_code=422, detail="路径不能为空")

    # 防止目录穿越
    resolved = Path(raw)
    if ".." in resolved.parts:
        raise HTTPException(status_code=422, detail="路径中不允许包含 '..'")

    try:
        core.set_charts_path(raw)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"路径设置失败: {e}")

    return ChartsPathResponse(success=True, path=raw)
