"""
流式对话路由
POST /api/chat/stream  → text/event-stream (SSE)

SSE 事件规范：
  event: status   data: {"message": "..."}
  event: intent   data: {"primary": "DATA", "logic": "TREND", "domain": "FINANCE"}
  event: token    data: {"content": "..."}       ← 模拟流式，按 CHUNK_SIZE 切割
  event: charts   data: {"files": [ChartItem, ...]}
    ChartItem: {"filename", "url", "type": "html"|"png", "chart_type": "bar"|"scatter"|...}
  event: tables   data: {"files": [TableItem, ...]}
    TableItem: {"filename", "url", "table_type": "groupby"|"pivot"|...}
  event: done     data: {"session_id": "abc123"}
  event: error    data: {"message": "..."}
"""
import asyncio
import json
import os
from datetime import datetime
from pathlib import Path

import pandas as pd
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from src.api.deps import get_opsmind_core
from src.api.schemas import ChatRequest
from src.main_workflow import OpsMindCore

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


def _build_chart_items(result: dict, ts: str) -> list:
    """
    构建 ChartItem 列表，合并两种图表来源：
    1. chart_files  ← matplotlib PNG 文件名列表
    2. interactive_charts ← {chart_type: plotly_figure_json}，落盘为 HTML 文件
    """
    items = []
    CHARTS_DIR.mkdir(parents=True, exist_ok=True)

    # ── 1. matplotlib PNG 静态图 ─────────────────────────────────────────────
    for fname in result.get("chart_files", []):
        fname = os.path.basename(fname)
        stem = Path(fname).stem                   # chart_20260321_143022_bar
        parts = stem.split("_", 3)                # ['chart', date, time, 'bar']
        chart_type = parts[3] if len(parts) >= 4 else "unknown"
        items.append({
            "filename": fname,
            "url": f"/api/charts/{fname}",
            "type": "png",
            "chart_type": chart_type,
        })

    # ── 2. Plotly 交互图（figure JSON → HTML 文件）──────────────────────────
    for chart_type, fig_json in result.get("interactive_charts", {}).items():
        html_fname = f"chart_{ts}_{chart_type}.html"
        html_path = CHARTS_DIR / html_fname
        try:
            html_path.write_text(_PLOTLY_PRE + fig_json + _PLOTLY_POST, encoding="utf-8")
        except Exception:
            continue
        items.append({
            "filename": html_fname,
            "url": f"/api/charts/{html_fname}",
            "type": "html",
            "chart_type": chart_type,
        })

    return items


def _build_table_items(result: dict, ts: str) -> list:
    """
    构建 TableItem 列表：
    - 读取 xlsx 文件 → pandas.to_html() → 落盘为 .html
    - table_type 从 table_config_file JSON 中取（生成时已知），而不猜文件名
    """
    xlsx_fnames = result.get("tables", [])
    if not xlsx_fnames:
        return []

    CHARTS_DIR.mkdir(parents=True, exist_ok=True)

    # 从 table_config_file 构建 filename_suffix → table_type 的映射
    # suffix 可能是 table_type 本身，也可能是被重命名后的 safe_title
    type_lookup: dict = {}
    config_path = result.get("table_config_file")
    if config_path and os.path.exists(config_path):
        try:
            with open(config_path, encoding="utf-8") as cf:
                cfg = json.load(cf)
            col_maps = cfg.get("column_mappings", {})
            for tt in cfg.get("table_types", []):
                type_lookup[tt] = tt                          # 原始名直接映射
                title = col_maps.get(tt, {}).get("title", "")
                if title:
                    safe = "".join(
                        c if (c.isalnum() or ord(c) > 127) else "_"
                        for c in title
                    )[:20].strip("_")
                    if safe:
                        type_lookup[safe] = tt                # 重命名后的 title 也映射回 type
        except Exception:
            pass

    items = []
    for idx, xlsx_fname in enumerate(xlsx_fnames):
        # 从文件名后缀查 table_type（先查 config，找不到则直接用后缀）
        stem = Path(xlsx_fname).stem               # table_20260321_143022_groupby
        parts = stem.split("_", 3)                 # ['table', date, time, 'groupby']
        suffix = parts[3] if len(parts) >= 4 else ""
        table_type = type_lookup.get(suffix, suffix) or "unknown"

        # XLSX → HTML
        xlsx_path = CHARTS_DIR / xlsx_fname
        html_fname = f"table_{ts}_{idx}.html"
        html_path = CHARTS_DIR / html_fname
        try:
            df = pd.read_excel(str(xlsx_path))
            html_path.write_text(
                df.to_html(border=0, classes="tbl", justify="left"),
                encoding="utf-8",
            )
        except Exception:
            continue

        items.append({
            "filename": html_fname,
            "url": f"/api/charts/{html_fname}",
            "table_type": table_type,
        })

    return items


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
            yield _sse("done", {"session_id": body.session_id})
            return

        if result.get("status") == "error":
            yield _sse("error", {"message": result.get("error", "处理失败")})
            yield _sse("done", {"session_id": body.session_id})
            return

        ts = datetime.now().strftime("%Y%m%d_%H%M%S")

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
        chart_items = _build_chart_items(result, ts)
        if chart_items:
            yield _sse("charts", {"files": chart_items})

        # 表格 → TableItem 列表（xlsx → html，table_type 从 config 取）
        table_items = _build_table_items(result, ts)
        if table_items:
            yield _sse("tables", {"files": table_items})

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
