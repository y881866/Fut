# 名稱:         T4_strategy_orb_v3.py T4策略模块（ORB + 自適應停損 實盤版 v3）
# 功能:         實現ORB開盤區間突破策略，搭配自適應MA動態移動停損
# 版本:         _01:2026/01/22 (基於orb_strategy_v3.py移植，整合自適應停損邏輯)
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
# ORB策略參數類（v3版本）- 支援從 config.yaml 讀取
class ORBParamsV3:
    def __init__(self):       # 初始化策略參數
        # ========== 預設值 ==========
        # OR 設定
        self.or_start_time = "09:00"
        self.or_end_time = "09:29"
        self.or_period = 30
        self.or_min_range = 40
        self.or_max_range = 120
        # 交易時段
        self.trade_start = "09:30"
        self.trade_end = "12:00"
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
    def _load_from_yaml(self):   # 從 YAML 檔案載入參數
        config_path = os.path.join(os.path.dirname(__file__), 'config.yaml')
        msg0 = ""
        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                config = yaml.safe_load(f)
            if not config or 'strategy' not in config:
                return
            strategy = config['strategy']
            # ===== OR 設定 =====
            if 'or_start' in strategy:
                self.or_start_time = strategy['or_start']
            if 'or_end' in strategy:
                # 轉換 "09:30" → "09:29"（因為我們收集到 or_end 前一分鐘）
                self.or_end_time = strategy['or_end']
            if 'or_min_range' in strategy:
                self.or_min_range = strategy['or_min_range']
            if 'or_max_range' in strategy:
                self.or_max_range = strategy['or_max_range']
            # ===== 交易時段 =====
            if 'trade_start' in strategy:
                self.trade_start = strategy['trade_start']
            if 'trade_end' in strategy:
                self.trade_end = strategy['trade_end']
            if 'force_exit' in strategy:
                self.force_exit_time = strategy['force_exit']
            # ===== 停損設定 =====
            if 'fixed_stop' in strategy:
                self.fixed_stop = strategy['fixed_stop']
            if 'ma_activation_bars' in strategy:
                self.ma_activation_bars = strategy['ma_activation_bars']
            # ===== 自適應停損 =====
            if 'adaptive_stop' in strategy:
                adaptive = strategy['adaptive_stop']
                if 'stage1_threshold' in adaptive:
                    self.stage1_threshold = adaptive['stage1_threshold']
                if 'stage1_ma' in adaptive:
                    self.stage1_ma = adaptive['stage1_ma']
                if 'stage1_offset' in adaptive:
                    self.stage1_offset = adaptive['stage1_offset']
                if 'stage2_threshold' in adaptive:
                    self.stage2_threshold = adaptive['stage2_threshold']
                if 'stage2_ma' in adaptive:
                    self.stage2_ma = adaptive['stage2_ma']
                if 'stage2_offset' in adaptive:
                    self.stage2_offset = adaptive['stage2_offset']
                if 'stage3_threshold' in adaptive:
                    self.stage3_threshold = adaptive['stage3_threshold']
                if 'stage3_ma' in adaptive:
                    self.stage3_ma = adaptive['stage3_ma']
                if 'stage3_offset' in adaptive:
                    self.stage3_offset = adaptive['stage3_offset']
                if 'stage4_ma' in adaptive:
                    self.stage4_ma = adaptive['stage4_ma']
                if 'stage4_offset' in adaptive:
                    self.stage4_offset = adaptive['stage4_offset']
            # ===== 交易限制 =====
            if 'max_trades_per_day' in strategy:
                self.max_trades_per_day = strategy['max_trades_per_day']
            # ===== 篩選條件 =====
            if 'volume_filter_enabled' in strategy:
                self.volume_filter_enabled = strategy['volume_filter_enabled']
            if 'volume_breakout_ratio' in strategy:
                self.volume_multiplier = strategy['volume_breakout_ratio']
            if 'or_avg_volume_min' in strategy:
                self.or_avg_volume_min = strategy['or_avg_volume_min']
            if 'volatility_filter_enabled' in strategy:
                self.volatility_filter_enabled = strategy['volatility_filter_enabled']
            # ===== 交易成本（從 costs 區塊）=====
            if 'costs' in config:
                costs = config['costs']
                if 'slippage' in costs:
                    self.slippage = costs['slippage']
            # 記錄載入成功
            msg0 = f"✅ 已從 {config_path} 載入策略參數"
        except FileNotFoundError:
            msg0 = f"⚠️ 找不到配置檔案: {config_path}，使用預設參數"
        except yaml.YAMLError as e:
            msg0 = f"❌ YAML 解析錯誤: {e}，使用預設參數"
        except Exception as e:
            msg0 = f"❌ 載入配置檔案失敗: {e}，使用預設參數"
        finally:
            utils.global_state.update_specific_field("T4_msg3", msg0)
    def print_params(self, logger=None):
        """輸出當前參數設定"""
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
            if logger:
                utils.output_msg_log(line, logger)
            else:
                print(line)
