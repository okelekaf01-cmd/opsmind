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
from contextlib import suppress
from datetime import datetime
from pathlib import Path

import pandas as pd
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse

from src.api.dependencies import get_current_user
from src.api.deps import get_query_runtime
from src.api.schemas import ChatRequest
from src.runtime import (
    CancelQuery,
    Principal,
    QueryAuthorizationError,
    QueryConflictError,
    QueryRequest,
    QueryRuntime,
    project_legacy_result,
)
from src.utils.chat_assets import build_chart_items, build_table_items
from src.utils.json_utils import json_safe_dumps
from src.services.analyst_contracts import WorkspaceConflict, WorkspaceNotFound, WorkspaceError

router = APIRouter()

TOKEN_CHUNK_SIZE = 20  # 每个 token 事件携带的字符数（模拟打字效果）
CHARTS_DIR = Path("./data/exports/charts")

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
    runtime: QueryRuntime = Depends(get_query_runtime),
    current_user=Depends(get_current_user),
):
    session_id = (body.session_id or "").strip()
    if not session_id:
        return JSONResponse(
            status_code=400,
            content={"detail": "session_id 不能为空"},
        )
    resolved_preset = body.model_preset or ("deep" if body.deep_thinking else "fast")
    try:
        run = await runtime.start(
            QueryRequest(
                session_id=session_id,
                query=body.query,
                principal=Principal(subject=current_user["id"]),
                model_preset=resolved_preset,
                mode=body.mode,
                collaboration=body.collaboration.model_dump() if body.collaboration else None,
            )
        )
    except QueryAuthorizationError:
        return JSONResponse(status_code=404, content={"detail": "会话不存在"})
    except QueryConflictError as exc:
        return JSONResponse(status_code=409, content={"detail": str(exc)})
    except WorkspaceNotFound:
        return JSONResponse(status_code=404,content={"detail":"协作对象不存在"})
    except WorkspaceConflict as exc:
        return JSONResponse(status_code=409,content={"detail":str(exc)})
    except WorkspaceError as exc:
        return JSONResponse(status_code=400,content={"detail":str(exc)})

    async def event_generator():
        preprocessing_streamed = False
        agent_trace_streamed = False
        response_blocks_streamed = False
        db_query_export_streamed = False

        # 收集 process_query 执行期间的中间事件（status 等）
        # 每 10 秒发送 keepalive 事件帧，防止代理/浏览器空闲超时断开；
        # 单轮 LLM 思考可能长达 30-40s，更短的心跳间隔配合前端 liveness 阈值
        # 能避免静默期误判断连。
        _HEARTBEAT_INTERVAL = 10.0
        iterator = run.events().__aiter__()
        next_event_task = None
        while True:
            if next_event_task is None:
                next_event_task = asyncio.create_task(iterator.__anext__())
            done, _ = await asyncio.wait(
                {next_event_task},
                timeout=_HEARTBEAT_INTERVAL,
            )
            if not done:
                if await request.is_disconnected():
                    with suppress(QueryAuthorizationError):
                        await runtime.cancel(
                            CancelQuery(
                                principal=Principal(subject=current_user["id"]),
                                session_id=session_id,
                                run_id=run.run_id,
                            )
                        )
                    next_event_task.cancel()
                    with suppress(asyncio.CancelledError, StopAsyncIteration):
                        await next_event_task
                    return
                yield "event: keepalive\ndata: {}\n\n"
                continue

            try:
                event = next_event_task.result()
            except StopAsyncIteration:
                break
            finally:
                next_event_task = None

            legacy_event = event.data.get("_legacy_event")
            if not isinstance(legacy_event, str):
                continue
            data = {
                key: value
                for key, value in event.data.items()
                if key != "_legacy_event"
            }
            if legacy_event == "preprocessing_issues":
                preprocessing_streamed = True
            if legacy_event == "agent_trace":
                agent_trace_streamed = True
            if legacy_event == "response_blocks":
                response_blocks_streamed = True
            if legacy_event == "db_query_export":
                db_query_export_streamed = True
            yield _sse(legacy_event, data)

        query_result = await run.result()
        result = project_legacy_result(query_result)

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
    runtime: QueryRuntime = Depends(get_query_runtime),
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
    try:
        found = await runtime.cancel(
            CancelQuery(
                principal=Principal(subject=current_user["id"]),
                session_id=session_id,
                run_id=body.get("run_id"),
            )
        )
    except QueryAuthorizationError:
        return JSONResponse(status_code=404, content={"detail": "会话不存在"})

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
