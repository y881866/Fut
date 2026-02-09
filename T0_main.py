# 名稱:         T0_main.py 主程序入口
# 功能:         交易系统启动、线程管理和GUI监控
# 版本:         _03:2026/01/01 (整合T5_gui功能，精简优化代码)
#              _04:2026/01/03 (log 設定,從 Class_SPFAPI 移至 T0_main)
import time
import datetime
import threading
import queue
import logging  # 导入logging模块
import os       # 导入os模块
import sys
import time
import wx
import Class_SPFAPI
import Class_utils as utils
import T1_market_data
import T2_execute_signal
import T3_proc_callback
import T4_strategy_orb_v3
import T5_trading_gui

class BusinessLogicThread(threading.Thread):  #业务逻辑线程
    def __init__(self,simu,gui):
        super().__init__(daemon=True)
        self.name = "BusinessLogic"
        self.spfapi =  None  # 明確聲明為實例變量
        self.logger = logging.getLogger('Thread0')
        self.simu = simu
        self.gui=gui
    def run(self):
        try:
            # 1. 初始化參數
            if not hasattr(utils.global_state, 'global_params') or not utils.global_state.global_params:  # 如果没有，才初始化
                global_params = utils.GlobalParams()
                global_params.validate()
                utils.global_state.global_params = global_params
            else:
                global_params = utils.global_state.global_params
            utils.global_state.flg_close = False
            t0 = global_params.t0
            # 2. 等待啟動時間
            if not self.simu: 
                self.gui.wait_time_gui(t0.tm_0840, '等待開盤(08:40) ')      
            # 3. 初始化API
            msg0= f'⏰ {t0.tm_0840}  API啟動連線...'
            utils.output_msg_log(msg0, self.logger)
            utils.global_state.update_specific_field("T0_msg2", msg0) 

            self.spfapi = Class_SPFAPI.SPFAPI(self.simu)    # 實例化                 
            utils.global_state.spfapi = self.spfapi 
            msg0= f'✅ API 實例化 連線成功'
            utils.output_msg_log(msg0, self.logger)
            utils.global_state.update_specific_field("T0_msg2", msg0)  
            msg0=self.spfapi.proc_login()                   # 帳號登入作業
            utils.output_msg_log(msg0, self.logger)
            utils.global_state.update_specific_field("T0_msg2", msg0)             
            if msg0.startswith('❌'): os_exit(1)
            msg0 =self.spfapi.subscribe_MXFcode()           # 訂閱(取得)小台指近月商品代號 
            utils.global_state.update_specific_field("T0_msg2", msg0)  
            if msg0.startswith('❌'): os_exit(1)
            msg0=self.spfapi.bind_quote_callback()          # 綁定回調函數 (即時行情)
            utils.global_state.update_specific_field("T0_msg2", msg0)  
            if msg0.startswith('❌'): os_exit(1)    
            msg0=self.spfapi.bind_order_callbacks()          # 綁定 回调函数 (委托回報/成交回报
            utils.global_state.update_specific_field("T0_msg2", msg0)  
            if msg0.startswith('❌'): os_exit(1)    
            # 4. 啟動交易線程
            msg0=f"🚀 啟動交易業務多線程...(T1,T2,T3,T4)"
            utils.output_msg_log(msg0, self.logger)         # 啟動交易線程 T1,T2,T3,T4 
            utils.global_state.update_specific_field("T0_msg1", msg0) 
            start_threads(self.spfapi, global_params,self.gui) 

        except Exception as e:
            msg0=f"❌ 交易業務多線程 執行失敗: {e}"
            utils.output_msg_log(msg0, self.logger, logging.ERROR)
            utils.global_state.update_specific_field("T0_msg1", msg0,{"color": "red"})  
            utils.global_state.flg_close = True           
        #finally:
        #    # 5. 無論如何都執行清理
        #    utils.output_msg_log(f"🧹 開始清理資源...", self.logger)
        #    self.cleanup()
    def cleanup(self):  # 清理資源   
        try:
            # 1. 先等待其他線程結束（如果有）
            if utils.global_state.flg_close:
                time.sleep(3)  # 給其他線程一點時間結束
            # 2. 執行API登出
            if self.spfapi:
                utils.global_state.update_specific_field(T0_msg1,f"🔌 正在關閉API連接...")
                self.spfapi.proc_logout()
                self.spfapi = None
                utils.global_state.spfapi = None                
            utils.global_state.update_specific_field(T0_msg1,f"✅ 資源清理完成")            
        except Exception as e:
            utils.global_state.update_specific_field(T0_msg1,f"⚠️ 清理資源時出現異常: {e}", {"color": "red"})  
