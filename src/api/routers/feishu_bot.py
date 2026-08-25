"""飞书 Bot 接收 endpoint（周期 5 + PRD 深度集成）。

PRD 周期 5：webhook + 鉴权 + 消息解析 + 异步任务调度。
PRD 深度集成：斜杠命令 + SQLite 持久化绑定 + 三级降级回复 + 加密事件解密。

端点：
  POST /api/feishu/bot/event   飞书事件订阅回调（含 URL 校验握手 + 消息事件）

设计约束（与 PRD 周期 5 用户决策对齐）：
  - **不引新依赖**：FastAPI BackgroundTasks 异步调度，不要 Celery / Redis
  - **加密支持**：配置 FEISHU_ENCRYPT_KEY 后可解密 AES-256-CBC 加密事件（Sub-D1）
  - **群聊须 @bot**：从 event.message.mentions 检查 @_user_<bot_open_id>（决策 1）
  - **默认 fast 模式**：deep 含 run_code 沙箱在群里 UX 差（决策 3）
  - **斜杠命令**：/bind /status /unbind /import（Sub-A1 / Sub-C2c）
  - **三级降级回复**：卡片 → 文本 → 文件（Sub-A3）
  - **SQLite 持久化绑定**：data/feishu_state.db（Sub-A2）

环境变量（可选；未配置时走 mock）：
  - FEISHU_APP_ID / FEISHU_APP_SECRET（已被 feishu_pusher.py 使用）
  - FEISHU_VERIFICATION_TOKEN  飞书后台事件订阅的 Verification Token
  - FEISHU_BOT_OPEN_ID         Bot 自身的 open_id（群聊 @ 检测必填，p2p 单聊可空）
  - FEISHU_ENCRYPT_KEY         飞书加密事件 AES 解密密钥（Sub-D1）
  - WEB_BASE_URL               前端 URL，用于卡片按钮链接（默认 http://localhost:3000）

会话映射：
  - chat_id ↔ session 一对一（用户决策 1，群聊接受多人混合）
  - SQLite 持久化（data/feishu_state.db），重启后恢复（Sub-A2）
  - _CHAT_TO_SESSION 进程级读缓存（重启后从 DB 恢复）
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request

from src.api.deps import get_opsmind_core, get_query_runtime
from src.main_workflow import OpsMindCore
from src.runtime import (
    Principal,
    QueryRequest,
    QueryRuntime,
    QueryRuntimeClient,
    project_legacy_result,
)

logger = logging.getLogger(__name__)

router = APIRouter()


# ─────────────────────────────────────────────────────────────────────────────
# 配置
# ─────────────────────────────────────────────────────────────────────────────


_VERIFICATION_TOKEN = os.getenv("FEISHU_VERIFICATION_TOKEN", "")
_BOT_OPEN_ID = os.getenv("FEISHU_BOT_OPEN_ID", "")
_TEXT_LEN_THRESHOLD = 1500   # Sub-A3 Tier 2 截断长度
_WEB_BASE_URL = os.getenv("WEB_BASE_URL", "http://localhost:3000")

# chat_id -> session_id 进程级读缓存（Sub-A2：重启从 DB 恢复）
_CHAT_TO_SESSION: Dict[str, str] = {}
_CHAT_TO_SESSION_LOCK = threading.Lock()


# ─────────────────────────────────────────────────────────────────────────────
# Sub-A2：SQLite 持久化（feishu_bindings）
# ─────────────────────────────────────────────────────────────────────────────

_STATE_DB_PATH = Path("data/feishu_state.db")

_FEISHU_STATE_SCHEMA = """
CREATE TABLE IF NOT EXISTS feishu_bindings (
    chat_id     TEXT PRIMARY KEY,
    space_id    TEXT,
    session_id  TEXT,
    bound_at    REAL,
    updated_at  REAL
);
"""


class _FeishuStateDB:
    """feishu_state.db CRUD — 线程安全。"""

    def __init__(self, db_path: Path = _STATE_DB_PATH) -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        self._init()

    def _init(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.executescript(_FEISHU_STATE_SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def get(self, chat_id: str) -> Optional[sqlite3.Row]:
        with self._lock, self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM feishu_bindings WHERE chat_id = ?", (chat_id,)
            ).fetchone()
        return row

    def upsert_session(self, chat_id: str, session_id: str) -> None:
        """写入/更新 session_id，保留现有 space_id。"""
        now = time.time()
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT INTO feishu_bindings (chat_id, session_id, bound_at, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET
                    session_id = excluded.session_id,
                    updated_at = excluded.updated_at
                """,
                (chat_id, session_id, now, now),
            )

    def bind_space(self, chat_id: str, space_id: str) -> None:
        """绑定 DataSpace，保留现有 session_id。"""
        now = time.time()
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT INTO feishu_bindings (chat_id, space_id, bound_at, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET
                    space_id = excluded.space_id,
                    bound_at = excluded.bound_at,
                    updated_at = excluded.updated_at
                """,
                (chat_id, space_id, now, now),
            )

    def unbind_space(self, chat_id: str) -> None:
        """清除 space_id（session_id 保留，避免历史丢失）。"""
        now = time.time()
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                UPDATE feishu_bindings SET space_id = NULL, updated_at = ?
                WHERE chat_id = ?
                """,
                (now, chat_id),
            )

    def restore_session_cache(self) -> Dict[str, str]:
        """从 DB 恢复 chat_id → session_id 映射（重启时调用）。"""
        with self._lock, self._conn() as conn:
            rows = conn.execute(
                "SELECT chat_id, session_id FROM feishu_bindings WHERE session_id IS NOT NULL"
            ).fetchall()
        return {row["chat_id"]: row["session_id"] for row in rows}


