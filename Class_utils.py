# 名稱:         Class_utils.py 共享工具模块
# 功能:         包含全局参数定义、共享函数和全局变量
# 版本:         _05:20251227 (第三批全局变量封装：行情数据相关)
# --------------------------------------------------------------------------#
# 01. 导入依赖库  
import logging
import queue
import threading
import pandas as pd
import datetime
import time
import sqlite3
from typing import Iterator 
logger = logging.getLogger('Utils  ')
# --------------------------------------------------------------------------#
# 02. 全局统一参数类（T1-T4所有参数集中管理）
class GlobalParams:
    # 全局参数主类：嵌套各阶段子参数类，统一管理+阶段隔离
    def __init__(self):
        self.t0 = self.T0Params()  # T0：主程序/GUI/時間常數 
        self.t1 = self.T1Params()  # T1：K线生成阶段参数      
        self.t2 = self.T2Params()  # T2：信号执行阶段参数
        self.t4 = self.T4Params()  # T4：策略核心阶段参数
    class T0Params:  # 嵌套子类：T0阶段参数（時間常數）
        def __init__(self,dt=None):
            if dt is None : 
                self.today = datetime.datetime.now().date()
            else:
                self.today = dt.date()
            self.tm_0840 = datetime.datetime.combine(self.today, datetime.time(8, 40, 0))
            self.tm_0845 = datetime.datetime.combine(self.today, datetime.time(8, 45, 0))
            self.tm_1345 = datetime.datetime.combine(self.today, datetime.time(13, 45, 0))
            self.tm_end  = self.tm_1345 + datetime.timedelta(seconds=30)    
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
            self.slippage_tolerance = 1.5 # 允许滑点（小台指1.5点）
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
# --------------------------------------------------------------------------#
# 03. 全局状态管理类（第三批封装：核心控制变量、通信队列、持仓和行情数据）
class GlobalState:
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
        self._q_kline = queue.Queue(maxsize=500)         # T1→T4：分钟K线
        self._q_t4_to_t2 = queue.Queue(maxsize=100)      # T4→T2：交易信号
        # 持仓相关变量（第二批封装）
        self._g_position = 0                             # 全局持仓（0=空仓，1=多仓，-1=空仓；T2写，T4读）
        self._g_position_lock = threading.Lock()         # 持仓锁
        # 行情数据相关变量（第三批封装）
        self._g_prev_refence    = 0                      # 昨日結算價 
        self._g_prev_close      = 0                      # 昨日收盤價 
        self._g_latest_tick_dt0 = datetime.datetime.now()# 最新Tick时间（datetime.datetime 秒）
        self._g_latest_tick_price = 0                    # 最新Tick价格
        self._g_tick_lock = threading.Lock()             # 行情数据锁：保护上面2个变量的读写一致性
        self._g_latest_tick_pri_h = 0                    # 當日最低价格
        self._g_latest_tick_pri_l = 99999                # 當日最高价格
        # 存储K线数据的DataFrame (未用)
        self._m_df = pd.DataFrame(columns=['ts', 'o', 'h', 'l', 'c', 'v'], dtype='int64')
        self._m_df[['o', 'h', 'l', 'c', 'v']] = self._m_df[['o', 'h', 'l', 'c', 'v']].astype('int32')
        # GUI字段更新队列
        self.gui_field_queue = queue.Queue(maxsize=500)
        # GUI K線歷史存儲 
        self._gui_kline = []                            # 存儲所有日盤K線（300根）
        self._gui_kline_lock = threading.RLock()        # K線數據鎖（使用RLock更安全）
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
                self.gui_field_queue.get_nowait()  # 丢弃最旧
                self.gui_field_queue.put_nowait({
                    'field_id': field_id,
                    'value': str(value) if value is not None else "--",
                    'style': style or {},
                    'timestamp': time.time()
                })
                return True
            except:
                return False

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
        self._g_prev_refence = value
 
    @property
    def g_prev_close(self):
        return self._g_prev_close
    @g_prev_close.setter
    def g_prev_close(self, value):
        self._g_prev_close = value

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
# --------------------------------------------------------------------------#
# 全局状态实例（单例模式）
global_state = GlobalState()
# --------------------------------------------------------------------------#
# 04. 共享工具函数
'''
def get_trading_timestamps() -> dict:
    # 动态获取当日交易时间戳
    now = datetime.datetime.now()
    return {
        'BEGN_TIMESTAMP': int(now.replace(hour=8, minute=45, second=0, microsecond=0).timestamp() * 1000),
        'LAST_TIMESTAMP': int(now.replace(hour=13, minute=46, second=0, microsecond=0).timestamp() * 1000),
        'MORNING_CUTOFF_TIMESTAMP': int(now.replace(hour=10, minute=30, second=0, microsecond=0).timestamp() * 1000),
        'CLEAR_POSITION_START_TIMESTAMP': int(now.replace(hour=13, minute=16, second=0, microsecond=0).timestamp() * 1000)
    }
'''
def date_range(start_date: datetime.date | datetime.datetime, end_date: datetime.date | datetime.datetime, delta: datetime.timedelta) -> Iterator[datetime.date | datetime.datetime]:
    # 取得日期區間
    if not (start_date <= end_date and delta > datetime.timedelta(0)):
        raise ValueError("开始日期必须小于等于结束日期且时间间隔必须为正数")
    while start_date <= end_date:
        yield start_date
        start_date += delta
def check_table_exists(db_path: str, table_name: str) -> bool:              # 检查SQLite数据库中指定的表是否存在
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
def timestamp_to_datetime_str(ts_millis):                                   # 将毫秒级时间戳转换为yyyymmdd-hh:mm:ss.sss格式字符串
    dt = datetime.datetime.fromtimestamp(ts_millis / 1000.0)
    ms = ts_millis % 1000
    return dt.strftime(f"%Y%m%d-%H:%M:%S.{ms:03d}")
def load_data_from_db(db_path, table_name, start_date, end_date):           # 從SQLite數據庫載入原始數據
    try:
        conn = sqlite3.connect(db_path)
        query = f"""SELECT ts, o, h, l, c, v FROM {table_name} WHERE ts >= ? AND ts <= ? ORDER BY ts ASC """
        start_ts = int(pd.Timestamp(f'{start_date} 00:00:00').timestamp())  # !!重要
        end_ts   = int(pd.Timestamp(f'{end_date} 23:59:59').timestamp())    # !!重要
        df = pd.read_sql_query(query, conn, params=(start_ts, end_ts))
        conn.close()
        if df.empty:
            raise ValueError(f"數據庫中無數據：{start_date} 到 {end_date}")
        df['datetime'] = pd.to_datetime(df['ts'], unit='s')
        df['dt0'] = df['datetime'].copy()  # 保留一份副本
        df.set_index('datetime', inplace=True)
        #df.sort_index(inplace=True)
        df = df[['dt0', 'o', 'h', 'l', 'c', 'v']]       # dt0 是 datetime.datetime
        #df.columns = ['open', 'high', 'low', 'close', 'volume']
        logger.info(f"✅ 載入 {len(df)} 筆原始數據")
        #logger.info(f"📅 時間範圍: {df.index[0]} 到 {df.index[-1]}")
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
