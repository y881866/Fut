# 名稱:         Class_utils.py 共享工具模块
# 功能:         包含全局参数定义、共享函数和全局变量
# 版本:         _06:20260216 (配合重構修改)
# --------------------------------------------------------------------------#
# 01. 导入依赖库  
import logging
import queue
import threading
import pandas as pd
import datetime
import time
import os
import sqlite3
from abc import ABC, abstractmethod
from typing import Iterator 
logger = logging.getLogger('Utils  ')
# --------------------------------------------------------------------------#
class StrategyConstants:                                # 共用常數 （策略相關常數 - 所有策略共用)         
    # 持倉確認超時
    OPEN_CONFIRM_TIMEOUT = 10       # 開倉確認超時（秒）
    CLOSE_CONFIRM_TIMEOUT = 15      # 平倉確認超時（秒）
    CLOSE_RETRY_MAX = 3             # 平倉重試次數
    # 策略運行常數
    HEARTBEAT_INTERVAL = 300        # 心跳日誌間隔（秒）  300
    WAIT_CHECK_INTERVAL = 0.5       # 等待確認檢查間隔（秒）
    # K線相關
    OR_PERIOD = 30                   # OR 區間K線數量
    FIXED_KLINE_COUNT = 300          # 固定顯示K線數量
class StrategyContext:                                  # 策略的執行環境
    def __init__(self, logger, global_params):
        self.logger = logger
        self.global_params = global_params
        self.t0 = global_params.t0
        # 未來可擴充：AI接口、回測工具等
class BaseStrategy(ABC):                                # 所有策略必須繼承的基底類別
    def __init__(self, context):
        self.context = context
        self.logger = context.logger
        self.name = "BaseStrategy"
        # 策略狀態
        self.entry_price = None
        self.entry_bar_index = None
        self.trailing_stop = None
        self.stop_type = None
        self.max_profit = None
        self.history_klines = []                # 策略自己維護
        self.trading_enabled = True             # 預設可交易
        # 統計 (由T4主程式更新，策略可讀)
        self.trade_count_today = 0
        self.daily_pnl_points = 0
    # ===== 抽象方法：子類別必須實作 =====
    @abstractmethod
    def on_kline(self, kline, current_pos): pass        # 每根K線到來時呼叫             # 回傳: signal dict 或 None
    @abstractmethod
    def on_confirm_success(self, signal):   pass        # 確認成功後的回呼，由 T4 呼叫    # 策略在此更新內部狀態    
    @abstractmethod
    def _clear_entry_state(self):           pass        # 清空進場狀態
    @abstractmethod
    def _get_latest_price(self):            pass        # 取得最新價格（用於重試）
    @abstractmethod
    def get_params(self):                   pass        # 回傳當前所有參數
    @abstractmethod
    def set_params(self, params_dict):      pass        # 設定參數    
    # ===== 共用工具方法 =====
    def update_or_status(self, message):        # 更新 OR 狀態到 GUI（供子類別呼叫）
        global_state.update_specific_field("T4_mg2", message)
    def update_signal_message(self, field, message, color="blue"):  # 更新信號訊息到 GUI（預留）
        global_state.update_specific_field(field, message, {"color": color})
    def wait_for_position_confirm(self, expected_pos, timeout_sec, action_desc):    # 等待持倉確認 (polling) - 供 T4 呼叫
        start = time.time()
        self.logger.info(f"等待{action_desc}確認 | 預期:{expected_pos} | 超時:{timeout_sec}秒")
        while time.time() - start < timeout_sec:
            if global_state.g_position == expected_pos:
                self.logger.info(f"{action_desc}確認成功 | 耗時:{time.time()-start:.1f}秒")
                return True
            time.sleep(StrategyConstants.WAIT_CHECK_INTERVAL)
        self.logger.warning(f"{action_desc}確認超時")
        return False
    def get_position(self):                     # 取得當前持倉
        return global_state.g_position
    def get_position_str(self):                 # 取得持倉文字說明
        pos = self.get_position()
        return {1: "多單", -1: "空單", 0: "空倉"}.get(pos, "未知")
    def reset(self):                            # 重置策略狀態 (新的一天)
        self.entry_price = None
        self.entry_bar_index = None
        self.trailing_stop = None
        self.stop_type = None
        self.max_profit = None
        self.history_klines = []
        self.trade_count_today = 0
        # 統計由 T4 重置
    def is_trading_enabled(self):               # 查詢策略是否允許交易
        return self.trading_enabled
    def disable_trading(self, reason=""):       # 停用交易（可選，供子類別呼叫）
        self.trading_enabled = False
        if reason:
            self.logger.warning(f"🚫 交易已停用: {reason}")
