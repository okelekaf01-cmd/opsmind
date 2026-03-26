"""
认证工具：密码哈希与轻量 JWT。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import time
from datetime import timedelta
from pathlib import Path
from typing import Any, Dict, Optional

import bcrypt

JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_DAYS = 7
logger = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = PROJECT_ROOT / ".env"


class TokenValidationError(Exception):
    """JWT 校验失败。"""


def _persist_secret_key(secret: str) -> None:
    ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
    if ENV_FILE.exists():
        content = ENV_FILE.read_text(encoding="utf-8")
        if "SECRET_KEY=" in content:
            return
        prefix = "" if content.endswith("\n") or not content else "\n"
        ENV_FILE.write_text(f"{content}{prefix}SECRET_KEY={secret}\n", encoding="utf-8")
    else:
        ENV_FILE.write_text(f"SECRET_KEY={secret}\n", encoding="utf-8")


def _secret_key() -> str:
    secret = (os.getenv("SECRET_KEY") or "").strip()
    if not secret:
        secret = base64.urlsafe_b64encode(os.urandom(32)).decode("utf-8").rstrip("=")
        _persist_secret_key(secret)
        os.environ["SECRET_KEY"] = secret
        logger.warning("未检测到 SECRET_KEY，已自动生成并写入 .env，请妥善备份。")
    return secret


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("utf-8")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode((data + padding).encode("utf-8"))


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
    expire_ts = int((now_ts + int((expires_delta or timedelta(days=ACCESS_TOKEN_EXPIRE_DAYS)).total_seconds())))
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
