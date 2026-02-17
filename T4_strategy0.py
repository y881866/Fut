# 功能:         實現ORB開盤區間突破策略，搭配自適應MA動態移動停損
# 版本:         _01:2026/01/22 (基於orb_strategy_v3.py移植，整合自適應停損邏輯)
# 版本:         _02:2026/02/05 (配合 T2 v2.0 新信號格式)
# 版本:         _03:2026/02/07 (重大修正：移除本地position，統一讀取g_position) (新增：等待持倉確認機制、緊急標記處理、LINE通知預留)
# 版本:         _04:2026/02/11 誤刪後 重建
# -------------------------------------------------------------------------#
# 架構原則：
#   - T4 只能【讀取】g_position，不能修改
#   - 持倉更新統一由 T3 處理（實盤+模擬盤）
#   - 開倉後需等待 g_position 確認（10秒超時）
#   - 平倉後需等待 g_position 確認（15秒超時，失敗重試3次）
#   - 平倉確認失敗啟動緊急標記，停止所有交易
# -------------------------------------------------------------------------#
# 信號格式：
# {   "action": "open_long" / "open_short" / "close",
#     "price": 14230,
#     "reason": "OR突破做多" / "止盈" / "止損" / "收盤清倉",
#     "timestamp": 1707123456000 }
# -------------------------------------------------------------------------#

import logging
import time
import queue
import datetime
import numpy as np
import pandas as pd
import Class_utils as utils
import os
import yaml