# --------------------------------------------------------------------------#
class GlobalParams:                                     # 全局统一参数类（T1-T4所有参数集中管理）
    # 全局参数主类：嵌套各阶段子参数类，统一管理+阶段隔离
    def __init__(self):
        self.simu_date = None
        self.simu = False
        self.yaml = None
        self.t0 = None             # 先設 None，稍後建立
        self.t1 = self.T1Params()  # T1：K线生成阶段参数      
        self.t2 = self.T2Params()  # T2：信号执行阶段参数
        self.t4 = self.T4Params()  # T4：策略核心阶段参数
    def init_t0(self):
        dt = self.simu_date if self.simu_date else datetime.date.today()
        self.t0 = self.T0Params(dt)
    class T0Params:  # 嵌套子类：T0阶段参数（時間常數）
        def __init__(self,dt=None):
            if dt is None:
                self.today = datetime.date.today()
            else:
                self.today = dt
            self.tm_0835 = datetime.datetime.combine(self.today, datetime.time(8, 35, 0))
            self.tm_0845 = datetime.datetime.combine(self.today, datetime.time(8, 45, 0))
            self.tm_1345 = datetime.datetime.combine(self.today, datetime.time(13, 45, 0))
            self.tm_end  = self.tm_1345 + datetime.timedelta(seconds=30) 
            self.tm_t1_end = self.tm_1345 + datetime.timedelta(minutes=1)                     # 13:46 
            self.tm_t2_end = datetime.datetime.combine(self.today, datetime.time(13, 5, 0))   # 13:05
            self.tm_t3_end = datetime.datetime.combine(self.today, datetime.time(13, 5, 0))   # 13:05
            self.tm_t4_end = datetime.datetime.combine(self.today, datetime.time(13, 5, 0))   # 13:05
    class T1Params:  # 嵌套子类：T1阶段参数（K线生成）
        def __init__(self):
            self.kline_interval      = 60          # K线周期（秒，默认1分钟）
            self.night_trading_start = "04:00:00"  # 夜盘开始时间
            self.night_trading_end   = "05:00:00"  # 夜盘结束时间
            self.min_tick_count      = 3           # 生成K线的最小tick数量（避免空K线）
            self.queue_maxsize       = 100         # T1→T4的K线队列最大容量
    class T2Params:  # 嵌套子类：T2阶段参数（信号执行）
        def __init__(self):
            self.order_timeout      = 5   # 订单超时时间（秒）
            self.max_order_retries  = 2   # 订单重试次数
            self.slippage_tolerance = 1   # 允许滑点（小台指1点）
            self.min_trade_volume   = 1   # 最小交易数量（1手）
    class T4Params:  # 嵌套子类：T4阶段参数（策略核心）
        def __init__(self):
            # 海龟策略基础参数
            self.turtle_period     = 10  # 基础海龟周期
            self.turtle_min_period = 5   # 最小动态海龟周期
            self.breakout_points   = 1   # 突破点（小台指最小变动单位）            
            # RSI指标参数
            self.rsi_period = 6  # RSI计算周期
            self.rsi_long_threshold_morning  = 75  # 早盘多头RSI阈值
            self.rsi_short_threshold_morning = 25  # 早盘空头RSI阈值
            self.rsi_long_threshold_noon     = 65  # 中盘多头RSI阈值
            self.rsi_short_threshold_noon    = 35  # 中盘空头RSI阈值            
            # 成交量过滤参数
            self.vol_ratio_morning = 1.1  # 早盘成交量比例
            self.vol_ratio_noon    = 1.3  # 中盘成交量比例
            self.min_valid_vol     = 10   # 最小有效成交量（避免零成交）            
            # ATR动态止损止盈参数
            self.atr_period            = 10   # ATR计算周期（日内适配）
            self.atr_stop_loss_coeff   = 1.2  # 止损系数
            self.atr_take_profit_coeff = 2.0  # 止盈系数
            self.min_atr               = 0.5  # 最小ATR（兜底）            
            # 数据管理参数
            self.max_history_extra    = 20          # 历史K线冗余数量
            self.morning_cutoff       = "08:45:00"  # 早盘/中盘分界时间
            self.clear_position_start = "13:26:00"  # 强制清仓开始时间    
    # 全局参数校验（确保所有参数合法）
    def validate(self) -> None:
        # 参数合法性校验，启动时执行一次
        # T4参数校验（核心必验）
        t4 = self.t4
        assert t4.turtle_period >= t4.turtle_min_period, "基础海龟周期不能小于最小周期"
        assert t4.atr_period >= 5, "ATR周期不能小于5"
        assert t4.atr_stop_loss_coeff > 0, "止损系数必须大于0"
        assert t4.vol_ratio_morning > 0, "早盘成交量比例必须大于0"
        # T1参数校验
        assert self.t1.kline_interval in [60, 300], "K线周期仅支持1分钟/5分钟"
        assert self.t1.queue_maxsize > 0, "队列容量必须大于0"
        # T2参数校验
        assert self.t2.order_timeout > 0, "订单超时时间必须大于0"
        assert self.t2.max_order_retries >= 0, "重试次数不能为负"
        #print("✅ 全局参数校验通过！")
