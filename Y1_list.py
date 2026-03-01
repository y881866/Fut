# 名稱:         Y1_list.py 
# 功能:         從 數據表 取出 一日的歷史數據 並顯示
# 版本:         2026/02/27 ver:A1 
#              透過 Class_utils.py 子函數  load_data_from_db(s_date:str, e_date:str)  取用歷史數據
import Class_utils as utils
# -------------------------------------------------------------
def main():
    d_str = '2025-05-23'
    df = utils.load_data_from_db(s_date=d_str, e_date=d_str)
    print(df)
    print(f"\n成功載入 {len(df)} 筆 {d_str} 的數據")
# -------------------------------------------------------
if __name__ == "__main__":
    print('# Y1_list.py (從 數據表 取出 一日的歷史數據 並顯示) ----------------------------#')
    main()