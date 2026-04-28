"""飞书 Bot 接收 endpoint（周期 5）。

PRD 周期 5：webhook + 鉴权 + 消息解析 + 异步任务调度。

端点：
  POST /api/feishu/bot/event   飞书事件订阅回调（含 URL 校验握手 + 消息事件）

设计约束（与 PRD 周期 5 用户决策对齐）：
  - **不引新依赖**：FastAPI BackgroundTasks 异步调度，不要 Celery / Redis
  - **加密暂不支持**：检测到加密事件即返回 400 + 友好提示（决策 2）
  - **群聊须 @bot**：从 event.message.mentions 检查 @_user_<bot_open_id>（决策 1）
  - **默认 fast 模式**：deep 含 run_code 沙箱在群里 UX 差（决策 3）
  - **不解析任何指令前缀**：MVP 完全无斜杠命令（决策 3 激进版）
  - **回复自动降级**：text < 3000 字 + 无 charts/tables → push_text；否则 push_file（决策 4）

环境变量（可选；未配置时走 mock）：
  - FEISHU_APP_ID / FEISHU_APP_SECRET（已被 feishu_pusher.py 使用）
  - FEISHU_VERIFICATION_TOKEN  飞书后台事件订阅的 Verification Token
  - FEISHU_BOT_OPEN_ID         Bot 自身的 open_id（群聊 @ 检测必填，p2p 单聊可空）

会话映射：
  - chat_id ↔ session 一对一（用户决策 1，群聊接受多人混合）
  - 进程级缓存 _CHAT_TO_SESSION，重启后丢失（MVP 可接受；决赛阶段可持久化）
  - user_id 用 "feishu_bot:{sender_open_id}"，与真实用户命名空间隔离
"""
from __future__ import annotations

import logging
import os
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

logger = logging.getLogger(__name__)

router = APIRouter()


# ─────────────────────────────────────────────────────────────────────────────
# 配置
# ─────────────────────────────────────────────────────────────────────────────


_VERIFICATION_TOKEN = os.getenv("FEISHU_VERIFICATION_TOKEN", "")
_BOT_OPEN_ID = os.getenv("FEISHU_BOT_OPEN_ID", "")
_TEXT_LEN_THRESHOLD = 3000  # 用户决策 4

# chat_id -> session_id 进程级映射（用户决策 1）
_CHAT_TO_SESSION: Dict[str, str] = {}
_CHAT_TO_SESSION_LOCK = threading.Lock()


# ─────────────────────────────────────────────────────────────────────────────
# 入口
# ─────────────────────────────────────────────────────────────────────────────


@router.post("/feishu/bot/event")
async def feishu_event(
    request: Request,
    background_tasks: BackgroundTasks,
):
    """飞书事件订阅回调入口。

    飞书要求：5 秒内返回 200，否则会重试。本端点仅做：
      1) 加密拒绝（决策 2）
      2) URL 校验握手（直接回 challenge）
      3) Token 校验
      4) @bot 过滤（群聊场景，决策 1）
      5) BackgroundTasks 异步调度真正处理 + 立即返回 ack

    参考飞书 Open Platform 文档：
      事件回调（v2 schema）：https://open.feishu.cn/document/server-docs/event-subscription-guide/event-subscription-configure-/request-url-configuration-case
      消息事件：im.message.receive_v1
    """
    # 解析 body
    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(status_code=400, detail="非 JSON 请求体")

    # ── 加密事件拒绝（决策 2） ─────────────────────────────────────────────
    if isinstance(payload, dict) and "encrypt" in payload and payload.get("encrypt"):
        raise HTTPException(
            status_code=400,
            detail=(
                "请在飞书开发者后台关闭事件订阅加密（Encrypt Key），"
                "本 Bot MVP 暂不支持加密事件"
            ),
        )

    # ── URL 校验握手（飞书首次配置 webhook 时发） ───────────────────────────
    # v1 schema: {"type":"url_verification","challenge":"...","token":"..."}
    # v2 schema: {"schema":"2.0","header":{"event_type":"url_verification"},"event":{"challenge":"..."}}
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
        # 非消息事件（卡片回调、应用授权等）一律忽略；返回 200 让飞书停止重试
        return {"code": 0, "msg": "ignored non-message event"}

    chat_id, chat_type, sender_open_id, mentions, text = parsed

    # ── 群聊须 @bot（决策 1） ──────────────────────────────────────────────
    if chat_type == "group":
        if not _is_bot_mentioned(mentions):
            return {"code": 0, "msg": "ignored: bot not mentioned in group"}
        # 去掉 @ 提及前缀，避免污染 query（飞书 text 中 @bot 会以 @_user_1 等占位）
        text = _strip_mentions(text, mentions)

    if not text or not text.strip():
        return {"code": 0, "msg": "ignored: empty text"}

    # ── 异步处理 + 立即 ack ────────────────────────────────────────────────
    background_tasks.add_task(
        _process_and_reply,
        chat_id=chat_id,
        sender_open_id=sender_open_id,
        text=text.strip(),
    )
    return {"code": 0, "msg": "accepted"}


# ─────────────────────────────────────────────────────────────────────────────
# 后台处理：调 OpsMindCore + 回复
# ─────────────────────────────────────────────────────────────────────────────


