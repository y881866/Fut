# 名稱:         Y0_歷史數據下載.py 主程序入口
# 功能:         小台指歷史數據下載處理 存入數據表
# 版本:         _01:2026/01/06 (新建)
#              _02:2026/01/07 (修改 1.不需要用ccode,調用接口api.kbars()使用.MXFR1可取得小台指歷史K線數據)
#              _03:2026/01/07 (优化：代码精简、性能提升、错误处理改进)
# 操作:         2026/01/07 取得數據 (2023-01-01 ~ 2025-12-31)
import os
import time            
import datetime
import sqlite3
import pandas as pd 
import Class_SPFAPI
# --------------------------------------------------------------------------------------------# 
def store_01K_to_db(m_df: pd.DataFrame, db_path: str, table_name: str) -> None:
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
# 主程序--------------------------------------------------------------------# 
def main():
    time_s = datetime.datetime.now()                                                                                 
    path0 = os.path.dirname(os.path.abspath(__file__))   # 程式所在當前目錄 
    data_path = os.path.join(path0, 'data')
    os.makedirs(data_path, exist_ok=True)
    db_path = os.path.join(path0, 'data', 'fut01.db')    # 數據庫 全路徑名稱
    tb_name = 'MXF01K'
    kl_dtype = {'ts':'int64', 'o':'int32', 'h':'int32', 'l':'int32', 'c':'int32', 'v':'int32'}
    spfapi = Class_SPFAPI.SPFAPI(simu=False)  # 初始化SPFAPI實例
    spfapi.proc_login()                       # 期貨帳號登入
    time.sleep(3)
    s_date_str='2023-01-01'
    e_date_str='2025-12-31'
    try:
        # 取得K線數據
        contract = spfapi.api.Contracts.Futures.MXF.MXFR1
        kbars = spfapi.api.kbars(contract=contract, start=s_date_str, end=e_date_str, timeout=30000)        
        # 處理K線數據
        if kbars and hasattr(kbars, 'ts') and len(kbars.ts) > 0:
            # 優化：使用列表推導式提升性能
            klines = [
                {
                    'ts': int(ts // 1_000_000_000),     # 將奈秒 轉為 秒
                    'o': int(open),
                    'h': int(high),
                    'l': int(low),
                    'c': int(close),
                    'v': int(volume)
                }
                for ts, open, high, low, close, volume in 
                zip(kbars.ts, kbars.Open, kbars.High, kbars.Low, kbars.Close, kbars.Volume)
            ]
            df0 = pd.DataFrame(klines).astype(kl_dtype)  
            store_01K_to_db(df0, db_path, tb_name)
            print(f'✅ 處理完成：{s_date_str}~{e_date_str} 分K數據  共{len(df0)}條1分K線')        
    except Exception as e:
        print(f"❌ 取得{s_date_str}~{e_date_str} 分K數據失敗: {str(e)}")   
    # 清理資源
    spfapi.api.logout()
    spfapi = None
    time_e = datetime.datetime.now()
    print(f'起始時間{time_s} ~ 終止時間{time_e} 共花費時間{time_e-time_s}')
# --------------------------------------------------------------------------#
if __name__ == "__main__":
    main()