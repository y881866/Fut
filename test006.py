import shioaji as sj
import pandas as pd
import time
import sys
import os
import datetime 
import Class_SPFAPI
import sqlite3

class Config:
    START_YEAR = 2025
    END_YEAR   = 2025
    # 日盤時段定義 (08:45:00 ~ 13:45:00)
    DAY_SESSION_START = datetime.time( 8, 45, 0)
    DAY_SESSION_END   = datetime.time(13, 45, 0)
    # 完整性標準
    PERFECT_BARS = 300   # 標準1分K數量
    MIN_BARS = 250       # 最小可補齊數量
    # 路徑配置
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    OUTPUT_DIR = os.path.join(BASE_DIR, 'logs')
def remove_duplicates(df: pd.DataFrame) -> pd.DataFrame:    # 去除重複時間戳，保留第一條
    if df.empty:    return df
    original_len = len(df)
    df = df.drop_duplicates(subset=['ts'], keep='first').reset_index(drop=True)
    removed = original_len - len(df)
    if removed > 0: print(f"🔧 去重: 移除 {removed} 條重複數據")
    return df
def filter_day_session(df: pd.DataFrame) -> pd.DataFrame:   # 只保留日盤時段 (08:45~13:45)
    if df.empty:    return df
    df['datetime'] = pd.to_datetime(df['ts'], unit='s')     # 將時間戳轉為datetime
    df['time'] = df['datetime'].dt.time
    df['date'] = df['datetime'].dt.date
    # 篩選日盤時段
    mask = (df['time'] >= Config.DAY_SESSION_START) & (df['time'] <= Config.DAY_SESSION_END)
    df_day = df[mask].copy()
    removed = len(df) - len(df_day)
    print(f"🌅 日盤篩選: 保留 {len(df_day)} 條，移除夜盤 {removed} 條")
    return df_day

def main():
    # 初始化API 登入永豐金
    spfapi = Class_SPFAPI.SPFAPI(simu=True)
    spfapi.proc_login()
    time.sleep(3)
    contract = spfapi.api.Contracts.Futures.MXF.MXFR1
    start= '2026-02-11'         # 只能給日期 不包含時間 要過濾 取出後自行過濾
    end  = '2026-02-11'
    msg0 = f" {start} ~ {end} "
    kbars = spfapi.api.kbars( contract=contract, start=start, end=end, timeout=30000 )
    if len(kbars.ts) == 0 :  return pd.DataFrame()
    # 轉換為DataFrame  永豐金API是"結束時間"標籤 (ex: 08:46 = 08:45~08:45:59) 減60秒轉成"開始時間"標籤 (ex: 08:45 = 08:45~08:45:59)
    df = pd.DataFrame({**kbars})
    print(len(df))
    df['ts'] = df['ts'] // 1_000_000_000 - 60   # 納秒→秒 然後減60秒
    #df['datetime'] = pd.to_datetime(df['ts'], unit='s')
    df=remove_duplicates(df)
    df= filter_day_session(df)
    print(df) 

# ------------------------------------------------------------------------------
if __name__ == "__main__":
    main()