# -------------------------------------------------------------------------#
from abc import ABC, abstractmethod
from Class_utils import StrategyConstants as Const
class BaseStrategy(ABC):                                # 策略基類 - 所有策略都要繼承這個
    def __init__(self, global_params, gui, logger):
        self.global_params = global_params
        self.gui = gui
        self.logger = logger
        self.t0 = global_params.t0
        self.name = "BaseStrategy"
        # 共用變數
        self.entry_price     = None
        self.entry_bar_index = None
        self.trailing_stop   = None
        self.stop_type  = None
        self.max_profit = None
        self.signal     = None
        # 統計
        self.trade_count_today = 0
        self.daily_pnl_points = 0
        self.trade_history = []
        self.total_entry_price = 0
    @abstractmethod
    def on_kline(self, kline, current_pos):         # 每根K線到來時呼叫
        pass
    @abstractmethod
    def get_params(self):                           # 取得策略參數（用於回測優化）
        pass
    def get_position(self):                         # 持倉庫存
        return utils.global_state.g_position
    def get_position_str(self):                     # 持倉狀況說明
        pos = self.get_position()
        return {1: "多單", -1: "空單", 0: "空倉"}.get(pos, "未知")
    def send_signal(self, action, price, reason):   # 發送交易信號（共用）
        signal = {
            "action": action,
            "price": price,
            "reason": reason,
            "timestamp": int(time.time() * 1000),
            "strategy": self.name
        }
        try:
            utils.global_state.q_t4_to_t2.put(signal, block=True, timeout=3)
            self.logger.info(f"信號發送 T4→T2 | {action} @ {price} | {reason} | 策略:{self.name}")
            return True
        except queue.Full:
            self.logger.error(f"信號發送失敗(隊列滿) | {action}")
            return False
    def _execute_open(self, action, price, reason): # 執行開倉（共用）
        expected_pos = 1 if action == "open_long" else -1
        if not self.send_signal(action, price, reason):
            return False
        if self.wait_for_position_confirm(expected_pos, Const.OPEN_CONFIRM_TIMEOUT, "開倉"):
            return True
        else:
            self.logger.warning("開倉確認超時,將在下根K線重新判斷")
            return False
    def _execute_close(self, price, reason):        # 執行平倉/含等待確認+重試(共用)
        # Args:      price: 平倉價格   reason: 平倉原因（止盈/止損/收盤清倉）
        # Returns:   bool: True=平倉成功, False=平倉失敗（已觸發緊急標記）
        # 使用全域設定（可從 config 讀取）
        for retry in range(Const.CLOSE_RETRY_MAX + 1):
            retry_desc = "" if retry == 0 else f"(重試{retry}/{Const.CLOSE_RETRY_MAX})"
            # 發送平倉信號
            if not self.send_signal("close", price, f"{reason}{retry_desc}"):
                continue
            # 等待持倉確認
            if self.wait_for_position_confirm(0, Const.CLOSE_CONFIRM_TIMEOUT, f"平倉{retry_desc}"):
                # 清空進場狀態（由子類別管理）
                self._clear_entry_state()
                return True
            # 超時，準備重試
            if retry < Const.CLOSE_RETRY_MAX:
                # 使用最新價格重試
                price = self._get_latest_price()
                self.logger.warning(f"平倉確認超時，準備重試 | 新價格:{price}")
                time.sleep(1)  # 等待 1 秒再重試
        # 所有重試都失敗，觸發緊急標記
        self.trigger_emergency(f"平倉確認失敗(重試{Const.CLOSE_RETRY_MAX}次) | 最後嘗試價格:{price}")
        return False
    def wait_for_position_confirm(self, expected_pos, timeout_sec, action_desc):    # 等待持倉狀態變化確認
        # Args:     expected_pos: 預期的持倉 (1=多, -1=空, 0=平)
        #           timeout_sec: 超時秒數
        #           action_desc: 動作描述（用於日誌）
        # Returns:  bool: True=確認成功, False=超時
        start_time = time.time()
        self.logger.info(f"等待{action_desc}確認 | 預期持倉:{expected_pos} | 超時:{timeout_sec}秒")
        while time.time() - start_time < timeout_sec:
            current_pos = self.get_position()
            if current_pos == expected_pos:
                elapsed = time.time() - start_time
                self.logger.info(f"{action_desc}確認成功 | 耗時:{elapsed:.1f}秒")
                return True
            time.sleep(Const.WAIT_CHECK_INTERVAL)
        elapsed = time.time() - start_time
        self.logger.warning(f"{action_desc}確認超時 | 耗時:{elapsed:.1f}秒 | 當前持倉:{self.get_position()}")
        return False
    def _clear_entry_state(self):                   # 清空進場狀態（由子類別實作）
        # 因為 entry_price, entry_bar_index 等是子類別的狀態 所以讓子類別自己處理
        pass
    def _get_latest_price(self):                    # 取得最新價格（由子類別實作）
        # 子類別可能有自己的 history_klines
        pass
    def trigger_emergency(self, reason):            # 觸發緊急標記，停止所有交易
        utils.global_state.emergency_flag = True            # 設定全域緊急標記
        msg = f"🚨 緊急標記啟動 | {reason} | 請人工介入！"      # 記錄緊急訊息
        self.logger.critical(msg)                           # 使用 self.logger（已在 BaseStrategy 初始化）
        utils.global_state.update_specific_field("T0_mg1", msg, {"color": "red", "blink": True})
        utils.global_state.update_specific_field("T0_mg2", "🚫 交易已停止，等待人工處理", {"color": "red"})
        self._send_emergency_notification(msg)              # 發送通知（預留）
    def _send_emergency_notification(self, msg):    # 發送緊急通知（預留給子類別實作）
        # 預設不做任何事，子類別可覆寫
        pass
    def send_line_notification(self, message):      # 發送 LINE 通知（預留接口）
        self.logger.warning(f"[LINE預留] {message}")
        # 未來實作
        # import requests
        # LINE_TOKEN = "your_token"
        # requests.post(
        #     "https://notify-api.line.me/api/notify",
        #     headers={"Authorization": f"Bearer {LINE_TOKEN}"},
        #     data={"message": message} )
