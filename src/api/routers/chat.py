"""
流式对话路由
POST /api/chat/stream  → text/event-stream (SSE)

SSE 事件规范：
  event: status   data: {"message": "..."}
  event: tool     data: {"name": "...", "status": "running"|"done"|"error", "errorMsg": "..."}
  event: agent_trace data: {"message": "...", "phase": "...", "level": "info"|"warning"|"error", "timestamp": "HH:MM:SS"}
  event: intent   data: {"primary": "DATA", "logic": "TREND", "domain": "FINANCE"}
  event: token    data: {"content": "..."}       ← 模拟流式，按 CHUNK_SIZE 切割
  event: response_blocks data: {"blocks": [{"type":"paragraph"|"chart_ref"|"table_ref", ...}, ...]}
  event: charts   data: {"files": [ChartItem, ...]}
    ChartItem: {"filename", "url", "type": "html"|"png", "chart_type": "bar"|"scatter"|...}
  event: tables   data: {"files": [TableItem, ...]}
    TableItem: {"filename", "url", "table_type": "groupby"|"pivot"|...}
  event: preprocessing_issues data: {"auto_applied": [...], "ask_issues": [...], "inform_issues": [...]}
  event: db_query_export data: {"mode": "inline"|"exported", "filename": "...", "total_rows": 123, ...}
  event: done     data: {"session_id": "abc123"}
  event: error    data: {"message": "..."}
"""
import asyncio
import json
import os
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

import pandas as pd
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse

from src.api.dependencies import get_current_user
from src.api.deps import get_opsmind_core
from src.api.schemas import ChatRequest
from src.main_workflow import OpsMindCore
from src.utils.chat_assets import build_chart_items, build_table_items
from src.utils.json_utils import json_safe_dumps
from src.utils.llm_timeouts import API_REQUEST_TIMEOUT_SECONDS

router = APIRouter()

TOKEN_CHUNK_SIZE = 20  # 每个 token 事件携带的字符数（模拟打字效果）
CHARTS_DIR = Path("./data/exports/charts")
_ACTIVE_CHAT_SESSION_LOCK = threading.Lock()
# session_id → (start_ts, request_id) — request_id 防止旧 task 的 finally 误删新请求的锁
_ACTIVE_CHAT_SESSIONS: dict[str, tuple[float, str]] = {}
_SESSION_TIMEOUT = 300  # 5 分钟后自动释放孤立 session

# session-level cancel 注册表：session_id → (event, request_id)
_CANCEL_EVENTS: dict[str, tuple[threading.Event, str]] = {}
_CANCEL_LOCK = threading.Lock()


def _register_cancel_event(session_id: str, request_id: str) -> threading.Event:
    """为 session 注册一个 cancel event，已存在则覆盖（旧的清掉）。"""
    ev = threading.Event()
    with _CANCEL_LOCK:
        _CANCEL_EVENTS[session_id] = (ev, request_id)
    return ev


def _pop_cancel_event(session_id: str, request_id: str) -> None:
    """仅当 request_id 匹配时才清理，防止旧 task 误删新请求的 cancel event。"""
    with _CANCEL_LOCK:
        stored = _CANCEL_EVENTS.get(session_id)
        if stored is not None and stored[1] == request_id:
            _CANCEL_EVENTS.pop(session_id, None)


def _signal_cancel(session_id: str) -> bool:
    """外部（stop endpoint）触发取消。返回 True 表示找到了事件并设置成功。"""
    with _CANCEL_LOCK:
        stored = _CANCEL_EVENTS.get(session_id)
    if stored is None:
        return False
    stored[0].set()
    return True

# Plotly HTML 包装模板（用字符串拼接避免 .format() 解析 JSON 里的花括号）
_PLOTLY_PRE = """\
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<script src="https://cdn.jsdelivr.net/npm/plotly.js-dist@2.24.1/plotly.min.js"></script>
<style>body{margin:0;padding:0;}</style>
</head>
<body>
<div id="fig" style="width:100%;height:100vh;"></div>
<script>
(function(){
var fig="""