# 全局实例（延迟初始化以避免模块加载时就创建目录）
_state_db: Optional[_FeishuStateDB] = None
_state_db_lock = threading.Lock()


def _get_state_db() -> _FeishuStateDB:
    global _state_db
    if _state_db is None:
        with _state_db_lock:
            if _state_db is None:
                _state_db = _FeishuStateDB()
                # 从 DB 恢复进程级缓存
                cached = _state_db.restore_session_cache()
                with _CHAT_TO_SESSION_LOCK:
                    _CHAT_TO_SESSION.update(cached)
                logger.info(
                    "[feishu_bot] 从 DB 恢复 %d 个 chat→session 映射", len(cached)
                )
    return _state_db


# ─────────────────────────────────────────────────────────────────────────────
# Sub-D1：AES-256-CBC 解密飞书加密事件
# ─────────────────────────────────────────────────────────────────────────────


def _decrypt_feishu_event(encrypted: str, encrypt_key: str) -> Dict[str, Any]:
    """AES-256-CBC 解密飞书加密事件。

    key = SHA-256(encrypt_key) 的前 32 字节
    密文 = Base64 解码后，前 16 字节是 IV，其余是密文
    """
    import base64
    import hashlib
    import json as _json

    from cryptography.hazmat.backends import default_backend
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    key = hashlib.sha256(encrypt_key.encode("utf-8")).digest()  # 32 bytes
    cipher_bytes = base64.b64decode(encrypted)
    iv = cipher_bytes[:16]
    ct = cipher_bytes[16:]

    cipher = Cipher(algorithms.AES(key), modes.CBC(iv), backend=default_backend())
    decryptor = cipher.decryptor()
    plaintext = decryptor.update(ct) + decryptor.finalize()
    # PKCS7 去填充
    pad = plaintext[-1]
    plaintext = plaintext[:-pad]
    return _json.loads(plaintext.decode("utf-8"))


# ─────────────────────────────────────────────────────────────────────────────
# 入口
# ─────────────────────────────────────────────────────────────────────────────


