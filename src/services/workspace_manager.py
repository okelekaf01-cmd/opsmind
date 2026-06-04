"""
Session workspace 管理：每个 session 拥有独立的 /srv/opsmind/sessions/{sid}/workspace/
目录，作为 inspect_data / run_python / declare_chart 三个新工具之间共享的文件系统。

核心职责：
  - 上传文件时把数据拷贝到 workspace（init_session + adopt_upload）
  - session 销毁时 rm -rf 整个 session 目录
  - 给 declare_chart 等工具解析 workspace-relative 路径（resolve）
  - workspace 配额检查（200MB 默认上限）
  - 给 docker bind-mount 返回 host 路径（host_mount_path）

设计原则：
  - 与现有 jobs 路径并存，不互相影响
  - 路径解析严格防止越界（不允许 .. 跳出 workspace）
  - 失败时只 raise / 返回 None，不静默吞错（让上层决定如何处理）
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# 仅接受 hex / 短 hex / uuid 风格，避免任何路径注入
_SAFE_SID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")

# 200MB 默认 workspace 配额
DEFAULT_QUOTA_MB = int(os.environ.get("WORKSPACE_QUOTA_MB", "200"))


def _default_sessions_base() -> Path:
    """根据平台返回默认的 sessions 根目录。与 sandbox_provider 的 jobs 路径保持同源风格。"""
    base = os.environ.get("SANDBOX_SESSIONS_PATH")
    if base:
        return Path(base)
    if sys.platform == "win32":
        return Path("C:/srv/opsmind/sessions")
    return Path("/srv/opsmind/sessions")


SESSIONS_BASE: Path = _default_sessions_base()


def _validate_session_id(session_id: str) -> str:
    sid = (session_id or "").strip()
    if not sid or not _SAFE_SID_RE.match(sid):
        raise ValueError(f"非法 session_id: {session_id!r}")
    return sid


# ─────────────────────────────────────────────────────────────────────────────
# 生命周期 API
# ─────────────────────────────────────────────────────────────────────────────

def workspace_dir(session_id: str) -> Path:
    """返回 workspace 目录路径（不一定存在）。"""
    sid = _validate_session_id(session_id)
    return SESSIONS_BASE / sid / "workspace"


def init_session(session_id: str) -> Path:
    """创建 workspace 目录（幂等）。返回目录路径。"""
    ws = workspace_dir(session_id)
    ws.mkdir(parents=True, exist_ok=True)
    return ws


def cleanup_session(session_id: str) -> bool:
    """删除整个 session 目录（含 workspace）。幂等。"""
    try:
        sid = _validate_session_id(session_id)
    except ValueError:
        return False
    sess_dir = SESSIONS_BASE / sid
    if not sess_dir.exists():
        return False
    shutil.rmtree(sess_dir, ignore_errors=True)
    logger.info("[workspace] 已清理 session %s", sid[:8])
    return True


def adopt_upload(
    session_id: str,
    source_path: Path,
    target_name: Optional[str] = None,
) -> Path:
    """
    把上传的源文件拷贝到 workspace；xlsx 自动转 csv 方便 LLM pandas 读取。

    target_name 默认 'data.csv'（或保持 parquet 原扩展名）。
    成功返回 workspace 内的绝对路径；失败 raise。
    """
    import pandas as pd

    ws = init_session(session_id)
    src = Path(source_path)
    if not src.is_file():
        raise FileNotFoundError(f"上传源文件不存在: {src}")

    suffix = src.suffix.lower()
    if target_name is None:
        target_name = "data.parquet" if suffix in {".parquet", ".pq"} else "data.csv"
    dest = ws / target_name

    if suffix in {".xlsx", ".xls"}:
        df = pd.read_excel(src)
        df.to_csv(dest, index=False, encoding="utf-8-sig")
    elif suffix == ".csv":
        shutil.copyfile(src, dest)
    elif suffix in {".parquet", ".pq"}:
        shutil.copyfile(src, dest)
    elif suffix == ".tsv":
        df = pd.read_csv(src, sep="\t")
        df.to_csv(dest, index=False, encoding="utf-8-sig")
    else:
        # 兜底：尝试 read_csv
        df = pd.read_csv(src)
        df.to_csv(dest, index=False, encoding="utf-8-sig")

    logger.info("[workspace] adopt_upload %s → %s", src.name, dest)
    return dest


# ─────────────────────────────────────────────────────────────────────────────
# 路径解析 / 查询 API
# ─────────────────────────────────────────────────────────────────────────────

def resolve(session_id: str, relative_path: str) -> Path:
    """
    把 workspace-relative 路径解析为绝对路径，并防止越界（.. 跳出）。

    raise ValueError 表示越界或路径为空。
    返回的 Path 不保证存在，只保证在 workspace 内。
    """
    ws = workspace_dir(session_id).resolve()
    raw = str(relative_path or "").strip()
    if not raw:
        raise ValueError("workspace 路径不能为空")
    # 拒绝任何绝对路径（让 LLM 习惯只写相对路径）
    if raw.startswith("/") or raw.startswith("\\") or (len(raw) > 1 and raw[1] == ":"):
        raise ValueError(f"workspace 路径必须相对：{relative_path!r}")
    candidate = (ws / raw).resolve()
    try:
        candidate.relative_to(ws)
    except ValueError as exc:
        raise ValueError(f"路径越界（必须在 workspace 内）: {relative_path!r}") from exc
    return candidate


def list_files(session_id: str) -> List[Dict[str, Any]]:
    """列出 workspace 根目录下的文件（不递归）。"""
    ws = workspace_dir(session_id)
    if not ws.exists():
        return []
    items: List[Dict[str, Any]] = []
    for entry in sorted(ws.iterdir()):
        if not entry.is_file():
            continue
        try:
            size = entry.stat().st_size
        except OSError:
            continue
        items.append({
            "name": entry.name,
            "size_bytes": int(size),
            "size_mb": round(size / 1024 / 1024, 3),
        })
    return items


def workspace_size_mb(session_id: str) -> float:
    """计算 workspace 已用空间（MB），含子目录递归。"""
    ws = workspace_dir(session_id)
    if not ws.exists():
        return 0.0
    total = 0
    for root, _dirs, files in os.walk(ws):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                continue
    return round(total / 1024 / 1024, 3)


def check_quota(session_id: str, limit_mb: Optional[float] = None) -> Optional[str]:
    """超额时返回错误描述字符串，否则 None。"""
    limit = float(limit_mb if limit_mb is not None else DEFAULT_QUOTA_MB)
    used = workspace_size_mb(session_id)
    if used > limit:
        return f"workspace 已使用 {used:.1f}MB，超过配额 {limit:.0f}MB；请删除中间 parquet 后重试"
    return None


def host_mount_path(session_id: str) -> str:
    """返回供 docker bind-mount 使用的 host 端字符串路径（统一斜杠）。"""
    sid = _validate_session_id(session_id)
    return str((SESSIONS_BASE / sid / "workspace").resolve()).replace("\\", "/")
