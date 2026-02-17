# 名稱:         T4_strategy.py  
# 功能:         策略/產生交易信號(T4->T2)/驗證持倉改變(T3->T4) 
# 版本:         _06:20260216 (重構)
# 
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
import os
import yaml
import importlib
import Class_utils as utils
from Class_utils import StrategyConstants as Const

# 輔助函數 ----------------------------------------------------------------- #
def load_strategy_from_config(config_path, context):                        #  從 YAML 讀取策略設定，動態導入策略類別並傳入參數
    # 參數:    config_path: YAML 檔案路徑         
    #         context: StrategyContext 實例
    # 回傳:    BaseStrategy 實例 (已設定好參數) 
    logger = context.logger
    # 1. 讀取 YAML
    try:
        with open(config_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f)
    except Exception as e:
        logger.error(f"❌ 讀取設定檔失敗: {e}")
        raise
    # 2. 檢查必要區塊
    if 'strategy_loader' not in config:
        raise KeyError("❌ 設定檔缺少 'strategy_loader' 區塊")
    if 'strategy' not in config:
        raise KeyError("❌ 設定檔缺少 'strategy' 區塊")
    # 3. 取得 loader 資訊
    loader = config['strategy_loader']
    module_path = loader.get('module')
    class_name = loader.get('class')
    if not module_path or not class_name:
        raise ValueError("❌ 'strategy_loader' 必須包含 module 和 class")
    # 4. 動態導入策略類別
    try:
        module = importlib.import_module(module_path)
        strategy_class = getattr(module, class_name)
        logger.info(f"✅ 動態導入成功: {module_path}.{class_name}")
    except (ImportError, AttributeError) as e:
        logger.error(f"❌ 導入策略失敗: {e}")
        raise
    # 5. 建立策略實例
    try:
        strategy = strategy_class(context)
        logger.info(f"✅ 策略實例建立: {getattr(strategy, 'name', class_name)}")
    except Exception as e:
        logger.error(f"❌ 建立策略實例失敗: {e}")
        raise
    # 6. 設定參數
    strategy_params = config['strategy']
    strategy.set_params(strategy_params)
    logger.info(f"✅ 參數已透過 set_params 設定完成") 
    return strategy
def _handle_signal(signal, strategy, gui, last_open_action):                # 處理信號  
    logger = strategy.logger
    # 1. 立即顯示信號
    if signal['action'] in ['open_long', 'open_short']:
        stop_str = f"|止損:{signal['stop']}" if 'stop' in signal else ""
        msg = f"📶 信號:{signal['reason']}|進場:{signal['price']}{stop_str}"
        utils.global_state.update_specific_field("T4_mg31", msg, {"color": "blue"})
    elif signal['action'] == 'close':
        msg = f"📶 信號:{signal['reason']}|出場:{signal['price']}"
        utils.global_state.update_specific_field("T4_mg41", msg, {"color": "blue"})
    # 2. 發送給 T2
    try:
        utils.global_state.q_t4_to_t2.put(signal, block=False)
        logger.info(f"📤 信號發送 | {signal['action']} @ {signal['price']}")
    except queue.Full:
        logger.error("❌ q_t4_to_t2 已滿，信號遺失")
        return last_open_action
    # 3. 等待確認
    expected = 1 if signal['action'] == 'open_long' else (-1 if signal['action'] == 'open_short' else 0)
    timeout = Const.OPEN_CONFIRM_TIMEOUT if signal['action'] != 'close' else Const.CLOSE_CONFIRM_TIMEOUT
    if strategy.wait_for_position_confirm(expected, timeout, signal['action']):
        # 4. 確認成功顯示成交 + 畫圖
        bar_dt = datetime.datetime.fromtimestamp(signal['timestamp'] / 1000)
        if signal['action'] in ['open_long', 'open_short']:
            pos_str = "多單" if signal['action'] == 'open_long' else "空單"
            msg = f"✅ 已建倉|{pos_str}@{signal['price']}"
            utils.global_state.update_specific_field("T4_mg32", msg, {"color": "blue"})
            bs = 'buy' if signal['action'] == 'open_long' else 'sell'
            gui.add_trade_marker( bar_index=bar_dt, price=signal['price'], marker_type=bs )
            return signal['action']  # 更新 last_open_action
        elif signal['action'] == 'close':
            msg = f"✅ 已平倉|空倉@{signal['price']}"
            utils.global_state.update_specific_field("T4_mg42", msg, {"color": "blue"})
            bs = 'sell' if last_open_action == 'open_long' else 'buy'
            gui.add_trade_marker(bar_index=bar_dt, price=signal['price'], marker_type=bs )
    return last_open_action
