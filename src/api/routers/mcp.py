"""OpsMind MCP Server 端点（Sub-D2）。

挂载路径：/mcp
传输层：SSE（Server-Sent Events）
鉴权：Authorization: Bearer {OPSMIND_API_KEY}

Claude Code 使用方式：
  claude mcp add opsmind --transport sse http://localhost:8000/mcp \\
    --header "Authorization: Bearer {token}"

6 个工具：
  1. analyze_data         — 自然语言提问 → OpsMindCore.process_query
  2. build_knowledge_base — 触发 build_kb_for_dataspace
  3. list_dataspaces      — 列出所有 DataSpace
  4. query_sql            — 对 dataspace 执行 SQL（DuckDB 只读）
  5. read_feishu_bitable  — 读飞书多维表格，返回结构化数据
  6. push_feishu_message  — 调 FeishuPusher 发消息

若 mcp[server] 包不可用，暴露简单的 GET /mcp 返回 503 提示。
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse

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

_OPSMIND_API_KEY = os.getenv("OPSMIND_API_KEY", "")


# ─────────────────────────────────────────────────────────────────────────────
# 鉴权
# ─────────────────────────────────────────────────────────────────────────────


def _check_auth(authorization: Optional[str]) -> None:
    """验证 Bearer token。无配置时全部放行（本地开发）。"""
    if not _OPSMIND_API_KEY:
        return
    if not authorization:
        raise HTTPException(status_code=401, detail="缺少 Authorization header")
    parts = authorization.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise HTTPException(status_code=401, detail="Authorization 格式错误，应为 Bearer <token>")
    if parts[1] != _OPSMIND_API_KEY:
        raise HTTPException(status_code=403, detail="API Key 无效")


# ─────────────────────────────────────────────────────────────────────────────
# 工具实现
# ─────────────────────────────────────────────────────────────────────────────


async def _tool_analyze_data(
    query: str,
    dataspace_id: Optional[str] = None,
    session_id: Optional[str] = None,
    *,
    core: OpsMindCore,
    runtime: QueryRuntime,
) -> Dict[str, Any]:
    """工具 1：自然语言分析数据。"""
    # 若无 session_id，自动新建
    if not session_id:
        try:
            session_id = await asyncio.to_thread(
                core.create_session,
                title="MCP 分析会话",
                user_id="mcp_client",
            )
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": f"create_session 失败: {exc}"}

    try:
        runtime_result = await QueryRuntimeClient(runtime).collect(
            QueryRequest(
                query=query,
                session_id=session_id,
                principal=Principal(subject="mcp_client", kind="service"),
                model_preset="fast",
            )
        )
        result = project_legacy_result(runtime_result)
        if result.get("status") == "error":
            return {
                "success": False,
                "session_id": session_id,
                "error": result.get("error") or "分析失败",
            }
        return {
            "success": True,
            "session_id": session_id,
            "answer": result.get("response") or result.get("answer") or "",
            "chart_files": list(result.get("chart_files") or []),
            "tables": list(result.get("tables") or []),
        }
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": str(exc)}


def _tool_build_knowledge_base(dataspace_id: str) -> Dict[str, Any]:
    """工具 2：对指定 dataspace_id 触发 KB 构建。"""
    from src.services.dataspace import DataSpaceRegistry
    from src.services.knowledge_base import build_kb_for_dataspace

    reg = DataSpaceRegistry()
    space = reg.get(dataspace_id)
    if space is None:
        return {"success": False, "error": f"DataSpace {dataspace_id} 不存在"}
    try:
        summary = build_kb_for_dataspace(space, db_handle=None)
        return {"success": True, "dataspace_id": dataspace_id, "summary": summary}
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": str(exc)}


def _tool_list_dataspaces() -> Dict[str, Any]:
    """工具 3：列出所有 DataSpace。"""
    from src.services.dataspace import DataSpaceRegistry
    reg = DataSpaceRegistry()
    try:
        spaces = reg.list_all()
        return {
            "success": True,
            "count": len(spaces),
            "dataspaces": [s.to_dict() for s in spaces],
        }
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": str(exc)}


def _tool_query_sql(dataspace_id: str, sql: str) -> Dict[str, Any]:
    """工具 4：对指定 dataspace_id 执行 SQL（DuckDB 只读）。"""
    from src.services.dataspace import DataSpaceRegistry
    from pathlib import Path

    reg = DataSpaceRegistry()
    space = reg.get(dataspace_id)
    if space is None:
        return {"success": False, "error": f"DataSpace {dataspace_id} 不存在"}

    db_path = space.db_path
    if not db_path or not Path(db_path).exists():
        return {"success": False, "error": f"DataSpace {dataspace_id} 的数据库文件不存在"}

    # 仅允许 SELECT/WITH
    sql_stripped = sql.strip().upper()
    if not (sql_stripped.startswith("SELECT") or sql_stripped.startswith("WITH")):
        return {"success": False, "error": "只允许 SELECT 或 WITH 查询"}

    try:
        import duckdb
        conn = duckdb.connect(str(db_path), read_only=True)
        try:
            rel = conn.execute(sql)
            columns = [desc[0] for desc in rel.description]
            rows = rel.fetchmany(1000)
            return {
                "success": True,
                "columns": columns,
                "rows": [list(r) for r in rows],
                "row_count": len(rows),
            }
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": str(exc)}


def _tool_read_feishu_bitable(
    url: str,
    filter_formula: Optional[str] = None,
) -> Dict[str, Any]:
    """工具 5：读飞书多维表格，返回结构化数据。"""
    from src.services.feishu_connector import FeishuConnector
    connector = FeishuConnector()
    try:
        app_token, table_id = connector.parse_bitable_url(url)
        df = connector.bitable_to_dataframe(app_token, table_id, filter_formula=filter_formula)
        if df.empty:
            return {"success": False, "error": "未读取到记录（可能为空表或权限不足）"}
        return {
            "success": True,
            "app_token": app_token,
            "table_id": table_id,
            "row_count": len(df),
            "columns": list(df.columns),
            "preview": df.head(10).to_dict(orient="records"),
        }
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": str(exc)}


def _tool_push_feishu_message(
    chat_id: str,
    text: Optional[str] = None,
    card_content: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """工具 6：调 FeishuPusher 发消息（text 或 card）。"""
    from src.services.feishu_pusher import FeishuPusher
    pusher = FeishuPusher()
    try:
        if card_content:
            result = pusher.push_card(chat_id, card_content)
        else:
            result = pusher.push_text(chat_id, text or "")
        return result
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": str(exc)}


# ─────────────────────────────────────────────────────────────────────────────
# MCP SSE 端点（尝试用 mcp[server]）
# ─────────────────────────────────────────────────────────────────────────────

# 工具分发表
_TOOL_DISPATCH = {
    "analyze_data": None,
    "build_knowledge_base": lambda args: _tool_build_knowledge_base(**args),
    "list_dataspaces": lambda args: _tool_list_dataspaces(),
    "query_sql": lambda args: _tool_query_sql(**args),
    "read_feishu_bitable": lambda args: _tool_read_feishu_bitable(**args),
    "push_feishu_message": lambda args: _tool_push_feishu_message(**args),
}

# MCP 工具 schema 定义
_MCP_TOOLS = [
    {
        "name": "analyze_data",
        "description": "Ask a natural language question about data in a DataSpace. Returns analysis result with optional charts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Natural language analysis question"},
                "dataspace_id": {"type": "string", "description": "DataSpace ID (optional)"},
                "session_id": {"type": "string", "description": "Session ID for conversation continuity (optional)"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "build_knowledge_base",
        "description": "Trigger knowledge base build for a DataSpace. Required before first use of analyze_data.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "dataspace_id": {"type": "string", "description": "DataSpace ID"},
            },
            "required": ["dataspace_id"],
        },
    },
    {
        "name": "list_dataspaces",
        "description": "List all available DataSpaces with their metadata.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "query_sql",
        "description": "Execute a read-only SQL query (SELECT/WITH) against a DataSpace's DuckDB database.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "dataspace_id": {"type": "string", "description": "DataSpace ID"},
                "sql": {"type": "string", "description": "Read-only SQL (SELECT or WITH only)"},
            },
            "required": ["dataspace_id", "sql"],
        },
    },
    {
        "name": "read_feishu_bitable",
        "description": "Read records from a Feishu Bitable (multi-dimensional table) and return structured data.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Feishu Bitable share URL"},
                "filter_formula": {"type": "string", "description": "Feishu filter formula (optional)"},
            },
            "required": ["url"],
        },
    },
    {
        "name": "push_feishu_message",
        "description": "Push a text message or interactive card to a Feishu group/chat.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "chat_id": {"type": "string", "description": "Feishu chat_id"},
                "text": {"type": "string", "description": "Plain text message (use either text or card_content)"},
                "card_content": {
                    "type": "object",
                    "description": "Feishu interactive card JSON (use either text or card_content)",
                },
            },
            "required": ["chat_id"],
        },
    },
]


# ── HTTP 端点：简单的 JSON-RPC over HTTP（兼容 MCP 协议）────────────────────


@router.get("/mcp")
async def mcp_info(authorization: Optional[str] = Header(None)):
    """MCP 服务信息端点。返回可用工具列表。"""
    _check_auth(authorization)
    return {
        "name": "opsmind",
        "version": "1.0.0",
        "description": "OpsMind MCP Server — 数据分析 + 飞书集成",
        "tools": _MCP_TOOLS,
    }


@router.post("/mcp")
async def mcp_call(
    request: Request,
    authorization: Optional[str] = Header(None),
    core: OpsMindCore = Depends(get_opsmind_core),
    runtime: QueryRuntime = Depends(get_query_runtime),
):
    """MCP JSON-RPC 调用端点。

    支持 MCP protocol methods:
      - initialize
      - tools/list
      - tools/call
    """
    _check_auth(authorization)

    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(status_code=400, detail="非 JSON 请求体")

    method = body.get("method", "")
    params = body.get("params") or {}
    req_id = body.get("id")

    def _ok(result: Any) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    def _err(code: int, message: str) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}

    if method == "initialize":
        return JSONResponse(_ok({
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "opsmind", "version": "1.0.0"},
        }))

    elif method == "tools/list":
        return JSONResponse(_ok({"tools": _MCP_TOOLS}))

    elif method == "tools/call":
        tool_name = params.get("name", "")
        tool_args = params.get("arguments") or {}

        if tool_name not in _TOOL_DISPATCH:
            return JSONResponse(_err(-32601, f"未知工具: {tool_name}"))

        try:
            dispatcher = _TOOL_DISPATCH[tool_name]
            if tool_name == "analyze_data":
                result = await _tool_analyze_data(
                    **tool_args,
                    core=core,
                    runtime=runtime,
                )
            else:
                result = await asyncio.to_thread(dispatcher, tool_args)
        except Exception as exc:  # noqa: BLE001
            logger.exception("[mcp] tools/call %s 失败", tool_name)
            return JSONResponse(_err(-32000, str(exc)))

        return JSONResponse(_ok({
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(result, ensure_ascii=False, default=str),
                }
            ],
        }))

    elif method == "notifications/initialized":
        # 客户端通知，无需响应
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {}})

    else:
        return JSONResponse(_err(-32601, f"不支持的 method: {method}"))


__all__ = ["router"]
