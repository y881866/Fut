# 名稱:         T1_market_data.py 
# 功能:         T1 行情資料處理模組  負責：即時 tick 接收、1分K生成、技術指標計算、資料傳送
# 版本:         _11:2026/02/18  拆分  改為 Class 
import logging
import collections
import datetime
import time
import queue
import pandas as pd
import numpy as np
import Class_utils as utils
from Class_utils import StrategyConstants as Const
logger = logging.getLogger('T1_PROC')
class T1MarketData:                                             # T1 行情資料處理類別 
    # 負責從 API 獲取即時 tick，生成1分鐘K線，
    # 計算技術指標，並將資料傳送給 T4 策略模組和 T5 GUI 模組。
    # 類別常數
    MAX_KLINE_BUFFER = 500  # 保留最多500根K線供GUI使用
    TICK_BATCH_SIZE = 100   # GUI更新批次大小
    COLOR_UP   = '#FF3333'      # 上漲紅色
    COLOR_DOWN = '#00DD00'      # 下跌綠色
    def __init__(self, spfapi, global_params):                  # 初始化 T1 處理器
        # Args:    spfapi: 永豐金API實例;   global_params: 全域參數物件，包含 t0, t1, simu 等設定
        self.spfapi = spfapi
        self.params = global_params
        self.logger = logging.getLogger('T1_PROC')
        self.t0 = global_params.t0
        # 統計變數 
        self.tick_count = 0          # tick總筆數
        self.qty_minute = 0           # 當分鐘成交量
        self.qty_total = 0            # 總成交量
        self.last_pri = 0
        self.last_qty_minute = 0
        self.last_tick_count = 0
        self.last_stat_update = self.t0.tm_0845
        self.last_gui_update = self.t0.tm_0845 - datetime.timedelta(seconds=15)
        # K線生成相關 
        self.tick_buffer = []         # 當前分鐘的tick緩衝區 [(ts, price, qty), ...]
        self.last_kline = None        # 上一根K線（用於補全）
        self.last_close_price = None  # 上一根K線收盤價（用於補全空K線）
        self.current_minute_end = self.t0.tm_0845 + datetime.timedelta(minutes=1)
        # GUI 增強版K線緩衝區
        self.enhanced_klines_buffer = []  # 儲存原始K線，用於計算指標
        # 資料來源模式 
        self.use_hist = False         # 是否正在回補歷史
        self.hist_gen = None          # 歷史回補 generator
        self.tick_gen = None          # 模擬盤   generator
        self.prix=0                   # 初始化參考價  
        utils.global_state.update_specific_field("TOP_SYMBOL",utils.global_state.symbol) # 商品代號-小台指近月
        # ========== 啟動訊息 ==========
        msg0 = f"✅ T1啟動中({utils.get_tstr(global_params)})..."
        utils.output_msg_log(msg0, self.logger)
        utils.global_state.update_specific_field("T1_mg1", msg0)
        self.last_heartbeat = time.time()
    # ========== 資料來源處理 ==========   
    def _setup_data_source(self):                               # 設定資料來源（歷史回補、模擬、即時）
        now = datetime.datetime.now()        
        if self.params.simu:
            # 模擬盤：從資料庫讀取歷史分K
            d_str = self.params.simu_date.strftime('%Y-%m-%d')
            self.tick_gen = self._generate_simulated_ticks(d_str)
            self.logger.info(f"🎮 模擬模式啟動，日期: {d_str}")
        elif now > self.t0.tm_0845:
            # 實盤且已過開盤：需要回補歷史
            msg0 = f"🔄 回補歷史資料 {self.t0.tm_0845.strftime('%H:%M')} ~ {now.strftime('%H:%M')}"
            utils.output_msg_log(msg0, self.logger)
            utils.global_state.update_specific_field("T1_mg1", msg0)
            self.hist_gen = self._generate_historical_ticks(self.t0.tm_0845, now)
            self.use_hist = True
            self.logger.info("📜 歷史回補模式啟動")
        else:
            self.logger.info("📡 即時行情模式啟動")
    def _generate_simulated_ticks(self, d_str):                 # 從數據表讀取指定日期的分K歷史數據，產生模擬 tick 的 generator
        # Args:     d_str: 日期字串 'YYYY-MM-DD'
        # Yields:  [dt0, pri0, qty0] 格式的 tick 資料
        df = utils.load_data_from_db(s_date=d_str, e_date=d_str)
        if df.empty:
            raise utils.DataError(f"模擬數據為空: {d_str}")    
        time_price_pairs = [(0, 'Open'), (15, 'High'), (30, 'Low'), (45, 'Close')]
        generated = 0
        for kline in df.to_dict('records'):
            if not all(k in kline for k in ['dt0', 'Volume', 'Open', 'High', 'Low', 'Close']):
                raise utils.DataError(f"K線資料缺少必要欄位: {kline}")
            qty0 = int(kline['Volume'] // 4)
            for seconds, price_key in time_price_pairs:
                generated += 1
                dt0 = kline['dt0'] + datetime.timedelta(seconds=seconds)
                pri0 = kline[price_key]
                yield [dt0, pri0, qty0]
        self.logger.info(f"🔄 產生 {generated} 個模擬 tick")  # 應該 1200
    def _generate_historical_ticks(self, s_time, e_time):       # 產生歷史 tick 的 generator（實盤回補用）
        # Args:     s_time: 開始時間 (datetime); e_time: 結束時間 (datetime)
        # Yields:   [dt0, pri0, qty0] 格式的 tick 資料
        import shioaji as sj
        today_str = s_time.strftime('%Y-%m-%d')
        ticks = self.spfapi.api.ticks(
            contract=self.spfapi.api.Contracts.Futures.MXF[self.spfapi.code],
            date=today_str,
            query_type=sj.constant.TicksQueryType.RangeTime,
            time_start=s_time.strftime('%H:%M:%S'),
            time_end=e_time.strftime('%H:%M:%S')  )
        for i in range(len(ticks.ts)):
            tick_time = pd.to_datetime(ticks.ts[i], unit='ns').to_pydatetime()
            tick_data = [tick_time, int(ticks.close[i]), ticks.volume[i]]
            yield tick_data
    def _get_next_tick(self):                                   # 取得下一筆 tick
        # Returns:          [dt0, pri0, qty0] 或 None（結束時）
        # Raises:           queue.Empty: 即時行情隊列空
        # StopIteration:    generator 結束
        if self.use_hist:                       # 歷史回補模式
            return next(self.hist_gen)
        elif self.params.simu:                  # 模擬模式
            tick = next(self.tick_gen)
            time.sleep(0.05) 
            return tick
        else:                                   # 即時行情模式
            return self.spfapi.t_que.get(block=True, timeout=0.1)
    # ========== K線處理 ==========
    @staticmethod
    def _generate_kline(minute_end_time, ticks, prev_close):    # 生成1分K線（靜態方法，無狀態）
        # Args:     minute_end_time: 該分鐘的結束時間
        #           ticks: 該分鐘內的tick列表 [(ts, price, qty), ...]
        #           prev_close: 前一根K線的收盤價（用於補全空K線）
        # Returns:  kline dict 或 None
        if ticks is None:
            raise utils.DataError("ticks 為 None")
        minute_start_time = minute_end_time - datetime.timedelta(minutes=1)
        dt0 = minute_start_time
        if ticks and len(ticks) > 0:        # 有tick數據：正常生成K線
            prices = [t[1] for t in ticks]
            volumes = [t[2] for t in ticks]
            kline = {
                'Time': dt0,
                'Open': prices[0],
                'High': max(prices),
                'Low': min(prices),
                'Close': prices[-1],
                'Volume': sum(volumes)
            }
        elif prev_close is not None:
            # 無tick數據但有前一根K線：補全空K線
            kline = {
                'Time': dt0,
                'Open': prev_close,
                'High': prev_close,
                'Low': prev_close,
                'Close': prev_close,
                'Volume': 0
            }
        else:
            return None
        return kline
    def _calculate_indicators_for_gui(self, df):                # 計算 GUI 需要的所有技術指標
        # Args:     df: DataFrame 包含 Open, High, Low, Close, Volume
        # Returns:  DataFrame: 加入 MA5, MA10, MA20, VOL_MA5, VOL_MA10, DIF, DEA, MACD
        df = df.copy()
        # 移動平均線
        df['MA5'] = df['Close'].rolling(window=5).mean()
        df['MA10'] = df['Close'].rolling(window=10).mean()
        df['MA20'] = df['Close'].rolling(window=20).mean()
        # 均量線
        df['VOL_MA5'] = df['Volume'].rolling(window=5).mean()
        df['VOL_MA10'] = df['Volume'].rolling(window=10).mean()
        # MACD 指標
        try:
            close = df['Close']
            ema_fast = close.ewm(span=12, adjust=False).mean()
            ema_slow = close.ewm(span=26, adjust=False).mean()
            dif = ema_fast - ema_slow
            dea = dif.ewm(span=9, adjust=False).mean()
            macd_hist = (dif - dea) * 2
            df['DIF'] = dif
            df['DEA'] = dea
            df['MACD'] = macd_hist
        except Exception as e:
            self.logger.warning(f"MACD 計算失敗: {e}")
            df['DIF'] = np.nan
            df['DEA'] = np.nan
            df['MACD'] = np.nan
        return df
    def _update_gui_enhanced_klines(self):                      # 更新 GUI 使用的增強版K線資料（含技術指標）
        # if len(self.enhanced_klines_buffer) < 5: return  # 至少要能算 MA5
        if len(self.enhanced_klines_buffer) == 0:  return
        # 轉為 DataFrame
        df = pd.DataFrame(self.enhanced_klines_buffer)
        df = df.set_index('Time')
        # 計算指標
        df = self._calculate_indicators_for_gui(df)
        # 轉回 dict 格式
        df_reset = df.reset_index()
        enhanced_klines = df_reset.to_dict('records')
        # === 時間戳 3：準備寫入 ===
        t1_before_write = time.time()
        # 更新到 global_state
        utils.global_state.gui_kline_enhanced = enhanced_klines
        #self.logger.debug(f"已更新 GUI 增強版K線，共 {len(enhanced_klines)} 筆")
    def _flush_kline(self, minute_end_time, ticks, prev_close): # 輸出K線到隊列並更新狀態
        # Args:     minute_end_time: 該分鐘的結束時間
        #           ticks: 該分鐘內的tick列表
        #           prev_close: 前一根K線收盤價
        # Returns:  新的 last_close_price
        minute_start_time = minute_end_time - datetime.timedelta(minutes=1)
        kline = self._generate_kline(minute_end_time, ticks, prev_close)
        if kline is None:
            time_str = minute_start_time.strftime('%H:%M:%S')
            utils.output_msg_log(
                f"⚠️ 無法生成K線 | 時間:{time_str} | 無tick且無前收盤價", 
                self.logger, logging.WARNING
            )
            return prev_close
        # 輸出到 T4 的隊列（原始格式）
        if utils.global_state.q_kline.full():
            time_str = minute_start_time.strftime('%H:%M:%S')
            utils.output_msg_log(f"⚠️ q_kline已滿，丟棄K線:{time_str}", self.logger, logging.WARNING )
        else:
            try:
                utils.global_state.q_kline.put(kline, timeout=0.5)
                # 將新K線加入增強版緩衝區
                self.enhanced_klines_buffer.append(kline)
                if len(self.enhanced_klines_buffer) > self.MAX_KLINE_BUFFER:
                    self.enhanced_klines_buffer = self.enhanced_klines_buffer[-self.MAX_KLINE_BUFFER:]
                # 更新 GUI 增強版K線
                self._update_gui_enhanced_klines()
                # 更新左面板顯示
                time_str = minute_start_time.strftime('%H:%M')
                msg0 = f"📊 {time_str}|開:{kline['Open']} 高:{kline['High']} 低:{kline['Low']} 收:{kline['Close']} 量:{kline['Volume']}"
                utils.output_msg_log(msg0, self.logger)
                utils.global_state.update_specific_field("T1_1mk", msg0)
                utils.global_state.update_specific_field("TOP_HIGH", f'高:{utils.global_state.g_latest_tick_pri_h}')
                utils.global_state.update_specific_field("TOP_LOW",  f'低:{utils.global_state.g_latest_tick_pri_l}')   
            except queue.Full:
                utils.output_msg_log( f"⚠️ q_kline放入超時", self.logger, logging.WARNING )
        self.last_kline = kline.copy()
        utils.global_state.g_total_volume = self.qty_total
        return kline['Close']
    def _process_minute_transition(self, dt0, last_close_price):# 處理分鐘切換：可能需要生成多根K線（處理跳空情況）
        # Args:     dt0: 當前tick的時間
        #           last_close_price: 上一根K線收盤價
        # Returns:  (new_last_close_price) 更新後的收盤價
        new_close = last_close_price
        while dt0 >= self.current_minute_end:
            # 輸出當前分鐘的K線
            new_close = self._flush_kline(self.current_minute_end, self.tick_buffer, new_close )
            self.tick_buffer.clear()
            utils.global_state.current_kline = None
            # 移動到下一分鐘
            self.current_minute_end += datetime.timedelta(minutes=1)
            if utils.global_state.flg_close:
                break
        return new_close
    # ========== GUI 更新 ==========
    def _update_gui_fields(self, dt0, pri0, qty0):              # 更新 GUI 顯示欄位
        # GUI更新（每2秒最多更新一次）
        if self.params.simu:
            update_interval = datetime.timedelta(seconds=0.5)   # 0.5
        else:
            update_interval = datetime.timedelta(seconds=1)     # 1
        now = datetime.datetime.now()
        if self.use_hist:                   # 回補模式只更新內部變數，不更新GUI
            if pri0 != self.last_pri: self.last_pri = pri0
            return
        if now - self.last_gui_update >= update_interval:
            self.last_gui_update  = now
            if pri0 != self.last_pri:       # 只在數值有變化時才更新
                pri_dif    = pri0 - self.prix
                change_pct = (pri_dif / self.prix * 100) if self.prix > 0 else 0
                color = "red" if pri_dif >= 0 else "green"
                arrow = '▲' if pri_dif >= 0 else '▼'
                strx = f"{arrow}{abs(pri_dif):.0f}({change_pct:+.2f}%)"
                utils.global_state.update_specific_field("TOP_PRICE", f'現價:{pri0}')           # 現價
                utils.global_state.update_specific_field("TOP_CHANGE", strx, {"color": color})  # 漲跌
                utils.global_state.update_specific_field("TOP_VOLUME",f'量:{self.qty_total}')   # 總量
                self.last_pri = pri0
    # ========== 錯誤處理 ==========
    def _handle_tick_error(self, tick0, error_msg):             # 處理 tick 錯誤
        utils.output_msg_log(f"⚠️ {error_msg}: {tick0}", self.logger, logging.WARNING)
        # 可考慮更新 GUI 狀態
        utils.global_state.update_specific_field("T1_mg1", f"數據錯誤", {"color": "orange"} )
    # ========== 主執行循環 ==========
    def run(self):                                              # 主執行循環
        # 設定資料來源
        self._setup_data_source()
        last_processed_time = self.t0.tm_0845
        self.last_heartbeat = time.time()
        while not utils.global_state.flg_close:
            # 檢查是否超過結束時間
            if utils.get_current_time(self.params) > self.t0.tm_t1_end:
                msg0 = f"⏰ T1 結束時間已到 ({self.t0.tm_t1_end.strftime('%H:%M')})，自動結束"
                utils.output_msg_log(msg0, self.logger)
                utils.global_state.update_specific_field("T1_mg1", msg0)
                break
            # 心跳
            if time.time() - self.last_heartbeat >= Const.HEARTBEAT_INTERVAL:
                msg0 = f"💓 T1運行中({utils.get_tstr(self.params)})..."
                self.logger.info(msg0)
                utils.global_state.update_specific_field("T1_mg1", msg0)
                self.last_heartbeat = time.time()
            try:
                # 取得下一筆 tick
                tick0 = self._get_next_tick()
            except StopIteration:
                # 資料源結束
                if self.use_hist:
                    # 歷史回補結束，切換到即時
                    self.logger.info("✅ 歷史資料回補完成，切換至即時行情")
                    self.use_hist = False
                    continue
                elif self.params.simu:
                    # 模擬盤結束
                    msg0 = "🏁 模擬數據播放完畢"
                    utils.global_state.update_specific_field("T1_1mk", msg0)
                    utils.output_msg_log(msg0, self.logger)
                    break
                else:
                    # 不應該發生的情況
                    break
            except queue.Empty:
                # 即時行情隊列空，檢查是否需要補全K線
                now = utils.global_state.g_latest_tick_dt0
                if now >= self.current_minute_end and self.last_close_price is not None:
                    self.last_close_price = self._process_minute_transition(now, self.last_close_price )
                continue
            except utils.DataError as e:
                self._handle_tick_error(tick0, str(e))
                time.sleep(0.1)
                continue
            except Exception as e:
                utils.global_state.update_specific_field("T1_mg1", f"錯誤: {str(e)[:20]}", {"color": "red", "blink": True} )
                utils.output_msg_log(f"❌ T1異常：{e}", self.logger, logging.ERROR)
                import traceback
                traceback.print_exc()
                utils.global_state.flg_close = True
                break
            # 驗證 tick 格式
            if not self._validate_tick(tick0):
                continue
            # 處理 tick
            self._process_tick(tick0, last_processed_time)
        # 收盤處理
        self._cleanup()
    def _validate_tick(self, tick0):                            # 驗證 tick 資料格式
        # Returns:  bool: 是否有效
        if not isinstance(tick0, (list, tuple)) or len(tick0) != 3:
            self._handle_tick_error(tick0, "tick 格式錯誤")
            return False
        dt0, pri0, qty0 = tick0
        if not isinstance(dt0, datetime.datetime):
            self._handle_tick_error(tick0, "tick 時間格式錯誤")
            return False
        if not isinstance(pri0, (int, float)) or pri0 <= 0:
            self._handle_tick_error(tick0, "tick 價格異常")
            return False
        if not isinstance(qty0, (int, float)) or qty0 < 0:
            self._handle_tick_error(tick0, "tick 數量異常")
            return False
        return True
    def _process_tick(self, tick0, last_processed_time):        # 處理單一 tick
        dt0, pri0, qty0 = tick0
        # 時間重複檢查
        if dt0 < last_processed_time:    return
        last_processed_time = dt0
        # ===== 加這裡 =====
        # 計算當前分鐘的未完成K線
        if len(self.tick_buffer) == 0:
            # 這是分鐘的第一個tick
            current_kline = {
                'Time': self.current_minute_end - datetime.timedelta(minutes=1),
                'Open': pri0,
                'High': pri0,
                'Low': pri0,
                'Close': pri0,
                'Volume': qty0
            }
        else:
            # 更新現有的
            all_prices = [t[1] for t in self.tick_buffer] + [pri0]
            current_kline = {
                'Time': self.current_minute_end - datetime.timedelta(minutes=1),
                'Open': self.tick_buffer[0][1],
                'High': max(all_prices),
                'Low': min(all_prices),
                'Close': pri0,
                'Volume': self.qty_minute + qty0
            }
        # 丟到 global_state
        utils.global_state.current_kline = current_kline
        # ===== 加完了 =====

        # 更新統計
        self.tick_count += 1
        self.qty_minute += qty0
        self.qty_total += qty0
        # 更新全局最新tick
        if  self.tick_count == 1 :
            self.prix = self.spfapi.get_prev_reference()
            utils.global_state.g_today_open   = pri0                    
            utils.global_state.update_specific_field("TOP_OPEN",f'開:{pri0}')          # 當日開盤價
            utils.global_state.update_specific_field("TOP_REF", f'昨:{self.prix}')     # 昨收參考價
            utils.global_state.update_specific_field("TOP_POS", f'持倉:{utils.global_state.g_position}') # 持倉 
        utils.global_state.g_latest_tick_dt0 = dt0
        utils.global_state.g_latest_tick_price = pri0
        if pri0 > utils.global_state.g_latest_tick_pri_h: 
            utils.global_state.g_latest_tick_pri_h = pri0 # 當日最高價
        if pri0 < utils.global_state.g_latest_tick_pri_l:
            utils.global_state.g_latest_tick_pri_l = pri0 # 當日最低價  
        # 檢查是否跨分鐘
        if dt0 >= self.current_minute_end:
            self.last_close_price = self._process_minute_transition(dt0, self.last_close_price )
            self.qty_minute = qty0                  # 重置分鐘成交量
        self.tick_buffer.append((dt0, pri0, qty0))  # 將tick加入當前分鐘緩衝區（一定要做）
        # 回補模式：只更新必要內部變數，不更新GUI
        if self.use_hist:   return
        self._update_gui_fields(dt0, pri0, qty0)    # 更新 GUI
    def _cleanup(self):                                         # 清理資源，輸出最後一根K線
        if self.tick_buffer:
            self._flush_kline(self.current_minute_end, self.tick_buffer, self.last_close_price )
        msg0 = (f"📌 T1線程結束({utils.get_tstr(self.params)}) "
                f"|總tick:{self.tick_count}|總成交量:{self.qty_total}|"
                f"q_kline:{len(self.enhanced_klines_buffer)}條")
        utils.global_state.update_specific_field("T1_mg1", msg0, {"color": "gray"})
        utils.output_msg_log(msg0, self.logger)
# ========== 保留的進入點函數（向後兼容） ==========
def T1_get_market_data(spfapi, global_params):                  # T1主函數的進入點（向後兼容） 此函數保留供外部呼叫，內部建立 T1MarketData 實例並執行
    t1 = T1MarketData(spfapi, global_params)
    t1.run()



