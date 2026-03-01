"""手动迁移旧数据库"""

import sqlite3
import uuid
from datetime import datetime

db_path = 'd:/opsmind/data/opsmind.db'

print("连接数据库...")
conn = sqlite3.connect(db_path)
cursor = conn.cursor()

cursor.execute('PRAGMA table_info(chat_messages)')
columns = [col[1] for col in cursor.fetchall()]
print(f"当前列: {columns}")

if 'session_id' not in columns:
    print("需要迁移: 缺少 session_id 列")
    
    col_names = []
    for col in ['id', 'role', 'content', 'timestamp', 'intent', 'created_at']:
        if col in columns:
            col_names.append(col)
    
    print(f"将迁移的列: {col_names}")
    
    cursor.execute(f'SELECT {", ".join(col_names)} FROM chat_messages')
    old_messages = cursor.fetchall()
    print(f"找到 {len(old_messages)} 条消息")
    
    session_id = str(uuid.uuid4())[:8]
    now = datetime.now().isoformat()
    
    cursor.execute('''
        INSERT OR IGNORE INTO sessions (session_id, title, created_at, updated_at)
        VALUES (?, ?, ?, ?)
    ''', (session_id, "默认会话", now, now))
    print(f"创建默认会话: {session_id}")
    
    cursor.execute('DROP TABLE chat_messages')
    print("删除旧表...")
    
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
    print("创建新表...")
    
    col_idx = {name: idx for idx, name in enumerate(col_names)}
    
    for msg in old_messages:
        role = msg[col_idx['role']] if 'role' in col_idx else ''
        content = msg[col_idx['content']] if 'content' in col_idx else ''
        timestamp = msg[col_idx['timestamp']] if 'timestamp' in col_idx else ''
        intent = msg[col_idx['intent']] if 'intent' in col_idx else None
        
        cursor.execute('''
            INSERT INTO chat_messages (session_id, role, content, timestamp, intent)
            VALUES (?, ?, ?, ?, ?)
        ''', (session_id, role, content, timestamp, intent))
    
    conn.commit()
    print(f"迁移完成: {len(old_messages)} 条消息已迁移")
else:
    print("数据库已是新版本，无需迁移")

cursor.execute('PRAGMA table_info(chat_messages)')
columns = [col[1] for col in cursor.fetchall()]
print(f"迁移后列: {columns}")

conn.close()
print("完成!")
