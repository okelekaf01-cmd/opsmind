"""
数据库连接敏感字段加解密工具。
"""

import logging
import os
from pathlib import Path

from cryptography.fernet import Fernet

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = PROJECT_ROOT / ".env"


def _persist_generated_key(key: str) -> None:
    ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
    if ENV_FILE.exists():
        content = ENV_FILE.read_text(encoding="utf-8")
        if "DB_ENCRYPTION_KEY=" in content:
            return
        prefix = "" if content.endswith("\n") or not content else "\n"
        ENV_FILE.write_text(
            f"{content}{prefix}DB_ENCRYPTION_KEY={key}\n",
            encoding="utf-8",
        )
    else:
        ENV_FILE.write_text(f"DB_ENCRYPTION_KEY={key}\n", encoding="utf-8")


def _get_or_create_key() -> str:
    key = (os.getenv("DB_ENCRYPTION_KEY") or "").strip()
    if key:
        return key

    generated = Fernet.generate_key().decode("utf-8")
    _persist_generated_key(generated)
    os.environ["DB_ENCRYPTION_KEY"] = generated
    logger.warning(
        "未检测到 DB_ENCRYPTION_KEY，已自动生成并写入 .env，请妥善备份该密钥。"
    )
    return generated


def get_fernet() -> Fernet:
    key = _get_or_create_key()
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
