# 名稱:         T2_execute_signal.py
# 功能:         T2 交易執行模組（精簡版）
# 職責:         收信號 → 執行下單（不負責持倉管理）
# 版本:         v2.0 2026/02/05 重寫精簡
# 版本:         v2.1 2026/02/07 模擬盤產生模擬成交回報，統一由T3更新持倉
# -------------------------------------------------------------------------#
# 信號格式：
# {
#     "action": "open_long" / "open_short" / "close",
#     "price": 14230,
#     "reason": "OR突破做多" / "止盈" / "止損" / "收盤清倉",
#     "timestamp": 1707123456000
# }
# -------------------------------------------------------------------------#
import logging
import time
import queue
import datetime
import Class_utils as utils

def T2_execute_signal(spfapi, global_params):
    """T2: 收信號 → 執行下單（精簡版）"""
    
    # --- 初始化 -----------------------------------------------------------#
    logger = logging.getLogger('T2_PROC')
    t2_params = global_params.t2
    CONTRACT_CODE = spfapi.code
    TRADE_HAND = t2_params.min_trade_volume
    REQUIRED_MARGIN = 100000 * TRADE_HAND
    
    # --- 輔助函數 ---------------------------------------------------------#
    def update_gui(msg, color="green"):
        utils.global_state.update_specific_field("T2_msg", msg, {"color": color})
    
    def update_last_action(action_text):
        utils.global_state.update_specific_field("T2_last", action_text)
    
    def get_position():
        with utils.global_state.g_position_lock:
            return utils.global_state.g_position
    
    def check_margin():
        """檢查保證金（僅實盤）"""
        if spfapi.simu:
            return True
        account = spfapi.get_account()
        if not account:
            utils.output_msg_log("無法查詢帳戶", logger, logging.ERROR)
            return False
        available = account.get("可用保证金", 0)
        if available < REQUIRED_MARGIN:
            utils.output_msg_log(f"保證金不足 | 需:{REQUIRED_MARGIN} 可用:{available}", logger, logging.WARNING)
            return False
        return True
    
    def generate_simulated_trade(bs, price):
        """產生模擬成交回報，放入 trade_que 讓 T3 處理"""
        fake_trade = {
            'bs': bs,
            'code': CONTRACT_CODE,
            'pri': price,
            'qty': TRADE_HAND,
            'id': f"SIM_{int(time.time()*1000)}"
        }
        spfapi.trade_que.put(fake_trade)
        utils.output_msg_log(f"[模擬] 產生模擬成交回報 | {bs} @ {price}", logger)
    
    def execute_order(action, price):
        """
        執行下單
        action: open_long / open_short / close
        price: 執行價格
        回傳: True=下單成功, False=下單失敗
        """
        current_pos = get_position()
        
        # 決定買賣方向
        if action == "open_long":
            bs = "B"
        elif action == "open_short":
            bs = "S"
        elif action == "close":
            bs = "S" if current_pos == 1 else "B"
        else:
            utils.output_msg_log(f"未知動作: {action}", logger, logging.ERROR)
            return False
        
        # 執行下單
        if spfapi.simu:
            # 模擬盤：產生模擬成交回報，由 T3 統一更新持倉
            generate_simulated_trade(bs, price)
            utils.output_msg_log(f"[模擬] {action} @ {price:.0f} | 等待T3更新持倉", logger)
            return True
        else:
            # 實盤：調用 API
            order_id = spfapi.proc_send_order(bs=bs, pri=int(price), qty=TRADE_HAND)
            if order_id:
                utils.output_msg_log(f"[實盤] {action} @ {price:.0f} | 委託單:{order_id}", logger)
                return True
            else:
                utils.output_msg_log(f"[實盤] 下單失敗 | {action} @ {price:.0f}", logger, logging.ERROR)
                return False

    def process_signal(signal):
        """處理信號"""
        action = signal.get("action")
        price = signal.get("price", 0)
        reason = signal.get("reason", "")
        
        # 檢查緊急標記
        if utils.global_state.emergency_flag:
            utils.output_msg_log("緊急標記啟動中，跳過信號", logger, logging.WARNING)
            return False
        
        if not action or price <= 0:
            utils.output_msg_log(f"信號格式錯誤: {signal}", logger, logging.ERROR)
            return False
        
        current_pos = get_position()
        
        # 開倉前檢查
        if action in ["open_long", "open_short"]:
            if current_pos != 0:
                utils.output_msg_log(f"已有持倉({current_pos})，跳過開倉", logger, logging.WARNING)
                return False
            if not check_margin():
                update_gui("保證金不足", "red")
                return False
        
        # 平倉前檢查
        if action == "close":
            if current_pos == 0:
                utils.output_msg_log("無持倉，跳過平倉", logger, logging.WARNING)
                return False
        
        # 執行下單
        update_gui("下單中...", "orange")
        success = execute_order(action, price)
        
        if success:
            action_display = {
                "open_long": f"開多@{price:.0f}",
                "open_short": f"開空@{price:.0f}",
                "close": f"平倉@{price:.0f}"
            }.get(action, action)
            
            update_gui(f"已送出: {reason}", "blue")
            update_last_action(action_display)
            utils.output_msg_log(f"下單送出 | {action} @ {price:.0f} | {reason}", logger)
        else:
            update_gui(f"失敗: {reason}", "red")
            utils.output_msg_log(f"下單失敗 | {action} @ {price:.0f} | {reason}", logger, logging.ERROR)
        
        return success
    
    # --- 主循環 -----------------------------------------------------------#
    msg0 = f"T2 運行中 | 合約:{CONTRACT_CODE} | 手數:{TRADE_HAND}"
    utils.output_msg_log(msg0, logger)
    update_gui(msg0, "green")
    
    last_heartbeat = time.time()
    
    while not utils.global_state.flg_close:
        try:
            # 等待信號（阻塞 1 秒）
            try:
                signal = utils.global_state.q_t4_to_t2.get(block=True, timeout=1)
                utils.global_state.q_t4_to_t2.task_done()
            except queue.Empty:
                # 心跳日誌（每 5 分鐘）
                if time.time() - last_heartbeat >= 300:
                    pos = get_position()
                    pos_str = {1: "多", -1: "空", 0: "無"}.get(pos, "?")
                    utils.output_msg_log(f"T2 運行中 | 持倉:{pos_str}", logger)
                    last_heartbeat = time.time()
                continue
            
            # 記錄收到信號
            ts = signal.get("timestamp", 0)
            signal_time = datetime.datetime.fromtimestamp(ts / 1000).strftime("%H:%M:%S") if ts else "--"
            utils.output_msg_log(f"收到信號 | {signal.get('action')} | {signal_time}", logger)
            
            # 處理信號
            process_signal(signal)
            
        except Exception as e:
            utils.output_msg_log(f"T2 異常: {e}", logger, logging.ERROR)
            update_gui(f"異常: {e}", "red")
            time.sleep(3)
    
    # 結束
    utils.output_msg_log("T2 線程結束", logger)
    update_gui("已停止", "gray")
