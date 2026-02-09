# 名稱:         T4_strategy_orb_v3.py T4策略模块（ORB + 自適應停損 實盤版 v3）
# 功能:         實現ORB開盤區間突破策略，搭配自適應MA動態移動停損
# 版本:         _01:2026/01/22 (基於orb_strategy_v3.py移植，整合自適應停損邏輯)
# 版本:         _02:2026/02/05 (配合 T2 v2.0 新信號格式)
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
            if 'or_start' in strategy:
                self.or_start_time = strategy['or_start']
            if 'or_end' in strategy:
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
            msg0 = f"✅ 已從 config.yaml 載入策略參數"
        except FileNotFoundError:
            msg0 = f"❌ 找不到 config.yaml，使用預設參數"
            
        except yaml.YAMLError as e:
            msg0 = f"❌ YAML 解析錯誤: {e}"
        except Exception as e:
            msg0 = f"❌ 載入配置失敗: {e}"
        finally:
            utils.output_msg_log(msg0, self.logger)
            if  msg0.startswith('✅'): 
                self._print_params()    # 輸出 策略參數  備查  
                return 
            else:
                raise

# --------------------------------------------------------------------------#
# T4主策略函數（v3版本）
def T4_strategy_orb(global_params):         # T4主策略函數 - ORB開盤區間突破 + 自適應MA停損（v3）
    logger = logging.getLogger('T4_PROC')
    orb = ORBParams(logger)                 # 從 config.yaml 導入 策略參數   
    msg0=f"✅ 已從 config.yaml 載入策略參數"   
    # ========== 狀態變量 ==========
    or_high = None
    or_low = None
    or_range = None
    or_volume_avg = None
    or_calculated = False
    or_valid = False
    or_klines = []
    
    position = None          # 當前持倉: None/'long'/'short'
    entry_price = None
    entry_bar_index = None
    trailing_stop = None
    stop_type = None
    
    history_klines = []
    trade_count_today = 0
    daily_pnl_points = 0
    trade_history = []
    
    # ========== 時間轉換 ==========
    or_start = datetime.datetime.strptime(orb.or_start_time, "%H:%M").time()
    or_end = datetime.datetime.strptime(orb.or_end_time, "%H:%M").time()
    trade_start = datetime.datetime.strptime(orb.trade_start, "%H:%M").time()
    trade_end = datetime.datetime.strptime(orb.trade_end, "%H:%M").time()
    force_exit = datetime.datetime.strptime(orb.force_exit_time, "%H:%M").time()
    
    # ========== GUI初始化 ==========
    msg0 = f"T4 運行中 ORB策略 | OR:{orb.or_start_time}~{orb.or_end_time} | 交易:{orb.trade_start}~{orb.trade_end}"
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T4_msg2", msg0)
 
    # --- 內部函數 --------------------------------------------------------------#
    def calc_ma(klines, period):                    # 內部函數：計算MA
        if len(klines) < period:
            return None
        close_prices = [k['c'] for k in klines[-period:]]
        return sum(close_prices) / period
    
    def calculate_adaptive_stop(entry_price, current_price, position_side, bars_held, klines):      # 計算自適應停損價格
        if position_side == 'long':
            profit = current_price - entry_price
        else:
            profit = entry_price - current_price
        
        # 前N根K棒：固定停損
        if bars_held < orb.ma_activation_bars:
            if position_side == 'long':
                stop_price = entry_price - orb.fixed_stop
            else:
                stop_price = entry_price + orb.fixed_stop
            return round(stop_price, 1), 'fixed_stop'
        
        # N根後：自適應MA停損
        ma_stage1 = calc_ma(klines, orb.stage1_ma)
        ma_stage2 = calc_ma(klines, orb.stage2_ma)
        ma_stage3 = calc_ma(klines, orb.stage3_ma)
        ma_stage4 = calc_ma(klines, orb.stage4_ma)
        
        if profit < orb.stage1_threshold:
            ma_value = ma_stage1
            offset = orb.stage1_offset
            s_type = f'ma{orb.stage1_ma}_tight'
        elif profit < orb.stage2_threshold:
            ma_value = ma_stage2
            offset = orb.stage2_offset
            s_type = f'ma{orb.stage2_ma}_medium'
        elif profit < orb.stage3_threshold:
            ma_value = ma_stage3
            offset = orb.stage3_offset
            s_type = f'ma{orb.stage3_ma}_standard'
        else:
            ma_value = ma_stage4
            offset = orb.stage4_offset
            s_type = f'ma{orb.stage4_ma}_protect'
        
        if ma_value is None:
            if position_side == 'long':
                return round(entry_price - orb.fixed_stop, 1), 'fixed_stop'
            else:
                return round(entry_price + orb.fixed_stop, 1), 'fixed_stop'
        
        if position_side == 'long':
            stop_price = ma_value + offset
            min_stop = entry_price - orb.fixed_stop
            stop_price = max(stop_price, min_stop)
        else:
            stop_price = ma_value - offset
            max_stop = entry_price + orb.fixed_stop
            stop_price = min(stop_price, max_stop)
        
        return round(stop_price, 1), s_type
    
    def check_breakout(prev_kline, current_time):   # 內部函數：檢查突破信號
        nonlocal or_high, or_low, or_volume_avg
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
       
    def send_signal(action, price, reason):         # 內部函數：發送交易信號到T2（新格式）
        # action: "open_long" / "open_short" / "close"
        # price: 執行價格
        # reason: 原因說明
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
    
    # --- T4 主程序 -------------------------------------------------------------#
    # --- 階段1：收集OR區間K線
    msg0 = f"T4 運行中 階段1:等待OR區間 ({orb.or_start_time}~{orb.or_end_time})"
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T4_msg1", msg0)
    
    while not utils.global_state.flg_close and not or_calculated:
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
                    msg0 = f"OR收集 {len(or_klines)}/{orb.or_period} 有效 | H:{or_high} L:{or_low} R:{or_range}"
                else:
                    or_valid = False
                    if or_range < orb.or_min_range:
                        msg0 = f"OR收集 {len(or_klines)}/{orb.or_period} 無效(太窄) | R:{or_range} < {orb.or_min_range}"
                    else:
                        msg0 = f"OR收集 {len(or_klines)}/{orb.or_period} 無效(太寬) | R:{or_range} > {orb.or_max_range}"
                
                utils.output_msg_log(msg0, logger)
                utils.global_state.update_specific_field("T4_msg2", msg0)
                or_calculated = True
                
        except queue.Empty:
            continue
        except Exception as e:
            utils.output_msg_log(f"OR收集異常: {e}", logger, logging.ERROR)
            time.sleep(1)
    if utils.global_state.flg_close:
        utils.output_msg_log(f"⚠️T4線程結束(在第一階段 收集OR資料被中斷)!!! ", logger, logging.WARNING)    
        return
    
    # --- 階段2：主策略循環
    msg0 = f"T4 運行中 階段2:策略運行中 | 交易時間:{orb.trade_start}~{orb.trade_end}"
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T4_msg1", msg0)
    
    while not utils.global_state.flg_close:
        try:
            # 取得K線
            try:
                kline = utils.global_state.q_kline.get(block=True, timeout=1)
                utils.global_state.q_kline.task_done()
            except queue.Empty:
                continue
            
            kline_time = kline['t'].time()
            
            # 強制平倉時間檢查
            if position is not None and kline_time >= force_exit:
                exit_price = kline['c']
                pnl_points = (exit_price - entry_price) if position == 'long' else (entry_price - exit_price)
                daily_pnl_points += pnl_points
                trade_count_today += 1
                
                trade_history.append({
                    "time": datetime.datetime.now().strftime("%H:%M:%S"),
                    "direction": position,
                    "entry": entry_price,
                    "exit": exit_price,
                    "pnl_points": pnl_points,
                    "exit_reason": "time_force_exit",
                    "bars_held": len(history_klines) - entry_bar_index
                })
                
                msg0 = f"強制平倉 | {position.upper()} | 損益:{pnl_points:.1f}點"
                utils.output_msg_log(msg0, logger)
                utils.global_state.update_specific_field("T4_msg4", msg0, {"color": "red"})
                
                # 發送平倉信號（新格式）
                if send_signal("close", exit_price, "收盤清倉"):
                    position = None
                    entry_price = None
                    entry_bar_index = None
                    trailing_stop = None
                    stop_type = None
                continue
            
            history_klines.append(kline)
            current_kline_index = len(history_klines)
            
            # ------------------------------------------------------------------#
            # 無持倉：檢查進場信號
            if position is None and trade_count_today < orb.max_trades_per_day and or_valid:
                if len(history_klines) >= 2:
                    prev_kline = history_klines[-2]
                    signal = check_breakout(prev_kline, kline_time)
                    
                    if signal != 'none':
                        # 計算進場價格
                        if signal == 'long':
                            entry_price = kline['o'] + orb.slippage
                            trailing_stop = entry_price - orb.fixed_stop
                            reason = "OR突破做多"
                            action = "open_long"
                        else:
                            entry_price = kline['o'] - orb.slippage
                            trailing_stop = entry_price + orb.fixed_stop
                            reason = "OR突破做空"
                            action = "open_short"
                        
                        stop_type = 'fixed_stop'
                        
                        msg0 = f"突破信號 | {signal.upper()} | 進場:{entry_price} | 止損:{trailing_stop:.1f}"
                        utils.output_msg_log(msg0, logger)
                        utils.global_state.update_specific_field("T4_msg3", msg0, {"color": "blue"})
                        
                        # 發送進場信號（新格式）
                        if send_signal(action, entry_price, reason):
                            position = signal
                            entry_bar_index = current_kline_index
                            msg0 = f"持倉建立 | {position.upper()} @ {entry_price}"
                            utils.output_msg_log(msg0, logger)
            
            # ------------------------------------------------------------------#
            # 有持倉：更新自適應停損並檢查出場
            elif position is not None :
                bars_held = current_kline_index - entry_bar_index
                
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
                        utils.global_state.update_specific_field("T4_msg4", f"止損:{trailing_stop:.1f} | {stop_type}")
                else:
                    if new_stop < trailing_stop:
                        trailing_stop = new_stop
                        stop_type = new_stop_type
                        profit = entry_price - prev_close
                        utils.global_state.update_specific_field("T4_msg4", f"止損:{trailing_stop:.1f} | {stop_type}")
                
                # 檢查止損觸發
                exit_price = None
                exit_reason = None
                
                if position == 'long':
                    if kline['l'] <= trailing_stop:
                        exit_price = trailing_stop - orb.slippage
                        exit_reason = stop_type
                else:
                    if kline['h'] >= trailing_stop:
                        exit_price = trailing_stop + orb.slippage
                        exit_reason = stop_type
                
                # 檢查強制平倉時間
                if exit_price is None and kline_time >= force_exit:
                    exit_price = kline['c']
                    exit_reason = 'time_force_exit'
                
                # 執行平倉
                if exit_price is not None:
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
                    result_icon = "+" if pnl_points > 0 else ""
                    msg0 = f"平倉 | {exit_reason} | {position.upper()} | {result_icon}{pnl_points:.1f}點"
                    utils.output_msg_log(msg0, logger)
                    color = "green" if pnl_points > 0 else "red"
                    utils.global_state.update_specific_field("T4_msg4", msg0, {"color": color})
                    
                    # 判斷平倉原因
                    if exit_reason == 'time_force_exit':
                        reason = "收盤清倉"
                    elif pnl_points > 0:
                        reason = "止盈"
                    else:
                        reason = "止損"
                    
                    # 發送平倉信號（新格式）
                    if send_signal("close", exit_price, reason):
                        position = None
                        entry_price = None
                        entry_bar_index = None
                        trailing_stop = None
                        stop_type = None
                        
                        pnl_ntd = daily_pnl_points * 50 - 75 * 2 * trade_count_today
                        msg0 = f"當日統計 | {trade_count_today}筆 | {daily_pnl_points:.1f}點 ({pnl_ntd:.0f}NTD)"
                        utils.output_msg_log(msg0, logger)
                        
        except Exception as e:
            utils.output_msg_log(f"T4策略異常: {e}", logger, logging.ERROR)
            utils.global_state.update_specific_field("T4_msg1", f"異常: {e}", {"color": "red"})
            time.sleep(3)
    
    # --- 收盤清理
    try:
        if utils.global_state.spfapi:
            account = utils.global_state.spfapi.get_account()
            if account:
                msg0 = f"帳戶狀態 | 損益:{account.get('今日结算损益', 'N/A')} | 淨值:{account.get('账户净值', 'N/A')}"
                utils.output_msg_log(msg0, logger)
    except Exception as e:
        utils.output_msg_log(f"查詢帳戶失敗: {e}", logger, logging.WARNING)
    
    # --- 輸出交易記錄
    if trade_history:
        utils.output_msg_log("===== 當日交易記錄 =====", logger)
        for i, trade in enumerate(trade_history, 1):
            utils.output_msg_log(
                f"  #{i} | {trade['time']} | {trade['direction'].upper()} | "
                f"進:{trade['entry']} 出:{trade['exit']:.1f} | "
                f"{trade['pnl_points']:.1f}點 | {trade['exit_reason']}",
                logger
            )
        utils.output_msg_log(f"===== 總計: {daily_pnl_points:.1f}點 =====", logger)    
    msg0 = f"✅ T4線程結束(完成當日交易,策略停止執行)|{trade_count_today}筆|{daily_pnl_points:.1f}點"
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T4_msg1", msg0, {"color": "red"})
    return
