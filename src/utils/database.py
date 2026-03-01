"""
对话历史数据库管理模块
使用 SQLite 存储会话和聊天记录
支持多会话管理和上下文持久化
"""

import sqlite3
import uuid
import json
from pathlib import Path
from typing import List, Dict, Optional, Any
from datetime import datetime
from dataclasses import dataclass, asdict
import logging

logger = logging.getLogger(__name__)


@dataclass
class Session:
    """会话数据结构"""
    session_id: str
    title: str
    created_at: str
    updated_at: str
    file_path: Optional[str] = None
    context_summary: Optional[str] = None
    metadata: Optional[str] = None
    is_active: int = 1


@dataclass
class Message:
    """消息数据结构"""
    id: Optional[int]
    session_id: str
    role: str
    content: str
    timestamp: str
    intent: Optional[str] = None
    metadata: Optional[str] = None


class ChatDatabase:
    """对话数据库管理类 - 支持多会话"""
    
    def __init__(self, db_path: str = "./data/opsmind.db"):
        self.db_path = db_path
        self._ensure_db_exists()
    
    def _ensure_db_exists(self):
        """确保数据库存在并初始化表，支持从旧版本迁移"""
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        self._migrate_old_schema(cursor)
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                file_path TEXT,
                context_summary TEXT,
                metadata TEXT,
                is_active INTEGER DEFAULT 1
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                intent TEXT,
                metadata TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (session_id) REFERENCES sessions(session_id)
            )
        ''')
        
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_messages_session 
            ON chat_messages(session_id)
        ''')
        
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_sessions_updated 
            ON sessions(updated_at DESC)
        ''')
        
        conn.commit()
        conn.close()
    
    def _migrate_old_schema(self, cursor):
        """从旧版本数据库迁移"""
        cursor.execute('''
            SELECT name FROM sqlite_master 
            WHERE type='table' AND name='chat_messages'
        ''')
        
        if not cursor.fetchone():
            return
        
        cursor.execute('PRAGMA table_info(chat_messages)')
        columns = [col[1] for col in cursor.fetchall()]
        
        if 'session_id' not in columns:
            logger.info("检测到旧版本数据库，开始迁移...")
            
            col_names = []
            for col in ['id', 'role', 'content', 'timestamp', 'intent', 'created_at']:
                if col in columns:
                    col_names.append(col)
            
            cursor.execute(f'SELECT {", ".join(col_names)} FROM chat_messages')
            old_messages = cursor.fetchall()
            
            cursor.execute('DROP TABLE chat_messages')
            
            cursor.execute('''
                CREATE TABLE chat_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    intent TEXT,
                    metadata TEXT,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (session_id) REFERENCES sessions(session_id)
                )
            ''')
            
            default_session = self._create_default_session_internal(cursor)
            
            col_idx = {name: idx for idx, name in enumerate(col_names)}
            
            for msg in old_messages:
                role = msg[col_idx['role']] if 'role' in col_idx else ''
                content = msg[col_idx['content']] if 'content' in col_idx else ''
                timestamp = msg[col_idx['timestamp']] if 'timestamp' in col_idx else ''
                intent = msg[col_idx['intent']] if 'intent' in col_idx else None
                
                cursor.execute('''
                    INSERT INTO chat_messages (session_id, role, content, timestamp, intent)
                    VALUES (?, ?, ?, ?, ?)
                ''', (default_session, role, content, timestamp, intent))
            
            logger.info(f"迁移完成: {len(old_messages)} 条消息已迁移到默认会话")
    
    def _create_default_session_internal(self, cursor) -> str:
        """在事务内部创建默认会话"""
        session_id = str(uuid.uuid4())[:8]
        now = datetime.now().isoformat()
        
        cursor.execute('''
            INSERT INTO sessions (session_id, title, created_at, updated_at)
            VALUES (?, ?, ?, ?)
        ''', (session_id, "默认会话", now, now))
        
        return session_id
    
    def create_session(self, title: str = None) -> str:
        """
        创建新会话
        
        Args:
            title: 会话标题，默认自动生成
            
        Returns:
            session_id: 新会话的ID
        """
        session_id = str(uuid.uuid4())[:8]
        now = datetime.now().isoformat()
        
        if title is None:
            title = f"新会话 {datetime.now().strftime('%m-%d %H:%M')}"
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT INTO sessions (session_id, title, created_at, updated_at)
            VALUES (?, ?, ?, ?)
        ''', (session_id, title, now, now))
        
        conn.commit()
        conn.close()
        
        logger.info(f"创建新会话: {session_id} - {title}")
        return session_id
    
    def get_session(self, session_id: str) -> Optional[Dict]:
        """
        获取会话信息
        
        Args:
            session_id: 会话ID
            
        Returns:
            会话信息字典，不存在返回None
        """
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT session_id, title, created_at, updated_at, 
                   file_path, context_summary, metadata, is_active
            FROM sessions
            WHERE session_id = ?
        ''', (session_id,))
        
        row = cursor.fetchone()
        conn.close()
        
        if row is None:
            return None
        
        return {
            "session_id": row[0],
            "title": row[1],
            "created_at": row[2],
            "updated_at": row[3],
            "file_path": row[4],
            "context_summary": row[5],
            "metadata": json.loads(row[6]) if row[6] else None,
            "is_active": bool(row[7])
        }
    
    def list_sessions(self, limit: int = 50) -> List[Dict]:
        """
        获取会话列表（按更新时间倒序）
        
        Args:
            limit: 返回数量限制
            
        Returns:
            会话列表
        """
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT session_id, title, created_at, updated_at, 
                   file_path, is_active
            FROM sessions
            WHERE is_active = 1
            ORDER BY updated_at DESC
            LIMIT ?
        ''', (limit,))
        
        rows = cursor.fetchall()
        conn.close()
        
        sessions = []
        for row in rows:
            sessions.append({
                "session_id": row[0],
                "title": row[1],
                "created_at": row[2],
                "updated_at": row[3],
                "file_path": row[4],
                "is_active": bool(row[5])
            })
        
        return sessions
    
    def update_session(self, session_id: str, **kwargs) -> bool:
        """
        更新会话信息
        
        Args:
            session_id: 会话ID
            **kwargs: 要更新的字段（title, file_path, context_summary, metadata）
            
        Returns:
            是否更新成功
        """
        allowed_fields = ['title', 'file_path', 'context_summary', 'metadata']
        updates = {}
        
        for key, value in kwargs.items():
            if key in allowed_fields:
                if key == 'metadata' and isinstance(value, dict):
                    value = json.dumps(value, ensure_ascii=False)
                updates[key] = value
        
        if not updates:
            return False
        
        updates['updated_at'] = datetime.now().isoformat()
        
        set_clause = ', '.join([f"{k} = ?" for k in updates.keys()])
        values = list(updates.values()) + [session_id]
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute(f'''
            UPDATE sessions 
            SET {set_clause}
            WHERE session_id = ?
        ''', values)
        
        affected = cursor.rowcount
        conn.commit()
        conn.close()
        
        return affected > 0
    
    def delete_session(self, session_id: str) -> bool:
        """
        删除会话（软删除）
        
        Args:
            session_id: 会话ID
            
        Returns:
            是否删除成功
        """
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            UPDATE sessions 
            SET is_active = 0, updated_at = ?
            WHERE session_id = ?
        ''', (datetime.now().isoformat(), session_id))
        
        affected = cursor.rowcount
        conn.commit()
        conn.close()
        
        logger.info(f"删除会话: {session_id}")
        return affected > 0
    
    def add_message(self, role: str, content: str, timestamp: str, 
                    intent: str = None, session_id: str = None,
                    metadata: Dict = None) -> int:
        """
        添加消息到数据库
        
        Args:
            role: 角色（user/assistant/info/error）
            content: 消息内容
            timestamp: 时间戳
            intent: 意图类型
            session_id: 会话ID，为None则使用默认会话
            metadata: 额外元数据
            
        Returns:
            消息ID
        """
        if session_id is None:
            session_id = self._get_or_create_default_session()
        
        metadata_str = json.dumps(metadata, ensure_ascii=False) if metadata else None
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT INTO chat_messages 
            (session_id, role, content, timestamp, intent, metadata)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (session_id, role, content, timestamp, intent, metadata_str))
        
        message_id = cursor.lastrowid
        
        cursor.execute('''
            UPDATE sessions 
            SET updated_at = ?
            WHERE session_id = ?
        ''', (datetime.now().isoformat(), session_id))
        
        conn.commit()
        conn.close()
        
        return message_id
    
    def get_messages(self, session_id: str, limit: int = 100) -> List[Dict]:
        """
        获取指定会话的消息
        
        Args:
            session_id: 会话ID
            limit: 返回数量限制
            
        Returns:
            消息列表
        """
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT id, session_id, role, content, timestamp, intent, metadata
            FROM chat_messages
            WHERE session_id = ?
            ORDER BY id ASC
            LIMIT ?
        ''', (session_id, limit))
        
        rows = cursor.fetchall()
        conn.close()
        
        messages = []
        for row in rows:
            messages.append({
                "id": row[0],
                "session_id": row[1],
                "role": row[2],
                "content": row[3],
                "timestamp": row[4],
                "intent": row[5],
                "metadata": json.loads(row[6]) if row[6] else None
            })
        
        return messages
    
    def get_all_messages(self, session_id: str = None) -> List[Dict]:
        """
        获取所有消息（向后兼容）
        
        Args:
            session_id: 会话ID，为None则获取默认会话消息
            
        Returns:
            消息列表
        """
        if session_id is None:
            session_id = self._get_or_create_default_session()
        return self.get_messages(session_id)
    
    def clear_session_messages(self, session_id: str) -> bool:
        """
        清空指定会话的消息
        
        Args:
            session_id: 会话ID
            
        Returns:
            是否成功
        """
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            DELETE FROM chat_messages
            WHERE session_id = ?
        ''', (session_id,))
        
        cursor.execute('''
            UPDATE sessions 
            SET updated_at = ?, context_summary = NULL
            WHERE session_id = ?
        ''', (datetime.now().isoformat(), session_id))
        
        conn.commit()
        conn.close()
        
        logger.info(f"清空会话消息: {session_id}")
        return True
    
    def clear_all_messages(self):
        """清空所有消息（向后兼容）"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('DELETE FROM chat_messages')
        
        conn.commit()
        conn.close()
    
    def get_message_count(self, session_id: str = None) -> int:
        """
        获取消息总数
        
        Args:
            session_id: 会话ID，为None则统计所有
            
        Returns:
            消息数量
        """
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        if session_id:
            cursor.execute(
                'SELECT COUNT(*) FROM chat_messages WHERE session_id = ?',
                (session_id,)
            )
        else:
            cursor.execute('SELECT COUNT(*) FROM chat_messages')
        
        count = cursor.fetchone()[0]
        conn.close()
        return count
    
    def get_recent_messages(self, session_id: str, limit: int = 20) -> List[Dict]:
        """
        获取最近N条消息（用于构建上下文）
        
        Args:
            session_id: 会话ID
            limit: 返回数量
            
        Returns:
            消息列表（按时间正序）
        """
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT role, content, intent
            FROM chat_messages
            WHERE session_id = ? AND role IN ('user', 'assistant')
            ORDER BY id DESC
            LIMIT ?
        ''', (session_id, limit))
        
        rows = cursor.fetchall()
        conn.close()
        
        messages = []
        for row in reversed(rows):
            messages.append({
                "role": row[0],
                "content": row[1],
                "intent": row[2]
            })
        
        return messages
    
    def update_context_summary(self, session_id: str, summary: str) -> bool:
        """
        更新会话的上下文摘要
        
        Args:
            session_id: 会话ID
            summary: 摘要内容
            
        Returns:
            是否成功
        """
        return self.update_session(session_id, context_summary=summary)
    
    def get_context_summary(self, session_id: str) -> Optional[str]:
        """
        获取会话的上下文摘要
        
        Args:
            session_id: 会话ID
            
        Returns:
            摘要内容，不存在返回None
        """
        session = self.get_session(session_id)
        if session:
            return session.get('context_summary')
        return None
    
    def _get_or_create_default_session(self) -> str:
        """获取或创建默认会话"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT session_id FROM sessions 
            WHERE is_active = 1 
            ORDER BY updated_at DESC 
            LIMIT 1
        ''')
        
        row = cursor.fetchone()
        conn.close()
        
        if row:
            return row[0]
        
        return self.create_session("默认会话")
    
    def migrate_from_old_format(self):
        """
        从旧格式迁移数据
        将没有session_id的消息关联到默认会话
        """
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT name FROM sqlite_master 
            WHERE type='table' AND name='chat_messages'
        ''')
        
        if not cursor.fetchone():
            conn.close()
            return
        
        cursor.execute('PRAGMA table_info(chat_messages)')
        columns = [col[1] for col in cursor.fetchall()]
        
        if 'session_id' not in columns:
            conn.close()
            return
        
        cursor.execute('''
            SELECT COUNT(*) FROM chat_messages 
            WHERE session_id IS NULL OR session_id = ''
        ''')
        
        orphan_count = cursor.fetchone()[0]
        
        if orphan_count > 0:
            default_session = self._get_or_create_default_session()
            
            cursor.execute('''
                UPDATE chat_messages 
                SET session_id = ?
                WHERE session_id IS NULL OR session_id = ''
            ''', (default_session,))
            
            conn.commit()
            logger.info(f"迁移了 {orphan_count} 条消息到默认会话")
        
        conn.close()