_PLOTLY_POST = """\
;
Plotly.newPlot("fig",fig.data,fig.layout,{responsive:true});
})();
</script>
</body>
</html>"""
@router.post("/chat/stream")
async def stream_chat(
    request: Request,
    body: ChatRequest,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    session_id = (body.session_id or "").strip()
    if not session_id:
        return JSONResponse(
            status_code=400,
            content={"detail": "session_id 不能为空"},
        )

    request_id = str(uuid.uuid4())

    with _ACTIVE_CHAT_SESSION_LOCK:
        existing = _ACTIVE_CHAT_SESSIONS.get(session_id)
        if existing is not None and time.time() - existing[0] < _SESSION_TIMEOUT:
            return JSONResponse(
                status_code=409,
                content={"detail": "当前会话仍在处理中，请稍后再试"},
            )
        _ACTIVE_CHAT_SESSIONS[session_id] = (time.time(), request_id)

    # 注册 cancel event（每个新请求覆盖旧的）
    cancel_event = _register_cancel_event(session_id, request_id)

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    def status_callback(event_type: str, data: dict) -> None:
        """从同步线程安全地向队列写入事件。"""
        loop.call_soon_threadsafe(
            queue.put_nowait,
            {"event": event_type, "data": data},
        )

    async def run_query():
        try:
            # 解析模型预设：model_preset 优先，否则 deep_thinking 映射
            resolved_preset = body.model_preset or ("deep" if body.deep_thinking else "fast")
            result = await asyncio.wait_for(
                asyncio.to_thread(
                    core.process_query,
                    body.query,
                    session_id,
                    status_callback,
                    current_user["id"],
                    resolved_preset,
                    cancel_event,
                ),
                timeout=API_REQUEST_TIMEOUT_SECONDS,
            )
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {"event": "__result__", "data": result},
            )
        except asyncio.TimeoutError:
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {
                    "event": "error",
                    "data": {
                        "message": f"请求处理超时（>{API_REQUEST_TIMEOUT_SECONDS}秒），请稍后重试或缩小问题范围",
                    },
                },
            )
        except Exception as e:
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {"event": "error", "data": {"message": str(e)}},
            )
        finally:
            # 仅当 request_id 匹配时才清理，防止旧 task 污染新请求状态
            with _ACTIVE_CHAT_SESSION_LOCK:
                stored = _ACTIVE_CHAT_SESSIONS.get(session_id)
                if stored is not None and stored[1] == request_id:
                    _ACTIVE_CHAT_SESSIONS.pop(session_id, None)
            _pop_cancel_event(session_id, request_id)
            loop.call_soon_threadsafe(queue.put_nowait, None)

    asyncio.create_task(run_query())

    async def event_generator():
        result = None
        preprocessing_streamed = False
        agent_trace_streamed = False
        response_blocks_streamed = False
        db_query_export_streamed = False

        # 收集 process_query 执行期间的中间事件（status 等）
        # 每 10 秒发送 keepalive 事件帧，防止代理/浏览器空闲超时断开；
        # 单轮 LLM 思考可能长达 30-40s，更短的心跳间隔配合前端 liveness 阈值
        # 能避免静默期误判断连。
        _HEARTBEAT_INTERVAL = 10.0
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=_HEARTBEAT_INTERVAL)
            except asyncio.TimeoutError:
                # 客户端断开时提前释放 session 锁，允许重连
                if await request.is_disconnected():
                    with _ACTIVE_CHAT_SESSION_LOCK:
                        _ACTIVE_CHAT_SESSIONS.pop(session_id, None)
                    return
                yield "event: keepalive\ndata: {}\n\n"
                continue
            if item is None:
                break
            event = item["event"]
            data = item["data"]
            if event == "__result__":
                result = data
            else:
                if event == "preprocessing_issues":
                    preprocessing_streamed = True
                if event == "agent_trace":
                    agent_trace_streamed = True
                if event == "response_blocks":
                    response_blocks_streamed = True
                if event == "db_query_export":
                    db_query_export_streamed = True
                yield _sse(event, data)

        # process_query 已返回，后处理结果
        if result is None:
            yield _sse("done", {"session_id": body.session_id})
            return

        if result.get("status") == "error":
            yield _sse("error", {"message": result.get("error", "处理失败")})
            yield _sse("done", {"session_id": body.session_id})
            return

        ts = datetime.now().strftime("%Y%m%d_%H%M%S")

        if not result.get("response_streamed"):
            # 意图标签
            yield _sse("intent", {
                "primary": result.get("intent", "RAG"),
                "logic": result.get("logic"),
                "domain": result.get("domain"),
            })

            # 模拟流式 token 输出
            answer = result.get("response") or result.get("answer", "")
            for i in range(0, max(len(answer), 1), TOKEN_CHUNK_SIZE):
                yield _sse("token", {"content": answer[i: i + TOKEN_CHUNK_SIZE]})

        # 图表 → ChartItem 列表（PNG + Plotly HTML）
        chart_items = result.get("chart_items") or build_chart_items(result, ts)
        if chart_items:
            yield _sse("charts", {"files": chart_items})

        # 表格 → TableItem 列表（xlsx → html，table_type 从 config 取）
        table_items = result.get("table_items") or build_table_items(result, ts)
        if table_items:
            yield _sse("tables", {"files": table_items})

        if result.get("db_query_export") and not db_query_export_streamed:
            yield _sse("db_query_export", result["db_query_export"])

        if result.get("response_blocks") and not response_blocks_streamed:
            yield _sse("response_blocks", {"blocks": result["response_blocks"]})

        if result.get("preprocessing_issues") and not preprocessing_streamed:
            yield _sse("preprocessing_issues", result["preprocessing_issues"])

        if result.get("agent_trace") and not agent_trace_streamed:
            for trace in result["agent_trace"]:
                if isinstance(trace, dict):
                    yield _sse("agent_trace", trace)

        yield _sse("done", {
            "session_id": body.session_id,
            "verified": result.get("verified"),
            "pack_id": result.get("pack_id"),
            "execution_mode": result.get("execution_mode"),
            "tool_calls_log": result.get("tool_calls_log", []),
        })

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.post("/chat/stop")
async def stop_chat(
    request: Request,
    current_user=Depends(get_current_user),
):
    """触发指定 session 的取消信号，让 ReAct 循环在下一轮检查时退出。

    返回不阻塞：set 完 event 立即返回。
    锁释放和 cancel 真正生效在 work 协程的 finally 中（约 1-3 秒后）。
    """
    body = await request.json() if request.headers.get("content-type", "").startswith("application/json") else {}
    session_id = (body.get("session_id") or "").strip()
    if not session_id:
        return JSONResponse(status_code=400, content={"detail": "session_id 不能为空"})

    found = _signal_cancel(session_id)

    # 立即把锁释放掉，让用户能马上发新请求（旧 task 检测到 cancel 后会自然退出）
    with _ACTIVE_CHAT_SESSION_LOCK:
        _ACTIVE_CHAT_SESSIONS.pop(session_id, None)

    return JSONResponse(content={"ok": True, "cancel_signaled": found})


