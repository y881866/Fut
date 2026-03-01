# 名稱:         Y1_list2.py 
# 功能:         從 API 取出 一日的歷史數據 並顯示
# 版本:         2026/02/27 ver:A1 
#              透過 Class_APFAPI.py 子函數 get_1mk(s_str,e_str)
#              取用 Shioaji - Taiwan's Leading Cross Platform Trading API 歷史數據
import time
import Class_utils as utils
import Class_SPFAPI
# --------------------------------------------------------------------------------------------
def main():
    # 初始化API 登入永豐金
    d_str = '2020-03-20'
    global_params = utils.GlobalParams()
    global_params.simu = True
    spfapi = Class_SPFAPI.SPFAPI(global_params)
    spfapi.proc_login()
    time.sleep(3)
    df = spfapi.get_1mk(s_str=d_str, e_str=d_str)
    print(df) 
    print(f"\n成功載入 {len(df)} 筆 {d_str} 的數據")
# ------------------------------------------------------------------------------
if __name__ == "__main__":
    print('# Y1_list2.py (從 API 取出 一日的歷史數據 並顯示) ----------------------------#')
    main()

