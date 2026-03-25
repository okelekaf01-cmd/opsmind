"""
聊天结果可视化资产构建工具。

用于：
- 在后端完成分析后，生成前端可直接消费的 chart/table item
- 持久化到消息 metadata，保证刷新后仍能恢复交互图表和工具步骤
"""

import json
import os
import re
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

_CHART_REF_PATTERN = re.compile(r"^\[\[chart_ref:(?P<ref>[^\]]+)\]\]$")
_TABLE_REF_PATTERN = re.compile(r"^\[\[table_ref:(?P<ref>[^\]]+)\]\]$")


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
            "ref": chart_type,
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
            "ref": chart_type,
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
            "ref": chart_type,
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
            "ref": table_type,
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
                "ref": "unknown",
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
            "ref": "unknown",
        })
    return items


def build_response_blocks_from_markdown(
    content: str,
    *,
    chart_refs: Optional[List[str]] = None,
    table_refs: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """将 Markdown 文本转换为 block 结构；若无显式锚点则回退为文段 + 资产尾插。"""
    text = str(content or "").strip()
    blocks: List[Dict[str, Any]] = []
    if text:
        chunks = [chunk.strip() for chunk in re.split(r"\n\s*\n", text) if chunk.strip()]
        blocks.extend({"type": "paragraph", "content": chunk} for chunk in chunks)

    for ref in chart_refs or []:
        blocks.append({"type": "chart_ref", "ref": ref})
    for ref in table_refs or []:
        blocks.append({"type": "table_ref", "ref": ref})
    return blocks


def parse_response_blocks(
    content: str,
    *,
    available_chart_refs: Optional[List[str]] = None,
    available_table_refs: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """解析回答中的 chart/table 标记，生成稳定 block 结构。"""
    chart_ref_set = set(available_chart_refs or [])
    table_ref_set = set(available_table_refs or [])
    text = str(content or "").strip()
    if not text:
        return []

    blocks: List[Dict[str, Any]] = []
    paragraph_lines: List[str] = []

    def flush_paragraph() -> None:
        nonlocal paragraph_lines
        raw = "\n".join(paragraph_lines).strip()
        if raw:
            chunks = [chunk.strip() for chunk in re.split(r"\n\s*\n", raw) if chunk.strip()]
            blocks.extend({"type": "paragraph", "content": chunk} for chunk in chunks)
        paragraph_lines = []

    for line in text.splitlines():
        stripped = line.strip()
        chart_match = _CHART_REF_PATTERN.match(stripped)
        table_match = _TABLE_REF_PATTERN.match(stripped)

        if chart_match:
            ref = chart_match.group("ref").strip()
            if ref in chart_ref_set:
                flush_paragraph()
                blocks.append({"type": "chart_ref", "ref": ref})
                continue
        if table_match:
            ref = table_match.group("ref").strip()
            if ref in table_ref_set:
                flush_paragraph()
                blocks.append({"type": "table_ref", "ref": ref})
                continue

        paragraph_lines.append(line)

    flush_paragraph()
    return blocks


def normalize_response_blocks(
    raw_blocks: Any,
    *,
    content: str = "",
    charts: Optional[List[Dict[str, Any]]] = None,
    tables: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """兼容新旧消息，统一得到 response_blocks。"""
    normalized: List[Dict[str, Any]] = []
    if isinstance(raw_blocks, list):
        for raw in raw_blocks:
            if not isinstance(raw, dict):
                continue
            block_type = raw.get("type")
            if block_type == "paragraph" and raw.get("content"):
                normalized.append({
                    "type": "paragraph",
                    "content": str(raw.get("content")),
                })
            elif block_type in {"chart_ref", "table_ref"} and raw.get("ref"):
                normalized.append({
                    "type": block_type,
                    "ref": str(raw.get("ref")),
                })

    if normalized:
        return normalized

    chart_refs = [item.get("ref") or item.get("chart_type") for item in charts or [] if isinstance(item, dict)]
    table_refs = [item.get("ref") or item.get("table_type") for item in tables or [] if isinstance(item, dict)]
    return build_response_blocks_from_markdown(
        content,
        chart_refs=[ref for ref in chart_refs if ref],
        table_refs=[ref for ref in table_refs if ref],
    )


def strip_response_ref_markers(content: str) -> str:
    lines: List[str] = []
    for line in str(content or "").splitlines():
        stripped = line.strip()
        if _CHART_REF_PATTERN.match(stripped) or _TABLE_REF_PATTERN.match(stripped):
            continue
        lines.append(line)
    return "\n".join(lines).strip()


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