def _sse(event: str, data: dict) -> str:
    """格式化单条 SSE 消息。"""
    return f"event: {event}\ndata: {json_safe_dumps(data, ensure_ascii=False)}\n\n"


# ── Drilldown API ──────────────────────────────────────────────────────────────

@router.post("/drilldown")
async def drilldown(
    request: Request,
    current_user=Depends(get_current_user),
):
    """
    按点击维度切片 session 最新 SQL 查询结果 DataFrame。

    请求体：
      {
        "session_id": "...",
        "filter_key": "month",          ← 点击的维度列
        "filter_value": "2024-03",      ← 点击的值
        "max_rows": 200                 ← 可选，默认 200
      }

    返回：
      {"columns": [...], "rows": [...], "total": N, "filter_key": "...", "filter_value": "..."}
    """
    from src.services.guardrails import check_feature
    if not check_feature("enable_drilldown"):
        return JSONResponse(status_code=403, content={"detail": "Drill-down 功能已关闭"})

    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=422, content={"detail": "无效的 JSON 请求体"})

    session_id = (body.get("session_id") or "").strip()
    filter_key = (body.get("filter_key") or "").strip()
    filter_value = body.get("filter_value")
    max_rows = int(body.get("max_rows") or 200)

    if not session_id or not filter_key:
        return JSONResponse(status_code=422, content={"detail": "session_id 和 filter_key 不能为空"})

    from src.utils.df_cache import load as _df_load
    df = _df_load(session_id)

    if df is None:
        return JSONResponse(status_code=404, content={"detail": "该会话暂无缓存数据，请先执行查询"})

    if filter_key not in df.columns:
        return JSONResponse(
            status_code=422,
            content={"detail": f"列 '{filter_key}' 不存在，可用列：{list(df.columns)}"},
        )

    try:
        col = df[filter_key]
        if filter_value is not None:
            try:
                typed_value = col.dtype.type(filter_value)
            except (ValueError, TypeError):
                typed_value = filter_value
            filtered = df[col == typed_value]
        else:
            filtered = df[col.isna()]
    except Exception as exc:
        return JSONResponse(status_code=500, content={"detail": f"过滤失败: {exc}"})

    total = len(filtered)
    subset = filtered.head(max_rows)

    rows = json.loads(subset.to_json(orient="records", force_ascii=False, date_format="iso"))

    return JSONResponse(content={
        "columns": list(subset.columns),
        "rows": rows,
        "total": total,
        "truncated": total > max_rows,
        "filter_key": filter_key,
        "filter_value": filter_value,
    })
