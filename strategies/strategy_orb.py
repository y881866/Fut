# 名稱:         strategy_orb.py  
# 功能:         ORB開盤區間突破策略
# 版本:         _02:20260217 (配合新架構)
# 版本:         _03:20260303 (自適應停損)
# 改進:         成本區用收盤判斷，獲利用低點判斷
# 夏普:         4.06 (2025-09-01~2026-02-28)
# -------------------------------------------------------------------------#
import datetime
import time
import Class_utils as utils
from Class_utils import BaseStrategy, StrategyConstants as Const
class ORBStrategy(BaseStrategy):                    # ORB開盤區間突破策略
    def __init__(self, context):
        super().__init__(context)
        self.name = "ORB"
        # 設定預設參數
        self._set_default_params()
        # OR 專屬狀態
        self.or_high = None
        self.or_low = None
        self.or_range = None
        self.or_volume_avg = None
        self.or_calculated = False
        self.or_valid = False
        self.or_klines = []
        self.cost_zone_multiplier = 1.0     # 預設值，可被設定檔覆蓋
        self.protection_bars = 5            # 前n根K線強制持有
        self.severe_loss_multiplier = 2.0   # 嚴重虧損倍數（2倍停損）
        # 第一階段 緩衝區相關參數
        self.buffer_ratio = 0.07       # 7%
        self.buffer_min = 5            # 最小5點
        self.buffer_max = 30           # 最大30點
        self.dynamic_buffer = 0        # 動態計算出的緩衝區
        # 第二階段 動態停損相關參數
        self.stop_ratio = 0.15          # 預設 OR Range 的 15% 作為停損
        self.stop_min = 30              # 最小停損 30點 (保護)
        self.stop_max = 80              # 最大停損 80點 (保護)
        self.dynamic_stop = 45          # 動態計算出的停損 (預設值)
        # 第三階段 動態觀察期參數
        self.ma_activation_base = 15     # 基礎觀察期
        self.ma_activation_min = 10      # 最小觀察期
        self.ma_activation_max = 25      # 最大觀察期
        self.dynamic_activation_bars = 15 # 動態計算出的觀察期
        # 第四階段 浮盈感知參數
        self.profit_stage = None
        self.logger.info(f"✅ ORBStrategy 初始化完成")
    def _set_default_params(self):                  # 設定預設參數
        self.or_start = "09:00"
        self.or_end = "09:30"
        self.or_period = 30
        self.or_min_range = 80              # 🔥 更新：最小範圍 80點
        self.or_max_range = 350             # 🔥 更新：最大範圍 350點
        self.trade_start = "09:30"
        self.trade_end = "12:00"
        self.force_exit = "13:00"
        self.fixed_stop = 45                # 保留但不再使用
        self.ma_activation_bars = 15        # 🔥 將被動態值覆蓋
        self.stage1_threshold = -20
        self.stage1_ma = 10
        self.stage1_offset = -10
        self.stage2_threshold = 22
        self.stage2_ma = 15
        self.stage2_offset = -15
        self.stage3_threshold = 35
        self.stage3_ma = 20
        self.stage3_offset = -20
        self.stage4_ma = 20
        self.stage4_offset = -55
        self.max_trades_per_day = 1
        self.slippage = 1
        self.volume_filter_enabled = False
        self.volume_multiplier = 1.2
    def _init_time_conversions(self):               # 初始化時間轉換
        self.or_start_t = datetime.datetime.strptime(self.or_start, "%H:%M").time()
        self.or_end_t = datetime.datetime.strptime(self.or_end, "%H:%M").time()
        self.trade_start_t = datetime.datetime.strptime(self.trade_start, "%H:%M").time()
        self.trade_end_t = datetime.datetime.strptime(self.trade_end, "%H:%M").time()
        self.force_exit_t = datetime.datetime.strptime(self.force_exit, "%H:%M").time()
    # ===== 抽象方法實作 =====
    def on_kline(self, kline, current_pos):         # 每根K線到來時處理 - 回傳信號
        kline_time = kline['Time'].time()
        # 記錄K線（永遠記錄，供OR計算用）
        self.history_klines.append(kline)
        current_idx = len(self.history_klines)
        # 收集OR區間（永遠計算，即使歷史K線也要算）
        if not self.or_calculated:
            self._collect_or_interval(kline)
            if not self.or_calculated:
                return None
        # ===== 新增：時間差檢查（實盤模式才需要） =====
        if not self.context.global_params.simu: # 實盤模式
            now = utils.global_state.g_latest_tick_dt0
            time_diff = (now - kline['Time']).total_seconds()
            # 如果時間差大於90秒（1.5分鐘），視為歷史K線，不產生交易訊號
            if time_diff > 90:
                # 但還是要檢查強制平倉（重要！）
                if current_pos != 0 and kline_time >= self.force_exit_t:
                    return {
                        "action": "close",
                        "price": kline['Close'],
                        "reason": "收盤清倉",
                        "timestamp": int(kline['Time'].timestamp() * 1000)
                    }
                return None  # 歷史K線，不交易
        # 強制平倉檢查（即時K線或模擬盤才執行）
        if current_pos != 0 and kline_time >= self.force_exit_t:
            return {
                "action": "close",
                "price": kline['Close'],
                "reason": "收盤清倉",
                "timestamp": int(kline['Time'].timestamp() * 1000)
            }
        # 主策略邏輯（只有即時K線才會執行到这里）
        if current_pos == 0 and self.trade_count_today < self.max_trades_per_day and self.or_valid:
            return self._check_entry(kline, kline_time, current_idx)
        elif current_pos != 0 and self.entry_price is not None:
            return self._manage_position(kline, current_pos, current_idx)
        return None
    def on_confirm_success(self, signal):           # 確認成功後的回呼 - 更新策略狀態
        if signal['action'] in ['open_long', 'open_short']:
            self.entry_price = signal['price']
            self.trailing_stop = signal.get('stop')
            self.entry_bar_index = signal.get('bar_index')  # 🔥 加上這行！
            self.stop_type = 'fixed_stop'
            self.trade_count_today += 1  # ✅ 開倉成功才計數
            # entry_bar_index 需要在呼叫時傳入，或在 signal 中加入
        elif signal['action'] == 'close':
            self._clear_entry_state()
    def _clear_entry_state(self):                   # 清空進場狀態
        self.entry_price = None
        self.entry_bar_index = None
        self.trailing_stop = None
        self.stop_type = None
    def _get_latest_price(self):                    # 取得最新價格（用於重試）
        if self.history_klines:
            return self.history_klines[-1]['Close']
        return 0 
    def get_params(self):                           # 回傳所有參數
        return {
            'or_start': self.or_start,
            'or_end': self.or_end,
            'or_period': self.or_period,
            'or_min_range': self.or_min_range,
            'or_max_range': self.or_max_range,
            'trade_start': self.trade_start,
            'trade_end': self.trade_end,
            'force_exit': self.force_exit,
            'fixed_stop': self.fixed_stop,
            'ma_activation_bars': self.ma_activation_bars,
            'stage1_threshold': self.stage1_threshold,
            'stage1_ma': self.stage1_ma,
            'stage1_offset': self.stage1_offset,
            'stage2_threshold': self.stage2_threshold,
            'stage2_ma': self.stage2_ma,
            'stage2_offset': self.stage2_offset,
            'stage3_threshold': self.stage3_threshold,
            'stage3_ma': self.stage3_ma,
            'stage3_offset': self.stage3_offset,
            'stage4_ma': self.stage4_ma,
            'stage4_offset': self.stage4_offset,
            'max_trades_per_day': self.max_trades_per_day,
            'slippage': self.slippage,
        }
    def set_params(self, params_dict):              # 設定參數
        for key, value in params_dict.items():
            if hasattr(self, key):
                setattr(self, key, value)
        # 特別處理 profit_stage
        if 'profit_stage' in params_dict:
            self.profit_stage = params_dict['profit_stage']
        if 'cost_zone_multiplier' in params_dict:
            self.cost_zone_multiplier = params_dict['cost_zone_multiplier']
        self._init_time_conversions()
    def reset(self):                                # 重置策略狀態
        super().reset()
        self.or_high = None
        self.or_low = None
        self.or_range = None
        self.or_volume_avg = None
        self.or_calculated = False
        self.or_valid = False
        self.or_klines = []
    # ===== 策略內部方法 =====
    def _collect_or_interval(self, kline):          # 收集OR區間K線
        kline_time = kline['Time'].time()
        if self.or_start_t < kline_time <= self.or_end_t and len(self.or_klines) < self.or_period:
            self.or_klines.append(kline)
            self.update_or_status(f"📊 OR收集 {len(self.or_klines)}/{self.or_period}")
        if kline_time > self.or_end_t and len(self.or_klines) >= self.or_period:
            self._calculate_or()
    def _calculate_or(self):                        # 計算OR區間
        self.or_high = max(k['High'] for k in self.or_klines)
        self.or_low = min(k['Low'] for k in self.or_klines)
        self.or_range = self.or_high - self.or_low
        self.or_volume_avg = sum(k['Volume'] for k in self.or_klines) / len(self.or_klines)
        if self.or_min_range <= self.or_range <= self.or_max_range:
            self.or_valid = True
            utils.global_state.or_queue.put({'valid': True, 'high': self.or_high, 'low': self.or_low, 'timestamp': time.time()})
            msg0=f"✅ OR有效 | R:{self.or_range} H:{self.or_high} L:{self.or_low} "
        else:
            self.or_valid = False
            self.trading_enabled = False            # 停止策略運行
            msg0=f"⚠️ OR無效 [{self.or_min_range},{self.or_max_range}] | R:{self.or_range} H:{self.or_high} L:{self.or_low}"
            utils.global_state.or_queue.put({'valid': False, 'high': self.or_high, 'low': self.or_low, 'timestamp': time.time()})
        self.logger.info(msg0)
        self.update_or_status(msg0)
        # 計算動態緩衝區
        self.dynamic_buffer = int(self.or_range * self.buffer_ratio)
        self.dynamic_buffer = max(self.dynamic_buffer, self.buffer_min)
        self.dynamic_buffer = min(self.dynamic_buffer, self.buffer_max)
        self.logger.info(f"📊 動態緩衝區: {self.dynamic_buffer}點 (OR: {self.or_range}點 * {self.buffer_ratio*100}%)")
        # 計算動態停損
        self.dynamic_stop = int(self.or_range * self.stop_ratio)
        self.dynamic_stop = max(self.dynamic_stop, self.stop_min)
        self.dynamic_stop = min(self.dynamic_stop, self.stop_max)
        self.logger.info(f"🛑 動態停損: {self.dynamic_stop}點 (OR: {self.or_range}點 * {self.stop_ratio*100}%)")
        # 計算動態觀察期             # 公式：基礎15根 * (OR/平均OR) 的調整因子，但限制在範圍內
        avg_or = 187              # 從歷史數據得出的平均OR (2025/01/01~2026/02/25)
        avg_or = 154              # 從歷史數據得出的平均OR (2025/09/01~2026/02/28)
        adjustment = self.or_range / avg_or
        self.dynamic_activation_bars = int(self.ma_activation_base * adjustment)
        self.dynamic_activation_bars = max(self.dynamic_activation_bars, self.ma_activation_min)
        self.dynamic_activation_bars = min(self.dynamic_activation_bars, self.ma_activation_max)
        self.ma_activation_bars = self.dynamic_activation_bars              # 🔥 重要：覆寫原來的 ma_activation_bars
        self.or_calculated = True
    def _check_entry(self, kline, kline_time, current_idx):                 # 檢查進場信號
        if len(self.history_klines) < 2:
            return None
        prev_kline = self.history_klines[-2]
        signal_type = self._detect_breakout(prev_kline, kline_time)  
        if signal_type == 'none':
            return None 
        if signal_type == 'long':
            price = kline['Open'] + self.slippage
            stop = price - self.dynamic_stop         # 🔥 修改：使用動態停損
            reason = f"OR突破做多(停損:{self.dynamic_stop}點)"
            action = "open_long"
        else:
            price = kline['Open'] - self.slippage
            stop = price + self.dynamic_stop         # 🔥 修改：使用動態停損
            reason = f"OR突破做空(停損:{self.dynamic_stop}點)"
            action = "open_short"
        return {
            "action": action,
            "price": round(price, 1),
            "reason": reason,
            "timestamp": int(kline['Time'].timestamp() * 1000),
            "stop": round(stop, 1),
            "bar_index": current_idx  # 傳入 bar_index 供後續使用
        }
    def _detect_breakout(self, prev_kline, current_time):                   # 檢測突破
        if current_time < self.trade_start_t or current_time > self.trade_end_t:
            return 'none'
        if not self.or_valid:
            return 'none'    
        prev_close = prev_kline['Close']      
    
        if self.volume_filter_enabled and self.or_volume_avg > 0:
            if prev_kline['Volume'] < self.or_volume_avg * self.volume_multiplier:
                return 'none' 
        # 🔥 修改：使用動態緩衝區
        if prev_close > self.or_high + self.dynamic_buffer:
            return 'long'
        elif prev_close < self.or_low - self.dynamic_buffer:
            return 'short'
        return 'none'
    def _manage_position(self, kline, current_pos, current_idx):            # 管理持倉 - 回傳平倉信號
        bars_held = current_idx - self.entry_bar_index if self.entry_bar_index else 0
        current_close = kline['Close']
        # 計算當前獲利
        if current_pos == 1:
            current_profit = current_close - self.entry_price
        else:
            current_profit = self.entry_price - current_close
        # 更新最高獲利（用於其他計算，但不用於觸發判斷）
        if self.max_profit is None:
            self.max_profit = current_profit
        else:
            self.max_profit = max(self.max_profit, current_profit)

        # ===== 🔥 1分K保護期：前n分鐘強制持有 =====
        if bars_held <= self.protection_bars:  # 前n根1分K 
            # 例外情況：嚴重虧損才允許出場（2倍停損）
            severe_loss = self.dynamic_stop * self.severe_loss_multiplier 
            if current_pos == 1:
                if current_profit < -severe_loss:
                    self.logger.warning(f"⚠️ 保護期嚴重虧損 {current_profit}點，強制出場")
                    return {
                        "action": "close",
                        "price": current_close,
                        "reason": "保護期嚴重虧損",
                        "timestamp": int(kline['Time'].timestamp() * 1000)
                    }
            elif current_pos == -1:
                if current_profit < -severe_loss:
                    self.logger.warning(f"⚠️ 保護期嚴重虧損 {current_profit}點，強制出場")
                    return {
                        "action": "close",
                        "price": current_close,
                        "reason": "保護期嚴重虧損",
                        "timestamp": int(kline['Time'].timestamp() * 1000)
                    }
            # 正常情況：保護期內不允許出場
            return None


        # 計算新停損
        new_stop, new_type = self._calc_adaptive_stop(current_close, bars_held, current_pos)
        # 更新停損
        if current_pos == 1:
            if self.trailing_stop is None or new_stop > self.trailing_stop:
                self.trailing_stop = new_stop
                self.stop_type = new_type
        else:
            if self.trailing_stop is None or new_stop < self.trailing_stop:
                self.trailing_stop = new_stop
                self.stop_type = new_type
        # ===== 🔥 自適應停損觸發判斷（修正版：改用 current_profit）=====
        exit_price = None
        exit_reason = None
        # 成本區閾值（可從設定檔讀取）
        cost_zone_threshold = getattr(self, 'cost_zone_multiplier', 1.0) * self.dynamic_stop
        if current_pos == 1 and self.trailing_stop:
            if current_profit < cost_zone_threshold:  # 🔥 改用 current_profit
                # 🟢 還在成本區：用收盤判斷，避免被洗
                if kline['Close'] <= self.trailing_stop:
                    exit_price = round(self.trailing_stop - self.slippage, 1)
                    exit_reason = f"{self.stop_type}_close_cost"
                    self.logger.debug(f"💰 成本區收盤觸發: Close={kline['Close']} <= Stop={self.trailing_stop}")
            else:
                # 🔴 已有獲利：用低點判斷，保護獲利
                if kline['Low'] <= self.trailing_stop:
                    exit_price = round(self.trailing_stop - self.slippage, 1)
                    exit_reason = f"{self.stop_type}_low_profit"
                    self.logger.debug(f"💰 獲利區低點觸發: Low={kline['Low']} <= Stop={self.trailing_stop}")
        elif current_pos == -1 and self.trailing_stop:
            if current_profit < cost_zone_threshold:  # 🔥 改用 current_profit
                # 🟢 還在成本區：用收盤判斷
                if kline['Close'] >= self.trailing_stop:
                    exit_price = round(self.trailing_stop + self.slippage, 1)
                    exit_reason = f"{self.stop_type}_close_cost"
            else:
                # 🔴 已有獲利：用高點判斷
                if kline['High'] >= self.trailing_stop:
                    exit_price = round(self.trailing_stop + self.slippage, 1)
                    exit_reason = f"{self.stop_type}_high_profit"
        if exit_price:
            # 計算損益
            if current_pos == 1:
                pnl = exit_price - self.entry_price
            else:
                pnl = self.entry_price - exit_price
            reason = "止盈" if pnl > 0 else "止損"
            return {
                "action": "close",
                "price": exit_price,
                "reason": reason,
                "timestamp": int(kline['Time'].timestamp() * 1000)
            }
        return None
    def _calc_adaptive_stop(self, current_price, bars_held, position_side): # 計算自適應停損
        if bars_held < self.ma_activation_bars:
            if position_side == 1:
            # 🔥 修改：使用動態停損
                return round(self.entry_price - self.dynamic_stop , 1), 'fixed_stop'
            else:
                return round(self.entry_price + self.dynamic_stop , 1), 'fixed_stop'

        # 🔥 第四階段：浮盈感知（如果有設定）
        if hasattr(self, 'profit_stage') and self.profit_stage:
            return self._calc_profit_aware_stop(current_price, bars_held, position_side)
        # 原有的三階段邏輯（向後兼容）       
        if self.max_profit < self.stage1_threshold:
            period, offset = self.stage1_ma, self.stage1_offset
        elif self.max_profit < self.stage2_threshold:
            period, offset = self.stage2_ma, self.stage2_offset
        elif self.max_profit < self.stage3_threshold:
            period, offset = self.stage3_ma, self.stage3_offset
        else:
            period, offset = self.stage4_ma, self.stage4_offset
        if len(self.history_klines) < period:
            if position_side == 1:
            # 🔥 修改：使用動態停損
                return round(self.entry_price - self.dynamic_stop, 1), 'fixed_stop'
            else:
                return round(self.entry_price + self.dynamic_stop, 1), 'fixed_stop'
        closes = [k['Close'] for k in self.history_klines[-period:]]
        ma = sum(closes) / period
        if position_side == 1:
            stop_price = ma + offset
        else:
            stop_price = ma - offset
        return round(stop_price, 1), f'ma{period}'
    def _calc_profit_aware_stop(self, current_price, bars_held, position_side):     # 第四階段：浮盈感知停損
        profit_stage = self.profit_stage
        # 從 profit_stage 取得參數
        stage1_threshold_mult = profit_stage.get('stage1_threshold_mult', -1.0)
        stage2_threshold_mult = profit_stage.get('stage2_threshold_mult', 0.8)
        stage3_threshold_mult = profit_stage.get('stage3_threshold_mult', 1.5)
        # 動態閾值（基於 dynamic_stop）
        dyn_stage1 = stage1_threshold_mult * self.dynamic_stop
        dyn_stage2 = stage2_threshold_mult * self.dynamic_stop
        dyn_stage3 = stage3_threshold_mult * self.dynamic_stop
        # 動態MA週期
        ma_base_divisor = profit_stage.get('ma_base_divisor', 12)
        ma_min = profit_stage.get('ma_min', 8)
        ma_max = profit_stage.get('ma_max', 25)
        base_ma = max(ma_min, min(ma_max, int(self.or_range / ma_base_divisor)))
        # 動態偏移量倍數
        stage1_offset_mult = profit_stage.get('stage1_offset_mult', -0.3)
        stage2_offset_mult = profit_stage.get('stage2_offset_mult', -0.5)
        stage3_offset_mult = profit_stage.get('stage3_offset_mult', -0.8)
        stage4_offset_mult = profit_stage.get('stage4_offset_mult', -1.5)
        # 根據浮盈決定使用哪個階段
        if self.max_profit < dyn_stage1:
            period = max(5, base_ma - 3)
            offset = stage1_offset_mult * self.dynamic_stop
            stage_name = 'stage1'
        elif self.max_profit < dyn_stage2:
            period = base_ma
            offset = stage2_offset_mult * self.dynamic_stop
            stage_name = 'stage2'
        elif self.max_profit < dyn_stage3:
            period = min(ma_max, base_ma + 3)
            offset = stage3_offset_mult * self.dynamic_stop
            stage_name = 'stage3'
        else:
            period = min(ma_max, base_ma + 3)
            offset = stage4_offset_mult * self.dynamic_stop
            stage_name = 'stage4'
        # 計算MA
        if len(self.history_klines) < period:
            if position_side == 1:
                return round(self.entry_price - self.dynamic_stop, 1), 'fixed_stop'
            else:
                return round(self.entry_price + self.dynamic_stop, 1), 'fixed_stop'
        
        closes = [k['Close'] for k in self.history_klines[-period:]]
        ma = sum(closes) / period
        if position_side == 1:
            stop_price = ma + offset
        else:
            stop_price = ma - offset
        return round(stop_price, 1), f'profit_{stage_name}'
    def calc_pnl_ntd(self, pnl_points, trade_count, avg_price=0):           # 計算損益（新台幣）
        gross_pnl = pnl_points * 50             
        commission_total = 16 * 2 * trade_count
        tax_total = (avg_price * 50 * 0.00002 * 2 * trade_count) if avg_price > 0 else 0
        return gross_pnl - commission_total - tax_total 
    