# --------------------------------------------------------------------------#
# T4主策略函數（v3版本）
def T4_strategy_orb(global_params, config_path=None):
    """T4主策略函數 - ORB開盤區間突破 + 自適應MA停損（v3）
    Args:
        global_params: 全局參數
        config_path: config.yaml 路徑（可選）
    """
    logger = logging.getLogger('T4_PROC')
    orb = ORBParamsV3()      # 導入策略參數 config.yaml 
    # 輸出參數設定
    orb.print_params(logger)
    # ========== 狀態變量 ==========
    # OR區間相關
    or_high = None           # OR區間最高價
    or_low = None            # OR區間最低價
    or_range = None          # OR區間大小
    or_volume_avg = None     # OR區間平均成交量
    or_calculated = False    # OR區間是否已計算完成
    or_valid = False         # OR區間是否有效
    or_klines = []           # OR區間K線數據
    # 持倉相關
    position = None          # 當前持倉方向: None/'long'/'short'
    entry_price = None       # 進場價格
    entry_bar_index = None   # 進場時的K棒索引
    trailing_stop = None     # 當前移動止損價
    stop_type = None         # 停損類型
    # K線歷史
    history_klines = []      # K線歷史數據
    # 統計相關
    trade_count_today = 0    # 本日交易次數
    daily_pnl_points = 0     # 當日累計損益（點數）
    trade_history = []       # 交易記錄
    # ========== 時間轉換 ==========
    or_start = datetime.datetime.strptime(orb.or_start_time, "%H:%M").time()
    or_end = datetime.datetime.strptime(orb.or_end_time, "%H:%M").time()
    trade_start = datetime.datetime.strptime(orb.trade_start, "%H:%M").time()
    trade_end = datetime.datetime.strptime(orb.trade_end, "%H:%M").time()
    force_exit = datetime.datetime.strptime(orb.force_exit_time, "%H:%M").time()
    # ========== GUI初始化顯示 ==========
    msg0 = f"✅ T4 運行中... | ORB策略v3|自適應停損 "
    msg1 = f"ORB策略v3|自適應停損|OR:{orb.or_start_time}~{orb.or_end_time}|交易:{orb.trade_start}~{orb.trade_end}"
    utils.output_msg_log(msg0, logger)
    utils.output_msg_log(msg1, logger)
    utils.global_state.update_specific_field("T4_msg1", msg0)
    utils.global_state.update_specific_field("T4_msg2", msg1)
    utils.global_state.update_specific_field("T4_msg3", "等待OR區間計算...")
    # --------------------------------------------------------------------------#
    # 內部函數：計算MA
    def calc_ma(klines, period):
        """計算簡單移動平均線"""
        if len(klines) < period:
            return None
        close_prices = [k['c'] for k in klines[-period:]]
        return sum(close_prices) / period
    # --------------------------------------------------------------------------#
    # 內部函數：計算自適應停損
    def calculate_adaptive_stop(entry_price, current_price, position_side, bars_held, klines):
        """
        計算自適應停損價格
        Args:
            entry_price: 進場價格
            current_price: 當前價格（使用前一根收盤價）
            position_side: 持倉方向 'long'/'short'
            bars_held: 持倉K棒數
            klines: K線歷史數據（用於計算MA）
        Returns:
            (stop_price, stop_type)
        """
        # 計算當前浮動獲利
        if position_side == 'long':
            profit = current_price - entry_price
        else:
            profit = entry_price - current_price
        # ===== 前N根K棒：固定停損 =====
        if bars_held < orb.ma_activation_bars:
            if position_side == 'long':
                stop_price = entry_price - orb.fixed_stop
            else:
                stop_price = entry_price + orb.fixed_stop
            return round(stop_price, 1), 'fixed_stop'
        # ===== N根後：自適應MA停損 =====
        # 計算各週期MA
        ma_stage1 = calc_ma(klines, orb.stage1_ma)
        ma_stage2 = calc_ma(klines, orb.stage2_ma)
        ma_stage3 = calc_ma(klines, orb.stage3_ma)
        ma_stage4 = calc_ma(klines, orb.stage4_ma)
        if profit < orb.stage1_threshold:
            # 虧損超過門檻：使用 stage1 MA
            ma_value = ma_stage1
            offset = orb.stage1_offset
            s_type = f'ma{orb.stage1_ma}_tight'
        elif profit < orb.stage2_threshold:
            # 小賺：使用 stage2 MA
            ma_value = ma_stage2
            offset = orb.stage2_offset
            s_type = f'ma{orb.stage2_ma}_medium'
        elif profit < orb.stage3_threshold:
            # 中賺：使用 stage3 MA
            ma_value = ma_stage3
            offset = orb.stage3_offset
            s_type = f'ma{orb.stage3_ma}_standard'
        else:
            # 大賺：使用 stage4 MA，收緊保護
            ma_value = ma_stage4
            offset = orb.stage4_offset
            s_type = f'ma{orb.stage4_ma}_protect'
        # 檢查MA是否有效
        if ma_value is None:
            if position_side == 'long':
                return round(entry_price - orb.fixed_stop, 1), 'fixed_stop'
            else:
                return round(entry_price + orb.fixed_stop, 1), 'fixed_stop'
        # 計算停損價
        if position_side == 'long':
            stop_price = ma_value + offset
            # 不能低於固定停損
            min_stop = entry_price - orb.fixed_stop
            stop_price = max(stop_price, min_stop)
        else:
            stop_price = ma_value - offset
            # 不能高於固定停損
            max_stop = entry_price + orb.fixed_stop
            stop_price = min(stop_price, max_stop)
        return round(stop_price, 1), s_type
    # --------------------------------------------------------------------------#
    # 內部函數：檢查突破信號
    def check_breakout(prev_kline, current_time):
        """
        檢查突破信號（使用前一根K線收盤價，避免未來函數）
        """
        nonlocal or_high, or_low, or_volume_avg
        # 檢查時間範圍
        if current_time < trade_start or current_time > trade_end:
            return 'none'
        # 檢查OR是否有效
        if not or_valid:
            return 'none'
        # 使用前一根K線收盤價判斷突破
        prev_close = prev_kline['c']
        # 成交量篩選（可選）
        if orb.volume_filter_enabled and or_volume_avg and or_volume_avg > 0:
            if prev_kline['v'] < or_volume_avg * orb.volume_multiplier:
                return 'none'
        # 檢查突破
        if prev_close > or_high:
            return 'long'
        elif prev_close < or_low:
            return 'short'
        return 'none'
    # --------------------------------------------------------------------------#
    # 內部函數：發送交易信號到T2
    def send_signal(signal_type, price, stop_loss=None, take_profit=None): # 發送交易信號到T2


        signal = {
            "action": "open_long",      # 或 "open_short"
            "price": current_price,
            "reason": "OR突破做多",      # 或 "海龜突破做多" 等
            "timestamp": current_kline['ts'],        }
        try:
            utils.global_state.q_t4_to_t2.put(signal, block=True, timeout=3)
            utils.output_msg_log(f"📤 信號已發送 T4→T2 | {signal_type} | 價格:{price}", logger)
            return True
        except queue.Full:
            utils.output_msg_log(f"❌ 信號發送失敗(隊列滿) | {signal_type}", logger, logging.ERROR)
            return False
    # --------------------------------------------------------------------------#
    # 階段1：收集OR區間K線
    msg0 = f"📊 T4階段1：等待OR區間K線 ({orb.or_start_time}~{orb.or_end_time} 收集{orb.or_period}根)"
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T4_msg1", msg0)
    while not utils.global_state.flg_close and not or_calculated:
        try:
            kline = utils.global_state.q_kline.get(block=True, timeout=5)
            utils.global_state.q_kline.task_done()
            history_klines.append(kline)
            # 取得K線時間
            kline_time = kline['t'].time()
            # 收集OR區間K線（09:00~09:29）
            if or_start <= kline_time <= or_end and len(or_klines) < orb.or_period:
                or_klines.append(kline)
                msg0 = f"📊 OR收集中 | {len(or_klines)}/{orb.or_period} | H:{kline['h']} L:{kline['l']} V:{kline['v']}"
                utils.global_state.update_specific_field("T4_msg3", msg0)
            # OR區間收集完成（當時間超過09:29且已收集足夠K線）
            if kline_time > or_end and len(or_klines) >= orb.or_period:
                # 計算OR高低點
                or_high = max(k['h'] for k in or_klines)
                or_low = min(k['l'] for k in or_klines)
                or_range = or_high - or_low
                or_volume_avg = sum(k['v'] for k in or_klines) / len(or_klines)
                # 檢查OR區間是否有效
                if or_range < orb.or_min_range:
                    or_valid = False
                    msg0 = f"⚠️ OR區間過小({or_range}點 < {orb.or_min_range}點)，今日不交易"
                    utils.output_msg_log(msg0, logger, logging.WARNING)
                    utils.global_state.update_specific_field("T4_msg3", msg0, {"color": "orange"})
                elif or_range > orb.or_max_range:
                    or_valid = False
                    msg0 = f"⚠️ OR區間過大({or_range}點 > {orb.or_max_range}點)，今日不交易"
                    utils.output_msg_log(msg0, logger, logging.WARNING)
                    utils.global_state.update_specific_field("T4_msg3", msg0, {"color": "orange"})
                else:
                    or_valid = True
                    msg0 = f"✅ OR計算完成 | 高:{or_high} 低:{or_low} 區間:{or_range}點 均量:{or_volume_avg:.0f}"
                    utils.output_msg_log(msg0, logger)
                    utils.global_state.update_specific_field("T4_msg3", msg0, {"color": "green"})
                or_calculated = True
        except queue.Empty:
            continue
        except Exception as e:
            msg0 = f"❌ OR區間收集異常: {e}"
            utils.output_msg_log(msg0, logger, logging.ERROR)
            utils.global_state.update_specific_field("T4_msg3", msg0, {"color": "green"})
            import traceback
            traceback.print_exc()
            time.sleep(1)
    # --------------------------------------------------------------------------#
    # 階段2：主交易循環
    msg0 = f"📊 階段2：進入主交易循環 | 自適應停損模式"
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T4_msg1", msg0)
    while not utils.global_state.flg_close:
        try:
            # 等待新K線
            try:
                kline = utils.global_state.q_kline.get(block=True, timeout=2)
                utils.global_state.q_kline.task_done()
            except queue.Empty:
                # 檢查強制平倉時間
                current_time = datetime.datetime.now().time()
                if position and current_time >= force_exit:
                    with utils.global_state.g_tick_lock:
                        exit_price = utils.global_state.g_latest_tick_price
                    if exit_price > 0:
                        # ===== 先統計再清空 =====
                        pnl_points = (exit_price - entry_price) if position == 'long' else (entry_price - exit_price)
                        daily_pnl_points += pnl_points
                        trade_count_today += 1
                        trade_history.append({
                            "time": datetime.datetime.now().strftime("%H:%M:%S"),
                            "direction": position,
                            "entry": entry_price,
                            "exit": exit_price,
                            "pnl_points": pnl_points,
                            "exit_reason": "time_force_exit"
                        })
                        msg0 = f"⏰ 強制平倉 | {position.upper()} | 進場:{entry_price} 出場:{exit_price:.1f} | 損益:{pnl_points:.1f}點"
                        utils.output_msg_log(msg0, logger)
                        utils.global_state.update_specific_field("T4_msg4", msg0, {"color": "red"})
                        # 發送平倉信號
                        if send_signal("clear_position", exit_price):
                            position = None
                            entry_price = None
                            entry_bar_index = None
                            trailing_stop = None
                            stop_type = None
                continue
            history_klines.append(kline)
            kline_time = kline['t'].time()
            current_kline_index = len(history_klines)
            # ------------------------------------------------------------------#
            # 無持倉：檢查進場信號
            if position is None and trade_count_today < orb.max_trades_per_day and or_valid:
                # 確保有前一根K線
                if len(history_klines) >= 2:
                    prev_kline = history_klines[-2]
                    signal = check_breakout(prev_kline, kline_time)
                    if signal != 'none':
                        # 計算進場價格（使用當前開盤價 + 滑點）
                        if signal == 'long':
                            entry_price = kline['o'] + orb.slippage
                        else:
                            entry_price = kline['o'] - orb.slippage
                        # 計算初始停損（固定停損）
                        if signal == 'long':
                            trailing_stop = entry_price - orb.fixed_stop
                        else:
                            trailing_stop = entry_price + orb.fixed_stop
                        stop_type = 'fixed_stop'
                        # 發送進場信號
                        signal_type = "buy" if signal == "long" else "sell"
                        msg0 = f"🚀 突破信號 | {signal.upper()} | 進場:{entry_price} | 初始止損:{trailing_stop:.1f} (固定{orb.fixed_stop}點)"
                        utils.output_msg_log(msg0, logger)
                        utils.global_state.update_specific_field("T4_mag4", msg0, {"color": "blue"})
                        if send_signal(signal_type, entry_price, stop_loss=trailing_stop):
                            position = signal
                            entry_bar_index = current_kline_index
                            msg0 = f"📌 持倉建立 | {position.upper()} | 進場:{entry_price} | 止損:{trailing_stop:.1f}"
                            utils.output_msg_log(msg0, logger)
                            utils.global_state.update_specific_field("T4_msg4", msg0)
            # ------------------------------------------------------------------#
            # 有持倉：更新自適應停損並檢查出場
            elif position is not None:
                # 計算持倉K棒數
                bars_held = current_kline_index - entry_bar_index
                # 使用前一根收盤價計算獲利（避免未來函數）
                if len(history_klines) >= 2:
                    prev_close = history_klines[-2]['c']
                else:
                    prev_close = kline['o']
                # 計算自適應停損
                new_stop, new_stop_type = calculate_adaptive_stop(
                    entry_price=entry_price,
                    current_price=prev_close,
                    position_side=position,
                    bars_held=bars_held,
                    klines=history_klines
                )
                # 更新停損（只能向有利方向移動）
                if position == 'long':
                    if new_stop > trailing_stop:
                        trailing_stop = new_stop
                        stop_type = new_stop_type
                        profit = prev_close - entry_price
                        msg0 = f"📈 停損更新 | {position.upper()} | 獲利:{profit:.1f}點 | 新止損:{trailing_stop:.1f} ({stop_type})"
                        utils.output_msg_log(msg0, logger, logging.DEBUG)
                        utils.global_state.update_specific_field("T4_msg4", f"止損:{trailing_stop:.1f} | {stop_type} | K棒:{bars_held}")
                else:  # short
                    if new_stop < trailing_stop:
                        trailing_stop = new_stop
                        stop_type = new_stop_type
                        profit = entry_price - prev_close
                        msg0 = f"📈 停損更新 | {position.upper()} | 獲利:{profit:.1f}點 | 新止損:{trailing_stop:.1f} ({stop_type})"
                        utils.output_msg_log(msg0, logger, logging.DEBUG)
                        utils.global_state.update_specific_field("T4_msg4", f"止損:{trailing_stop:.1f} | {stop_type} | K棒:{bars_held}")
                # 檢查止損觸發
                exit_price = None
                exit_reason = None
                if position == 'long':
                    if kline['l'] <= trailing_stop:
                        exit_price = trailing_stop - orb.slippage
                        exit_reason = stop_type
                else:  # short
                    if kline['h'] >= trailing_stop:
                        exit_price = trailing_stop + orb.slippage
                        exit_reason = stop_type
                # 檢查強制平倉時間
                if exit_price is None and kline_time >= force_exit:
                    exit_price = kline['c']
                    exit_reason = 'time_force_exit'
                # 執行平倉
                if exit_price is not None:
                    # ===== 先統計再清空 =====
                    pnl_points = (exit_price - entry_price) if position == 'long' else (entry_price - exit_price)
                    daily_pnl_points += pnl_points
                    trade_count_today += 1
                    trade_history.append({
                        "time": datetime.datetime.now().strftime("%H:%M:%S"),
                        "direction": position,
                        "entry": entry_price,
                        "exit": exit_price,
                        "pnl_points": pnl_points,
                        "exit_reason": exit_reason,
                        "bars_held": bars_held
                    })
                    # 顯示結果
                    emoji = "🟢" if pnl_points > 0 else "🔴"
                    msg0 = f"{emoji} 平倉 | {exit_reason} | {position.upper()} | 進場:{entry_price} 出場:{exit_price:.1f} | 損益:{pnl_points:.1f}點 | 持倉:{bars_held}根"
                    utils.output_msg_log(msg0, logger)
                    utils.global_state.update_specific_field("T4_msg4", msg0, {"color": "green" if pnl_points > 0 else "red"})
                    # 當日統計
                    pnl_ntd = daily_pnl_points * 50 - 75 * 2 * trade_count_today
                    msg0 = f"📊 當日統計 | 交易:{trade_count_today}筆 | 累計:{daily_pnl_points:.1f}點 ({pnl_ntd:.0f} NTD)"
                    utils.output_msg_log(msg0, logger)
                    # 發送平倉信號
                    if exit_reason == 'time_force_exit':
                        signal_type = "clear_position"
                    else:
                        signal_type = "stop_loss" if pnl_points < 0 else "take_profit"
                    if send_signal(signal_type, exit_price):
                        # 清空持倉狀態
                        position = None
                        entry_price = None
                        entry_bar_index = None
                        trailing_stop = None
                        stop_type = None
                        msg0 = f"✅ 平倉完成 | 今日剩餘次數:{orb.max_trades_per_day - trade_count_today}"
                        utils.output_msg_log(msg0, logger)
                        utils.global_state.update_specific_field("T4_msg4", msg0)
        except Exception as e:
            msg0 = f"❌ T4策略異常: {e}"
            utils.output_msg_log(msg0, logger, logging.ERROR)
            utils.global_state.update_specific_field("T4_msg1", msg0, {"color": "red"})
            time.sleep(3)
    # --------------------------------------------------------------------------#
    # 收盤清理：查詢帳戶實際損益
    try:
        if utils.global_state.spfapi:
            account = utils.global_state.spfapi.get_account()
            if account:
                msg0 = f"📊 帳戶狀態 | 今日結算損益:{account.get('今日结算损益', 'N/A')} | 淨值:{account.get('账户净值', 'N/A')}"
                utils.output_msg_log(msg0, logger)
    except Exception as e:
        utils.output_msg_log(f"⚠️ 查詢帳戶失敗: {e}", logger, logging.WARNING)
    # 輸出當日交易記錄
    if trade_history:
        utils.output_msg_log(f"===== 當日交易記錄 =====", logger)
        for i, trade in enumerate(trade_history, 1):
            utils.output_msg_log(
                f"  #{i} | {trade['time']} | {trade['direction'].upper()} | "
                f"進:{trade['entry']} 出:{trade['exit']:.1f} | "
                f"損益:{trade['pnl_points']:.1f}點 | {trade['exit_reason']}",
                logger
            )
        utils.output_msg_log(f"===== 總計: {daily_pnl_points:.1f}點 =====", logger)
    msg0 = f"📌 T4 收盤 | 線程結束 | 交易:{trade_count_today}筆 | 損益:{daily_pnl_points:.1f}點"
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T4_msg1", msg0, {"color": "gray"})
    return
