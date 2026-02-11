import logging
import queue
import threading
import pandas as pd
import datetime
import time
import sqlite3  # 👈 加上這行

def load_data_from_db(db_path, table_name, start_date, end_date):
    """從SQLite數據庫載入原始數據"""
    try:
        conn = sqlite3.connect(db_path)
        query = f"""
        SELECT ts, o, h, l, c, v
        FROM {table_name}
        WHERE ts >= ? AND ts <= ?
        ORDER BY ts ASC
        """
        # ✅ 修正1：不乘1000，直接用秒
        start_ts = int(pd.Timestamp(f'{start_date} 00:00:00').timestamp())
        end_ts   = int(pd.Timestamp(f'{end_date} 23:59:59').timestamp())

        df = pd.read_sql_query(query, conn, params=(start_ts, end_ts))
        conn.close()
        
        if df.empty:
            # 👇 加上這行來顯示實際查詢的時間戳，幫助除錯
            print(f"🔍 查詢時間戳範圍: {start_ts} ({start_date}) 到 {end_ts} ({end_date})")
            raise ValueError(f"數據庫中無數據：{start_date} 到 {end_date}")
        
        # ✅ 修正2：unit='s' 不是 'ms'
        df['datetime'] = pd.to_datetime(df['ts'], unit='s')
        #df['datetime'] = df['datetime'].dt.tz_localize('UTC').dt.tz_convert('Asia/Taipei')
        df.set_index('datetime', inplace=True)
        df.sort_index(inplace=True)
        
        df = df[['o', 'h', 'l', 'c', 'v']]
        df.columns = ['open', 'high', 'low', 'close', 'volume']
        
        print(f"✅ 載入 {len(df)} 筆原始數據")
        print(f"📅 時間範圍: {df.index[0]} 到 {df.index[-1]}")
        return df
        
    except Exception as e:
        print(f"❌ 載入數據失敗: {e}")
        raise

def main():
    d_str = '2026-02-11'
    df = load_data_from_db(
        db_path='data/fut01.db',
        table_name='MXF01K',
        start_date=d_str,
        end_date=d_str
    )

    print(f"\n成功載入 {len(df)} 筆 2026-02-11 的數據")
    print(df.head(100))
# -------------------------------------------------------
if __name__ == "__main__":
    print(datetime.datetime.today())
    main()