"""
认证工具：密码哈希、输入校验与轻量 JWT。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import time
from datetime import timedelta
from typing import Any, Dict, Optional

import bcrypt

JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_DAYS = 7
PASSWORD_MIN_LENGTH = 8
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PASSWORD_LETTER_PATTERN = re.compile(r"[A-Za-z]")
PASSWORD_DIGIT_PATTERN = re.compile(r"\d")

logger = logging.getLogger(__name__)


class TokenValidationError(Exception):
    """JWT 校验失败。"""


def _is_production_env() -> bool:
    env = (os.getenv("APP_ENV") or "development").strip().lower()
    return env in {"production", "prod"}


def _secret_key() -> str:
    secret = (os.getenv("SECRET_KEY") or "").strip()
    if secret:
        return secret

    if _is_production_env():
        raise RuntimeError("SECRET_KEY 未配置，生产环境无法启用本地认证")

    secret = base64.urlsafe_b64encode(os.urandom(32)).decode("utf-8").rstrip("=")
    os.environ["SECRET_KEY"] = secret
    logger.warning("未检测到 SECRET_KEY，当前使用进程内临时密钥，仅适用于开发环境")
    return secret


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("utf-8")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode((data + padding).encode("utf-8"))


def normalize_email(email: str) -> str:
    normalized = str(email or "").strip().lower()
    if not normalized:
        raise ValueError("邮箱不能为空")
    if len(normalized) > 254 or not EMAIL_PATTERN.fullmatch(normalized):
        raise ValueError("邮箱格式不正确")
    return normalized


def validate_password_strength(password: str) -> str:
    value = str(password or "")
    if len(value) < PASSWORD_MIN_LENGTH:
        raise ValueError(f"密码至少需要 {PASSWORD_MIN_LENGTH} 位")
    if len(value) > 128:
        raise ValueError("密码长度不能超过 128 位")
    if value != value.strip():
        raise ValueError("密码不能以空格开头或结尾")
    if not PASSWORD_LETTER_PATTERN.search(value):
        raise ValueError("密码必须包含字母")
    if not PASSWORD_DIGIT_PATTERN.search(value):
        raise ValueError("密码必须包含数字")
    return value


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(
        str(plain).encode("utf-8"),
        bcrypt.gensalt(),
    ).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(
            str(plain).encode("utf-8"),
            str(hashed).encode("utf-8"),
        )
    except ValueError:
        return False


def create_access_token(user_id: str, expires_delta: Optional[timedelta] = None) -> str:
    now_ts = int(time.time())
    expire_ts = int(
        now_ts + int((expires_delta or timedelta(days=ACCESS_TOKEN_EXPIRE_DAYS)).total_seconds())
    )
    payload = {
        "sub": str(user_id),
        "iat": now_ts,
        "exp": expire_ts,
    }
    header = {
        "alg": JWT_ALGORITHM,
        "typ": "JWT",
    }
    signing_input = ".".join(
        [
            _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8")),
            _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")),
        ]
    )
    signature = hmac.new(
        _secret_key().encode("utf-8"),
        signing_input.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return f"{signing_input}.{_b64url_encode(signature)}"


def decode_token(token: str) -> Dict[str, Any]:
    try:
        header_b64, payload_b64, signature_b64 = token.split(".")
    except ValueError as exc:
        raise TokenValidationError("Token 格式无效") from exc

    signing_input = f"{header_b64}.{payload_b64}"
    expected_signature = hmac.new(
        _secret_key().encode("utf-8"),
        signing_input.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    provided_signature = _b64url_decode(signature_b64)
    if not hmac.compare_digest(expected_signature, provided_signature):
        raise TokenValidationError("Token 签名无效")

    try:
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise TokenValidationError("Token 内容无效") from exc

    if header.get("alg") != JWT_ALGORITHM:
        raise TokenValidationError("Token 算法不受支持")

    exp = payload.get("exp")
    if not isinstance(exp, int) or exp <= int(time.time()):
        raise TokenValidationError("Token 已过期")

    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub.strip():
        raise TokenValidationError("Token 缺少用户标识")

    return payload