def _show_summary(strategy):                                                # 顯示交易總結
    logger = strategy.logger
    if hasattr(strategy, 'trade_history') and strategy.trade_history:
        logger.info("="*50)
        logger.info("📊 當日交易記錄")
        for i, t in enumerate(strategy.trade_history, 1):
            logger.info(f"  #{i} | {t['time']} | {t['direction']} | 進:{t['entry']} 出:{t['exit']} | {t['pnl_points']}點")
def send_signal_to_t2(signal):                                              # 發送信號到 T2 (queue size = 1)
    try:
        utils.global_state.q_t4_to_t2.put(signal, block=False)
        return True
    except queue.Full:
        return False
def _handle_signal(signal, strategy, gui, last_open_action, current_idx):   # 統一處理所有信號
    logger = strategy.logger
    # 1. 立即顯示信號
    if signal['action'] in ['open_long', 'open_short']:
        stop_str = f"|止損:{signal['stop']}" if 'stop' in signal else ""
        msg = f"📶 信號:{signal['reason']}|進場:{signal['price']}{stop_str}"
        utils.global_state.update_specific_field("T4_mg31", msg, {"color": "blue"})
    elif signal['action'] == 'close':
        msg = f"📶 信號:{signal['reason']}|出場:{signal['price']}"
        utils.global_state.update_specific_field("T4_mg41", msg, {"color": "blue"})
    # 2. 發送給 T2（含重試機制）
    expected = 1 if signal['action'] == 'open_long' else (-1 if signal['action'] == 'open_short' else 0)
    timeout = Const.OPEN_CONFIRM_TIMEOUT if signal['action'] != 'close' else Const.CLOSE_CONFIRM_TIMEOUT
    for retry in range(Const.CLOSE_RETRY_MAX + 1 if signal['action'] == 'close' else 1):
        retry_desc = "" if retry == 0 else f"(重試{retry}/{Const.CLOSE_RETRY_MAX})"
        if not send_signal_to_t2(signal):
            logger.error(f"❌ q_t4_to_t2 已滿，信號遺失{retry_desc}")
            continue
        # 3. 等待確認
        if strategy.wait_for_position_confirm(expected, timeout, f"{signal['action']}{retry_desc}"):
            # 4. 確認成功 → 呼叫策略回呼
            if 'bar_index' not in signal and current_idx is not None:
                signal['bar_index'] = current_idx
            strategy.on_confirm_success(signal)
            # 5. 更新 GUI 成交訊息 + 畫圖
            bar_dt = datetime.datetime.fromtimestamp(signal['timestamp'] / 1000)
            if signal['action'] in ['open_long', 'open_short']:
                pos_str = "多單" if signal['action'] == 'open_long' else "空單"
                msg = f"✅ 已建倉|{pos_str}@{signal['price']}"
                utils.global_state.update_specific_field("T4_mg32", msg, {"color": "blue"})
                bs = 'buy' if signal['action'] == 'open_long' else 'sell'
                gui.add_trade_marker(bar_index=bar_dt, price=signal['price'], marker_type=bs)
                return signal['action']  # 更新 last_open_action
            elif signal['action'] == 'close':
                msg = f"✅ 已平倉|空倉@{signal['price']}"
                utils.global_state.update_specific_field("T4_mg42", msg, {"color": "blue"})
                bs = 'sell' if last_open_action == 'open_long' else 'buy'
                gui.add_trade_marker(bar_index=bar_dt, price=signal['price'], marker_type=bs)
            return last_open_action
        # 重試邏輯（僅平倉）
        if signal['action'] == 'close' and retry < Const.CLOSE_RETRY_MAX:
            signal['price'] = strategy._get_latest_price()
            logger.warning(f"平倉確認超時，準備重試 | 新價格:{signal['price']}")
            time.sleep(1)
    # 所有重試失敗
    if signal['action'] == 'close':
        _trigger_emergency(f"平倉確認失敗(重試{Const.CLOSE_RETRY_MAX}次)")
    return last_open_action