class GlobalState:                                      # 全局状态管理类（第三批封装：核心控制变量、通信队列、持仓和行情数据）
    _instance = None
    _lock = threading.Lock()
    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._initialize()
        return cls._instance
    def _initialize(self):
        # 全局共用变量
        self._spfapi = None                              # API实例
        self._symbol = None
        self._global_params = None                       # 全局参数对象
        self.logger = logger
        # 核心控制变量
        self._flg_close = False                          # 收盘标志（T1/T4/T2共享）
        self._flg_o_send = False                         # 旗標: 允許下單
        self._flg_o_del = False                          # 旗標: 允許刪單
        self._flg_online = True                          # 旗標: 連線處理 (未用)
        self._control_lock = threading.Lock()            # 控制变量锁
        self._tm_end = None                              # 程序结束时间
        # 新增：緊急標記 
        self._emergency_flag = False                     # 平倉確認失敗時啟動，停止所有交易
        # 通信队列
        self._q_kline = queue.Queue(maxsize=500)         # T1→T4:分钟K线
        self._q_t4_to_t2 = queue.Queue(maxsize=10)       # T4→T2:交易信号
        self._q_t3_to_t4 = queue.Queue(maxsize=20)       # T3→T4:回報信息
        self.active_order = None                         # 目前正在處理的訂單 {order_id, signal, time} 
        # 持仓相关变量（第二批封装）
        self._g_position = 0                             # 全局持仓（0=空仓，1=多仓，-1=空仓；T2写，T4读）
        self._g_position_lock = threading.Lock()         # 持仓锁
        # 行情数据相关变量（第三批封装）
        self._g_prev_refence    = 0                      # 昨日結算價 
        self._g_today_open      = 0                      # 當日開盤價 
        self._g_latest_tick_dt0 = datetime.datetime.now()# 最新Tick时间（datetime.datetime 秒）
        self._g_latest_tick_price = 0                    # 最新Tick价格
        self._g_tick_lock = threading.Lock()             # 行情数据锁：保护上面2个变量的读写一致性
        self._g_latest_tick_pri_h = 0                    # 當日最低价格
        self._g_latest_tick_pri_l = 99999                # 當日最高价格
        self._g_total_volume      = 0                    # 當日累計成交量 (每分鐘累計一次)              
        # 存储K线数据的DataFrame (未用)
        self._m_df = pd.DataFrame(columns=['ts', 'o', 'h', 'l', 'c', 'v'], dtype='int64')
        self._m_df[['o', 'h', 'l', 'c', 'v']] = self._m_df[['o', 'h', 'l', 'c', 'v']].astype('int32')
        # GUI字段更新队列
        self.gui_field_queue = queue.Queue(maxsize=1000)
        self.or_queue = queue.Queue(maxsize=10) 
        # GUI K線歷史存儲 
        self._gui_kline = []                            # 存儲所有日盤K線（300根）
        self._gui_kline_lock = threading.RLock()        # K線數據鎖（使用RLock更安全）
        self.current_kline = None                       # 新增：當前正在形成的K線（給GUI用）
        # 交易控制
        self._trading_allowed = True                    # 全域是否允許交易
        self._trading_lock = threading.Lock()
    # -------------------------------------------------------------------------------------------------    
    def update_specific_field(self, field_id, value, style=None):   # 更新特定字段的值到GUI
        # 参数：
        #- field_id: 字段ID，对应config_display.py中的键
        #- value: 要显示的值（会自动转为字符串）
        #- style: 可选，显示样式字典，如{"color": "red", "blink": True}
        try:
            self.gui_field_queue.put_nowait({
                'field_id': field_id,
                'value': str(value) if value is not None else "--",
                'style': style or {},
                'timestamp': time.time()
            })
            return True
        except queue.Full:
            # 队列满时，尝试移除最旧的一条消息
            try:
                miss=self.gui_field_queue.get_nowait()  # 丢弃最旧
                self.logger.warning(f"gui_field_queue 爆滿 移除{miss}")
                self.gui_field_queue.put_nowait({
                    'field_id': field_id,
                    'value': str(value) if value is not None else "--",
                    'style': style or {},
                    'timestamp': time.time()
                })
                return True
            except:
                return False
    def set_active_order(self, order_id, signal):                   # T2 下單後呼叫：記錄正在處理的訂單
        self.active_order = {
            'order_id': order_id,
            'signal': signal,
            'sent_time': time.time()
        }
    def clear_active_order(self):                                   # 訂單完成後清除
        self.active_order = None
    def get_active_order(self):                                     # 取得目前處理中的訂單
        return self.active_order
    # 控制变量的属性访问器
    @property
    def emergency_flag(self):
        """緊急標記：True=停止所有交易，等待人工介入"""
        with self._control_lock:
            return self._emergency_flag
    @emergency_flag.setter
    def emergency_flag(self, value):
        with self._control_lock:
            self._emergency_flag = bool(value)
            if value:
                # 記錄啟動時間
                import logging
                logger = logging.getLogger('EMERGENCY')
                logger.critical(f"緊急標記已啟動！所有交易停止。")
    
    @property
    def flg_close(self):
        with self._control_lock:
            return self._flg_close
    @flg_close.setter
    def flg_close(self, value):
        with self._control_lock:
            self._flg_close = value

    @property
    def flg_o_send(self):
        with self._control_lock:
            return self._flg_o_send
    @flg_o_send.setter
    def flg_o_send(self, value):
        with self._control_lock:
            self._flg_o_send = value

    @property
    def flg_o_del(self):
        with self._control_lock:
            return self._flg_o_del
    @flg_o_del.setter
    def flg_o_del(self, value):
        with self._control_lock:
            self._flg_o_del = value

    @property
    def flg_online(self):
        with self._control_lock:
            return self._flg_online
    @flg_online.setter
    def flg_online(self, value):
        with self._control_lock:
            self._flg_online = value

    # 队列访问器
    @property
    def q_kline(self):
        return self._q_kline
    @property
    def q_t4_to_t2(self):
        return self._q_t4_to_t2
    @property
    def q_t3_to_t4(self):
        return self._q_t3_to_t4
 
    # 持仓相关的属性访问器（第二批封装）
    @property
    def g_position(self):
        with self._g_position_lock:
            return self._g_position
    @g_position.setter
    def g_position(self, value):
        with self._g_position_lock:
            # 持仓值只能是-1（空仓）、0（平仓）或1（多仓）
            if value not in [-1, 0, 1]:
                raise ValueError(f"持仓值必须是-1、0或1，当前值: {value}")
            self._g_position = value

    @property
    def g_position_lock(self):
        # 保留锁的直接访问，以便现有代码可以使用with语句
        return self._g_position_lock

    # 行情数据相关的属性访问器（第三批封装）
    @property
    def g_prev_refence(self):
        return self._g_prev_refence
    @g_prev_refence.setter
    def g_prev_refence(self, value):
        self._g_prev_refence = int(value)
 
    @property
    def g_today_open(self):
        return self._g_today_open
    @g_today_open.setter
    def g_today_open(self, value):
        self._g_today_open = value

    @property
    def g_latest_tick_dt0(self):
        with self._g_tick_lock:
            return self._g_latest_tick_dt0
    @g_latest_tick_dt0.setter
    def g_latest_tick_dt0(self, value):
        with self._g_tick_lock:
            self._g_latest_tick_dt0 = value

    @property
    def g_latest_tick_price(self):
        with self._g_tick_lock:
            return self._g_latest_tick_price
    @g_latest_tick_price.setter
    def g_latest_tick_price(self, value):
        with self._g_tick_lock:
            if not isinstance(value, (int, float)) or value < 0:
                raise ValueError(f"价格必须是非负数，当前值: {value}")
            self._g_latest_tick_price = value

    @property
    def g_latest_tick_pri_h(self):
        return self._g_latest_tick_pri_h
    @g_latest_tick_pri_h.setter
    def g_latest_tick_pri_h(self, value):
        if not isinstance(value, (int, float)) or value < 0: raise ValueError(f"价格必须是非负数，当前值: {value}")
        self._g_latest_tick_pri_h = value

    @property
    def g_latest_tick_pri_l(self):
        return self._g_latest_tick_pri_l
    @g_latest_tick_pri_l.setter
    def g_latest_tick_pri_l(self, value):
        if not isinstance(value, (int, float)) or value < 0: raise ValueError(f"价格必须是非负数，当前值: {value}")
        self._g_latest_tick_pri_l = value

    @property
    def g_total_volume(self):
        return self._g_total_volume
    @g_total_volume.setter
    def g_total_volume(self, value):
        self._g_total_volume = value

    @property
    def g_tick_lock(self):
        # 保留锁的直接访问，以便现有代码可以使用with语句
        return self._g_tick_lock

    @property
    def m_df(self):
        # 返回DataFrame的副本以避免并发修改问题
        return self._m_df.copy()
    @m_df.setter
    def m_df(self, value):
        # 允许替换整个DataFrame
        if not isinstance(value, pd.DataFrame):
            raise ValueError(f"m_df必须是DataFrame类型，当前值: {value}")
        self._m_df = value

    @property
    def spfapi(self):
        with self._control_lock:
            return self._spfapi
    @spfapi.setter
    def spfapi(self, value):
        with self._control_lock:
            self._spfapi = value

    @property
    def symbol(self):
        with self._control_lock:
            return self._symbol               
    @symbol.setter
    def symbol(self, value):
        self._symbol = value
        # 可以添加其他邏輯，比如更新GUI

    @property
    def global_params(self):
        with self._control_lock:
            return self._global_params
    @global_params.setter
    def global_params(self, value):
        with self._control_lock:
            self._global_params = value

    @property
    def tm_end(self):
        with self._control_lock:
            return self._tm_end
    @tm_end.setter
    def tm_end(self, value):
        with self._control_lock:
            self._tm_end = value

    @property
    def gui_kline_get(self):            # 獲取K線歷史（線程安全副本）
        with self._gui_kline_lock:      
            return self._gui_kline[:] 
    def gui_kline_append(self, kline):  # 添加一根K線到歷史（線程安全）
        with self._gui_kline_lock:      
            self._gui_kline.append(kline)
    # 交易控制
    @property
    def trading_allowed(self):
        with self._trading_lock:
            return self._trading_allowed
    @trading_allowed.setter
    def trading_allowed(self, value):
        with self._trading_lock:
            self._trading_allowed = bool(value)

