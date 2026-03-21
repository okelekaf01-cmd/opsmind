"""
流式对话路由
POST /api/chat/stream  → text/event-stream (SSE)

SSE 事件规范：
  event: status   data: {"message": "..."}
  event: intent   data: {"primary": "DATA", "logic": "TREND", "domain": "FINANCE"}
  event: token    data: {"content": "..."}       ← 模拟流式，按 CHUNK_SIZE 切割
  event: charts   data: {"files": ["chart_xxx.html"]}
  event: tables   data: {"html": ["<table>...</table>"]}
  event: done     data: {"session_id": "abc123"}
  event: error    data: {"message": "..."}
"""
import asyncio
import json
import os

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from src.api.deps import get_opsmind_core
from src.api.schemas import ChatRequest
from src.main_workflow import OpsMindCore

router = APIRouter()

# 每个 token 事件携带的字符数（模拟打字效果）
TOKEN_CHUNK_SIZE = 20


@router.post("/chat/stream")
async def stream_chat(
    body: ChatRequest,
    core: OpsMindCore = Depends(get_opsmind_core),
):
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
            result = await asyncio.to_thread(
                core.process_query,
                body.query,
                body.session_id,
                status_callback,
            )
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {"event": "__result__", "data": result},
            )
        except Exception as e:
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {"event": "error", "data": {"message": str(e)}},
            )
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)

    asyncio.create_task(run_query())

    async def event_generator():
        result = None

        # 收集 process_query 执行期间的中间事件（status 等）
        while True:
            item = await queue.get()
            if item is None:
                break
            event = item["event"]
            data = item["data"]
            if event == "__result__":
                result = data
            else:
                yield _sse(event, data)

        # process_query 已返回，后处理结果
        if result is None:
            # 只可能是 error 事件已在上面 yield
            yield _sse("done", {"session_id": body.session_id})
            return

        if result.get("status") == "error":
            yield _sse("error", {"message": result.get("error", "处理失败")})
            yield _sse("done", {"session_id": body.session_id})
            return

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

        # 图表文件列表（只发文件名，前端拼接 /api/charts/{filename}）
        chart_files = result.get("chart_files", [])
        if chart_files:
            names = [os.path.basename(f) for f in chart_files]
            yield _sse("charts", {"files": names})

        # 表格 HTML 列表
        tables = result.get("tables", [])
        if tables:
            yield _sse("tables", {"html": tables})

        yield _sse("done", {"session_id": body.session_id})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


def _sse(event: str, data: dict) -> str:
    """格式化单条 SSE 消息。"""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
