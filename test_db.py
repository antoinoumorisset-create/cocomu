import sys
sys.path.insert(0, '.')
from database import Database
db = Database('test_bot_data.db')
print('Tables created successfully')
import sqlite3
conn = sqlite3.connect('test_bot_data.db')
cursor = conn.cursor()
cursor.execute('SELECT name FROM sqlite_master WHERE type="table"')
for t in cursor.fetchall():
    print(f'  {t[0]}')
conn.close()
import os
os.remove('test_bot_data.db')
if os.path.exists('test_bot_data.db-wal'):
    os.remove('test_bot_data.db-wal')
if os.path.exists('test_bot_data.db-shm'):
    os.remove('test_bot_data.db-shm')