global_state = GlobalState()                            # 全局状态实例（单例模式）
# --------------------------------------------------------------------------#
# 交易系統錯誤類別
class TradingSystemError(Exception):                    # 交易系統基礎錯誤
    pass
class ConfigError(TradingSystemError):                  # 配置錯誤（config.yaml、JSON等）
    pass
class APIInitializationError(TradingSystemError):       # API初始化錯誤（登入、訂閱、綁定回調）
    pass
class OrderExecutionError(TradingSystemError):          # 下單執行錯誤
    pass
class SignalError(TradingSystemError):                  # 信號格式錯誤
    pass
class DataError(TradingSystemError):                    # 數據錯誤（K線、tick等）
    pass
# --------------------------------------------------------------------------#
class APIInitializer:                                   # API初始化專責類別：API初始化、登入、訂閱、綁定回調 
    def __init__(self, global_params, logger=None):
        self.global_params = global_params
        self.logger = logger or logging.getLogger('API_INIT')
        self.spfapi = None
        self.simu   = global_params.simu
        self._init_steps = [
            ("proc_login",          "帳號登入"),
            ("get_ccode",           "取得商品代號"),
            ("subscribe_MXFcode",   "訂閱商品代號"),
            ("bind_quote_callback", "綁定行情回調"),
            ("bind_order_callbacks","綁定委託回調"),        ]
    def initialize(self):                               # 執行完整的API初始化流程，回傳 spfapi 實例
        import Class_SPFAPI
        try:
            # 1. 建立API實例
            import Class_SPFAPI
            self.spfapi = Class_SPFAPI.SPFAPI(self.global_params)
            global_state.spfapi = self.spfapi
            self._log("✅ API 實例化成功", "T0_mg1")
            # 2. 執行初始化步驟
            for method_name, desc in self._init_steps:
                self._log(f"⏰ {desc}...", "T0_mg1")
                method = getattr(self.spfapi, method_name)
                result = method()
                self._log(result, "T0_mg1")
            return self.spfapi
        except Exception as e:
            self._log(f"❌ API初始化失敗: {e}", "T0_mg1", {"color": "red"})
            raise
    def cleanup(self):                                  # 清理API資源
        if self.spfapi:
            try:
                self._log("🔌 正在關閉API連接...", "T0_mg1")
                self.spfapi.proc_logout()
                self.spfapi = None
                global_state.spfapi = None
                self._log("✅ API資源清理完成", "T0_mg1")
            except Exception as e:
                self._log(f"⚠️ API清理異常: {e}", "T0_mg1", {"color": "red"})
    def _log(self, message, field_id=None, style=None): # 內部日誌統一處理
        if self.logger:
            if message.startswith('❌'):
                self.logger.error(message)
            elif message.startswith('✅'):
                self.logger.info(message)
            else:
                self.logger.info(message)   
        if field_id:
            global_state.update_specific_field(field_id, message, style or {})