@router.post("/feishu/bot/event")
async def feishu_event(
    request: Request,
    background_tasks: BackgroundTasks,
    core: OpsMindCore = Depends(get_opsmind_core),
    runtime: QueryRuntime = Depends(get_query_runtime),
):
    """飞书事件订阅回调入口。

    飞书要求：5 秒内返回 200，否则会重试。本端点仅做：
      1) 加密事件解密（Sub-D1）
      2) URL 校验握手（直接回 challenge）
      3) Token 校验
      4) @bot 过滤（群聊场景，决策 1）
      5) BackgroundTasks 异步调度真正处理 + 立即返回 ack
    """
    # 解析 body
    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(status_code=400, detail="非 JSON 请求体")

    # ── 加密事件解密（Sub-D1） ─────────────────────────────────────────────
    if isinstance(payload, dict) and payload.get("encrypt"):
        encrypt_key = os.getenv("FEISHU_ENCRYPT_KEY", "")
        if not encrypt_key:
            raise HTTPException(
                status_code=400,
                detail=(
                    "收到加密事件，请配置环境变量 FEISHU_ENCRYPT_KEY 后重试，"
                    "或在飞书开发者后台关闭事件订阅加密（Encrypt Key）"
                ),
            )
        try:
            payload = _decrypt_feishu_event(payload["encrypt"], encrypt_key)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[feishu_bot] 加密事件解密失败: %s", exc)
            raise HTTPException(status_code=400, detail="加密事件解密失败") from exc

    # ── URL 校验握手（飞书首次配置 webhook 时发） ───────────────────────────
    challenge = _extract_challenge(payload)
    if challenge:
        token = _extract_token(payload)
        if _VERIFICATION_TOKEN and token != _VERIFICATION_TOKEN:
            logger.warning("[feishu_bot] URL 校验 token 不匹配")
            raise HTTPException(status_code=401, detail="verification token 不匹配")
        return {"challenge": challenge}

    # ── 普通事件 token 校验 ────────────────────────────────────────────────
    if _VERIFICATION_TOKEN:
        token = _extract_token(payload)
        if token != _VERIFICATION_TOKEN:
            logger.warning("[feishu_bot] 事件 token 不匹配")
            raise HTTPException(status_code=401, detail="verification token 不匹配")

    # ── 解析消息事件 ───────────────────────────────────────────────────────
    parsed = _parse_message_event(payload)
    if parsed is None:
        return {"code": 0, "msg": "ignored non-message event"}

    chat_id, chat_type, sender_open_id, union_id, mentions, text = parsed

    # ── 群聊须 @bot（决策 1） ──────────────────────────────────────────────
    if chat_type == "group":
        if not _is_bot_mentioned(mentions):
            return {"code": 0, "msg": "ignored: bot not mentioned in group"}
        text = _strip_mentions(text, mentions)

    if not text or not text.strip():
        return {"code": 0, "msg": "ignored: empty text"}

    # ── 异步处理 + 立即 ack ────────────────────────────────────────────────
    background_tasks.add_task(
        _process_and_reply,
        chat_id=chat_id,
        sender_open_id=sender_open_id,
        union_id=union_id,
        text=text.strip(),
        core=core,
        runtime=runtime,
    )
    return {"code": 0, "msg": "accepted"}


# ─────────────────────────────────────────────────────────────────────────────
# Sub-A1：斜杠命令处理
# ─────────────────────────────────────────────────────────────────────────────


