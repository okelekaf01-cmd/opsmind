"""
简化的会话上下文管理测试
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.utils.database import ChatDatabase

def test_database():
    print('=' * 60)
    print('测试 1: 数据库初始化')
    print('=' * 60)
    
    db = ChatDatabase('./data/test_opsmind.db')
    print('✓ 数据库初始化成功')
    return db

def test_session_creation(db):
    print()
    print('=' * 60)
    print('测试 2: 创建会话')
    print('=' * 60)
    
    session_id = db.create_session('测试会话1')
    print(f'✓ 创建会话: {session_id}')
    
    session = db.get_session(session_id)
    print(f'✓ 会话信息: {session["title"]}')
    return session_id

def test_messages(db, session_id):
    print()
    print('=' * 60)
    print('测试 3: 添加消息')
    print('=' * 60)
    
    msg_id = db.add_message('user', '你好', '10:00', session_id=session_id)
    print(f'✓ 添加消息 ID: {msg_id}')
    
    msg_id = db.add_message('assistant', '你好！有什么可以帮助您的？', '10:01', intent='RAG', session_id=session_id)
    print(f'✓ 添加消息 ID: {msg_id}')
    
    messages = db.get_messages(session_id)
    print(f'✓ 消息数量: {len(messages)}')
    
    for msg in messages:
        print(f'  - [{msg["role"]}] {msg["content"][:30]}')

def test_session_list(db):
    print()
    print('=' * 60)
    print('测试 4: 会话列表')
    print('=' * 60)
    
    sessions = db.list_sessions()
    print(f'✓ 会话总数: {len(sessions)}')
    for s in sessions:
        print(f'  - {s["session_id"]}: {s["title"]}')

def test_delete_session(db):
    print()
    print('=' * 60)
    print('测试 5: 删除会话')
    print('=' * 60)
    
    session_id = db.create_session('待删除会话')
    print(f'✓ 创建会话: {session_id}')
    
    result = db.delete_session(session_id)
    print(f'✓ 删除结果: {result}')
    
    session = db.get_session(session_id)
    print(f'✓ 会话状态: is_active={session["is_active"]}')

if __name__ == '__main__':
    db = test_database()
    session_id = test_session_creation(db)
    test_messages(db, session_id)
    test_session_list(db)
    test_delete_session(db)
    
    print()
    print('=' * 60)
    print('所有测试通过！')
    print('=' * 60)
