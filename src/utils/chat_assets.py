"""
聊天结果可视化资产构建工具。

用于：
- 在后端完成分析后，生成前端可直接消费的 chart/table item
- 持久化到消息 metadata，保证刷新后仍能恢复交互图表和工具步骤
"""

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

CHARTS_DIR = Path("./data/exports/charts")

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


def build_asset_timestamp(timestamp: Optional[str] = None) -> str:
    """将 ISO 时间戳转换为稳定的资产时间戳；缺失时回退到当前时间。"""
    if not timestamp:
        return datetime.now().strftime("%Y%m%d_%H%M%S")
    try:
        return datetime.fromisoformat(timestamp).strftime("%Y%m%d_%H%M%S")
    except ValueError:
        return datetime.now().strftime("%Y%m%d_%H%M%S")


def build_chart_items(result: Dict[str, Any], ts: str) -> List[Dict[str, Any]]:
    """构建 ChartItem 列表，必要时为 Plotly 图落盘 HTML。"""
    items: List[Dict[str, Any]] = []
    CHARTS_DIR.mkdir(parents=True, exist_ok=True)

    for fname in result.get("chart_files", []):
        fname = os.path.basename(fname)
        stem = Path(fname).stem
        parts = stem.split("_", 3)
        chart_type = parts[3] if len(parts) >= 4 else "unknown"
        items.append({
            "filename": fname,
            "url": f"/api/charts/{fname}",
            "type": "png",
            "chart_type": chart_type,
        })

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


def normalize_chart_items(raw_items: Any) -> List[Dict[str, Any]]:
    """兼容旧 metadata 中的图表字符串列表。"""
    if not raw_items:
        return []

    if isinstance(raw_items, list) and raw_items and isinstance(raw_items[0], dict):
        return raw_items

    items: List[Dict[str, Any]] = []
    for raw in raw_items if isinstance(raw_items, list) else []:
        if not isinstance(raw, str):
            continue
        fname = os.path.basename(raw)
        stem = Path(fname).stem
        parts = stem.split("_", 3)
        inferred_type = "html" if fname.endswith(".html") else "png"
        chart_type = parts[3] if len(parts) >= 4 else stem
        items.append({
            "filename": fname,
            "url": f"/api/charts/{fname}",
            "type": inferred_type,
            "chart_type": chart_type,
        })
    return items


def build_table_items(result: Dict[str, Any], ts: str) -> List[Dict[str, Any]]:
    """构建 TableItem 列表，并将 xlsx 导出转成可嵌入 HTML。"""
    xlsx_fnames = result.get("tables", [])
    if not xlsx_fnames:
        return []

    CHARTS_DIR.mkdir(parents=True, exist_ok=True)

    type_lookup: Dict[str, str] = {}
    config_path = result.get("table_config_file")
    if config_path and os.path.exists(config_path):
        try:
            with open(config_path, encoding="utf-8") as cf:
                cfg = json.load(cf)
            col_maps = cfg.get("column_mappings", {})
            for table_type in cfg.get("table_types", []):
                type_lookup[table_type] = table_type
                title = col_maps.get(table_type, {}).get("title", "")
                if title:
                    safe = "".join(
                        c if (c.isalnum() or ord(c) > 127) else "_"
                        for c in title
                    )[:20].strip("_")
                    if safe:
                        type_lookup[safe] = table_type
        except Exception:
            pass

    items: List[Dict[str, Any]] = []
    for idx, xlsx_fname in enumerate(xlsx_fnames):
        stem = Path(xlsx_fname).stem
        parts = stem.split("_", 3)
        suffix = parts[3] if len(parts) >= 4 else ""
        table_type = type_lookup.get(suffix, suffix) or "unknown"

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


def normalize_table_items(raw_items: Any) -> List[Dict[str, Any]]:
    """兼容旧 metadata 中的表格字符串列表。"""
    if not raw_items:
        return []

    if isinstance(raw_items, list) and raw_items and isinstance(raw_items[0], dict):
        return raw_items

    items: List[Dict[str, Any]] = []
    for idx, raw in enumerate(raw_items if isinstance(raw_items, list) else []):
        if not isinstance(raw, str):
            continue
        fname = os.path.basename(raw)
        if fname.endswith(".html"):
            items.append({
                "filename": fname,
                "url": f"/api/charts/{fname}",
                "table_type": "unknown",
            })
            continue

        if not fname.endswith((".xlsx", ".xls")):
            continue

        xlsx_path = CHARTS_DIR / fname
        html_fname = f"legacy_{Path(fname).stem}_{idx}.html"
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
            "table_type": "unknown",
        })
    return items


def build_tool_items(tool_calls_log: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """将后端 tool log 转成前端展示所需结构。"""
    items: List[Dict[str, Any]] = []
    for call in tool_calls_log or []:
        item = {
            "name": call.get("name", "unknown_tool"),
            "status": "error" if call.get("status") == "error" else "done",
        }
        if call.get("status") == "error":
            item["errorMsg"] = call.get("error") or "工具执行失败"
        items.append(item)
    return items


def normalize_tool_items(raw_tools: Any, raw_tool_calls: Any = None) -> List[Dict[str, Any]]:
    """兼容新旧 metadata 中的 tools/tool_calls 结构。"""
    if isinstance(raw_tools, list) and raw_tools:
        if isinstance(raw_tools[0], dict) and "name" in raw_tools[0]:
            return raw_tools

    return build_tool_items(raw_tool_calls if isinstance(raw_tool_calls, list) else [])
