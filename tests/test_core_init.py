"""测试 OpsMindCore 初始化"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.main_workflow import OpsMindCore

print("正在初始化 OpsMindCore...")
core = OpsMindCore()
print("✓ OpsMindCore 初始化成功")
print(f"✓ 当前会话: {core.current_session_id}")

sessions = core.list_sessions()
print(f"✓ 会话列表: {len(sessions)} 个")
for s in sessions:
    print(f"  - {s['session_id']}: {s['title']}")
