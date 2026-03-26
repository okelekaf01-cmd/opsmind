"""
FastAPI 鉴权依赖。
"""

from __future__ import annotations

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer

from src.api.deps import get_opsmind_core
from src.main_workflow import OpsMindCore
from src.utils.auth import TokenValidationError, decode_token

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


def get_current_user(
    token: str = Depends(oauth2_scheme),
    core: OpsMindCore = Depends(get_opsmind_core),
):
    try:
        payload = decode_token(token)
    except (RuntimeError, TokenValidationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc) or "身份验证失败",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user_id = payload.get("sub")
    user = core.get_user(str(user_id))
    if user is None or not user.get("is_active", False):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户不存在或已停用",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def get_current_admin_user(user=Depends(get_current_user)):
    if not user.get("is_admin", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="当前操作需要管理员权限",
        )
    return user