class ThreadManager:                                    # 線程管理專責類別：啟動、監控、等待所有交易線程
    def __init__(self, spfapi, global_params, gui, logger=None):
        self.spfapi = spfapi
        self.global_params = global_params
        self.gui = gui
        self.logger = logger or logging.getLogger('THREAD_MGR')
        self.SHUTDOWN_TIMEOUT = 10
        self.threads = []
        import T1_market_data
        import T2_execute_signal
        import T3_proc_callback
        import T4_strategy
        self._thread_configs = [
            ("T1", T1_market_data.T1_get_market_data,   (spfapi, global_params)),
            ("T2", T2_execute_signal.T2_execute_signal, (spfapi, global_params)),
            ("T3", T3_proc_callback.T3_proc_callback,   (spfapi, global_params)),
            ("T4", T4_strategy.T4_strategy,             (global_params, gui)),        ]
    def start_all(self):    # 啟動所有交易線程
        for name, target, args in self._thread_configs:
            thread = threading.Thread(target=target, args=args, name=name, daemon=True)
            thread.start()
            self.threads.append(thread)
            self._log(f"✅ {name} 線程啟動", f"T0_mg1")
            time.sleep(1)  # 避免同時啟動造成資源競爭
        
        return self.threads
    def wait_all(self, timeout=None):                   # 等待所有線程結束
        timeout = timeout or self.SHUTDOWN_TIMEOUT
        alive_threads = []
        for thread in self.threads:
            thread.join(timeout=timeout)
            if thread.is_alive():
                alive_threads.append(thread.name)
                self._log(f"⚠️ {thread.name} 未在 timeout 內結束", "T0_mg1")
        return alive_threads  # 回報哪些沒結束
    def wait_for_completion(self):                      # 等待所有線程自然結束（沒有 timeout）
        for thread in self.threads:
            thread.join()  # 無 timeout，等到天荒地老
        logger.info("✅ 所有線程已自然結束")
    def stop_all(self, set_flg_close=True):             # 停止所有線程
        # set_flg_close: 是否設定 flg_close
        #                - True: 錯誤或用戶關閉時（會通知 T5）
        #                - False: 正常結束時（不影響 T5）
        self._log("🛑 停止所有線程...", "T0_mg1")        
        # 只有在需要時才設定 flg_close
        if set_flg_close:
            global_state.flg_close = True    
        return self.wait_all(timeout=5)
    def _log(self, message, field_id=None, style=None): # 內部日誌統一處理
        if self.logger:
            if message.startswith('❌'):
                self.logger.error(message)
            elif message.startswith('✅'):
                self.logger.info(message)
            else:
                self.logger.info(message)
        if field_id:
            global_state.update_specific_field(field_id, message, style or {})
