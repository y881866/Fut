# 名稱:         Y1_histdata_proc.py
# 功能:         小台指歷史數據 分年下載→去重→日盤篩選→完整性檢查→補齊→輸出
# 版本:         _01:2026/02/11 (新建)
# 邏輯流程:
#   1. 按年分段下載數據
#   2. 去除重複時間戳
#   3. 只保留日盤時段 (08:45~13:45)
#   4. 按日分組檢查:
#      - 標準: 300根/日
#      - >250根: 補齊至300根
#      - <250根: 捨棄該日
#   5. 輸出統計結果
#
# ------------------------------------------------------------------------------
import os
import time
import datetime
import pandas as pd
import Class_SPFAPI
import sqlite3

# 配置區 ------------------------------------------------------------------------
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

# 核心處理函數 -------------------------------------------------------------------
def download_year_kbars(spfapi, year: int) -> pd.DataFrame: # 下載指定年份的K線數據
    s_date = f'{year}-01-01'
    e_date = f'{year}-12-31'
    print(f"\n📥 正在下載 {year} 年數據...")
    try:
        contract = spfapi.api.Contracts.Futures.MXF.MXFR1
        kbars = spfapi.api.kbars(
            contract=contract, 
            start=s_date, 
            end=e_date, 
            timeout=30000
        )
        if not kbars or not hasattr(kbars, 'ts') or len(kbars.ts) == 0:
            print(f"❌ {year} 年無數據")
            return pd.DataFrame()
        # 轉換為DataFrame
        klines = [
            {
                'ts': ts // 1_000_000_000,  # 納秒→秒
                'o': int(open),
                'h': int(high),
                'l': int(low),
                'c': int(close),
                'v': int(volume)
            }
            for ts, open, high, low, close, volume in 
            zip(kbars.ts, kbars.Open, kbars.High, kbars.Low, kbars.Close, kbars.Volume)
        ]
        df = pd.DataFrame(klines)
        print(f"✅ {year} 年下載完成: {len(df)} 條K線")
        return df
    except Exception as e:
        print(f"❌ {year} 年下載失敗: {str(e)}")
        return pd.DataFrame()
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
def check_and_fill_daily_bars(df: pd.DataFrame) -> dict:    # 按日檢查完整性並補齊  
    # Returns:
    #    dict: {
    #        'date': YYYYMMDD,
    #        'bars': DataFrame or None,
    #        'status': 'perfect' | 'filled' | 'discarded',
    #        'count': int,
    #        'comment': str
    #    }
    if df.empty:
        print("⚠️ 警告: 輸入 DataFrame 為空")
        return {}
    results = {}
    for date, group in df.groupby('date'):
        date_str = date.strftime('%Y%m%d')
        bar_count = len(group)
        # 排序並重置索引
        group = group.sort_values('ts').reset_index(drop=True)
        # 檢查完整性
        if bar_count == Config.PERFECT_BARS:
            # ✅ 完美數據
            results[date_str] = {
                'date': date_str,
                'bars': group[['ts', 'o', 'h', 'l', 'c', 'v']],
                'status': 'perfect',
                'count': bar_count,
                'comment': 'OK - 標準300根'
            }
        elif bar_count >= Config.MIN_BARS:
            # 🔧 可補齊
            filled_bars = fill_missing_bars(group, date)
            results[date_str] = {
                'date': date_str,
                'bars': filled_bars,
                'status': 'filled',
                'count': bar_count,
                'comment': f'補齊 - 原始{bar_count}根→300根 (前後填充)'
            } 
        else:
            # ❌ 捨棄
            results[date_str] = {
                'date': date_str,
                'bars': group[['ts', 'o', 'h', 'l', 'c', 'v']],
                'status': 'discarded',
                'count': bar_count,
                'comment': f'捨棄 - 僅{bar_count}根 (<250根)'
            }
    return results
def fill_missing_bars(group: pd.DataFrame, date: datetime.date) -> pd.DataFrame:    # 補齊缺失的1分K線 (向前向後填充)
    # 生成完整的300個時間戳 (08:45:00 ~ 13:44:00)
    start_dt = datetime.datetime.combine(date, Config.DAY_SESSION_START)
    full_timestamps = [
        int((start_dt + datetime.timedelta(minutes=i)).timestamp())
        for i in range(Config.PERFECT_BARS)
    ]
    # 創建完整時間序列DataFrame
    full_df = pd.DataFrame({'ts': full_timestamps})
    # 合併現有數據
    merged = full_df.merge(
        group[['ts', 'o', 'h', 'l', 'c', 'v']], 
        on='ts', 
        how='left'
    )
    # 向前填充 (ffill) 然後向後填充 (bfill)
    merged[['o', 'h', 'l', 'c']] = merged[['o', 'h', 'l', 'c']].ffill().bfill()
    merged['v'] = merged['v'].fillna(0).astype(int)
    return merged[['ts', 'o', 'h', 'l', 'c', 'v']]
