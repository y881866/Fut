# 名稱:         Y1_gen.py
# 功能:         小台指歷史數據 下載→去重→日盤篩選→完整性檢查→補齊→存入數據表
# 版本:         _01:2026/02/11 (新建)
#
# ------------------------------------------------------------------------------
import os
import time
import datetime
import pandas as pd
import sqlite3
import logging
#-----------------------------------
import Class_utils as utils
import Class_SPFAPI
# 配置區 ------------------------------------------------------------------------
class Config:
    # 已取得 2020-0323 ~ 2026-0226 歷史數據
    S_DATE  = '2020-03-22'
    E_DATE  = '2021-12-31'
    # 日盤時段定義 (08:45:00 ~ 13:45:00)
    DAY_SESSION_START = datetime.time( 8, 45, 0)
    DAY_SESSION_END   = datetime.time(13, 45, 0)
    # 完整性標準
    PERFECT_BARS = 300   # 標準1分K數量
    MIN_BARS     = 250       # 最小可補齊數量
    # 路徑配置
    BASE_DIR   = os.path.dirname(os.path.abspath(__file__))
    OUTPUT_DIR = os.path.join(BASE_DIR, 'logs')
# 核心處理函數 -------------------------------------------------------------------
def _init_global_params(simu, d_str,logger):    # 初始化全局參數（主程式專責）
    global_params = utils.GlobalParams()
    global_params.simu = simu
    if simu:
        dt = datetime.datetime.strptime(d_str, '%Y-%m-%d')
        global_params.simu_date = dt
        utils.output_msg_log(f"🧪 模擬盤模式，使用測試日期: {dt}", logger)
    else:
        utils.output_msg_log(f"🚀 實盤模式，使用今天日期", logger)
    global_params.init_t0()
    global_params.validate()
    utils.global_state.global_params = global_params
    utils.global_state.g_latest_tick_dt0 = global_params.t0.tm_0835 
    return global_params
def download_kbars(spfapi) -> pd.DataFrame:                 # 下載/去重複/過濾留日盤數據
    # 參數  spfapi: 永豐金API實例;  s_date/e_date: 起訖日期字串 只能給日期 不包含時間
    # 輸出  df0 欄位 ['ts','Open','High','Low','Close','Volume','Amount','Datetime','time','date']
    print(f"\n📥 正在下載 數據...")
    s_date, e_date = Config.S_DATE,  Config.E_DATE
    try:
        contract = spfapi.api.Contracts.Futures.MXF.MXFR1
        kbars = spfapi.api.kbars(contract=contract, start=s_date, end=e_date, timeout=30000)
        if not kbars or len(kbars.ts) == 0:
            print(f"❌ 無數據")
            return pd.DataFrame()
        # 轉換為DataFrame  永豐金API是"結束時間"標籤 (ex: 08:46 = 08:45~08:45:59) 減60秒轉成"開始時間"標籤 (ex: 08:45 = 08:45~08:45:59)
        df = pd.DataFrame({**kbars})
        df['ts'] = df['ts'] // 1_000_000_000 - 60   # 納秒→秒 然後減60秒
        print(f"✅ {s_date} ~ {e_date} 分K歷史數據 下載完成: {len(df)} 條K線")
        # 除重複時間戳，保留第一條
        df = df.drop_duplicates(subset=['ts'], keep='first').reset_index(drop=True)
        # 建立 新欄位 'datetime' 和 'date' 和 'time'
        df['datetime'] = pd.to_datetime(df['ts'], unit='s')
        df['date'] = df['datetime'].dt.date    
        df['time'] = df['datetime'].dt.time
        # 篩選 只保留日盤時段 (08:45~13:45)
        mask = (df['time'] >= Config.DAY_SESSION_START) & (df['time'] <= Config.DAY_SESSION_END)
        df0 = df[mask].copy()
        return df0
    except Exception as e:
        print(f"❌ 下載失敗: {str(e)}")
        return pd.DataFrame()
def check_and_fill_daily_bars(df: pd.DataFrame) -> dict:    # 按日檢查完整性並補齊  
    if df.empty:  return {}
    results = {}
    bar_cols = ['ts', 'Open', 'High', 'Low', 'Close', 'Volume']
    print("\n🔍 檢查每日數據完整性...")
    for date, group in df.groupby('date'):
        group = group.sort_values('ts')[bar_cols].reset_index(drop=True)
        cnt = len(group)
        date_str = date.strftime('%Y%m%d')    
        # 三元表達式 + dict 建構
        if cnt == Config.PERFECT_BARS:
            bars, status, comment = group, 'perfect', 'OK - 標準300根'
        elif cnt > Config.PERFECT_BARS:
            # 超過300根：取前300根（通常是多了13:45的K線）
            bars = group.iloc[:Config.PERFECT_BARS]
            status, comment = 'perfect', f'OK - 取前300根 (原{cnt}根)'
        elif cnt >= Config.MIN_BARS:
            # 不足300根但可補齊
            bars = fill_missing_bars(group, date)
            status, comment = 'filled', f'補齊 {cnt}→{Config.PERFECT_BARS}根'
        else:
            # 太少根，直接捨棄
            bars, status, comment = group, 'discarded', f'捨棄 {cnt}<{Config.MIN_BARS}根'
        results[date_str] = { 'date': date_str, 'bars': bars, 'status': status,'count': cnt, 'comment': comment }
    return results
