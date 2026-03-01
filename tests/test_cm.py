"""测试 ContextManager"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

print("测试 ContextManager...")

from src.services.context_manager import ContextManager

cm = ContextManager()
print(f"当前会话: {cm.current_session_id}")

sessions = cm.list_sessions()
print(f"会话数: {len(sessions)}")

context = cm.get_current_session()
print(f"会话标题: {context.title}")
print(f"消息数: {len(context.messages)}")
print(f"意图历史: {context.intent_history[:5]}...")

stats = cm.get_session_stats()
print(f"统计: RAG={stats['rag_query_count']}, DATA={stats['data_query_count']}")

print("\nContextManager 测试通过!")