def output_daily_files(results: dict, output_dir: str) -> None:                     # 輸出每日K線到獨立txt檔案
    os.makedirs(output_dir, exist_ok=True)
    perfect_count = 0
    filled_count = 0
    discarded_count = 0
    all_bars = []
    timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    filepath = os.path.join(output_dir, f"download_kbars_{timestamp}.txt")      
    with open(filepath, 'w', encoding='utf-8') as f:
        # 寫入標頭註釋
        f.write("# date,    count,    status\n")       
        for date_str, data in sorted(results.items()):
            # 寫入每日 統計 (一日一行)
            f.write(f"# 日期: {date_str} 根數: {data['count']}  狀態: {data['comment']}\n")
            if data['bars'] is not None:
                if data['status'] in ['perfect', 'filled']:
                    all_bars.append(data['bars'])
                if data['status'] == 'perfect':
                    perfect_count += 1
                elif data['status'] == 'filled':
                    filled_count += 1
                else:
                    discarded_count += 1
    print(f"\n📊 輸出統計:")
    print(f"  ✅ 完美數據: {perfect_count} 天")
    print(f"  🔧 補齊數據: {filled_count} 天")
    print(f"  ❌ 捨棄數據: {discarded_count} 天")
    print(f"  📁 輸出目錄: {output_dir}")
    df0 = pd.concat(all_bars, ignore_index=True) if all_bars else pd.DataFrame()
    return df0
def store_01K_to_db(m_df: pd.DataFrame, db_path: str, table_name: str) -> None:     # 將歷史數據 存入數據庫/數據表
    if m_df.empty:
        print("❌ 無數據可存入, DataFrame為空")
        return    
    try:
        with sqlite3.connect(db_path) as conn:
            create_sql = f"CREATE TABLE IF NOT EXISTS {table_name} (" \
                        f"ts INTEGER PRIMARY KEY, " \
                        f"o INTEGER NOT NULL, " \
                        f"h INTEGER NOT NULL, " \
                        f"l INTEGER NOT NULL, " \
                        f"c INTEGER NOT NULL, " \
                        f"v INTEGER NOT NULL)"
            conn.execute(create_sql)            
            insert_sql = f"INSERT OR IGNORE INTO {table_name} " \
                        f"(ts, o, h, l, c, v) " \
                        f"VALUES (?, ?, ?, ?, ?, ?)"            
            datas = m_df[['ts', 'o', 'h', 'l', 'c', 'v']].to_records(index=False).tolist()            
            conn.executemany(insert_sql, datas)
            conn.commit()
            print(f"✅ 成功存入 {len(datas)} 筆1分K線數據到資料表 {table_name}")    
    except sqlite3.Error as e:
        print(f"❌ 存入SQLite錯誤:{str(e)}")
    except KeyError as e:
        print(f"❌ DataFrame缺少必要欄位:{str(e)}")
    except Exception as e:
        print(f"❌ 處理過程發生未知錯誤:{str(e)}")
# 主流程 ------------------------------------------------------------------------
def main():
    path0 = os.path.dirname(os.path.abspath(__file__))   # 程式所在當前目錄 
    data_path = os.path.join(path0, 'data')
    os.makedirs(data_path, exist_ok=True)
    db_path = os.path.join(path0, 'data', 'fut01.db')    # 數據庫 全路徑名稱
    tb_name = 'MXF01K'
    ps0 = "="*70
    print(f"{ps0}\n 小台指歷史數據處理系統\n{ps0}")
    time_start = datetime.datetime.now()
    # 初始化API
    spfapi = Class_SPFAPI.SPFAPI(simu=False)
    spfapi.proc_login()
    time.sleep(3)
    all_data = []
    # 分年下載
    for year in range(Config.START_YEAR, Config.END_YEAR + 1):
        df_year = download_year_kbars(spfapi, year)
        if not df_year.empty:
            all_data.append(df_year)
        time.sleep(2)  # 避免API過載
    # 合併所有年份數據
    if not all_data:
        print("❌ 無任何數據下載成功")
        spfapi.api.logout()
        return
    df_all = pd.concat(all_data, ignore_index=True)
    print(f"\n📦 總數據量: {len(df_all)} 條K線")
    # 數據處理流程
    print(f"{ps0}\n 開始數據處理...\n{ps0}")   
    # 1. 去重
    df_all = remove_duplicates(df_all)  
    # 2. 日盤篩選
    df_all = filter_day_session(df_all)
    # 3. 完整性檢查與補齊
    print("\n🔍 檢查每日數據完整性...")
    results = check_and_fill_daily_bars(df_all)
    # 4. 輸出檔案
    print("\n📝 輸出每日K線檔案...")
    df0 = output_daily_files(results, Config.OUTPUT_DIR)
    # 5. 存入 數據表
    store_01K_to_db(df0, db_path, tb_name)
    # 清理
    spfapi.api.logout()
    time_end = datetime.datetime.now()
    print(f"\n⏱️  總耗時: {time_end - time_start}")
    print(ps0)
# ------------------------------------------------------------------------------
if __name__ == "__main__":
    main()
