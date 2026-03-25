"""
数据库连接敏感字段加解密工具。

约束：
- 仅在显式配置 DB_ENCRYPTION_KEY 时工作
- 不在运行时自动改写 .env，避免服务环境中的密钥漂移
"""

import os

from cryptography.fernet import Fernet


def get_fernet() -> Fernet:
    key = (os.getenv("DB_ENCRYPTION_KEY") or "").strip()
    if not key:
        raise RuntimeError(
            "缺少 DB_ENCRYPTION_KEY，无法保存数据库连接密码。"
            "请先在环境变量中配置一个 Fernet 密钥。"
        )

    try:
        return Fernet(key.encode("utf-8"))
    except Exception as exc:
        raise RuntimeError(
            "DB_ENCRYPTION_KEY 格式无效，请提供合法的 Fernet 密钥。"
        ) from exc


def encrypt(plaintext: str) -> str:
    return get_fernet().encrypt(str(plaintext).encode("utf-8")).decode("utf-8")


def decrypt(ciphertext: str) -> str:
    return get_fernet().decrypt(str(ciphertext).encode("utf-8")).decode("utf-8")