def fill_missing_bars(group: pd.DataFrame, date: datetime.date) -> pd.DataFrame:    # 補齊缺失的1分K線 (向前向後填充)
    # 生成完整300根K線的時間戳 (08:45:00 ~ 13:44:00)
    start = datetime.datetime.combine(date, Config.DAY_SESSION_START)
    full_ts = [int((start + datetime.timedelta(minutes=i)).timestamp()) for i in range(Config.PERFECT_BARS)]
    # 合併並填充
    merged = pd.DataFrame({'ts': full_ts}).merge(group, on='ts', how='left')
    # 向前填充 (ffill) 然後向後填充 (bfill)
    p_cols = ['Open', 'High', 'Low', 'Close']
    merged[p_cols] = merged[p_cols].ffill().bfill()
    merged['Volume'] = merged['Volume'].fillna(0).astype(int)
    return merged[['ts', 'Open', 'High', 'Low', 'Close', 'Volume']]
def output_daily_files(results: dict) ->  pd.DataFrame:     # 輸出統計報告到獨立檔案
    print("\n📝 輸出彙整報告檔案...")
    # 初始化計數器
    stats = {'perfect': 0, 'filled': 0, 'discarded': 0}
    all_bars = []
    # 產生檔案名稱
    timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    filepath = os.path.join(Config.OUTPUT_DIR, f"download_kbars_{timestamp}.txt")
    os.makedirs(Config.OUTPUT_DIR, exist_ok=True)
    # 處理數據統計
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(f"# {Config.S_DATE} ~ {Config.E_DATE}   Reoprt   \n----------------------------------------------\n")
        f.write("# Date      Count  Status\n")                  # 寫入標頭註釋
        for date_str, data in sorted(results.items()):
            status, comment, count = data['status'], data['comment'], data['count']
            f.write(f"# {date_str}  {count:4d}   {comment}\n")  # 寫入日統計
            # 收集有效數據和計數
            if data['bars'] is not None and status in ['perfect', 'filled']:
                all_bars.append(data['bars'])
                stats[status] += 1
            else:
                stats['discarded'] += 1
            # 輸出總統計
        msg0 = (
            f"\n📊 輸出統計:\n"
            f"  ✅ 完美數據: {stats['perfect']} 天\n"
            f"  🔧 補齊數據: {stats['filled']} 天\n"
            f"  ❌ 捨棄數據: {stats['discarded']} 天\n"
            f"  📁 輸出目錄: {Config.OUTPUT_DIR}\n"     )
        f.write("#------------------------------------------\n")
        f.write(msg0)
    print(msg0)
    return pd.concat(all_bars, ignore_index=True) if all_bars else pd.DataFrame()
def store_1mk_to_db(df: pd.DataFrame) -> None:              # 將分K歷史數據 存入數據庫/數據表
    db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'fut01.db')
    tb_name = 'MXF01K'    
    if df.empty:
        print("❌ 無數據可存入, DataFrame為空")
        return 
    print("\n📥 將分K歷史數據存入數據表...")   
    try:
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        with sqlite3.connect(db_path) as conn:
            pk = " INTEGER PRIMARY KEY"
            nn = " INTEGER NOT NULL"
            create_sql = f"CREATE TABLE IF NOT EXISTS {tb_name} ( ts{pk}, Open{nn}, High{nn}, Low{nn}, Close{nn}, Volume{nn} )"
            conn.execute(create_sql)            
            insert_sql = f"INSERT OR IGNORE INTO {tb_name} (ts, Open, High, Low, Close, Volume)  VALUES (?, ?, ?, ?, ?, ?)"            
            data = df[['ts', 'Open', 'High', 'Low', 'Close', 'Volume']].values.tolist()            
            conn.executemany(insert_sql, data)
            conn.commit()
            print(f"✅ 成功存入 {len(data)} 筆1分K線數據到資料表 {tb_name}")  
    except Exception as e:
        print(f"❌ 處理過程發生錯誤:{str(e)}")
# 主流程 ------------------------------------------------------------------------
def main():
    print(f"# Y1_gen.py (小台指歷史數據 下載→去重→日盤篩選→完整性檢查→補齊→存入數據表) --------------------#")
    time_start = datetime.datetime.now()
    # 初始化
    d_str = '2025-12-30'
    simu = True  # 模擬盤
    logger = logging.getLogger(__name__)
    global_params = _init_global_params(simu, d_str,logger)
    spfapi = Class_SPFAPI.SPFAPI(global_params)
    spfapi.proc_login()
    time.sleep(3)
    df = download_kbars(spfapi)                 # 下載
    if df.empty: 
        print("❌ 無數據，程式結束")
        return 
    results = check_and_fill_daily_bars(df)     # 數據處理流程  完整性檢查與補齊
    df0 = output_daily_files(results)           # 輸出統計報告到獨立檔案
    store_1mk_to_db(df0)                        # 將分K歷史數據 存入數據庫/數據表
    # 結束清理
    spfapi.api.logout()
    time_end = datetime.datetime.now()
    print(f"\n⏱️  總耗時: {time_end - time_start}")

# ------------------------------------------------------------------------------
if __name__ == "__main__":
    main()
