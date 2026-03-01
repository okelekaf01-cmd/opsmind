"""测试 OpsMindCore 初始化"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

print("开始测试...")

from src.utils.database import ChatDatabase

print("1. 测试数据库...")
db = ChatDatabase()
sessions = db.list_sessions()
print(f"   会话数: {len(sessions)}")

from src.services.context_manager import ContextManager

print("2. 测试 ContextManager...")
cm = ContextManager()
print(f"   当前会话: {cm.current_session_id}")

from src.main_workflow import OpsMindCore

print("3. 测试 OpsMindCore...")
core = OpsMindCore()
print(f"   初始化成功!")
print(f"   当前会话: {core.current_session_id}")

stats = core.get_session_stats()
print(f"   消息数: {stats['message_count']}")

print("\n所有测试通过!")
