# 名稱:         T4_strategy_orb_v3.py T4策略模块（ORB + 自適應停損 實盤版 v3）
# 功能:         實現ORB開盤區間突破策略，搭配自適應MA動態移動停損
# 版本:         _01:2026/01/22 (基於orb_strategy_v3.py移植，整合自適應停損邏輯)
# 版本:         _02:2026/02/05 (配合 T2 v2.0 新信號格式)
# 版本:         _03:2026/02/09 (誤刪後 補回)
# 策略邏輯:
#   1. 開盤區間(OR): 09:00-09:29 計算30分鐘內的最高價/最低價
#   2. 進場條件: 09:30-12:00 期間，前一根K線收盤價突破OR高點做多/突破OR低點做空
#   3. 出場條件: 自適應MA停損 或 13:00強制平倉
#   4. 當日最大交易次數可配置
# 自適應停損邏輯:
#   - 前15根K棒: 固定停損 55點
#   - 虧損 > 5點: MA10 + offset(-5)
#   - 獲利 < 15點: MA15 + offset(-12)
#   - 獲利 < 30點: MA20 + offset(-15)
#   - 獲利 >= 30點: MA20 + offset(-18) 
# --------------------------------------------------------------------------#
# 新信號格式（配合 T2 v2.0）:
# {
#     "action": "open_long" / "open_short" / "close",
#     "price": 14230,
#     "reason": "OR突破做多" / "止盈" / "止損" / "收盤清倉",
#     "timestamp": 1707123456000
# }
# --------------------------------------------------------------------------#
import logging
import time
import queue
import datetime
import numpy as np
import pandas as pd
import Class_utils as utils
# --------------------------------------------------------------------------#
import os
import yaml
# --------------------------------------------------------------------------#
# ORB策略參數類 - 從 config.yaml 讀取
class ORBParams:
    def __init__(self,logger=None):         # 初始化策略參數
        # ========== 預設值 ==========
        if logger is None : logger = logging.getLogger(__name__)
        self.logger = logger
        # OR 設定
        self.or_start_time = "09:00"
        self.or_end_time = "09:29"
        self.or_period = 30
        self.or_min_range = 35
        self.or_max_range = 130
        # 交易時段
        self.trade_start = "09:31"
        self.trade_end = "13:00"
        self.force_exit_time = "13:00"
        # 停損設定
        self.fixed_stop = 55
        self.ma_activation_bars = 15
        # 自適應停損階段
        self.stage1_threshold = -5
        self.stage1_ma = 10
        self.stage1_offset = -5
        self.stage2_threshold = 15
        self.stage2_ma = 15
        self.stage2_offset = -12
        self.stage3_threshold = 30
        self.stage3_ma = 20
        self.stage3_offset = -15
        self.stage4_ma = 20
        self.stage4_offset = -18
        # 交易限制
        self.max_trades_per_day = 1
        self.slippage = 2
        # 篩選條件
        self.volume_filter_enabled = False
        self.volume_multiplier = 1.2
        self.or_avg_volume_min = 100
        self.volatility_filter_enabled = False
        # 載入 config.yaml 
        self._load_from_yaml()

    def _print_params(self):                # 輸出當前參數設定
        lines = [
            "=" * 60,
            "ORB 策略參數 (v3)",
            "=" * 60,
            f"  OR 時間: {self.or_start_time} ~ {self.or_end_time}",
            f"  OR 範圍: {self.or_min_range} ~ {self.or_max_range} 點",
            f"  交易時段: {self.trade_start} ~ {self.trade_end}",
            f"  強制平倉: {self.force_exit_time}",
            f"  固定停損: {self.fixed_stop} 點",
            f"  MA啟動: {self.ma_activation_bars} 根後",
            "  自適應停損:",
            f"    Stage1: 虧損>{-self.stage1_threshold}點 → MA{self.stage1_ma} + {self.stage1_offset}",
            f"    Stage2: 獲利<{self.stage2_threshold}點 → MA{self.stage2_ma} + {self.stage2_offset}",
            f"    Stage3: 獲利<{self.stage3_threshold}點 → MA{self.stage3_ma} + {self.stage3_offset}",
            f"    Stage4: 獲利>={self.stage3_threshold}點 → MA{self.stage4_ma} + {self.stage4_offset}",
            f"  每日交易: {self.max_trades_per_day} 次",
            f"  滑點: {self.slippage} 點",
            f"  成交量篩選: {'啟用' if self.volume_filter_enabled else '停用'}",
            f"  波動率篩選: {'啟用' if self.volatility_filter_enabled else '停用'}",
            "=" * 60,
        ]
        for line in lines:
            utils.output_msg_log(line, self.logger)

    def _load_from_yaml(self):              # 從 YAML 檔案載入參數
        config_path = os.path.join(os.path.dirname(__file__), 'config.yaml')
        msg0 = ""
        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                config = yaml.safe_load(f)
            if not config or 'strategy' not in config:
                return
            strategy = config['strategy']
            # ===== OR 設定 =====
            if 'or_start'     in strategy: self.or_start_time = strategy['or_start']                        
            if 'or_end'       in strategy: self.or_end_time = strategy['or_end']
            if 'or_min_range' in strategy: self.or_min_range = strategy['or_min_range']
            if 'or_max_range' in strategy: self.or_max_range = strategy['or_max_range']
            
            # 交易時段
            if 'trade_start' in strategy: self.trade_start = strategy['trade_start']
            if 'trade_end'   in strategy: self.trade_end = strategy['trade_end']
            if 'force_exit'  in strategy: self.force_exit_time = strategy['force_exit']
            
            # 停損設定
            if 'fixed_stop'         in strategy: self.fixed_stop = strategy['fixed_stop']
            if 'ma_activation_bars' in strategy: self.ma_activation_bars = strategy['ma_activation_bars']
            
            # 自適應停損
            if 'adaptive_stop' in strategy:
                adaptive = strategy['adaptive_stop']
                if 'stage1_threshold' in adaptive: self.stage1_threshold = adaptive['stage1_threshold']
                if 'stage1_ma'        in adaptive: self.stage1_ma = adaptive['stage1_ma']
                if 'stage1_offset'    in adaptive: self.stage1_offset = adaptive['stage1_offset']
                if 'stage2_threshold' in adaptive: self.stage2_threshold = adaptive['stage2_threshold']
                if 'stage2_ma'        in adaptive: self.stage2_ma = adaptive['stage2_ma']
                if 'stage2_offset'    in adaptive: self.stage2_offset = adaptive['stage2_offset']
                if 'stage3_threshold' in adaptive: self.stage3_threshold = adaptive['stage3_threshold']
                if 'stage3_ma'        in adaptive: self.stage3_ma = adaptive['stage3_ma']
                if 'stage3_offset'    in adaptive: self.stage3_offset = adaptive['stage3_offset']
                if 'stage4_ma'        in adaptive: self.stage4_ma = adaptive['stage4_ma']
                if 'stage4_offset'    in adaptive: self.stage4_offset = adaptive['stage4_offset']
            
            # 交易限制
            if 'max_trades_per_day'   in strategy: self.max_trades_per_day = strategy['max_trades_per_day']
            
            # 篩選條件
            if 'volume_filter_enabled'     in strategy: self.volume_filter_enabled = strategy['volume_filter_enabled']
            if 'volume_breakout_ratio'     in strategy: self.volume_multiplier = strategy['volume_breakout_ratio']
            if 'or_avg_volume_min'         in strategy: self.or_avg_volume_min = strategy['or_avg_volume_min']
            if 'volatility_filter_enabled' in strategy: self.volatility_filter_enabled = strategy['volatility_filter_enabled']
            
            # 交易成本
            if 'costs' in config:
                costs = config['costs']
                if 'commission' in costs: self.commission = costs['commission']
                if 'tax_rate'   in costs: self.tax_rate = costs['tax_rate']
                if 'slippage'   in costs: self.slippage = costs['slippage']

            # 合約規格
            if 'contract' in config:
                contract = config['contract']
                if 'multiplier' in contract: self.multiplier = contract['multiplier']
                if 'margin'     in contract: self.margin = contract['margin']
            
            msg0 = "已從 config.yaml 載入策略參數"
        except FileNotFoundError:
            msg0 = "找不到 config.yaml，使用預設參數"
        except yaml.YAMLError as e:
            msg0 = f"YAML 解析錯誤: {e}"
        except Exception as e:
            msg0 = f"載入配置失敗: {e}"
        finally:
            utils.global_state.update_specific_field("T4_msg2", msg0)

    def calc_trade_cost(self, price, qty=1):
        """
        計算單次交易成本（雙邊）
        price: 成交價格
        qty: 手數
        回傳: 總成本（NTD）
        """
        # 手續費（雙邊）
        commission_total = self.commission * 2 * qty
        # 交易稅（雙邊）
        contract_value = price * self.multiplier * qty
        tax_total = contract_value * self.tax_rate * 2
        return commission_total + tax_total
    
    def calc_pnl_ntd(self, pnl_points, trade_count, avg_price=0):
        """
        計算損益（NTD）
        pnl_points: 總損益點數
        trade_count: 交易筆數
        avg_price: 平均成交價（用於計算交易稅，0則忽略交易稅）
        回傳: 淨損益（NTD）
        """
        # 點數損益
        gross_pnl = pnl_points * self.multiplier
        # 手續費（每筆交易雙邊）
        commission_total = self.commission * 2 * trade_count
        # 交易稅
        if avg_price > 0:
            contract_value = avg_price * self.multiplier
            tax_total = contract_value * self.tax_rate * 2 * trade_count
        else:
            tax_total = 0
        return gross_pnl - commission_total - tax_total

    def _print_params(self):
        lines = [
            "=" * 60,
            "ORB 策略參數 (v3)",
            "=" * 60,
            f"  OR 時間: {self.or_start_time} ~ {self.or_end_time}",
            f"  OR 範圍: {self.or_min_range} ~ {self.or_max_range} 點",
            f"  交易時段: {self.trade_start} ~ {self.trade_end}",
            f"  強制平倉: {self.force_exit_time}",
            f"  固定停損: {self.fixed_stop} 點",
            f"  MA啟動: {self.ma_activation_bars} 根後",
            "  自適應停損:",
            f"    Stage1: 虧損>{-self.stage1_threshold}點 → MA{self.stage1_ma}+{self.stage1_offset}",
            f"    Stage2: 獲利<{self.stage2_threshold}點 → MA{self.stage2_ma}+{self.stage2_offset}",
            f"    Stage3: 獲利<{self.stage3_threshold}點 → MA{self.stage3_ma}+{self.stage3_offset}",
            f"    Stage4: 獲利>={self.stage3_threshold}點 → MA{self.stage4_ma}+{self.stage4_offset}",
            f"  每日交易: {self.max_trades_per_day} 次",
            f"  滑點: {self.slippage} 點",
            "=" * 60,
        ]
        for line in lines:
            utils.output_msg_log(line, self.logger)