def start_threads(spfapi, global_params,gui):  # 启动各个业务线程
    threads = []
    if spfapi.simu:
        d_str = global_params.t0.today.strftime('%Y-%m-%d')
        t0 =  threading.Thread(target=getdata_from_db,   args=(spfapi, d_str,))                         # 模擬盤 讀取數據表
        threads.append(t0)
    t1 = threading.Thread(target=T1_market_data.T1_get_market_data,   args=(spfapi, global_params))     # 创建并启动T1线程（市场数据获取）
    threads.append(t1)
    t2 = threading.Thread(target=T2_execute_signal.T2_execute_signal, args=(spfapi, global_params))     # 创建并启动T2线程（交易执行）
    threads.append(t2)
    t3 = threading.Thread(target=T3_proc_callback.T3_proc_callback,   args=(spfapi, global_params))     # 创建并启动T3线程（回報处理）
    threads.append(t3)
    t4 = threading.Thread(target=T4_strategy_orb_v3.T4_strategy_orb,  args=(global_params,gui))         # 创建并启动T4线程（策略处理）
    threads.append(t4) 

    for thread in threads:      # 启动所有线程
        thread.start()
        time.sleep(1)
    for thread in threads:      # 等待所有线程结束
        thread.join()

def getdata_from_db(spfapi, d_str):    # 讀取數據表
    utils.global_state.g_prev_settlement = spfapi.get_y_close(d_str)  # 取得 昨收價  
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'orb_backtrader', 'src'))
    from data_loader import load_data_from_db, create_data_feed
    db_path    = '/home/yar/Python/Fut/data/fut01.db'
    table_name = 'MXF01K'   
    df = load_data_from_db(db_path=db_path, table_name=table_name, start_date=d_str, end_date=d_str ) # df:colume  ['t','o','h','l','c','v'] 
    time_price_pairs = [ (0, 'o'), (15, 'h'), (30, 'l'), (45, 'c')]
    for kline in df.to_dict('records'):
        try:
            time.sleep(0.5)
            vv = int(kline['v'])
            for i, (seconds, price_key) in enumerate(time_price_pairs):
                t = kline['t'] + datetime.timedelta(seconds=seconds)
                p = kline[price_key]
                spfapi.t_que.put([t, p, vv])
        except:
            continue
    return
# ---------------------------------------------------------------------------------------------------------#
def main():
# 主程序入口函数 - 管理程序启动、时间调度和线程控制
    # 添加全局日志配置
    log_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logs')
    os.makedirs(log_dir, exist_ok=True)      # 确保logs目录存在
    timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    log_filename = os.path.join(log_dir, f"trading_system_{timestamp}.log")   
    logging.basicConfig(filename=log_filename, level=logging.DEBUG,format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    logger = logging.getLogger('T0_main')    # 获取T0_main的日志记录器
    utils.output_msg_log(f"✅ 日志配置完成, 日志文件路径:{log_filename}",logger,logging.INFO)
    #simu = True    # 模擬盤
    d_str ='2025-12-31'
    simu = False  # 實盤

    # 全局参数初始化
    try:
        global_params = utils.GlobalParams()
        if simu : 
            global_params.t0 = global_params.T0Params(d_str)
            utils.output_msg_log(f"🧪 模擬盤模式，使用測試日期: {d_str}", logger)    
        else:
            utils.output_msg_log(f"🚀 實盤模式，使用今天日期: {datetime.date.today()} ",logger)
        global_params.validate()
        utils.global_state.global_params = global_params  # ✅ 提前设置 
        utils.output_msg_log(f"📅 全局参数初始化完成 " , logger)         
    except Exception as e:
        utils.output_msg_log(f"❌ 全局参数初始化失败 {e}", logger,logging.ERROR)
        raise
    auto_close_seconds = 300
    t0 = global_params.t0
    now = datetime.datetime.now()  
    if now < t0.tm_end:
        auto_close_seconds = (t0.tm_end- now).total_seconds()
        utils.output_msg_log(f"⏰ GUI将在 {t0.tm_end.strftime('%H:%M:%S')} 自動關閉 ",logger)   
    app = wx.App()                           # 创建wxPython应用程序 & GUI
    gui = T5_trading_gui.TradingGUI(None, title="小台指交易系统 监控中心", auto_close_seconds=int(auto_close_seconds))
    msg0= f'✅ T0 主線程啟動...|API 預計連線時刻：{t0.tm_0840}'
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T0_msg1", msg0)    
    business_thread = BusinessLogicThread(simu,gui)                                   # 启动业务逻辑线程
    business_thread.start()
    app.MainLoop()  # 运行GUI主循环
    time.sleep(3)
    utils.output_msg_log(f"✅ T0 主線程結束 ...",logger,logging.INFO)
# -----------------------------------------------------------------------------------------------#
if __name__ == "__main__":
    main()
    # /home/yar/Python/Fut
    # 代碼撰寫風格 1.用#取代'''    2.絕對不允許空白行存在代碼任何部份