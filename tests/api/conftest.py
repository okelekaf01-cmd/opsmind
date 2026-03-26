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
from src.api.dependencies import get_current_admin_user, get_current_user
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
    core.update_preprocess_fix.return_value = True
    core.get_db_connection_info.return_value = None
    core.set_db_connection.return_value = {
        "name": "HR 数据库",
        "db_type": "mysql",
        "host": "127.0.0.1",
        "port": 3306,
        "database": "hr_db",
        "username": "readonly",
    }
    core.remove_db_connection.return_value = True
    core.test_db_connection.return_value = {
        "success": True,
        "latency_ms": 18,
        "error": None,
    }
    core.test_session_db_connection.return_value = {
        "success": True,
        "latency_ms": 22,
        "error": None,
    }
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
    core.get_workbench_settings.return_value = {
        "theme": "dark",
        "default_home": "chat",
        "default_report_format": "md",
        "context_auto_compress_enabled": True,
        "context_auto_compress_threshold": 24,
        "context_summary_refresh_interval": 8,
        "recent_messages_with_summary": 8,
    }
    core.update_workbench_settings.return_value = core.get_workbench_settings.return_value
    core.get_admin_settings.return_value = {
        "charts_path": "./data/exports/charts",
        "report_default_format": "md",
        "context_auto_compress_enabled": True,
        "context_auto_compress_threshold": 24,
        "context_summary_refresh_interval": 8,
        "recent_messages_with_summary": 8,
    }
    core.update_admin_settings.return_value = core.get_admin_settings.return_value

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
                "agent_trace": [
                    {
                        "message": "第 1 轮推理：分析当前问题并决定下一步动作。",
                        "phase": "agent_loop",
                        "level": "info",
                        "timestamp": "10:00:01",
                    }
                ],
                "preprocessing_issues": {
                    "auto_applied": [],
                    "ask_issues": [
                        {
                            "issue_type": "wide_table",
                            "user_message": "检测到宽表格式，建议把年份改成单独一列后再继续分析。",
                            "params": {
                                "action": "melt",
                                "id_vars": ["省份"],
                                "value_vars": ["2021", "2022"],
                            },
                            "confidence": 0.78,
                        }
                    ],
                    "inform_issues": [],
                },
            },
            "session_id": "sess-001",
        }
    ]
    core.context_manager.db = MagicMock()
    core.context_manager.db.get_session.return_value = {
        "session_id": "sess-001",
        "title": "测试会话",
        "created_at": "2026-03-22T10:00:00",
        "updated_at": "2026-03-22T10:00:00",
        "file_path": None,
        "context_summary": None,
        "metadata": {},
        "is_active": True,
        "user_id": "user-001",
    }
    core.context_manager.db.update_session.return_value = True
    core.context_manager.db.list_kb_documents.return_value = {
        "documents": [
            {
                "id": "kb-doc-001",
                "filename": "员工请假制度.md",
                "display_name": "员工请假制度",
                "collection_type": "enterprise",
                "category": "制度",
                "tags": ["人事"],
                "status": "ready",
                "chunk_count": 6,
                "uploaded_by": "user-001",
                "created_at": "2026-03-24T12:00:00",
                "updated_at": "2026-03-24T12:00:00",
                "size_bytes": 2048,
            }
        ],
        "total_documents": 1,
        "total_chunks": 42,
        "offset": 0,
        "limit": 20,
        "has_more": False,
    }
    core.context_manager.db.get_kb_categories.return_value = ["制度"]
    core.context_manager.db.get_kb_document_by_filename.return_value = {
        "id": "kb-doc-001",
        "filename": "员工请假制度.md",
        "display_name": "员工请假制度",
        "collection_type": "enterprise",
        "uploaded_by": "user-001",
    }
    core.context_manager.db.delete_kb_document.return_value = True

    # 文件上传
    core.set_uploaded_file.return_value = None
    core.ingest_knowledge_document.return_value = {
        "success": True,
        "filename": "员工请假制度.md",
        "chunks_added": 6,
        "replaced_chunks_removed": 0,
        "total_chunks": 42,
        "collection": "opsmind_kb_api",
    }
    core.list_knowledge_documents.return_value = {
        "documents": [
            {
                "filename": "员工请假制度.md",
                "size_bytes": 2048,
                "updated_at": "2026-03-24T12:00:00",
            }
        ],
        "total_documents": 1,
        "offset": 0,
        "limit": 20,
        "has_more": False,
    }
    core.delete_knowledge_document.return_value = {
        "success": True,
        "filename": "员工请假制度.md",
        "removed_chunks": 6,
    }
    core._ensure_kb_engine.return_value.get_stats.return_value = {
        "document_chunks": 42,
    }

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
    fake_user = {
        "id": "user-001",
        "email": "ann@example.com",
        "display_name": "Ann",
        "is_active": True,
        "is_admin": True,
        "auth_provider": "local",
        "created_at": "2026-03-22T09:00:00",
        "last_login_at": None,
    }
    app.dependency_overrides[get_opsmind_core] = lambda: mock_core
    app.dependency_overrides[get_current_user] = lambda: fake_user
    app.dependency_overrides[get_current_admin_user] = lambda: fake_user
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
