# 名稱:         T0_main.py 
# 功能:         交易系统启动、线程管理和GUI监控
# 架構：        T0_main                  主程序入口、線程管理、GUI啟動
#              T1_market_data           行情數據獲取、分K生成(T1->T4,T1->T5)
#              T2_execute_signal        交易信號執行、下單邏輯(收到T4信號 執行交易 新倉/平倉)
#              T3_proc_callback         委託/成交回報處理 (處理回報  更新持倉狀態)
#              T4_strategy              策略/產生交易信號(T4->T2)/驗證持倉改變(T3->T4)  
#              T5_trading_gui           wxPython監控介面 顯示訊息和圖表
#              Class_SPFAPI             永豐金API封裝
#              Class_utils              全局狀態管理、工具函數
#
# 版本:         2026/02/13               測試後 首次完成基礎修改 
# ---------------------------------------------------------------------------------------
import time
import datetime
import threading
import queue
import logging 
import os       
import sys
import wx
# ----------------------------------------------------------------------------------------
import Class_SPFAPI
import Class_utils as utils
import T5_trading_gui
# ----------------------------------------------------------------------------------------
def setup_logging():                            # 設定日誌系統，回傳 T0_main 的 logger
    log_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logs')
    os.makedirs(log_dir, exist_ok=True)
    timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    log_filename = os.path.join(log_dir, f"trading_system_{timestamp}.log")
    logging.basicConfig(
        filename=log_filename,
        level=logging.DEBUG,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'  )
    logger = logging.getLogger('T0_main')
    utils.output_msg_log(f"✅ 日誌配置完成, 檔案路徑:{log_filename}", logger, logging.INFO)
    return logger
def _init_global_params(simu, d_str, yaml, logger):    # 初始化全局參數（主程式專責）
    global_params = utils.GlobalParams()
    global_params.simu = simu
    global_params.yaml = yaml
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
def _create_gui(t0, logger):                    # 建立 GUI（主程式專責）
    auto_close_seconds = 300
    now = utils.global_state.g_latest_tick_dt0
    if now < t0.tm_end:
        auto_close_seconds = (t0.tm_end - now).total_seconds()
        utils.output_msg_log(f"⏰ GUI 將在 {t0.tm_end.strftime('%H:%M:%S')} 自動關閉", logger)
    gui = T5_trading_gui.TradingGUI(None, title="小台指交易系統監控中心", auto_close_seconds=int(auto_close_seconds))
    msg0 = f'✅ T0 主線程啟動...|API 預計連線時刻：{t0.tm_0835}'
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T0_mg1", msg0)
    gui.set_market_open_time(t0.tm_0845)
    return gui
# ----------------------------------------------------------------------------------------
class BusinessLogicThread(threading.Thread):    # 业务逻辑线程
    def __init__(self,global_params, gui):
        super().__init__(daemon=True)
        self.name = "BusinessLogic"
        self.spfapi =  None  # 明確聲明為實例變量
        self.logger = logging.getLogger('BLogTrd')
        self.global_params = global_params
        self.simu = global_params.simu
        self.gui  = gui
        self.api_initializer = None
        self.thread_manager = None
    def run(self):
        try:
            # 1. 初始化參數
            utils.global_state.flg_close = False
            t0 = self.global_params.t0
            # 2. 等待開盤時間
            self._wait_for_market_open(t0)
            if utils.global_state.flg_close:
                self.logger.info("🛑 收到關閉訊號，跳過API初始化")
                return
            # 3. API初始化（委託給 APIInitializer）
            self.api_initializer = utils.APIInitializer(self.global_params, self.logger)
            self.spfapi = self.api_initializer.initialize()
            # 4. 啟動交易線程（委託給 ThreadManager）
            self.thread_manager = utils.ThreadManager(self.spfapi, self.global_params, self.gui, self.logger)
            self.thread_manager.start_all()
            #self.thread_manager.wait_all()
            self.thread_manager.wait_for_completion()
        except utils.TradingSystemError as e:
            self._handle_error(f"❌ 系統錯誤: {e}")
        except Exception as e:
            self._handle_error(f"❌ 未知錯誤: {e}")
        finally:
            self.cleanup()
    def _wait_for_market_open(self, t0):        # 等待開盤時間（僅實盤）
        if not self.global_params.simu:
            utils.global_state.update_specific_field( "T0_mg1", f"⏰ 等待開盤 {t0.tm_0845.strftime('%H:%M:%S')}..."   )   
            # 等待但不操作 GUI
            while datetime.datetime.now() < t0.tm_0835 and not utils.global_state.flg_close:
                now = datetime.datetime.now()
                utils.global_state.g_latest_tick_dt0 = now
                remaining = (t0.tm_0845 - now).seconds
                utils.global_state.update_specific_field("T0_mg2", f"⏰ 距離開盤 {remaining:5d}秒" )
                time.sleep(1)
    def _handle_error(self, message):           # 統一錯誤處理
        utils.output_msg_log(message, self.logger, logging.ERROR)
        utils.global_state.update_specific_field("T0_mg1", message, {"color": "red"})
        utils.global_state.flg_close = True
    def cleanup(self):                          # 清理資源
        utils.output_msg_log("🧹 開始清理資源...", self.logger)
        # 1. 先停止所有線程
        if self.thread_manager:
            self.thread_manager.stop_all(set_flg_close=False)
        # 2. 再清理API資源
        if self.api_initializer:
            self.api_initializer.cleanup()
        utils.output_msg_log("✅ 資源清理完成", self.logger)
# ---------------------------------------------------------------------------------------------------------#
def main(): # 主程序入口函数 - 管理程序启动、时间调度和线程控制
    # 1. 設定參數
    d_str = '2026-02-11'
    simu = True # 模擬盤
    yaml = 'config_orb_202603.yaml' 
    logger = setup_logging() 
    # 2. 初始化 GlobalParams（主程式唯一負責）
    global_params = _init_global_params(simu, d_str,yaml, logger)
     # 3. 建立 GUI
    app = wx.App()
    gui = _create_gui(global_params.t0, logger)
    # 4. 啟動業務線程管理
    business_thread = BusinessLogicThread(global_params, gui)
    business_thread.start()
    # 5. 進入 GUI 主循環
    #gui.y_pri = utils.global_state.g_prev_refence     # 昨收參考價
    gui.Show()
    app.MainLoop()
    # 6. GUI 關閉後，優雅關閉系統
    logger.info("📌 GUI 已關閉，等待線程結束...")
    utils.global_state.flg_close = True
    business_thread.join(timeout=35)
    if business_thread.is_alive():
        logger.warning("⚠️ 業務線程未正常結束")
        # 可以選擇強制結束或其他處理    
    logger.info("✅ 主程式結束")
# -----------------------------------------------------------------------------------------------#
if __name__ == "__main__":
    main()