def _handle_command(
    core: Any,
    pusher: Any,
    chat_id: str,
    user_id: str,
    text: str,
    background_tasks_local: Optional[Any] = None,
) -> bool:
    """处理斜杠命令。返回 True 表示已处理，False 表示不是命令。"""
    stripped = text.strip()
    if not stripped.startswith("/"):
        return False

    parts = stripped.split(None, 2)  # 最多 3 段：命令 参数 剩余
    cmd = parts[0].lower()
    arg = parts[1] if len(parts) > 1 else ""
    db = _get_state_db()

    try:
        if cmd == "/bind":
            if not arg:
                pusher.push_text(chat_id, "用法：/bind <数据空间名称或ID>")
                return True
            from src.services.dataspace import DataSpaceRegistry
            reg = DataSpaceRegistry()
            # 先按 ID 查，再按名称查
            space = reg.get(arg)
            if space is None:
                space = reg.get_by_name(arg)
            if space is None:
                pusher.push_text(chat_id, f"未找到数据空间「{arg}」，请检查名称或 ID 是否正确。")
                return True
            db.bind_space(chat_id, space.id)
            pusher.push_text(
                chat_id,
                f"已绑定数据空间「{space.name}」（ID: {space.id}），现在可以直接提问了。",
            )
            return True

        elif cmd == "/status":
            row = db.get(chat_id)
            if row is None or not row["space_id"]:
                pusher.push_text(chat_id, "当前未绑定任何数据空间。使用 /bind <名称或ID> 绑定。")
            else:
                from src.services.dataspace import DataSpaceRegistry
                reg = DataSpaceRegistry()
                space = reg.get(row["space_id"])
                name = space.name if space else row["space_id"]
                pusher.push_text(
                    chat_id,
                    f"当前绑定数据空间：「{name}」（ID: {row['space_id']}）",
                )
            return True

        elif cmd == "/unbind":
            db.unbind_space(chat_id)
            pusher.push_text(chat_id, "已解绑数据空间。会话历史保留。")
            return True

        elif cmd == "/import":
            if not arg:
                pusher.push_text(chat_id, "用法：/import <飞书 Bitable 链接>")
                return True
            _handle_import_command(core, pusher, chat_id, user_id, arg)
            return True

        else:
            pusher.push_text(
                chat_id,
                "未知命令，支持：/bind <名称或ID>、/status、/unbind、/import <Bitable链接>",
            )
            return True

    except Exception as exc:  # noqa: BLE001
        logger.exception("[feishu_bot] 命令处理失败 cmd=%s chat=%s", cmd, chat_id)
        try:
            pusher.push_text(chat_id, f"命令执行失败：{type(exc).__name__}: {str(exc)[:200]}")
        except Exception:  # noqa: BLE001
            pass
        return True


# ─────────────────────────────────────────────────────────────────────────────
# Sub-C2c：/import 命令 — 从飞书 Bitable 导入数据
# ─────────────────────────────────────────────────────────────────────────────


def _handle_import_command(
    core: Any,
    pusher: Any,
    chat_id: str,
    user_id: str,
    url: str,
) -> None:
    """处理 /import <url> 命令，读取 Bitable 数据写入 DataSpace，异步触发 KB 构建。"""
    from src.services.feishu_connector import FeishuConnector

    pusher.push_text(chat_id, f"正在读取飞书数据表…")

    connector = FeishuConnector()
    try:
        app_token, table_id = connector.parse_bitable_url(url)
    except ValueError as exc:
        pusher.push_text(chat_id, f"链接解析失败：{exc}")
        return

    df = connector.bitable_to_dataframe(app_token, table_id)
    if df.empty:
        pusher.push_text(chat_id, "读取数据为空（可能是权限不足或空表），请检查应用权限后重试。")
        return

    rows, cols = len(df), len(df.columns)

    # 查找或新建 DataSpace
    db = _get_state_db()
    row = db.get(chat_id)
    space_id = row["space_id"] if row else None

    from src.services.dataspace import DataSpaceRegistry
    reg = DataSpaceRegistry()

    if space_id:
        space = reg.get(space_id)
    else:
        space = None

    if space is None:
        # 新建 DataSpace
        space = reg.create(
            name=f"feishu_bitable_{table_id[:12]}",
            description=f"从飞书 Bitable 导入 app={app_token} tbl={table_id}",
            owner_user_id=user_id,
        )
        db.bind_space(chat_id, space.id)
        logger.info("[feishu_bot] /import 新建 DataSpace %s", space.id)

    # 写入 DuckDB
    from src.services.dataset_ingestor import DatasetIngestor
    table_name = re.sub(r"\W+", "_", table_id).strip("_") or "bitable_data"
    ingestor = DatasetIngestor(
        csv_dir=Path(space.db_path).parent,  # 占位，ingest_dataframe 不使用
        db_path=space.db_path,
    )
    ingestor.ingest_dataframe(df, table_name)

    pusher.push_text(
        chat_id,
        f"已导入「{table_id}」表，共 {rows} 行 × {cols} 列，正在构建知识库…",
    )

    # 异步触发 KB 构建
    def _build_kb() -> None:
        try:
            from src.services.knowledge_base import build_kb_for_dataspace
            reg2 = DataSpaceRegistry()
            sp = reg2.get(space.id)
            if sp is None:
                return
            build_kb_for_dataspace(sp, db_handle=None)
            pusher.push_text(chat_id, f"知识库构建完成，可以开始提问了！")
        except Exception as exc:  # noqa: BLE001
            logger.exception("[feishu_bot] /import KB 构建失败 space=%s", space.id)
            try:
                pusher.push_text(chat_id, f"知识库构建失败：{exc}")
            except Exception:  # noqa: BLE001
                pass

    t = threading.Thread(target=_build_kb, daemon=True)
    t.start()