# -------------------------------------------------------------------------#
class ORBStrategy(BaseStrategy):                        # ORB開盤區間突破策略
    def __init__(self, global_params, gui, logger):                     # 初始化
        super().__init__(global_params, gui, logger)
        self.name = "ORB"
        self.params = None
        self._set_default_params()                  # 設定所有參數的預設值
        self._load_from_yaml()                      # 從參數檔載入(覆蓋預設值)
        self._validate_params()                     # 檢查驗證必要參數
        self._init_state()                          # 初始化OR專屬變數
        self._init_time_conversions()               # 時間轉換
        self._print_params()                        # 印出參數
    def _set_default_params(self):                                      # 設定所有參數的預設值
        # OR 設定
        self.or_start = "09:00"           # 屬性直接用 config 的 key
        self.or_end = "09:30"
        self.or_period = 30
        self.or_min_range = 40
        self.or_max_range = 120
        # 交易時段
        self.trade_start = "09:30"
        self.trade_end = "12:00"
        self.force_exit = "13:00"
        # 停損設定
        self.fixed_stop = 45
        self.ma_activation_bars = 15
        # 自適應停損階段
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
        # 交易限制
        self.max_trades_per_day = 1
        self.slippage = 1
        # 篩選條件
        self.volume_filter_enabled = False
        self.volume_multiplier = 1.2
        self.or_avg_volume_min = 100
        self.volatility_filter_enabled = False
        # 交易成本
        self.commission = 16      
        self.tax_rate = 0.00002   
        # 合約規格
        self.multiplier = 50      
        self.margin = 50000
        # 建立參數字典
        self.params=self.get_params()
    def _load_from_yaml(self):                                          # 載入參數檔（覆蓋預設值）
        config_path = os.path.join(os.path.dirname(__file__), 'config_orb.yaml')
        changed_params = []
        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                config = yaml.safe_load(f)
            if not config:
                self.logger.warning("config.yaml 為空，使用預設參數")
                return
            # 載入 strategy 區段
            if 'strategy' in config:
                strategy = config['strategy']
                for key, value in strategy.items():
                    if key == 'adaptive_stop':
                        for sub_key, sub_value in value.items():
                            if hasattr(self, sub_key):
                                old = getattr(self, sub_key)
                                if old != sub_value:
                                    changed_params.append(f"{sub_key}: {old} → {sub_value}")
                                    setattr(self, sub_key, sub_value)
                    else:
                        if hasattr(self, key):
                            old = getattr(self, key)
                            if old != value:
                                changed_params.append(f"{key}: {old} → {value}")
                                setattr(self, key, value)
            # 載入 costs 區段
            if 'costs' in config:
                costs = config['costs']
                for key in ['commission', 'tax_rate', 'slippage']:
                    if key in costs and hasattr(self, key):
                        old = getattr(self, key)
                        if old != costs[key]:
                            changed_params.append(f"{key}: {old} → {costs[key]}")
                            setattr(self, key, costs[key])
            # 載入 contract 區段
            if 'contract' in config:
                contract = config['contract']
                for key in ['multiplier', 'margin']:
                    if key in contract and hasattr(self, key):
                        old = getattr(self, key)
                        if old != contract[key]:
                            changed_params.append(f"{key}: {old} → {contract[key]}")
                            setattr(self, key, contract[key])
            if changed_params:
                self.logger.info(f"📝 參數變更: {', '.join(changed_params)}")
                # ✅ 參數有變更，重建 params 字典
                self.params=self.get_params()
            else:
                self.logger.info("✅ 從 config.yaml 載入參數完成（無變更）")                
        except FileNotFoundError:
            self.logger.warning(f"找不到 config.yaml，使用預設參數")
        except Exception as e:
            self.logger.error(f"載入 config.yaml 失敗: {e}")    
    def _validate_params(self):                                         # 檢查必要參數是否存在（直接檢查屬性）
        required_params = [ 'or_start','or_end','or_min_range','or_max_range',
                            'trade_start','trade_end',
                            'force_exit','fixed_stop','ma_activation_bars']
        missing = [p for p in required_params if not hasattr(self, p)]
        if missing:
            raise utils.ConfigError(f"缺少必要參數: {missing}")
    def _init_state(self):                                              # OR專屬變數（非參數）
        self.or_high = None
        self.or_low = None
        self.or_range = None
        self.or_volume_avg = None
        self.or_calculated = False
        self.or_valid = False
        self.or_klines = []
        self.history_klines = []
    def _init_time_conversions(self):                                   # 初始化時間轉換
        self.or_start_obj   = datetime.datetime.strptime(self.params['or_start'], "%H:%M").time()
        self.or_end_obj     = datetime.datetime.strptime(self.params['or_end'], "%H:%M").time()
        self.trade_start_obj= datetime.datetime.strptime(self.params['trade_start'], "%H:%M").time()
        self.trade_end_obj  = datetime.datetime.strptime(self.params['trade_end'], "%H:%M").time()
        self.force_exit_obj = datetime.datetime.strptime(self.params['force_exit'], "%H:%M").time()
    def _print_params(self):                                            # 印出策略參數
        ps0 = '# ' + '-' * 60
        lines = [
            f"{ps0}",
            f"ORB 策略參數",
            f"      OR 時間: {self.or_start} ~ {self.or_end}",
            f"      OR 範圍: {self.or_min_range} ~ {self.or_max_range} 點",
            f"      交易時段: {self.trade_start} ~ {self.trade_end}",
            f"      強制平倉: {self.force_exit}",
            f"      固定停損: {self.fixed_stop} 點",
            f"      MA啟動 : {self.ma_activation_bars} 根後",
            f"      每日交易: {self.max_trades_per_day} 次",
            f"      滑點   : {self.slippage} 點",            
            f"      自適應停損:",
            f"      Stage1: 虧損>{-self.stage1_threshold}點 → MA{self.stage1_ma}+{self.stage1_offset}",
            f"      Stage2: 獲利<{self.stage2_threshold}點 → MA{self.stage2_ma}+{self.stage2_offset}",
            f"      Stage3: 獲利<{self.stage3_threshold}點 → MA{self.stage3_ma}+{self.stage3_offset}",
            f"      Stage4: 獲利>={self.stage3_threshold}點 → MA{self.stage4_ma}+{self.stage4_offset}",
            f"{ps0}"
        ]
        for line in lines:
            utils.output_msg_log(line, self.logger)         
    def get_params(self):                                               # 回傳所有參數（用於回測優化）31 個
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
            'volume_filter_enabled': self.volume_filter_enabled,
            'volume_multiplier': self.volume_multiplier,
            'or_avg_volume_min': self.or_avg_volume_min,
            'volatility_filter_enabled': self.volatility_filter_enabled,
            'commission': self.commission,
            'tax_rate': self.tax_rate,
            'multiplier': self.multiplier,
            'margin': self.margin,
        }
    def set_params(self, params):                                       # 批量設定參數（用於回測優化）
        for key, value in params.items():
            if hasattr(self, key):
                setattr(self, key, value)
        # 重新計算時間轉換
        self._init_time_conversions()
    def calc_trade_cost(self, price, qty=1):                            # 計算單次交易成本（雙邊）
        commission_total = self.commission * 2
        tax_total = (price * self.multiplier * qty) * self.tax_rate * 2
        return commission_total + tax_total
    def calc_pnl_ntd(self, pnl_points, trade_count, avg_price=0):       # 計算損益（NTD）
        gross_pnl = pnl_points * self.multiplier
        commission_total = self.commission * 2 * trade_count
        if avg_price > 0:
            ct_value = avg_price * self.multiplier
            tax_total = ct_value * self.tax_rate * 2 * trade_count
        else:
            tax_total = 0
        return gross_pnl - commission_total - tax_total
    # 策略核心方法 
    def on_kline(self, kline, current_pos):                             # 處理每根K線（原主循環邏輯搬過來）
        kline_time = kline['t'].time()     
        # 強制平倉時間檢查
        if current_pos != 0 and kline_time >= self.force_exit_obj:
            self._handle_force_exit(kline, current_pos)
            return
        self.history_klines.append(kline)
        current_kline_index = len(self.history_klines)
        # 階段1：收集OR區間（如果還沒計算）
        if not self.or_calculated:
            self._collect_or_interval(kline)
            if not self.or_calculated:
                return  # 還在收集，不繼續
        # 階段2：主策略邏輯
        if current_pos == 0 and self.trade_count_today < self.max_trades_per_day and self.or_valid:
            self._check_entry(kline, kline_time, current_kline_index)
        elif current_pos != 0 and self.entry_price is not None:
            self._manage_position(kline, current_pos, current_kline_index)
    def _collect_or_interval(self, kline):                              # 收集OR區間K線
        kline_time = kline['t'].time()
        # OR 區間內且尚未收集完
        if self.or_start_obj < kline_time <= self.or_end_obj and len(self.or_klines) < self.or_period:
            self.or_klines.append(kline)
            utils.global_state.update_specific_field( "T4_mg2", f"OR收集 {len(self.or_klines)}/{self.or_period}")
        # OR 區間結束且已收集足夠K線
        if kline_time > self.or_end_obj and len(self.or_klines) >= self.or_period:
            self._calculate_or()
    def _calculate_or(self):                                            # 計算OR區間
        self.or_high = max(k['h'] for k in self.or_klines)
        self.or_low = min(k['l'] for k in self.or_klines)
        self.or_range = self.or_high - self.or_low
        self.or_volume_avg = sum(k['v'] for k in self.or_klines) / len(self.or_klines)
        if self.params['or_min_range'] <= self.or_range <= self.params['or_max_range']:
            self.or_valid = True
            msg0 = f"OR有效 | H:{self.or_high} L:{self.or_low} R:{self.or_range}"
            self.gui.set_or_range(self.or_high, self.or_low)
        else:
            self.or_valid = False
            if self.or_range < self.params['or_min_range']:
                msg0 = f"OR無效(太窄) | H:{self.or_high} L:{self.or_low} R:{self.or_range} < {self.params['or_min_range']}"
            else:
                msg0 = f"OR無效(太寬) | H:{self.or_high} L:{self.or_low} R:{self.or_range} > {self.params['or_max_range']}"
        self.logger.info(msg0)
        utils.global_state.update_specific_field("T4_mg2", msg0)
        self.or_calculated = True
    def _check_entry(self, kline, kline_time, current_kline_index):
        if len(self.history_klines) < 1:    return        
        prev_kline = self.history_klines[-1]
        signal = self._check_breakout(prev_kline, kline_time)
        if signal == 'none':                return
        # 計算進場價格
        if signal == 'long':
            calc_entry_price = kline['o'] + self.params['slippage']
            calc_trailing_stop = int(round(calc_entry_price - self.params['fixed_stop'], 1))
            reason = "OR突破做多"
            action = "open_long"
        else:
            calc_entry_price = kline['o'] - self.params['slippage']
            calc_trailing_stop = int(round(calc_entry_price + self.params['fixed_stop'], 1))
            reason = "OR突破做空"
            action = "open_short"
        self.signal_msg = f"信號:{reason}|進場:{calc_entry_price}|止損:{calc_trailing_stop:.0f}"
        self.logger.info(self.signal_msg)
        utils.global_state.update_specific_field("T4_mg3", self.signal_msg, {"color": "blue"})
        # 執行開倉
        if self._execute_open(action, calc_entry_price, reason):
            self.entry_price = calc_entry_price
            self.entry_bar_index = current_kline_index
            self.trailing_stop = calc_trailing_stop
            self.stop_type = 'fixed_stop'
            confirm_msg = f"✅已建倉|{self.get_position_str()}@{self.entry_price}"
            self.logger.info(confirm_msg)
            utils.global_state.update_specific_field( "T4_mg3", f"{self.signal_msg} {confirm_msg}", {"color": "blue"} )
            self.gui.set_stop_loss(self.trailing_stop)
            bs = 'buy' if action == "open_long" else 'sell'
            self.gui.add_trade_marker(bar_index=kline['t'], price=self.entry_price, marker_type=bs)
    def _check_breakout(self, prev_kline, current_time):                # 檢查突破信號（原 check_breakout 函數）
        if current_time < self.trade_start_obj or current_time > self.trade_end_obj:
            return 'none'
        if not self.or_valid:
            return 'none'
        prev_close = prev_kline['c']
        if self.params['volume_filter_enabled'] and self.or_volume_avg and self.or_volume_avg > 0:
            if prev_kline['v'] < self.or_volume_avg * self.params['volume_multiplier']:
                return 'none'        
        if prev_close > self.or_high:
            return 'long'
        elif prev_close < self.or_low:
            return 'short'
        return 'none'  
    def _manage_position(self, kline, current_pos, current_kline_index):# 管理持倉（更新停損、檢查出場）
        bars_held = current_kline_index - self.entry_bar_index if self.entry_bar_index else 0
        current_close = self.history_klines[-1]['c']
        # 計算當前獲利
        if current_pos == 1:
            current_profit = current_close - self.entry_price
        else:
            current_profit = self.entry_price - current_close
        # 更新最高獲利記錄
        if self.max_profit is None:
            self.max_profit = current_profit
        else:
            self.max_profit = max(self.max_profit, current_profit)
        # 計算自適應停損
        new_stop, new_stop_type = self._calculate_adaptive_stop(
            entry_px=self.entry_price,
            current_price=current_close,
            position_side=current_pos,
            bars_held=bars_held,
            klines=self.history_klines,
            profit_for_stage=self.max_profit
        )
        # 更新停損（只能往有利方向移動）
        if current_pos == 1:
            if self.trailing_stop is None or new_stop > self.trailing_stop:
                self.trailing_stop = new_stop
                self.stop_type = new_stop_type
        else:
            if self.trailing_stop is None or new_stop < self.trailing_stop:
                self.trailing_stop = new_stop
                self.stop_type = new_stop_type
        # 檢查止損觸發
        exit_price = None
        exit_reason = None
        if current_pos == 1:  # 多單
            if self.trailing_stop and kline['l'] <= self.trailing_stop:
                exit_price = int(round(self.trailing_stop - self.slippage, 1))
                exit_reason = self.stop_type
        else:  # 空單
            if self.trailing_stop and kline['h'] >= self.trailing_stop:
                exit_price = int(round(self.trailing_stop + self.slippage, 1))
                exit_reason = self.stop_type
        # 執行平倉
        if exit_price is not None:
            self._handle_exit(exit_price, exit_reason, current_pos, bars_held)
    def _calculate_adaptive_stop(self, entry_px, current_price, position_side, bars_held, klines, profit_for_stage=None):   # 計算自適應停損價格
        # 計算當前獲利
        if position_side == 1:
            current_profit = current_price - entry_px
        else:
            current_profit = entry_px - current_price
        if profit_for_stage is None:
            profit_for_stage = current_profit
        # 前 N 根 K 棒：固定停損
        if bars_held < self.ma_activation_bars:
            if position_side == 1:
                stop_price = entry_px - self.fixed_stop
            else:
                stop_price = entry_px + self.fixed_stop
            return round(stop_price, 1), 'fixed_stop'
        # 根據最高獲利決定使用哪個 MA
        if profit_for_stage < self.stage1_threshold:
            ma_period = self.stage1_ma
            offset = self.stage1_offset
            s_type = f'ma{ma_period}_tight'
        elif profit_for_stage < self.stage2_threshold:
            ma_period = self.stage2_ma
            offset = self.stage2_offset
            s_type = f'ma{ma_period}_medium'
        elif profit_for_stage < self.stage3_threshold:
            ma_period = self.stage3_ma
            offset = self.stage3_offset
            s_type = f'ma{ma_period}_standard'
        else:
            ma_period = self.stage4_ma
            offset = self.stage4_offset
            s_type = f'ma{ma_period}_protect'
        # 計算 MA
        ma_value = self._calc_ma(klines, ma_period)
        if ma_value is None:
            if position_side == 1:
                return round(entry_px - self.fixed_stop, 1), 'fixed_stop'
            else:
                return round(entry_px + self.fixed_stop, 1), 'fixed_stop'
        # 計算停損價
        if position_side == 1:
            stop_price = ma_value + offset
        else:
            stop_price = ma_value - offset
        return int(round(stop_price, 1)), s_type
    def _calc_ma(self, klines, period):                                 # 計算簡單移動平均線
        if len(klines) < period:
            return None
        close_prices = [k['c'] for k in klines[-period:]]
        return sum(close_prices) / period
    def _handle_exit(self, exit_price, exit_reason, current_pos, bars_held): # 收盤前清倉平倉
        pnl_points = (exit_price - self.entry_price) if current_pos == 1 else (self.entry_price - exit_price)
        self.daily_pnl_points += pnl_points
        self.trade_count_today += 1
        self.total_entry_price += self.entry_price
        self.trade_history.append({
            "time": datetime.datetime.now().strftime("%H:%M:%S"),
            "direction": "long" if current_pos == 1 else "short",
            "entry": self.entry_price,
            "exit": exit_price,
            "pnl_points": pnl_points,
            "exit_reason": exit_reason,
            "bars_held": bars_held     })
        reason = "止盈" if pnl_points > 0 else "止損"
        self.signal_msg = f"信號:{exit_reason}|出場:{exit_price}"
        self.logger.info(self.signal_msg)
        utils.global_state.update_specific_field("T4_mg4", self.signal_msg, {"color": "blue"})
        # 執行平倉
        if self._execute_close(exit_price, reason):
            avg_price = self.total_entry_price / self.trade_count_today if self.trade_count_today > 0 else 0
            pnl_ntd = self.calc_pnl_ntd(self.daily_pnl_points, self.trade_count_today, avg_price)
            confirm_msg = f"✅已平倉|{self.get_position_str()}@{exit_price}"
            self.logger.info(confirm_msg)
            utils.global_state.update_specific_field("T4_mg4", f"{self.signal_msg}{confirm_msg}",{"color": "blue"} )
            self.gui.add_trade_marker(bar_index=self.history_klines[-1]['t'], price=exit_price, marker_type='sell' if current_pos == 1 else 'buy')
    def _handle_force_exit(self, kline, current_pos):                   # 正常出場平倉
        exit_price = kline['c']
        if self.entry_price:
            pnl_points = (exit_price - self.entry_price) if current_pos == 1 else (self.entry_price - exit_price)
            self.daily_pnl_points += pnl_points
            self.trade_count_today += 1
            self.total_entry_price += self.entry_price
            self.trade_history.append({
                "time": datetime.datetime.now().strftime("%H:%M:%S"),
                "direction": "long" if current_pos == 1 else "short",
                "entry": self.entry_price,
                "exit": exit_price,
                "pnl_points": pnl_points,
                "exit_reason": "time_force_exit",
                "bars_held": len(self.history_klines) - self.entry_bar_index if self.entry_bar_index else 0 })
        self.signal_msg = f"信號:收盤前清倉|出場:{exit_price}"
        self.logger.info(self.signal_msg)
        utils.global_state.update_specific_field("T4_mg4", self.signal_msg, {"color": "blue"})
        # 執行平倉
        if self._execute_close(exit_price, '收盤清倉'):
            confirm_msg = f"✅已平倉|{self.get_position_str()}@{exit_price}"
            self.logger.info(confirm_msg)
            utils.global_state.update_specific_field("T4_mg4", f"{self.signal_msg}{confirm_msg}", {"color": "blue"})
            self.gui.add_trade_marker(bar_index=kline['t'], price=exit_price, marker_type='sell' if current_pos == 1 else 'buy')
    def _clear_entry_state(self):                                       # 清空進場狀態
        self.entry_price = None
        self.entry_bar_index = None
        self.trailing_stop = None
        self.stop_type = None
    def _get_latest_price(self):                                        # 取得最新價格
        if self.history_klines:
            return self.history_klines[-1]['c']
        return 0
    def _send_emergency_notification(self, msg):                        # 送緊急通知
        pass
        # 預留接口，目前只記錄日誌  TODO: 實作 LINE Notify 或 LINE Bot
        #utils.output_msg_log(f"[LINE預留] {message}", logger, logging.WARNING)
        # 未來實作範例：
        # import requests
        # LINE_TOKEN = "your_token"
        # requests.post(
        #     "https://notify-api.line.me/api/notify",
        #     headers={"Authorization": f"Bearer {LINE_TOKEN}"},
        #     data={"message": message} )
