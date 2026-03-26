"""
认证与当前用户路由
"""

from fastapi import APIRouter, Depends, HTTPException

from src.api.dependencies import get_current_user
from src.api.deps import get_opsmind_core
from src.api.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    LoginResponse,
    LogoutResponse,
    UpdateProfileRequest,
    UserInfo,
)
from src.main_workflow import OpsMindCore

router = APIRouter()


@router.post("/auth/login", response_model=LoginResponse)
def login(
    body: LoginRequest,
    core: OpsMindCore = Depends(get_opsmind_core),
):
    try:
        payload = core.login(body.email, body.password)
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    return LoginResponse(**payload)


@router.post("/auth/logout", response_model=LogoutResponse)
def logout():
    return LogoutResponse(success=True)


@router.get("/auth/me", response_model=UserInfo)
def me(user=Depends(get_current_user)):
    public_user = dict(user)
    public_user.pop("password_hash", None)
    return UserInfo(**public_user)


@router.patch("/auth/me", response_model=UserInfo)
def update_me(
    body: UpdateProfileRequest,
    user=Depends(get_current_user),
    core: OpsMindCore = Depends(get_opsmind_core),
):
    try:
        payload = core.update_profile(user["id"], body.display_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return UserInfo(**payload)


@router.post("/auth/change-password")
def change_password(
    body: ChangePasswordRequest,
    user=Depends(get_current_user),
    core: OpsMindCore = Depends(get_opsmind_core),
):
    try:
        success = core.change_password(user["id"], body.old_password, body.new_password)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"success": bool(success)}


# TODO: OAuth callback
# POST /api/auth/oauth/{provider}