def _trigger_emergency(reason):                                             # 觸發緊急標記
    utils.global_state.emergency_flag = True
    msg = f"🚨 緊急標記啟動 | {reason} | 請人工介入！"
    logger = logging.getLogger('T4_PROC')
    logger.critical(msg)
    utils.global_state.update_specific_field("T0_mg1", msg, {"color": "red", "blink": True})
    utils.global_state.update_specific_field("T0_mg2", "🚫 交易已停止，等待人工處理", {"color": "red"})
# T4 主程式 - 策略執行引擎 --------------------------------------------------- # 
def T4_strategy(global_params, gui):                                        # T4 主程式 - 策略執行引擎
    # 參數:   global_params: 全域參數
    #        gui: GUI 實例
    # 1. 建立策略環境
    logger = logging.getLogger('T4_PROC')   
    context = utils.StrategyContext(logger, global_params) 
    # 2. 從 YAML 載入策略
    config_path = os.path.join(os.path.dirname(__file__), 'strategies', 'config_orb.yaml')
    try:
        strategy = load_strategy_from_config(config_path, context)
    except Exception as e:
        logger.error(f"❌ 策略載入失敗,T4 終止: {e}")
        utils.global_state.update_specific_field("T4_mg1", f"❌ 策略載入失敗", {"color": "red"})
        return
    # 3. GUI 初始化
    strategy_name = getattr(strategy, 'name', 'Unknown')
    or_start = getattr(strategy, 'or_start', 'N/A')
    or_end = getattr(strategy, 'or_end', 'N/A')
    utils.global_state.update_specific_field("T4_mg1", f"✅ T4啟動 | 策略:{strategy_name} OR:{or_start}~{or_end}")
    # 4. T4 主程式狀態
    last_open_action = None
    last_heartbeat = time.time()
    # 5. 主循環
    while not utils.global_state.flg_close:
        # 5.1 檢查緊急標記
        if utils.global_state.emergency_flag:
            logger.warning("🚨 緊急標記啟動，T4停止")
            break
        # 5.2 檢查結束時間
        if utils.get_current_time(global_params) > context.t0.tm_t4_end:
            logger.info(f"⏰ T4結束時間到")
            break
        # 5.3 心跳
        if time.time() - last_heartbeat >= Const.HEARTBEAT_INTERVAL:
            logger.info(f"💓 T4運行中 | 策略:{strategy.name}")
            utils.global_state.update_specific_field("T4_mg1", f"💓 運行中 | {strategy.name}")
            last_heartbeat = time.time()
        try:
            # 5.4 取得K線
            kline = utils.global_state.q_kline.get(timeout=1)
            utils.global_state.q_kline.task_done()
            # 5.5 取得當前持倉
            current_pos = utils.global_state.g_position
            current_idx = len(strategy.history_klines) + 1  # 預估下一根K線的索引
            # 5.6 呼叫策略
            signal = strategy.on_kline(kline, current_pos)
            # 5.7 處理信號
            if signal:
                last_open_action = _handle_signal(signal, strategy, gui, last_open_action, current_idx)
        except queue.Empty:
            continue
        except Exception as e:
            logger.error(f"❌ T4異常: {e}")
            time.sleep(3)
    # 6. 結束處理
    _show_summary(strategy)
    final_msg = f"🛑 T4線程結束({utils.get_tstr(global_params)}) "
    utils.output_msg_log(final_msg, logger, logging.INFO)
    utils.global_state.update_specific_field("T4_mg1", final_msg, {"color": "gray"})
    return