# --------------------------------------------------------------------------#
# 共享工具函数
def date_range(start_date: datetime.date | datetime.datetime, end_date: datetime.date | datetime.datetime, delta: datetime.timedelta) -> Iterator[datetime.date | datetime.datetime]:
    # 取得日期區間
    if not (start_date <= end_date and delta > datetime.timedelta(0)):
        raise ValueError("开始日期必须小于等于结束日期且时间间隔必须为正数")
    while start_date <= end_date:
        yield start_date
        start_date += delta
def check_table_exists(db_path: str, table_name: str) -> bool:      # 检查SQLite数据库中指定的表是否存在
    try:
        with sqlite3.connect(db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table_name,))
            return cursor.fetchone() is not None
    except Exception as e:
        print(f"检查表存在性错误: {e}")
        return False
def output_msg_log(msg: str, logger: logging.Logger = None, level: int = logging.INFO) -> None: # 输出消息到日志记录器
    if logger:
        if level == logging.INFO:
            logger.info(msg)
        elif level == logging.WARNING:
            logger.warning(msg)
        elif level == logging.ERROR:
            logger.error(msg)
        else:
            logger.info(msg)
def timestamp_to_datetime_str(ts_millis):                           # 将毫秒级时间戳转换为yyyymmdd-hh:mm:ss.sss格式字符串
    dt = datetime.datetime.fromtimestamp(ts_millis / 1000.0)
    ms = ts_millis % 1000
    return dt.strftime(f"%Y%m%d-%H:%M:%S.{ms:03d}")