def _process_and_reply(
    *,
    chat_id: str,
    sender_open_id: str,
    text: str,
) -> None:
    """BackgroundTasks 入口：调 process_query → push 回复。

    全程不抛异常（飞书 BackgroundTasks 失败仅记 log，不影响其他事件）。
    """
    from src.main_workflow import OpsMindCore  # 延迟 import 防循环
    from src.services.feishu_pusher import FeishuPusher

    pusher = FeishuPusher()
    try:
        core = _get_or_create_core()
        session_id = _resolve_session_for_chat(core, chat_id, sender_open_id)
        user_id = f"feishu_bot:{sender_open_id}" if sender_open_id else "feishu_bot:unknown"

        result = core.process_query(
            query=text,
            session_id=session_id,
            status_callback=None,
            user_id=user_id,
            deep_thinking=False,  # 决策 3：默认 fast
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("[feishu_bot] process_query 失败 chat=%s", chat_id)
        try:
            pusher.push_text(
                chat_id,
                f"处理失败：{type(exc).__name__}: {str(exc)[:200]}",
            )
        except Exception:  # noqa: BLE001
            logger.warning("[feishu_bot] 失败回执推送也失败", exc_info=True)
        return

    # ── 回复降级逻辑（决策 4） ─────────────────────────────────────────────
    response_text = str(result.get("response") or result.get("answer") or "").strip()
    chart_files = list(result.get("chart_files") or [])
    tables = list(result.get("tables") or [])
    db_query_export = result.get("db_query_export") or {}
    has_artifacts = bool(chart_files) or bool(tables)
    artifact_file = _pick_first_artifact_path(chart_files, tables, db_query_export)

    try:
        if (
            len(response_text) < _TEXT_LEN_THRESHOLD
            and not has_artifacts
            and not artifact_file
        ):
            pusher.push_text(chat_id, response_text or "（无内容）")
        else:
            # 降级：先发文件 + 一句文本提示
            if artifact_file and Path(artifact_file).exists():
                pusher.push_file(file_path=artifact_file, chat_id=chat_id)
                tip = "分析结果已发送为附件。"
                if response_text:
                    tip = (response_text[: _TEXT_LEN_THRESHOLD - 100]
                           + ("…" if len(response_text) > _TEXT_LEN_THRESHOLD - 100 else "")
                           + "\n\n（附件已单独发送）")
                pusher.push_text(chat_id, tip)
            else:
                # 没文件可发，强行截断文本
                snippet = response_text[: _TEXT_LEN_THRESHOLD]
                if len(response_text) > _TEXT_LEN_THRESHOLD:
                    snippet += "\n…(回复过长已截断)"
                pusher.push_text(chat_id, snippet or "（无内容）")
    except Exception:  # noqa: BLE001
        logger.exception("[feishu_bot] 回复推送失败 chat=%s", chat_id)


def _resolve_session_for_chat(
    core: Any,
    chat_id: str,
    sender_open_id: str,
) -> str:
    """chat_id ↔ session 一对一（用户决策 1）。首次访问时新建 session。"""
    with _CHAT_TO_SESSION_LOCK:
        cached = _CHAT_TO_SESSION.get(chat_id)
        if cached:
            return cached
        # 新建 session；user_id 用 feishu 命名空间，避免侵入真实用户
        user_id = f"feishu_bot:{sender_open_id}" if sender_open_id else "feishu_bot:anonymous"
        try:
            session_id = core.create_session(
                title=f"飞书 Bot · chat={chat_id[:10]}",
                user_id=user_id,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "[feishu_bot] create_session 失败 chat=%s: %s — fallback uuid",
                chat_id, exc,
            )
            session_id = f"feishu_{uuid.uuid4().hex[:16]}"
        _CHAT_TO_SESSION[chat_id] = session_id
        return session_id


def _get_or_create_core():
    """复用全局 OpsMindCore 实例（与 chat router 一致）。"""
    from src.main_workflow import get_core
    return get_core()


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
) -> Optional[Tuple[str, str, str, List[Dict[str, Any]], str]]:
    """解析 im.message.receive_v1 事件。

    返回 (chat_id, chat_type, sender_open_id, mentions, text) 或 None（非消息事件）。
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
    chat_type = str(message.get("chat_type") or "")  # "p2p" or "group"
    msg_type = str(message.get("message_type") or "")
    mentions = list(message.get("mentions") or [])
    sender_open_id = str(sender_id.get("open_id") or "")

    if not chat_id:
        return None

    # 仅处理 text；其他类型（image/file/audio）不响应
    if msg_type != "text":
        return None

    text = _extract_text_content(message.get("content"))
    return chat_id, chat_type, sender_open_id, mentions, text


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
    """检查 mentions 中是否含 bot（决策 1）。

    mentions 元素结构：{"key":"@_user_1","id":{"open_id":"..."},"name":"...","tenant_key":"..."}
    若设置了 FEISHU_BOT_OPEN_ID 则按 open_id 严格匹配；否则只要有 mentions 就认为命中。
    """
    if not mentions:
        return False
    if not _BOT_OPEN_ID:
        # 未配置 bot open_id 时，群聊任何 @ 都视为命中（避免阻塞 MVP；
        # 用户决策 1 强调"3 行代码"，更严格的匹配作为 polish 项）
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
