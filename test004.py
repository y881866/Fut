import sqlite3
import pandas as pd

db_path = 'data/fut01.db'
table_name = 'MXF01K'

conn = sqlite3.connect(db_path)

# 1. 總筆數
df = pd.read_sql_query(f"SELECT COUNT(*) FROM {table_name}", conn)
print(f"總筆數: {df.iloc[0,0]}")

# 2. 時間範圍
df = pd.read_sql_query(f"SELECT MIN(ts), MAX(ts) FROM {table_name}", conn)
min_dt = pd.to_datetime(df.iloc[0,0], unit='s')
max_dt = pd.to_datetime(df.iloc[0,1], unit='s')
print(f"時間範圍: {min_dt} ~ {max_dt}")

# 3. 最新5筆
df = pd.read_sql_query(f"SELECT ts, o, c, v FROM {table_name} ORDER BY ts DESC LIMIT 5", conn)
df['datetime'] = pd.to_datetime(df['ts'], unit='s')
print("\n最新5筆:")
for _, row in df.iterrows():
    print(f"  {row['datetime']} O:{row['o']} C:{row['c']} V:{row['v']}")

conn.close()