def load_data_from_db(s_date:str, e_date:str):                              # 從SQLite數據庫載入原始數據
    # Args:     s_date (str): 開始日期，格式 'YYYY-MM-DD'
    #           e_date (str): 結束日期，格式 'YYYY-MM-DD'
    # Returns:  pd.DataFrame: 包含 dt0, Open, High, Low, Close, Volume 
    db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'fut01.db')
    table_name = 'MXF01K'    
    try:
        conn = sqlite3.connect(db_path)
        query = f"""SELECT ts, Open, High, Low, Close, Volume FROM {table_name} WHERE ts >= ? AND ts <= ? ORDER BY ts ASC """
        s_ts = int(pd.Timestamp(f'{s_date} 00:00:00').timestamp())      # !!重要
        e_ts = int(pd.Timestamp(f'{e_date} 23:59:59').timestamp())      # !!重要
        df = pd.read_sql_query(query, conn, params=(s_ts, e_ts))        # 從數據表 讀取分k歷史數據
        conn.close()
        if df.empty:
            raise ValueError(f"數據庫中無數據：{s_date} 到 {e_date}")
        df['datetime'] = pd.to_datetime(df['ts'], unit='s')
        df['dt0'] = df['datetime'].copy()  # 保留一份副本
        df.set_index('datetime', inplace=True)
        df = df[['dt0', 'Open', 'High', 'Low', 'Close', 'Volume']]       # dt0 是 datetime.datetime
        logger.info(f"✅ 載入 {len(df)} 筆原始數據")
        return df
    except Exception as e:
        logger.error(f"❌ 載入數據失敗: {e}")
        raise
