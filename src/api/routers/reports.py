"""
报告导出路由。

当前已由 FastAPI 主应用注册，提供报告预览、导出和渲染接口。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import Response

from src.api.dependencies import get_current_user
from src.api.deps import get_opsmind_core
from src.services.report_builder import ReportBuilder
from src.main_workflow import OpsMindCore

router = APIRouter()
report_builder = ReportBuilder()


def _markdown_table(columns: List[str], rows: List[Dict[str, Any]]) -> str:
    if not columns or not rows:
        return ""
    header = "| " + " | ".join(columns) + " |"
    divider = "| " + " | ".join("---" for _ in columns) + " |"
    body = []
    for row in rows:
        body.append("| " + " | ".join(str(row.get(column, "")) for column in columns) + " |")
    return "\n".join([header, divider, *body])


def _build_report_preview(
    core: OpsMindCore,
    session_id: str,
    current_user: Dict[str, Any],
) -> Dict[str, Any]:
    session = core.context_manager.db.get_session(session_id, user_id=current_user["id"])
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")

    messages = core.context_manager.get_messages(session_id)
    assistant_messages = [message for message in messages if message.get("role") == "assistant"]
    if not assistant_messages:
        raise HTTPException(status_code=400, detail="当前会话暂无可导出的助手内容")

    data_sources: List[str] = []
    if session.get("file_path"):
        data_sources.append(Path(str(session["file_path"])).name)
    db_connection = ((session.get("metadata") or {}).get("db_connection") or {})
    if isinstance(db_connection, dict) and db_connection.get("name"):
        data_sources.append(str(db_connection["name"]))

    sections = []
    for index, message in enumerate(assistant_messages, start=1):
        metadata = message.get("metadata") or {}
        db_query_export = metadata.get("db_query_export") or {}
        tables = []
        if db_query_export.get("preview_rows") and db_query_export.get("columns"):
            tables.append(
                {
                    "columns": [str(column) for column in db_query_export.get("columns", [])],
                    "rows": list(db_query_export.get("preview_rows", []) or []),
                }
            )
        sections.append(
            {
                "heading": f"分析结果 {index}",
                "content": str(message.get("content") or "").strip(),
                "charts": [
                    str(item.get("url") or item.get("filename"))
                    for item in metadata.get("charts", []) or []
                    if isinstance(item, dict)
                ],
                "tables": tables,
            }
        )

    summary = str(assistant_messages[0].get("content") or "").strip()
    if len(summary) > 400:
        summary = summary[:400] + "…"

    return {
        "title": str(session.get("title") or "OpsMind 报告"),
        "generated_at": datetime.now().isoformat(),
        "session_id": session_id,
        "user_display_name": current_user.get("display_name") or current_user.get("email") or "OpsMind 用户",
        "summary": summary,
        "sections": sections,
        "data_sources": data_sources,
    }


def _preview_to_builder_payload(preview: Dict[str, Any]) -> Dict[str, Any]:
    sections = []
    for section in preview["sections"]:
        content_parts = [section["content"]]
        for chart in section.get("charts", []):
            chart_name = Path(str(chart)).name
            content_parts.append(f"![{chart_name}]({chart})")
        for table in section.get("tables", []):
            markdown_table = _markdown_table(
                [str(column) for column in table.get("columns", [])],
                list(table.get("rows", []) or []),
            )
            if markdown_table:
                content_parts.append(markdown_table)
        sections.append(
            {
                "title": section["heading"],
                "content": "\n\n".join(part for part in content_parts if str(part).strip()),
                "kind": "markdown",
            }
        )
    return {
        "title": preview["title"],
        "summary": preview["summary"],
        "generated_at": preview["generated_at"],
        "metadata": {
            "session_id": preview["session_id"],
            "user_display_name": preview["user_display_name"],
            "data_sources": ", ".join(preview["data_sources"]),
        },
        "sections": sections,
    }


@router.get("/sessions/{session_id}/report/preview")
def preview_session_report(
    session_id: str,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    return _build_report_preview(core, session_id, current_user)


@router.get("/sessions/{session_id}/report/export")
def export_session_report(
    session_id: str,
    format: str = Query("md", description="导出格式: md | pdf"),
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    preview = _build_report_preview(core, session_id, current_user)
    export_format = "markdown" if format == "md" else format
    try:
        result = report_builder.export(_preview_to_builder_payload(preview), export_format=export_format)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"报告导出失败: {exc}") from exc

    headers = {
        "Content-Disposition": f'attachment; filename="{result["filename"]}"',
        "X-Report-Requested-Format": result["requested_format"],
        "X-Report-Actual-Format": result["actual_format"],
    }
    if result.get("warning"):
        headers["X-Report-Warning"] = result["warning"]

    return Response(
        content=result["content"],
        media_type=result["media_type"],
        headers=headers,
    )


@router.post("/reports/export")
def export_report(
    payload: Dict[str, Any] = Body(..., description="ReportDocument 结构化载荷"),
    format: str = Query("markdown", description="导出格式: markdown | html | pdf"),
):
    try:
        result = report_builder.export(payload, export_format=format)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"报告导出失败: {exc}") from exc

    headers = {
        "Content-Disposition": f'attachment; filename="{result["filename"]}"',
        "X-Report-Requested-Format": result["requested_format"],
        "X-Report-Actual-Format": result["actual_format"],
    }
    if result.get("warning"):
        headers["X-Report-Warning"] = result["warning"]

    return Response(
        content=result["content"],
        media_type=result["media_type"],
        headers=headers,
    )


@router.post("/reports/render")
def render_report_inline(
    payload: Dict[str, Any] = Body(..., description="ReportDocument 结构化载荷"),
    format: str = Query("html", description="渲染格式: markdown | html | pdf"),
):
    try:
        result = report_builder.export(payload, export_format=format)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"报告渲染失败: {exc}") from exc

    actual_format = result["actual_format"]
    raw_content = result["content"]
    if actual_format in {"markdown", "html"}:
        rendered_content: Any = raw_content.decode("utf-8")
    else:
        rendered_content = None

    return {
        "requested_format": result["requested_format"],
        "actual_format": actual_format,
        "filename": result["filename"],
        "media_type": result["media_type"],
        "warning": result.get("warning"),
        "content": rendered_content,
        "binary_size": len(raw_content),
    }
