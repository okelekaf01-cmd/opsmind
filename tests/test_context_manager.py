"""
测试会话上下文管理功能
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.services.context_manager import ContextManager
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

def test_context_manager():
    print()
    print('=' * 60)
    print('测试 4: ContextManager')
    print('=' * 60)
    
    cm = ContextManager(db_path='./data/test_opsmind.db')
    print(f'✓ 当前会话: {cm.current_session_id}')
    
    new_session = cm.create_session('新测试会话')
    print(f'✓ 创建新会话: {new_session}')
    
    cm.switch_session(new_session)
    print(f'✓ 切换到新会话')
    
    cm.add_message('user', '测试消息')
    cm.add_message('assistant', '测试回复', intent='DATA')
    
    context = cm.get_current_session()
    print(f'✓ 会话标题: {context.title}')
    print(f'✓ 消息数: {len(context.messages)}')
    print(f'✓ 意图历史: {context.intent_history}')
    return cm

def test_llm_context(cm):
    print()
    print('=' * 60)
    print('测试 5: LLM 上下文构建')
    print('=' * 60)
    
    llm_context = cm.build_context_for_llm()
    print(f'✓ LLM 上下文消息数: {len(llm_context)}')
    for msg in llm_context:
        content = msg['content'][:30] if len(msg['content']) > 30 else msg['content']
        print(f'  - [{msg["role"]}] {content}...')

def test_stats(cm):
    print()
    print('=' * 60)
    print('测试 6: 会话统计')
    print('=' * 60)
    
    stats = cm.get_session_stats()
    print(f'✓ 会话ID: {stats["session_id"]}')
    print(f'✓ 消息数: {stats["message_count"]}')
    print(f'✓ RAG查询: {stats["rag_query_count"]}')
    print(f'✓ DATA查询: {stats["data_query_count"]}')

def test_session_list(cm):
    print()
    print('=' * 60)
    print('测试 7: 会话列表')
    print('=' * 60)
    
    sessions = cm.list_sessions()
    print(f'✓ 会话总数: {len(sessions)}')
    for s in sessions:
        print(f'  - {s["session_id"]}: {s["title"]}')

if __name__ == '__main__':
    db = test_database()
    session_id = test_session_creation(db)
    test_messages(db, session_id)
    cm = test_context_manager()
    test_llm_context(cm)
    test_stats(cm)
    test_session_list(cm)
    
    print()
    print('=' * 60)
    print('所有测试通过！')
    print('=' * 60)