# T4 主策略函數 ------------------------------------------------------------------------
def T4_strategy_orb(global_params, gui):
    logger = logging.getLogger('T4_PROC') 
    # 直接使用 ORBStrategy
    strategy = ORBStrategy(global_params, gui, logger)
    # GUI初始化
    mm1 = f"OR:{strategy.params['or_start']}~{strategy.params['or_end']}"
    mm2 = f"交易:{strategy.params['trade_start']}~{strategy.params['trade_end']}"
    msg0 = f"✅ T4啟動中({utils.get_tstr(global_params)})...|{mm1}  {mm2}"
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T4_mg1", msg0)
    utils.global_state.update_specific_field("T4_mg2", f"{mm1} | {mm2}")
    last_heartbeat = time.time()
    while not utils.global_state.flg_close:
        # 檢查緊急標記
        if utils.global_state.emergency_flag:
            logger.warning("緊急標記啟動,T4停止運行")
            break
        # T4 線程結束時間
        if utils.get_current_time(global_params) > strategy.t0.tm_t4_end:
            logger.info(f"⏰ T4 結束時間已到 ({strategy.t0.tm_t4_end.strftime('%H:%M')})，自動結束")
            break
        # 心跳日誌
        if time.time() - last_heartbeat >= Const.HEARTBEAT_INTERVAL:
            msg0 = f"💓 T4運行中({utils.get_tstr(global_params)})...|階段2:策略運行中|{mm2}"
            logger.info(msg0)
            utils.global_state.update_specific_field("T4_mg1", msg0)
            last_heartbeat = time.time()
        try:
            # 取得K線
            kline = utils.global_state.q_kline.get(block=True, timeout=1)
            utils.global_state.q_kline.task_done()
            # 取得當前持倉
            current_pos = utils.global_state.g_position
            # 交給策略處理
            strategy.on_kline(kline, current_pos)
        except queue.Empty:
            continue
        except Exception as e:
            logger.error(f"T4策略異常: {e}")
            utils.global_state.update_specific_field("T4_mg1", f"異常: {e}", {"color": "red"})
            time.sleep(3)
    # 收盤處理
    if strategy.trade_history:
        logger.info("===== 當日交易記錄 =====")
        for i, trade in enumerate(strategy.trade_history, 1):
            logger.info(f"  #{i} | {trade['time']} | {trade['direction'].upper()} | "
                       f"進:{trade['entry']} 出:{trade['exit']:.1f} | "
                       f"{trade['pnl_points']:.1f}點 | {trade['exit_reason']}")
    if utils.global_state.emergency_flag:
        msg0 = "❌❌❌T4 緊急停止 | 請人工檢查持倉狀態！"
    else:
        avg_price = strategy.total_entry_price / strategy.trade_count_today if strategy.trade_count_today > 0 else 0
        pnl_ntd = strategy.calc_pnl_ntd(strategy.daily_pnl_points, strategy.trade_count_today, avg_price)
        msg0 = f"🛑 T4線程結束({utils.get_tstr(global_params)})|{strategy.trade_count_today}筆|{strategy.daily_pnl_points:.1f}點|{pnl_ntd:.0f} NTD"
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T4_mg1", msg0, {"color": "red" if utils.global_state.emergency_flag else "gray"})
    return