# ─────────────────────────────────────────────────────────────────────────────
# Sub-A3：三级降级回复卡片构建
# ─────────────────────────────────────────────────────────────────────────────


def _build_reply_card(
    result: Dict[str, Any],
    session_id: str,
) -> Dict[str, Any]:
    """从 process_query 结果构建飞书交互卡片内容。Sub-A3。

    卡片结构：
      - 正文（前 800 字）
      - 含 N 张图表（可选）
      - 查看完整报告按钮
    """
    response_text = str(result.get("response") or result.get("answer") or "").strip()
    chart_files = list(result.get("chart_files") or [])
    body_text = response_text[:800]
    if len(response_text) > 800:
        body_text += "…"

    elements: List[Dict[str, Any]] = []

    if body_text:
        elements.append({
            "tag": "div",
            "text": {
                "content": body_text,
                "tag": "lark_md",
            },
        })

    if chart_files:
        elements.append({
            "tag": "div",
            "text": {
                "content": f"**含 {len(chart_files)} 张图表**",
                "tag": "lark_md",
            },
        })

    report_url = f"{_WEB_BASE_URL}/chat?session={session_id}"
    elements.append({
        "tag": "action",
        "actions": [
            {
                "tag": "button",
                "text": {"content": "查看完整报告", "tag": "plain_text"},
                "type": "primary",
                "url": report_url,
            }
        ],
    })

    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "title": {"content": "OpsMind 分析结果", "tag": "plain_text"},
            "template": "blue",
        },
        "elements": elements,
    }


# ─────────────────────────────────────────────────────────────────────────────
# 后台处理：调 OpsMindCore + 三级降级回复
# ─────────────────────────────────────────────────────────────────────────────


async def _process_and_reply(
    *,
    core: OpsMindCore,
    runtime: QueryRuntime,
    chat_id: str,
    sender_open_id: str,
    union_id: str,
    text: str,
) -> None:
    """BackgroundTasks 入口：调 Runtime → 三级降级 push 回复。Sub-A3。

    全程不抛异常（飞书 BackgroundTasks 失败仅记 log，不影响其他事件）。
    """
    from src.services.feishu_pusher import FeishuPusher

    pusher = FeishuPusher()
    try:
        session_id, user_id = await asyncio.to_thread(
            _resolve_session_for_chat,
            core,
            chat_id,
            sender_open_id,
            union_id,
        )

        # ── 斜杠命令检查（Sub-A1）────────────────────────────────────────────
        if await asyncio.to_thread(
            _handle_command,
            core,
            pusher,
            chat_id,
            user_id,
            text,
        ):
            return

        runtime_result = await QueryRuntimeClient(runtime).collect(
            QueryRequest(
                query=text,
                session_id=session_id,
                principal=Principal(subject=user_id, kind="service"),
                model_preset="fast",  # 决策 3：默认 fast
            )
        )
        result = project_legacy_result(runtime_result)
        if result.get("status") == "error":
            await asyncio.to_thread(
                pusher.push_text,
                chat_id,
                f"处理失败：{str(result.get('error') or '未知错误')[:200]}",
            )
            return
    except Exception as exc:  # noqa: BLE001
        logger.exception("[feishu_bot] Runtime 查询失败 chat=%s", chat_id)
        try:
            await asyncio.to_thread(
                pusher.push_text,
                chat_id,
                f"处理失败：{type(exc).__name__}: {str(exc)[:200]}",
            )
        except Exception:  # noqa: BLE001
            logger.warning("[feishu_bot] 失败回执推送也失败", exc_info=True)
        return

    await asyncio.to_thread(_push_query_result, pusher, chat_id, session_id, result)


