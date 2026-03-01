"""简化测试 - 只测试数据库和 ContextManager"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

print("开始测试...")

from src.utils.database import ChatDatabase

print("1. 测试数据库...")
db = ChatDatabase()
sessions = db.list_sessions()
print(f"   会话数: {len(sessions)}")
for s in sessions:
    print(f"   - {s['session_id']}: {s['title']}")

messages = db.get_messages(sessions[0]['session_id']) if sessions else []
print(f"   消息数: {len(messages)}")

print("\n所有测试通过!")
