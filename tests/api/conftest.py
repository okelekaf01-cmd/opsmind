"""
FastAPI 测试 fixtures

说明：
- 使用 fastapi.testclient.TestClient（同步），不依赖 pytest-asyncio
- mock_core 覆盖 get_opsmind_core 依赖，不触发真实 DeepSeek API 调用
- test_curl.sh 已覆盖真实集成验证，pytest 专注 FastAPI 层（路由/SSE格式/错误处理）
"""
import pytest
from unittest.mock import MagicMock
from fastapi.testclient import TestClient

from src.api.main import app
from src.api.deps import get_opsmind_core


@pytest.fixture
def mock_core():
    """模拟 OpsMindCore，所有方法预设正常返回值。"""
    core = MagicMock()

    # 会话管理
    core.list_sessions.return_value = [
        {
            "session_id": "sess-001",
            "title": "测试会话",
            "created_at": "2026-03-22T10:00:00",
            "file_path": None,
        }
    ]
    core.create_session.return_value = "sess-new"
    core.delete_session.return_value = True
    core.clear_session.return_value = True
    core.get_status.return_value = {
        "state": "idle",
        "intent": None,
        "has_file": False,
        "file_path": None,
        "session_id": "sess-001",
        "session_title": "测试会话",
        "message_count": 1,
        "timestamp": "2026-03-22T10:00:00",
    }

    # context_manager（历史消息 + 重命名）
    core.context_manager = MagicMock()
    core.context_manager.get_messages.return_value = [
        {
            "id": 1,
            "role": "user",
            "content": "你好",
            "timestamp": "2026-03-22T10:00:00",
            "intent": None,
            "metadata": None,
            "session_id": "sess-001",
        },
        {
            "id": 2,
            "role": "assistant",
            "content": "测试回答内容",
            "timestamp": "2026-03-22T10:00:01",
            "intent": "DATA",
            "metadata": {
                "logic": "TREND",
                "domain": "FINANCE",
                "charts": [
                    {
                        "filename": "chart_20260324_line.html",
                        "url": "/api/charts/chart_20260324_line.html",
                        "type": "html",
                        "chart_type": "line",
                    }
                ],
                "tables": [
                    {
                        "filename": "table_20260324_0.html",
                        "url": "/api/charts/table_20260324_0.html",
                        "table_type": "trend",
                    }
                ],
                "tools": [
                    {"name": "plan_analysis", "status": "done"}
                ],
            },
            "session_id": "sess-001",
        }
    ]
    core.context_manager.db = MagicMock()
    core.context_manager.db.update_session.return_value = True

    # 文件上传
    core.set_uploaded_file.return_value = None

    # 流式对话（RAG 正常返回，无图表/表格）
    core.process_query.return_value = {
        "response": "测试回答内容",
        "answer": "测试回答内容",
        "intent": "RAG",
        "logic": None,
        "domain": None,
        "chart_files": [],
        "interactive_charts": {},
        "tables": [],
        "table_config_file": None,
    }

    return core


@pytest.fixture
def client(mock_core):
    """TestClient，已注入 mock_core，隔离所有外部依赖。"""
    app.dependency_overrides[get_opsmind_core] = lambda: mock_core
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
