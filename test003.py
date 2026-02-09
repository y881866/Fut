# 名稱:         Y0_1mk_get.py 子程序 
# 功能:         小台指歷史數據下載處理 顯示
# 版本:         _01:2026/02/05 (新建)

import os
import time            
import datetime
import sqlite3
import pandas as pd 
import numpy  as np
import Class_SPFAPI

# --------------------------------------------------------------------------------------------# 
if __name__ == "__main__":
    time_s = datetime.datetime.now()
    spfapi = Class_SPFAPI.SPFAPI(simu=False)
    msg1 = spfapi.proc_login()                  # 帳號登入作業
    msg2 = spfapi.subscribe_MXFcode()           # 訂閱(取得)小台指近月商品代號 
    time.sleep(2)
    print (spfapi.contract)

    # 清理資源
    spfapi.api.logout()
    spfapi = None
    time_e = datetime.datetime.now()
    print(f'⏱️  起始時間: {time_s} ～ 終止時間: {time_e}   總花費時間: {time_e - time_e}')