def _push_query_result(
    pusher: Any,
    chat_id: str,
    session_id: str,
    result: Dict[str, Any],
) -> None:
    """Run the synchronous Feishu push fallback chain outside the ASGI loop."""
    response_text = str(result.get("response") or result.get("answer") or "").strip()
    chart_files = list(result.get("chart_files") or [])
    tables = list(result.get("tables") or [])
    db_query_export = result.get("db_query_export") or {}
    has_artifacts = bool(chart_files) or bool(tables)
    artifact_file = _pick_first_artifact_path(chart_files, tables, db_query_export)
    is_chat = str(result.get("intent") or "").upper() == "CHAT"

    try:
        # CHAT 意图：直接发文本，不套卡片
        if is_chat:
            snippet = response_text[:_TEXT_LEN_THRESHOLD]
            pusher.push_text(chat_id, snippet or "（无内容）")
            return

        # DATA / 其他分析意图：三级降级
        # Tier 1：尝试发卡片（含「查看完整报告」跳转）
        _sent = False
        if hasattr(pusher, "push_card"):
            try:
                card_content = _build_reply_card(result, session_id)
                card_result = pusher.push_card(chat_id, card_content)
                if card_result.get("success"):
                    _sent = True
            except Exception as card_exc:  # noqa: BLE001
                logger.warning(
                    "[feishu_bot] Tier1 push_card 失败，降级到 Tier2: %s", card_exc
                )

        if not _sent:
            # Tier 2：纯文本，限 _TEXT_LEN_THRESHOLD 字
            snippet = response_text[:_TEXT_LEN_THRESHOLD]
            if len(response_text) > _TEXT_LEN_THRESHOLD:
                snippet += "……（完整报告见附件）"

            if has_artifacts and artifact_file and Path(artifact_file).exists():
                # Tier 3：发附件 + 文本摘要
                pusher.push_file(file_path=artifact_file, chat_id=chat_id)
                tip = snippet or "分析结果已发送为附件。"
                pusher.push_text(chat_id, tip + "\n\n（附件已单独发送）")
            else:
                pusher.push_text(chat_id, snippet or "（无内容）")

    except Exception:  # noqa: BLE001
        logger.exception("[feishu_bot] 回复推送失败 chat=%s", chat_id)


