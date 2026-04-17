"""
认证与当前用户路由
"""

from fastapi import APIRouter, Depends, HTTPException

from src.api.dependencies import get_current_admin_user, get_current_user
from src.api.deps import get_opsmind_core
from src.api.schemas import (
    AdminResetPasswordRequest,
    AdminUserUpdateRequest,
    ChangePasswordRequest,
    LoginRequest,
    LoginResponse,
    LogoutResponse,
    RegisterRequest,
    RegisterResponse,
    SendEmailCodeRequest,
    SendEmailCodeResponse,
    SuccessResponse,
    UpdateProfileRequest,
    UserListResponse,
    UserInfo,
    VerifyEmailRequest,
)
from src.main_workflow import OpsMindCore

router = APIRouter()


@router.post("/auth/send-email-code", response_model=SendEmailCodeResponse)
def send_email_code(
    body: SendEmailCodeRequest,
    core: OpsMindCore = Depends(get_opsmind_core),
):
    try:
        core.send_email_code(body.email)
    except ValueError as exc:
        detail = str(exc)
        status_code = 409 if "已被注册" in detail else 400
        raise HTTPException(status_code=status_code, detail=detail) from exc
    return SendEmailCodeResponse(success=True)


@router.post("/auth/register", response_model=LoginResponse, status_code=200)
def register(
    body: RegisterRequest,
    core: OpsMindCore = Depends(get_opsmind_core),
):
    try:
        payload = core.register_user(
            body.email,
            body.password,
            body.display_name,
            body.code,
        )
    except ValueError as exc:
        detail = str(exc)
        status_code = 409 if "已被注册" in detail else 400
        raise HTTPException(status_code=status_code, detail=detail) from exc
    return LoginResponse(**payload)


@router.post("/auth/verify-email", response_model=LoginResponse)
def verify_email(
    body: VerifyEmailRequest,
    core: OpsMindCore = Depends(get_opsmind_core),
):
    try:
        payload = core.verify_email(body.token)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return LoginResponse(**payload)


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


@router.get("/auth/admin/users", response_model=UserListResponse)
def list_users(
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_admin_user),
):
    try:
        users = core.list_users(current_user["id"])
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return UserListResponse(users=[UserInfo(**user) for user in users])


@router.patch("/auth/admin/users/{user_id}", response_model=UserInfo)
def update_user(
    user_id: str,
    body: AdminUserUpdateRequest,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_admin_user),
):
    payload = body.model_dump(exclude_none=True) if hasattr(body, "model_dump") else body.dict(exclude_none=True)
    if not payload:
        raise HTTPException(status_code=400, detail="至少需要提供一个可更新字段")
    try:
        user = core.admin_update_user(current_user["id"], user_id, **payload)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        detail = str(exc)
        status_code = 404 if "不存在" in detail else 400
        raise HTTPException(status_code=status_code, detail=detail) from exc
    return UserInfo(**user)


@router.post("/auth/admin/users/{user_id}/reset-password", response_model=SuccessResponse)
def reset_user_password(
    user_id: str,
    body: AdminResetPasswordRequest,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_admin_user),
):
    try:
        success = core.admin_reset_user_password(current_user["id"], user_id, body.new_password)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        detail = str(exc)
        status_code = 404 if "不存在" in detail else 400
        raise HTTPException(status_code=status_code, detail=detail) from exc
    return SuccessResponse(success=bool(success))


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