def create_data_feed(df, name='MXF'):                               # 將DataFrame轉換為Backtrader數據源  
    from backtrader.feeds import PandasData
    class CustomData(PandasData):
        lines = ('volume',)
        params = (
            ('datetime', None),
            ('open', 'open'),
            ('high', 'high'),
            ('low', 'low'),
            ('close', 'close'),
            ('volume', 'volume'),
            ('openinterest', None),
        )
    data = CustomData(dataname=df, name=name)
    return data
def resample_dataframe(df, timeframe):                              # 重採樣DataFrame到指定時間框架
    timeframe_map = {
        '1min': '1min',      
        '5min': '5min',      
        '15min': '15min',    
        '30min': '30min',    
        '1h': '1h',
        '4h': '4h',
        '1d': '1D'
    }
    if timeframe not in timeframe_map:
        raise ValueError(f"不支持的時間框架: {timeframe}")
    resample_rule = timeframe_map[timeframe]
    resampled = df.resample(resample_rule).agg({
        'open': 'first',
        'high': 'max',
        'low': 'min',
        'close': 'last',
        'volume': 'sum'
    }).dropna()
    logger.info(f"✅ 重採樣為 {timeframe}: {len(resampled)} 筆數據")
    return resampled
def load_multi_timeframe_data(config):                              # 載入三重時間框架數據 
    logger.info("📊 開始載入三重時間框架數據...")
    df_m1 = load_data_from_db(
        db_path=config['data']['db_path'],
        table_name=config['data']['table_name'],
        start_date=config['data']['start_date'],
        end_date=config['data']['end_date']
    )
    df_m5 = resample_dataframe(df_m1, '5min')
    df_m15 = resample_dataframe(df_m1, '15min')
    data_m1 = create_data_feed(df_m1, name='MXF_M1')
    data_m5 = create_data_feed(df_m5, name='MXF_M5')
    data_m15 = create_data_feed(df_m15, name='MXF_M15')
    logger.info("✅ 三重時間框架數據載入完成")
    return data_m1, data_m5, data_m15
def load_single_timeframe_data(config):                             # 載入單一時間框架數據（用於原始策略）"""
    logger.info("📊 開始載入單一時間框架數據...")
    df_m1 = load_data_from_db(
        db_path=config['data']['db_path'],
        table_name=config['data']['table_name'],
        start_date=config['data']['start_date'],
        end_date=config['data']['end_date']
    )
    data_m1 = create_data_feed(df_m1, name='MXF_M1')
    logger.info("✅ 單一時間框架數據載入完成")
    return data_m1
def get_current_time(global_params):                                # 智慧取得當前時間
    tick_time = global_state.g_latest_tick_dt0
    # 模擬盤：用 tick 時間
    if global_params.simu: return tick_time         
    # 實盤：有 tick 就用 tick，沒有就用 now
    if tick_time:
        if (datetime.datetime.now() - tick_time).total_seconds() < 30:
            return tick_time
    # tick 太久沒更新，用系統時間
    return datetime.datetime.now()
def get_tstr(global_params=None):                                   # 取得當前時間字串（HH:MM:SS）
    # global_params: 如果提供，會根據模式選擇時間來源
    #                如果沒有提供，直接用 global_state.g_latest_tick_dt0
    if global_params:
        current_time = get_current_time(global_params)
    else:
        current_time = global_state.g_latest_tick_dt0
    return current_time.strftime('%H:%M:%S')



