# 程式名稱  Class_TaiFex.py 
# 程式功能  class Market_Fut01:建立期貨 專用類別及專屬操作方法  
# 數據位置  1.系統參數檔案(config01.bin) 固定放置於 /home/yar/Python/Fut 目錄下  (檔案內容記錄 主要數據全路徑,帳號,密碼,自選股代號)
#          2.主要數據全路徑 目前指定為 /home/yar/Python/Fut/data
#          3.每年開市日期檔(holidaySchedule_yyyy.csv)存放於 /home/yar/Python/Fut/data 
#          4.
# 程式版本  _01: 20230824 (新建 gen_dayset,...)
#          _02: 20250801 (修正 gen_dayset 證交所變動假日文檔格式,儲存休市日期到數據庫fut00.db) 
#          _03: 20250802 (優化數據處理效能,新增期貨數據分析功能)         
#          _05: 20251227 (優化代碼結構,改進錯誤處理,移除冗余代碼)
# --------------------------------------------------------------------------------------#
import requests
import os
import datetime
import sqlite3
import json
import pandas as pd 
import Class_utils as utils
# --------------------------------------------------------------------------------------#
class Market_Fut01:
    def __init__(self):                                               
        path0 = os.path.dirname(os.path.abspath(__file__))
        self.path0 = os.path.join(path0, 'data')
        os.makedirs(self.path0, exist_ok=True)
        self.day_set = set()
        self.gen_dayset()
    # --建立開市日期集合---20250802------------------------------------------------------#
    def gen_dayset(self):
        db_path = os.path.join(self.path0, "fut00.db")
        tb_name = 'fut_holiday'
        now = datetime.datetime.now()
        with sqlite3.connect(db_path) as conn:
            cursor = conn.cursor()
            if not utils.check_table_exists(db_path, tb_name):
                create_sql = 'CREATE TABLE IF NOT EXISTS {} (year INTEGER PRIMARY KEY , data TEXT)'
                cursor.execute(create_sql.format(tb_name))
                conn.commit()
                count = 5
            else:
                query_sql = f"SELECT MAX(year) FROM {tb_name}"
                cursor.execute(query_sql)
                max_year = cursor.fetchone()[0]
                if max_year is None:
                    count = 5
                else:
                    count = now.year - max_year
                    count = max(count, 0)
            for i in range(count):
                year0 = now.year - i
                url = f"https://www.twse.com.tw/rwd/zh/holidaySchedule/holidaySchedule?date={year0}"
                try:
                    response = requests.get(url, timeout=10)  
                    if response.status_code != 200:
                        raise Exception(f"無法取得{year0}年度休市日期資料，HTTP狀態碼：{response.status_code}")
                    insert_sql = 'INSERT OR REPLACE INTO {} (year, data) VALUES (?, ?)'
                    cursor.execute(insert_sql.format(tb_name), (year0, response.text))
                    conn.commit() 
                    print(f" {year0} 休市日期數據 存入數據表")
                except Exception as e:
                    print(f' **{e} 程序中止執行!! ')
                    raise
            query_sql = f"SELECT * FROM {tb_name} ORDER BY year DESC LIMIT 5"
            cursor.execute(query_sql)
            rows = cursor.fetchall()
        for row in rows:
            sx = self.extract_holidays(row[1])
            start_date = datetime.date.fromisoformat(f"{row[0]}-01-01")
            end_date = datetime.date.fromisoformat(f"{row[0]}-12-31")
            delta = datetime.timedelta(days=1)
            set0 = set(d for d in utils.date_range(start_date, end_date, delta) if d not in sx and d.weekday() < 5)
            self.day_set = self.day_set | set0
    # --解析 JSON 數據，提取當年所有放假日期----------------------------------------------#
    def extract_holidays(self, json_data) -> set:
        try:
            data = json.loads(json_data) if isinstance(json_data, str) else json_data
        except json.JSONDecodeError as e:
            print(f"JSON解析錯誤: {e}")
            return set()
        if data.get('stat') != 'ok':
            print("資料狀態異常，無法解析")
            return set()
        holidays = set()
        SPEC01="農曆春節前最後交易日" 
        SPEC02="無交易"
        HOLIDAY_KEYWORDS = {"紀念日","無交易","除夕","春節","和平紀念日","兒童","掃墓","勞動","端午","中秋","國慶"}    
        TRADE_KEYWORDS = {"開始交易日", "最後交易日"}
        for item in data.get('data', []):
            if len(item) < 3:
                continue
            date_str, name, desc = item
            desc = desc.split('\r\n')[0]
            try:
                date_obj = datetime.datetime.strptime(date_str, '%Y-%m-%d').date()
            except ValueError:
                print(f"無效日期格式: {date_str}")
                continue
            if SPEC01 in name and SPEC02 in desc:
                holidays.add(date_obj)
                continue     
            if any(kw in name for kw in TRADE_KEYWORDS):
                continue
            if any(kw in name for kw in HOLIDAY_KEYWORDS):
                holidays.add(date_obj)
                continue     
            error_msg = f'❌ 無法判定日期 {date_str}(名稱: {name}, 說明: {desc}) 請人工處理後再執行程式!!'
            print(error_msg)
            raise Exception(error_msg)
        return holidays
    # --指定日期 判斷是否爲開市日---------------------------------------------------------#
    def get_status(self, day:datetime.date) -> bool:                                        
        return day in self.day_set      
    # --取得(上/下)一個開市日-------------------------------------------------------------#
    def get_next_open_day(self, day: datetime.datetime.date, direct: int) -> datetime.datetime.date:        
        if direct not in (-1, 1): 
            raise ValueError("Invalid direction provided. Expect -1 or 1.")
        max_attempts = 30
        attempts = 0
        day0 = day
        delta = datetime.timedelta(days=direct)  
        while attempts < max_attempts:
            day0 += delta
            attempts += 1
            if day0 in self.day_set:
                return day0    
        direction = "下一个" if direct == 1 else "上一个"
        raise ValueError(f"查找{direction}开市日时，超过{max_attempts}天未找到，可能存在超长假期或数据错误")      
    # --计算月结日（当月第三个星期三），若早于输入日期则自动返回下个月的月结日----------------#
    def get_xday(self, day0: datetime.date) -> datetime.date:
        first_day = datetime.date(day0.year, day0.month, 1)
        days_to_wednesday = (2 - first_day.weekday()) % 7  
        first_wednesday = first_day + datetime.timedelta(days=days_to_wednesday)
        xday = first_wednesday + datetime.timedelta(weeks=2)
        if xday == datetime.datetime.strptime('2023-01-18', '%Y-%m-%d').date():
            xday = datetime.datetime.strptime('2023-01-17', '%Y-%m-%d').date()
        if xday < day0:
            if day0.month == 12:
                next_month_first_day = datetime.date(day0.year + 1, 1, 1)
            else:
                next_month_first_day = datetime.date(day0.year, day0.month + 1, 1)
            next_days_to_wed = (2 - next_month_first_day.weekday()) % 7
            next_first_wed = next_month_first_day + datetime.timedelta(days=next_days_to_wed)
            xday = next_first_wed + datetime.timedelta(weeks=2)  
        if xday not in self.day_set:
            xday = self.get_next_open_day(xday, 1)
        return xday                                
    # --獲取小台指當月合約代號 (ccode) 格式規則，例如MXFG5（2025年7月合約-----------#
    def get_mtx_ccode(self, date: datetime.datetime|datetime.date) -> tuple[str, str]:
        month_code_map = {1: 'A', 2: 'B', 3: 'C', 4: 'D', 5: 'E', 6: 'F',
                          7: 'G', 8: 'H', 9: 'I', 10: 'J', 11: 'K', 12: 'L'}
        if isinstance(date, datetime.datetime):
            day0 = date.date()
        else:
            day0 = date
        xday = self.get_xday(day0)
        contract_year = xday.year
        contract_month = xday.month    
        month_code = month_code_map[contract_month]
        year_digit = str(contract_year)[-1]
        ccode = f"MXF{month_code}{year_digit}"
        symbol = f"MXF{contract_year}{contract_month:02d}"
        return ccode, symbol       
    # --從期交所下載 期貨交易原始數據壓縮檔------------------------------------------------#
    def fex_dayzip_download(self) -> bool:
        today = datetime.date.today()
        s_date = today - datetime.timedelta(days=42)
        e_date = today - datetime.timedelta(days=1)
        success_count = 0
        error_count = 0
        d = s_date
        while d <= e_date:
            if self.get_status(d):
                d_str = d.strftime('%Y%m%d')
                url0 = f"Daily_{d_str[0:4]}_{d_str[4:6]}_{d_str[6:]}.zip"
                url = f"https://www.taifex.com.tw/file/taifex/Dailydownload/Dailydownload/{url0}"
                fname = os.path.join(self.path0, f"{d_str}Fex.zip")
                if not os.path.isfile(fname):
                    try:
                        response = requests.get(url, timeout=10)
                        if response.status_code == 200 and len(response.content) >= 1024:
                            with open(fname, "wb") as f:
                                f.write(response.content)
                            print(f"{d_str} (下載完成) 期交所原始數據檔")
                            success_count += 1
                        else:
                            print(f"{d_str} (下載失敗) HTTP {response.status_code} 或內容過小")
                            error_count += 1
                    except requests.RequestException as e:
                        print(f"{d_str} (下載失敗) 網路錯誤: {e}")
                        error_count += 1
                    except Exception as e:
                        print(f"{d_str} (下載失敗) 未知錯誤: {e}")
                        error_count += 1
                else:
                    print(f"{d_str} (檔案已存在) 跳過下載")
                    success_count += 1
            d += datetime.timedelta(days=1)     
        return success_count > 0
    # --將含ccode的1分K線數據存入SQLite（包含ccode欄位）---------------------------#
    def store_1minK_to_db(self, m_df: pd.DataFrame, db_path: str, table_name: str) -> None:
        if m_df.empty:
            print("❌ 無數據可存入，DataFrame為空")
            return    
        try:
            with sqlite3.connect(db_path) as conn:
                create_sql = f"CREATE TABLE IF NOT EXISTS {table_name} (" \
                            f"ts INTEGER PRIMARY KEY, " \
                            f"o INTEGER NOT NULL, " \
                            f"h INTEGER NOT NULL, " \
                            f"l INTEGER NOT NULL, " \
                            f"c INTEGER NOT NULL, " \
                            f"v INTEGER NOT NULL, " \
                            f"ccode TEXT NOT NULL)"           
                conn.execute(create_sql)            
                insert_sql = f"INSERT OR IGNORE INTO {table_name} " \
                            f"(ts, o, h, l, c, v, ccode) " \
                            f"VALUES (?, ?, ?, ?, ?, ?, ?)"            
                datas = m_df[['ts', 'o', 'h', 'l', 'c', 'v', 'ccode']].to_records(index=False).tolist()            
                conn.executemany(insert_sql, datas)
                conn.commit()
                print(f"✅ 成功存入 {len(datas)} 筆1分K線數據到資料表 {table_name}")    
        except sqlite3.Error as e:
            print(f"❌ 存入SQLite錯誤：{str(e)}")
        except KeyError as e:
            print(f"❌ DataFrame缺少必要欄位：{str(e)}")
        except Exception as e:
            print(f"❌ 處理過程發生未知錯誤：{str(e)}")
#=======================================================================================#
