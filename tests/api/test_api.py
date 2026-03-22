"""
FastAPI 层自动化测试（pytest）
覆盖：健康检查 / 会话 CRUD / 文件上传 / SSE 流式对话
错误场景：A（process_query 返回 error）/ B（process_query 抛异常）/ C（非法文件类型）
路径穿越防护验证

运行方式：
    pytest tests/api/test_api.py -v
前提：无需启动 FastAPI 服务（TestClient 直接调用 ASGI app）
"""
import json
import os
import pytest

FIXTURE_CSV = os.path.join(os.path.dirname(__file__), "..", "fixtures", "sample.csv")


# ─────────────────────────── 工具函数 ────────────────────────────────────────

def _parse_sse_events(response) -> list[str]:
    """从 TestClient 流式响应中提取所有 event 名称列表。"""
    events = []
    with response as r:
        for line in r.iter_lines():
            if line.startswith("event:"):
                events.append(line.split(":", 1)[1].strip())
    return events


# ─────────────────────────── 1. 健康检查 ─────────────────────────────────────

def test_health(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["version"] == "0.6.0"


# ─────────────────────────── 2. 会话管理 ─────────────────────────────────────

def test_create_session(client, mock_core):
    resp = client.post("/api/sessions", json={"name": "pytest会话"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["session_id"] == "sess-new"
    assert body["name"] == "pytest会话"
    mock_core.create_session.assert_called_once_with("pytest会话")


def test_create_session_default_name(client, mock_core):
    resp = client.post("/api/sessions", json={})
    assert resp.status_code == 200
    mock_core.create_session.assert_called_once_with("新对话")


def test_list_sessions(client):
    resp = client.get("/api/sessions")
    assert resp.status_code == 200
    body = resp.json()
    assert "sessions" in body
    assert len(body["sessions"]) == 1
    session = body["sessions"][0]
    assert session["id"] == "sess-001"
    assert session["name"] == "测试会话"
    assert session["has_file"] is False


def test_rename_session(client, mock_core):
    resp = client.patch("/api/sessions/sess-001", json={"name": "新名称"})
    assert resp.status_code == 200
    assert resp.json()["success"] is True
    mock_core.context_manager.db.update_session.assert_called_once_with(
        "sess-001", title="新名称"
    )


def test_rename_session_not_found(client, mock_core):
    mock_core.context_manager.db.update_session.return_value = False
    resp = client.patch("/api/sessions/no-such-id", json={"name": "x"})
    assert resp.status_code == 404


def test_delete_session(client, mock_core):
    resp = client.delete("/api/sessions/sess-001")
    assert resp.status_code == 200
    assert resp.json()["success"] is True


def test_delete_session_not_found(client, mock_core):
    mock_core.delete_session.return_value = False
    resp = client.delete("/api/sessions/nonexistent")
    assert resp.status_code == 404


def test_get_messages(client):
    resp = client.get("/api/sessions/sess-001/messages")
    assert resp.status_code == 200
    body = resp.json()
    assert body["session_id"] == "sess-001"
    assert len(body["messages"]) == 1
    assert body["messages"][0]["role"] == "user"


def test_get_messages_session_not_found(client, mock_core):
    mock_core.context_manager.get_messages.return_value = None
    resp = client.get("/api/sessions/no-such-id/messages")
    assert resp.status_code == 404


# ─────────────────────────── 3. 文件上传 ─────────────────────────────────────

def test_upload_csv(client, mock_core):
    with open(FIXTURE_CSV, "rb") as f:
        resp = client.post(
            "/api/files/upload",
            files={"file": ("sample.csv", f, "text/csv")},
            data={"session_id": "sess-001"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["filename"] == "sample.csv"
    assert body["rows"] == 3
    assert body["columns"] == 3
    assert len(body["preview"]) == 3
    mock_core.set_uploaded_file.assert_called_once()


def test_upload_invalid_type(client):
    """错误场景 C：上传 .txt 文件 → 400"""
    resp = client.post(
        "/api/files/upload",
        files={"file": ("data.txt", b"hello", "text/plain")},
        data={"session_id": "sess-001"},
    )
    assert resp.status_code == 400
    assert ".txt" in resp.json()["detail"]


# ─────────────────────────── 4. SSE 流式对话 ─────────────────────────────────

def test_chat_stream_sse_format(client):
    """正常流程：验证 SSE 事件序列包含 intent / token / done。"""
    stream_ctx = client.stream(
        "POST",
        "/api/chat/stream",
        json={"session_id": "sess-001", "query": "你好"},
    )
    events = _parse_sse_events(stream_ctx)
    assert "intent" in events, f"缺少 intent 事件，实际: {events}"
    assert "token" in events, f"缺少 token 事件，实际: {events}"
    assert "done" in events, f"缺少 done 事件，实际: {events}"
    # done 必须是最后一个事件
    assert events[-1] == "done", f"done 不是最后事件，实际: {events}"


def test_chat_stream_done_contains_session_id(client):
    """done 事件的 data 中必须包含 session_id。"""
    done_data = None
    with client.stream(
        "POST",
        "/api/chat/stream",
        json={"session_id": "sess-001", "query": "测试"},
    ) as resp:
        current_event = None
        for line in resp.iter_lines():
            if line.startswith("event:"):
                current_event = line.split(":", 1)[1].strip()
            elif line.startswith("data:") and current_event == "done":
                done_data = json.loads(line.split(":", 1)[1].strip())
    assert done_data is not None
    assert done_data["session_id"] == "sess-001"


def test_chat_stream_error_on_error_result(client, mock_core):
    """错误场景 A：process_query 返回 error 状态 → SSE error 事件。"""
    mock_core.process_query.return_value = {
        "status": "error",
        "error": "请先上传数据文件后再进行数据分析",
    }
    stream_ctx = client.stream(
        "POST",
        "/api/chat/stream",
        json={"session_id": "sess-001", "query": "分析数据趋势"},
    )
    events = _parse_sse_events(stream_ctx)
    assert "error" in events, f"缺少 error 事件，实际: {events}"
    assert "done" in events, f"缺少 done 事件，实际: {events}"


def test_chat_stream_error_on_exception(client, mock_core):
    """错误场景 B：process_query 抛异常（如 session 不存在）→ SSE error 事件。"""
    mock_core.process_query.side_effect = Exception("会话不存在")
    stream_ctx = client.stream(
        "POST",
        "/api/chat/stream",
        json={"session_id": "no-such-session", "query": "测试"},
    )
    events = _parse_sse_events(stream_ctx)
    assert "error" in events, f"缺少 error 事件，实际: {events}"


# ─────────────────────────── 5. 图表静态资源 ─────────────────────────────────

def test_get_chart_not_found(client):
    resp = client.get("/api/charts/nonexistent_chart.html")
    assert resp.status_code == 404


def test_get_chart_path_traversal_dotdot(client):
    """路径穿越防护：文件名含 '..' → 400。"""
    resp = client.get("/api/charts/..evil.html")
    assert resp.status_code == 400


def test_get_chart_path_traversal_encoded_slash(client):
    """
    路径穿越防护：URL 编码斜杠 %2F。
    Starlette 将 %2F 解码为 / 后路由不匹配 → 404（路由层拦截）。
    400（handler 层拦截）或 404 均为安全响应，确认非 200 即可。
    """
    resp = client.get("/api/charts/sub%2Fevil.html")
    assert resp.status_code in (400, 404), (
        f"路径穿越应被拦截（400 或 404），实际: {resp.status_code}"
    )