def _resolve_session_for_chat(
    core: Any,
    chat_id: str,
    sender_open_id: str,
    union_id: str,
) -> Tuple[str, str]:
    """chat_id ↔ session 一对一。首次访问时新建 session，写 SQLite。Sub-A2。

    返回 (session_id, user_id)。
    """
    # 用 union_id 查找/创建真实 DB 用户，使 Bot session 与 web 登录共享同一账号
    real_user_id: str
    try:
        feishu_user = core.get_or_create_feishu_user(union_id)
        real_user_id = feishu_user["id"]
    except Exception:  # noqa: BLE001
        real_user_id = f"feishu_bot:{sender_open_id}" if sender_open_id else "feishu_bot:anonymous"

    with _CHAT_TO_SESSION_LOCK:
        cached = _CHAT_TO_SESSION.get(chat_id)
        if cached:
            return cached, real_user_id

        try:
            session_id = core.create_session(
                title=f"飞书 Bot · chat={chat_id[:10]}",
                user_id=real_user_id,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "[feishu_bot] create_session 失败 chat=%s: %s — fallback uuid",
                chat_id, exc,
            )
            session_id = f"feishu_{uuid.uuid4().hex[:16]}"

        _CHAT_TO_SESSION[chat_id] = session_id

    # 持久化到 SQLite（Sub-A2）
    try:
        _get_state_db().upsert_session(chat_id, session_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[feishu_bot] upsert_session 失败: %s", exc)

    return session_id, real_user_id


# ─────────────────────────────────────────────────────────────────────────────
# 解析工具
# ─────────────────────────────────────────────────────────────────────────────


def _extract_challenge(payload: Dict[str, Any]) -> Optional[str]:
    """支持 v1 + v2 两种 schema 的 url_verification。"""
    if not isinstance(payload, dict):
        return None
    # v1
    if payload.get("type") == "url_verification" and payload.get("challenge"):
        return str(payload["challenge"])
    # v2
    schema = payload.get("schema")
    header = payload.get("header") or {}
    event = payload.get("event") or {}
    if schema and header.get("event_type") == "url_verification" and event.get("challenge"):
        return str(event["challenge"])
    return None


def _extract_token(payload: Dict[str, Any]) -> str:
    """v1 顶层 token；v2 在 header.token。"""
    if not isinstance(payload, dict):
        return ""
    if "token" in payload and isinstance(payload["token"], str):
        return payload["token"]
    header = payload.get("header") or {}
    return str(header.get("token") or "")


def _parse_message_event(
    payload: Dict[str, Any],
) -> Optional[Tuple[str, str, str, str, List[Dict[str, Any]], str]]:
    """解析 im.message.receive_v1 事件。

    返回 (chat_id, chat_type, sender_open_id, union_id, mentions, text) 或 None。
    """
    if not isinstance(payload, dict):
        return None

    # v2 schema
    header = payload.get("header") or {}
    event_type = header.get("event_type") or payload.get("event_type") or ""
    event = payload.get("event") or {}

    if event_type != "im.message.receive_v1":
        return None

    message = event.get("message") or {}
    sender = event.get("sender") or {}
    sender_id = sender.get("sender_id") or {}

    chat_id = str(message.get("chat_id") or "")
    chat_type = str(message.get("chat_type") or "")
    msg_type = str(message.get("message_type") or "")
    mentions = list(message.get("mentions") or [])
    sender_open_id = str(sender_id.get("open_id") or "")
    union_id = str(sender_id.get("union_id") or "")

    if not chat_id:
        return None

    if msg_type != "text":
        return None

    text = _extract_text_content(message.get("content"))
    return chat_id, chat_type, sender_open_id, union_id, mentions, text


def _extract_text_content(content: Any) -> str:
    """飞书 message.content 是 JSON 字符串：{"text": "..."}。"""
    if not content:
        return ""
    if isinstance(content, dict):
        return str(content.get("text") or "")
    if isinstance(content, str):
        try:
            import json as _json
            data = _json.loads(content)
            if isinstance(data, dict):
                return str(data.get("text") or "")
        except Exception:  # noqa: BLE001
            return content
    return ""


def _is_bot_mentioned(mentions: List[Dict[str, Any]]) -> bool:
    """检查 mentions 中是否含 bot（决策 1）。"""
    if not mentions:
        return False
    if not _BOT_OPEN_ID:
        return True
    for m in mentions:
        if not isinstance(m, dict):
            continue
        mid = m.get("id") or {}
        if isinstance(mid, dict) and mid.get("open_id") == _BOT_OPEN_ID:
            return True
    return False


def _strip_mentions(text: str, mentions: List[Dict[str, Any]]) -> str:
    """飞书 text 中 @ 提及形如 "@_user_1 你好"，把这些占位剔除让 query 干净。"""
    if not text or not mentions:
        return text or ""
    out = text
    for m in mentions:
        if not isinstance(m, dict):
            continue
        key = str(m.get("key") or "")
        if key:
            out = out.replace(key, "")
    return out.strip()


def _pick_first_artifact_path(
    chart_files: List[Any],
    tables: List[Any],
    db_query_export: Dict[str, Any],
) -> Optional[str]:
    """选第一个本地路径作为附件。优先 db_query_export.file_path（含 parquet/csv）。"""
    fp = db_query_export.get("file_path")
    if isinstance(fp, str) and fp and Path(fp).exists():
        return fp
    for c in chart_files:
        if isinstance(c, dict):
            p = c.get("path") or c.get("file_path")
            if isinstance(p, str) and p and Path(p).exists():
                return p
        elif isinstance(c, str) and Path(c).exists():
            return c
    for t in tables:
        if isinstance(t, dict):
            p = t.get("path") or t.get("file_path")
            if isinstance(p, str) and p and Path(p).exists():
                return p
    return None


__all__ = ["router"]
