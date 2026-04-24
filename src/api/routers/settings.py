"""
工作台与管理设置路由。

同时保留图表导出路径的兼容更新接口。
"""
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

from src.api.dependencies import get_current_admin_user, get_current_user
from src.api.deps import get_opsmind_core
from src.api.schemas import (
    AdminSettings,
    AdminSettingsUpdate,
    ChartsPathRequest,
    ChartsPathResponse,
    WorkbenchSettings,
    WorkbenchSettingsUpdate,
)
from src.main_workflow import OpsMindCore

router = APIRouter()


@router.get("/settings/workbench", response_model=WorkbenchSettings)
def get_workbench_settings(
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    return WorkbenchSettings(**core.get_workbench_settings(current_user["id"]))


@router.patch("/settings/workbench", response_model=WorkbenchSettings)
def update_workbench_settings(
    body: WorkbenchSettingsUpdate,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    payload = body.model_dump(exclude_none=True) if hasattr(body, "model_dump") else body.dict(exclude_none=True)
    return WorkbenchSettings(**core.update_workbench_settings(current_user["id"], payload))


@router.get("/settings/admin", response_model=AdminSettings)
def get_admin_settings(
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_admin_user),
):
    return AdminSettings(**core.get_admin_settings())


@router.patch("/settings/admin", response_model=AdminSettings)
def update_admin_settings(
    body: AdminSettingsUpdate,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_admin_user),
):
    payload = body.model_dump(exclude_none=True) if hasattr(body, "model_dump") else body.dict(exclude_none=True)
    if "charts_path" in payload:
        raw = str(payload["charts_path"]).strip()
        if not raw:
            raise HTTPException(status_code=422, detail="路径不能为空")
        resolved = Path(raw)
        if ".." in resolved.parts:
            raise HTTPException(status_code=422, detail="路径中不允许包含 '..'")
        payload["charts_path"] = raw
    return AdminSettings(**core.update_admin_settings(current_user["id"], payload))


@router.patch("/settings/charts-path", response_model=ChartsPathResponse)
def update_charts_path(
    body: ChartsPathRequest,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_admin_user),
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


@router.get("/settings/guardrails")
def get_guardrails(
    current_user=Depends(get_current_admin_user),
):
    from src.services.guardrails import get_policy
    return get_policy()


@router.patch("/settings/guardrails")
def update_guardrails(
    body: dict,
    current_user=Depends(get_current_admin_user),
):
    from src.services.guardrails import update_policy
    try:
        updated = update_policy(body)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"策略更新失败: {exc}")
    return updated


@router.get("/settings/features")
def get_features(
    current_user=Depends(get_current_admin_user),
):
    from src.services.guardrails import get_policy
    return get_policy().get("features", {})


@router.patch("/settings/features")
def update_features(
    body: dict,
    current_user=Depends(get_current_admin_user),
):
    from src.services.guardrails import update_policy
    try:
        updated = update_policy({"features": body})
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"功能开关更新失败: {exc}")
    return updated.get("features", {})
