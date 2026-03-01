"""检查数据库状态"""

import sqlite3
import os

db_path = 'd:/opsmind/data/opsmind.db'

if not os.path.exists(db_path):
    print("数据库文件不存在")
else:
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = cursor.fetchall()
    print(f"表: {[t[0] for t in tables]}")
    
    for table in tables:
        table_name = table[0]
        cursor.execute(f"PRAGMA table_info({table_name})")
        columns = cursor.fetchall()
        print(f"\n{table_name} 表结构:")
        for col in columns:
            print(f"  - {col[1]} ({col[2]})")
    
    conn.close()