# ==========================================================================#
# T4 主策略函數
# ==========================================================================#
def T4_strategy_orb(global_params, gui): # T4主策略函數 - ORB開盤區間突破 + 自適應MA停損（v3）
    logger = logging.getLogger('T4_PROC')
    orb = ORBParams(logger)
    # ===== 狀態變量 =====
    # OR區間相關
    or_high = None
    or_low = None
    or_range = None
    or_volume_avg = None
    or_calculated = False
    or_valid = False
    or_klines = []
    
    # 進場相關（不再維護 position！改為讀取 g_position）
    entry_price = None       # 進場價格
    entry_bar_index = None   # 進場時的K棒索引
    trailing_stop = None     # 當前移動止損價
    stop_type = None         # 停損類型
    max_profit = None        # 新增：記錄持倉期間最高獲利
    
    # K線歷史
    history_klines = []
    
    # 統計相關
    trade_count_today = 0
    daily_pnl_points = 0
    trade_history = []
    total_entry_price = 0  # 用於計算平均進場價
    # ===== 時間轉換 =====
    or_start = datetime.datetime.strptime(orb.or_start_time, "%H:%M").time()
    or_end = datetime.datetime.strptime(orb.or_end_time, "%H:%M").time()
    trade_start = datetime.datetime.strptime(orb.trade_start, "%H:%M").time()
    trade_end = datetime.datetime.strptime(orb.trade_end, "%H:%M").time()
    force_exit = datetime.datetime.strptime(orb.force_exit_time, "%H:%M").time()
    
    # ===== GUI初始化 =====
    msg0 = f"T4 運行中|ORB策略|OR:{orb.or_start_time}~{orb.or_end_time}|交易:{orb.trade_start}~{orb.trade_end}"
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T4_msg1", msg0)
    utils.global_state.update_specific_field("T4_msg2", f"OR:{orb.or_start_time}~{orb.or_end_time} | 交易:{orb.trade_start}~{orb.trade_end}")
    
    # ==========================================================================#
    # 內部輔助函數
    # ==========================================================================#
    def get_position():     # 從 global_state 讀取持倉（唯一真相來源）
            return utils.global_state.g_position
    
    def get_position_str(): # "取得持倉字串表示
        pos = get_position()
        return {1: "多單", -1: "空單", 0: "空倉"}.get(pos, "未知")
    
    def get_latest_price():
        """取得最新價格"""
        if history_klines:
            return history_klines[-1]['c']
        return 0
    
    def send_line_notification(message):
        """
        發送 LINE 通知（預留接口）
        TODO: 實作 LINE Notify 或 LINE Bot
        """
        # 預留接口，目前只記錄日誌
        utils.output_msg_log(f"[LINE預留] {message}", logger, logging.WARNING)
        # 未來實作範例：
        # import requests
        # LINE_TOKEN = "your_token"
        # requests.post(
        #     "https://notify-api.line.me/api/notify",
        #     headers={"Authorization": f"Bearer {LINE_TOKEN}"},
        #     data={"message": message}
        # )
    
    def trigger_emergency(reason):
        """
        觸發緊急標記，停止所有交易
        """
        utils.global_state.emergency_flag = True
        msg = f"緊急標記啟動 | {reason} | 請人工介入！"
        utils.output_msg_log(msg, logger, logging.CRITICAL)
        utils.global_state.update_specific_field("T4_msg1", msg, {"color": "red"})
        utils.global_state.update_specific_field("T4_msg4", "交易已停止，等待人工處理", {"color": "red"})
        
        # 發送通知（預留）
        send_line_notification(f"[緊急] {msg}")
    
    def wait_for_position_confirm(expected_pos, timeout_sec, action_desc):
        """
        等待持倉狀態變化確認
        expected_pos: 預期的持倉 (1=多, -1=空, 0=平)
        timeout_sec: 超時秒數
        action_desc: 動作描述（用於日誌）
        回傳: True=確認成功, False=超時
        """
        start_time = time.time()
        check_interval = 0.5  # 每 0.5 秒檢查一次
        
        utils.output_msg_log(f"等待{action_desc}確認 | 預期持倉:{expected_pos} | 超時:{timeout_sec}秒", logger)
        
        while time.time() - start_time < timeout_sec:
            current_pos = get_position()
            if current_pos == expected_pos:
                elapsed = time.time() - start_time
                utils.output_msg_log(f"{action_desc}確認成功 | 耗時:{elapsed:.1f}秒", logger)
                return True
            time.sleep(check_interval)
        
        elapsed = time.time() - start_time
        utils.output_msg_log(f"{action_desc}確認超時 | 耗時:{elapsed:.1f}秒 | 當前持倉:{get_position()}", logger, logging.WARNING)
        return False
    
    def send_signal(action, price, reason): #  發送交易信號到T2 
        signal = {
            "action": action,
            "price": price,
            "reason": reason,
            "timestamp": int(time.time() * 1000)
        }
        try:
            utils.global_state.q_t4_to_t2.put(signal, block=True, timeout=3)
            utils.output_msg_log(f"信號發送 T4→T2 | {action} @ {price} | {reason}", logger)
            return True
        except queue.Full:
            utils.output_msg_log(f"信號發送失敗(隊列滿) | {action}", logger, logging.ERROR)
            return False
    
    def execute_open(action, price, reason):    # 執行開倉（含等待確認）
        # 回傳: True=開倉成功, False=開倉失敗或超時
        expected_pos = 1 if action == "open_long" else -1
        if not send_signal(action, price, reason): return False
        # 等待持倉確認
        if wait_for_position_confirm(expected_pos, OPEN_CONFIRM_TIMEOUT, "開倉"):
            #utils.global_state.update_specific_field("T4_msg4", f"開倉成功 | {get_position_str()} @ {price}", {"color": "green"})
            return True
        else:
            # 開倉超時：記錄警告，不觸發緊急，下根K線重新判斷
            utils.output_msg_log(f"開倉確認超時，將在下根K線重新判斷", logger, logging.WARNING)
            utils.global_state.update_specific_field("T4_msg0", "開倉確認超時", {"color": "orange"})
            return False
    
    def execute_close(price, reason):
        """
        執行平倉（含等待確認 + 重試機制）
        回傳: True=平倉成功, False=平倉失敗（已觸發緊急標記）
        """
        nonlocal entry_price, entry_bar_index, trailing_stop, stop_type
        
        for retry in range(CLOSE_RETRY_MAX + 1):
            retry_desc = "" if retry == 0 else f"(重試{retry}/{CLOSE_RETRY_MAX})"
            
            if not send_signal("close", price, f"{reason}{retry_desc}"):
                continue
            
            # 等待持倉確認
            if wait_for_position_confirm(0, CLOSE_CONFIRM_TIMEOUT, f"平倉{retry_desc}"):
                #utils.global_state.update_specific_field("T4_msg4", f"平倉成功 | @ {price}", {"color": "green"})
                # 清空進場狀態
                entry_price = None
                entry_bar_index = None
                trailing_stop = None
                stop_type = None
                return True
            
            # 超時，準備重試
            if retry < CLOSE_RETRY_MAX:
                # 使用最新價格重試
                price = get_latest_price()
                utils.output_msg_log(f"平倉確認超時，準備重試 | 新價格:{price}", logger, logging.WARNING)
                time.sleep(1)  # 等待 1 秒再重試
        
        # 所有重試都失敗，觸發緊急標記
        trigger_emergency(f"平倉確認失敗(重試{CLOSE_RETRY_MAX}次) | 最後嘗試價格:{price}")
        return False
    
    def calc_ma(klines, period):
        """計算簡單移動平均線"""
        if len(klines) < period:
            return None
        close_prices = [k['c'] for k in klines[-period:]]
        return sum(close_prices) / period

    def calculate_adaptive_stop(entry_px, current_price, position_side, bars_held, klines, profit_for_stage=None):
        """
        計算自適應停損價格
        profit_for_stage: 用於決定階段的獲利值（應傳入最高獲利）
        """
        # 計算當前獲利（用於 MA 計算基準）
        if position_side == 1:
            current_profit = current_price - entry_px
        else:
            current_profit = entry_px - current_price
        
        # 決定階段用的獲利（使用最高獲利，避免回吐時收緊）
        if profit_for_stage is None:
            profit_for_stage = current_profit
        
        # 前 N 根 K 棒：固定停損
        if bars_held < orb.ma_activation_bars:
            if position_side == 1:
                stop_price = entry_px - orb.fixed_stop
            else:
                stop_price = entry_px + orb.fixed_stop
            return round(stop_price, 1), 'fixed_stop'
        
        # N 根後：根據【最高獲利】決定使用哪個 MA
        if profit_for_stage < orb.stage1_threshold:
            # 虧損超過門檻
            ma_period = orb.stage1_ma
            offset = orb.stage1_offset
            s_type = f'ma{ma_period}_tight'
        elif profit_for_stage < orb.stage2_threshold:
            # 小賺或小虧
            ma_period = orb.stage2_ma
            offset = orb.stage2_offset
            s_type = f'ma{ma_period}_medium'
        elif profit_for_stage < orb.stage3_threshold:
            # 中等獲利
            ma_period = orb.stage3_ma
            offset = orb.stage3_offset
            s_type = f'ma{ma_period}_standard'
        else:
            # 大獲利
            ma_period = orb.stage4_ma
            offset = orb.stage4_offset
            s_type = f'ma{ma_period}_protect'
        
        # 計算 MA
        ma_value = calc_ma(klines, ma_period)
        
        if ma_value is None:
            if position_side == 1:
                return round(entry_px - orb.fixed_stop, 1), 'fixed_stop'
            else:
                return round(entry_px + orb.fixed_stop, 1), 'fixed_stop'
        
        # 計算停損價
        if position_side == 1:  # 多單：停損在 MA 下方
            stop_price = ma_value + offset  # offset 是負數
            #min_stop = entry_px - orb.fixed_stop
            #stop_price = max(stop_price, min_stop)
        else:  # 空單：停損在 MA 上方
            stop_price = ma_value - offset  # offset 是負數，所以 MA - (-15) = MA + 15
            #max_stop = entry_px + orb.fixed_stop
            #stop_price = min(stop_price, max_stop)
        
        return int(round(stop_price, 1)), s_type

    '''
    def calculate_adaptive_stop(entry_px, current_price, position_side, bars_held, klines):
        """計算自適應停損價格"""
        if position_side == 1:  # 多單
            profit = current_price - entry_px
        else:  # 空單
            profit = entry_px - current_price
        
        # 前N根K棒：固定停損
        if bars_held < orb.ma_activation_bars:
            if position_side == 1:
                stop_price = entry_px - orb.fixed_stop
            else:
                stop_price = entry_px + orb.fixed_stop
            return int(round(stop_price, 1)), 'fixed_stop'
        
        # N根後：自適應MA停損
        ma_stage1 = calc_ma(klines, orb.stage1_ma)
        ma_stage2 = calc_ma(klines, orb.stage2_ma)
        ma_stage3 = calc_ma(klines, orb.stage3_ma)
        ma_stage4 = calc_ma(klines, orb.stage4_ma)
        
        if profit < orb.stage1_threshold:
            ma_value, offset, s_type = ma_stage1, orb.stage1_offset, f'ma{orb.stage1_ma}_tight'
        elif profit < orb.stage2_threshold:
            ma_value, offset, s_type = ma_stage2, orb.stage2_offset, f'ma{orb.stage2_ma}_medium'
        elif profit < orb.stage3_threshold:
            ma_value, offset, s_type = ma_stage3, orb.stage3_offset, f'ma{orb.stage3_ma}_standard'
        else:
            ma_value, offset, s_type = ma_stage4, orb.stage4_offset, f'ma{orb.stage4_ma}_protect'
        
        if ma_value is None:
            if position_side == 1:
                return int(round(entry_px - orb.fixed_stop, 1)), 'fixed_stop'
            else:
                return int(round(entry_px + orb.fixed_stop, 1)), 'fixed_stop'
        
        if position_side == 1:  # 多單
            stop_price = ma_value + offset
            min_stop = entry_px - orb.fixed_stop
            stop_price = max(stop_price, min_stop)
        else:  # 空單
            stop_price = ma_value - offset
            max_stop = entry_px + orb.fixed_stop
            stop_price = min(stop_price, max_stop)
        
        return int(round(stop_price, 1)), s_type
    '''
    def check_breakout(prev_kline, current_time):
        """檢查突破信號"""
        if current_time < trade_start or current_time > trade_end:
            return 'none'
        if not or_valid:
            return 'none'
        
        prev_close = prev_kline['c']
        
        if orb.volume_filter_enabled and or_volume_avg and or_volume_avg > 0:
            if prev_kline['v'] < or_volume_avg * orb.volume_multiplier:
                return 'none'
        
        if prev_close > or_high:
            return 'long'
        elif prev_close < or_low:
            return 'short'
        return 'none'
    
    # --- 階段1：收集OR區間K線 ----------------------------------------------------#
    t_str = utils.global_state.g_latest_tick_dt0.strftime('%H:%M:%S')
    msg0 = f"T4運行中{t_str}|階段1:等待OR區間 ({orb.or_start_time}~{orb.or_end_time})"
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T4_msg1", msg0)
    
    while not utils.global_state.flg_close and not or_calculated:
        # 檢查緊急標記
        if utils.global_state.emergency_flag:
            utils.output_msg_log("緊急標記啟動,T4停止運行", logger, logging.WARNING)
            return
        
        try:
            kline = utils.global_state.q_kline.get(block=True, timeout=5)
            utils.global_state.q_kline.task_done()
            history_klines.append(kline)
            
            kline_time = kline['t'].time()
            
            # 收集OR區間K線
            if or_start <= kline_time <= or_end and len(or_klines) < orb.or_period:
                or_klines.append(kline)
                utils.global_state.update_specific_field("T4_msg2", f"OR收集 {len(or_klines)}/{orb.or_period}")
            
            # OR區間收集完成
            if kline_time > or_end and len(or_klines) >= orb.or_period:
                or_high = max(k['h'] for k in or_klines)
                or_low = min(k['l'] for k in or_klines)
                or_range = or_high - or_low
                or_volume_avg = sum(k['v'] for k in or_klines) / len(or_klines)
                
                # 驗證OR區間
                if orb.or_min_range <= or_range <= orb.or_max_range:
                    or_valid = True
                    msg0 = f"OR有效 | H:{or_high} L:{or_low} R:{or_range}"
                    gui.set_or_range(or_high, or_low)
                else:
                    or_valid = False
                    if or_range < orb.or_min_range:
                        msg0 = f"OR無效(太窄) | R:{or_range} < {orb.or_min_range}"
                    else:
                        msg0 = f"OR無效(太寬) | R:{or_range} > {orb.or_max_range}"
                
                utils.output_msg_log(msg0, logger)
                utils.global_state.update_specific_field("T4_msg2", msg0)
                or_calculated = True
                
        except queue.Empty:
            continue
        except Exception as e:
            utils.output_msg_log(f"OR收集異常: {e}", logger, logging.ERROR)
            time.sleep(1)
    
    if utils.global_state.flg_close:  return
    
    # --- 階段2：主策略循環 -------------------------------------------------------#
    t_str = utils.global_state.g_latest_tick_dt0.strftime('%H:%M:%S')
    msg0 = f"T4運行中{t_str}|階段2:策略運行中|交易:{orb.trade_start}~{orb.trade_end}"
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T4_msg1", msg0)
    last_heartbeat = time.time()
    while not utils.global_state.flg_close:
        # --- 檢查緊急標記 --------------------------------------------------------#
        if utils.global_state.emergency_flag:
            utils.output_msg_log("緊急標記啟動,T4停止運行", logger, logging.WARNING)
            break
        # 心跳日誌（每 5 分鐘）
        if time.time() - last_heartbeat >= 300: # 300
            t_str=utils.global_state.g_latest_tick_dt0.strftime('%H:%M:%S')
            msg0 =  msg0 = f"💓 T4運行中({t_str})...|階段2:策略運行中|交易:{orb.trade_start}~{orb.trade_end}"
            #utils.output_msg_log(msg0, logger)
            utils.global_state.update_specific_field("T4_msg1", msg0 )  
            last_heartbeat = time.time()
        try:
            # --- 取得K線 --------------------------------------------------------#
            try:
                kline = utils.global_state.q_kline.get(block=True, timeout=1)
                utils.global_state.q_kline.task_done()
            except queue.Empty:
                continue
            kline_time = kline['t'].time()
            current_pos = get_position()  # 每次都從 g_position 讀取！
            # --- 強制平倉時間檢查 --------------------------------------------------#
            if current_pos != 0 and kline_time >= force_exit:
                exit_price = kline['c']
                bs = 'sell' if (current_pos == 1)  else 'buy'
                if entry_price:
                    pnl_points = (exit_price - entry_price) if current_pos == 1 else (entry_price - exit_price)
                    daily_pnl_points += pnl_points
                    trade_count_today += 1
                    total_entry_price += entry_price
                    trade_history.append({
                        "time": datetime.datetime.now().strftime("%H:%M:%S"),
                        "direction": "long" if current_pos == 1 else "short",
                        "entry": entry_price,
                        "exit": exit_price,
                        "pnl_points": pnl_points,
                        "exit_reason": "time_force_exit",
                        "bars_held": len(history_klines) - entry_bar_index if entry_bar_index else 0
                    })
                    msg = msg0 = f"信號:收盤前清倉|出場:{exit_price}"
                    utils.output_msg_log(msg0, logger)
                    utils.global_state.update_specific_field("T4_msg4", msg0, {"color": "blue"})
                if execute_close(exit_price, '收盤清倉'): 
                    msg0 = f"✅已平倉|{get_position_str()}@{exit_price}"
                    utils.output_msg_log(msg0, logger)
                    utils.global_state.update_specific_field("T4_msg4", msg+msg0, {"color": "blue"})
                    gui.add_trade_marker(current_kline_index , exit_price, bs)
                break       # 結束 T4
                #continue
            history_klines.append(kline)
            current_kline_index = len(history_klines)
            # --- 無持倉：檢查進場信號 -----------------------------------------------#
            if current_pos == 0 and trade_count_today < orb.max_trades_per_day and or_valid:
                if len(history_klines) >= 2:
                    prev_kline = history_klines[-2]
                    signal = check_breakout(prev_kline, kline_time)
                    if signal != 'none':
                        # 計算進場價格
                        if signal == 'long':
                            calc_entry_price = kline['o'] + orb.slippage
                            calc_trailing_stop = int(round(calc_entry_price - orb.fixed_stop,1))
                            reason = "OR突破做多"
                            action = "open_long"
                        else:
                            calc_entry_price = kline['o'] - orb.slippage
                            calc_trailing_stop = int(round(calc_entry_price + orb.fixed_stop,1))
                            reason = "OR突破做空"
                            action = "open_short"
                        msg = msg0 = f"信號:{reason}|進場:{calc_entry_price}|止損:{calc_trailing_stop:.0f}"
                        utils.output_msg_log(msg0, logger)
                        utils.global_state.update_specific_field("T4_msg3", msg0, {"color": "blue"})
                        # --- 執行開倉（含等待確認）----------------------------------------------#
                        if execute_open(action, calc_entry_price, reason):  # 發出交易訊號+(確認開倉成功)
                            entry_price = calc_entry_price
                            entry_bar_index = current_kline_index
                            trailing_stop = calc_trailing_stop
                            stop_type = 'fixed_stop'
                            msg0 = f"✅已建倉|{get_position_str()}@{entry_price}"
                            utils.output_msg_log(msg0, logger)
                            utils.global_state.update_specific_field("T4_msg3", msg+msg0, {"color": "blue"})
                            gui.set_stop_loss(trailing_stop)
                            bs = 'buy' if (action == "open_long") else 'sell'
                            gui.add_trade_marker(current_kline_index, entry_price, bs)
            # --- 有持倉:更新自適應停損並檢查出場 -----------------------------------#
            elif current_pos != 0 and entry_price is not None:
                bars_held = current_kline_index - entry_bar_index if entry_bar_index else 0
                
                # 使用當前K棒收盤價（已完成的K棒）
                current_close = history_klines[-1]['c']
                
                # 計算當前獲利
                if current_pos == 1:
                    current_profit = current_close - entry_price
                else:
                    current_profit = entry_price - current_close
                
                # 更新最高獲利記錄（用於決定停損階段）
                if 'max_profit' not in dir() or max_profit is None:
                    max_profit = current_profit
                else:
                    max_profit = max(max_profit, current_profit)
                
                # 計算自適應停損（使用最高獲利決定階段，而非當前獲利）
                new_stop, new_stop_type = calculate_adaptive_stop(
                    entry_px=entry_price,
                    current_price=current_close,
                    position_side=current_pos,
                    bars_held=bars_held,
                    klines=history_klines,
                    profit_for_stage=max_profit  # 新增：使用最高獲利決定階段
                )
                # 更新停損（只能往有利方向移動）
                if current_pos == 1:
                    if trailing_stop is None or new_stop > trailing_stop:
                        trailing_stop = new_stop
                        stop_type = new_stop_type
                        utils.global_state.update_specific_field("T4_msg2", f"止損:{trailing_stop:.0f} | {stop_type} | 獲利:{current_profit:.0f} | 最高:{max_profit:.0f}")
                        gui.set_stop_loss(trailing_stop)
                else:
                    if trailing_stop is None or new_stop < trailing_stop:
                        trailing_stop = new_stop
                        stop_type = new_stop_type
                        utils.global_state.update_specific_field("T4_msg2", f"止損:{trailing_stop:.0f} | {stop_type} | 獲利:{current_profit:.0f} | 最高:{max_profit:.0f}")
                        gui.set_stop_loss(trailing_stop)
                # 檢查止損觸發
                exit_price = None
                exit_reason = None
                if current_pos == 1:  # 多單
                    if trailing_stop and kline['l'] <= trailing_stop:
                        exit_price = int(round(trailing_stop - orb.slippage,1))
                        exit_reason = stop_type
                else:  # 空單
                    if trailing_stop and kline['h'] >= trailing_stop:
                        exit_price = int(round(trailing_stop + orb.slippage,1))
                        exit_reason = stop_type
                # 執行平倉
                bs = 'sell' if (current_pos == 1)  else 'buy'
                if exit_price is not None:
                    pnl_points = (exit_price - entry_price) if current_pos == 1 else (entry_price - exit_price)
                    daily_pnl_points += pnl_points
                    trade_count_today += 1
                    total_entry_price += entry_price
                    trade_history.append({
                        "time": datetime.datetime.now().strftime("%H:%M:%S"),
                        "direction": "long" if current_pos == 1 else "short",
                        "entry": entry_price,
                        "exit": exit_price,
                        "pnl_points": pnl_points,
                        "exit_reason": exit_reason,
                        "bars_held": bars_held
                    })
                    # 顯示結果
                    result_icon = "+" if pnl_points > 0 else ""
                    # 判斷平倉原因
                    reason = "止盈" if pnl_points > 0 else "止損" 
                    msg = msg0 = f"信號:{exit_reason}|出場:{exit_price}"
                    utils.output_msg_log(msg0, logger)
                    utils.global_state.update_specific_field("T4_msg4", msg0, {"color": "blue"})
                    reason = "止盈" if pnl_points > 0 else "止損" 
                    # 執行平倉（含等待確認 + 重試）
                    if execute_close(exit_price, reason): # 使用 config.yaml 的參數計算損益
                        avg_price = total_entry_price / trade_count_today if trade_count_today > 0 else 0
                        pnl_ntd = orb.calc_pnl_ntd(daily_pnl_points, trade_count_today, avg_price)
                        msg0 = f"✅已平倉|{get_position_str()}@{exit_price}"
                        utils.output_msg_log(msg0, logger)
                        utils.global_state.update_specific_field("T4_msg4", msg+msg0, {"color": "blue"})
                        gui.add_trade_marker(current_kline_index , exit_price, bs)
                    break   # 結束 T4
                                    
        except Exception as e:
            utils.output_msg_log(f"T4策略異常: {e}", logger, logging.ERROR)
            utils.global_state.update_specific_field("T4_msg1", f"異常: {e}", {"color": "red"})
            time.sleep(3)
    
    # ==========================================================================#
    # 收盤清理
    # ==========================================================================#
    try:
        if utils.global_state.spfapi:
            if utils.global_state.spfapi.simu: return
            account = utils.global_state.spfapi.get_account()
            if account:
                msg0 = f"帳戶狀態 | 損益:{account.get('今日结算损益', 'N/A')} | 淨值:{account.get('账户净值', 'N/A')}"
                utils.output_msg_log(msg0, logger)
    except Exception as e:
        utils.output_msg_log(f"查詢帳戶失敗: {e}", logger, logging.WARNING)
    
    # 輸出交易記錄
    if trade_history:
        utils.output_msg_log("===== 當日交易記錄 =====", logger)
        for i, trade in enumerate(trade_history, 1):
            utils.output_msg_log(
                f"  #{i} | {trade['time']} | {trade['direction'].upper()} | "
                f"進:{trade['entry']} 出:{trade['exit']:.1f} | "
                f"{trade['pnl_points']:.1f}點 | {trade['exit_reason']}",
                logger
            )
        # 最終損益計算（使用 config.yaml 參數）
        avg_price = total_entry_price / trade_count_today if trade_count_today > 0 else 0
        pnl_ntd = orb.calc_pnl_ntd(daily_pnl_points, trade_count_today, avg_price)
        utils.output_msg_log(f"===== 總計: {daily_pnl_points:.1f}點 | {pnl_ntd:.0f} NTD =====", logger)
    
    if utils.global_state.emergency_flag:
        msg0 = f"❌❌❌T4 緊急停止 | 請人工檢查持倉狀態！"
    else:
        avg_price = total_entry_price / trade_count_today if trade_count_today > 0 else 0
        pnl_ntd = orb.calc_pnl_ntd(daily_pnl_points, trade_count_today, avg_price)
        msg0 = f"🛑T4 線程結束 | {trade_count_today}筆 | {daily_pnl_points:.1f}點 | {pnl_ntd:.0f} NTD"
    
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T4_msg1", msg0, {"color": "red" if utils.global_state.emergency_flag else "gray"})
    return
