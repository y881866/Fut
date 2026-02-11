# 名稱:         T2_execute_signal.py
# 功能:         T2 交易執行模組（精簡版）
# 職責:         收信號 → 執行下單（不負責持倉管理）
# 版本:         _01 2026/02/05 重寫精簡
# 版本:         _02 2026/02/07 模擬盤產生模擬成交回報，統一由T3更新持倉
# 版本:         _03:2026/02/11 誤刪後 重建
# -------------------------------------------------------------------------#
# 信號格式： {
#           "action": "open_long" / "open_short" / "close",
#           "price": 14230,
#           "reason": "OR突破做多" / "止盈" / "止損" / "收盤清倉",
#           "timestamp": 1707123456000
#           }
# -------------------------------------------------------------------------#
import logging
import time
import queue
import datetime
import Class_utils as utils

def T2_execute_signal(spfapi, global_params):   # T2: 收信號 → 執行下單（精簡版）    
    logger = logging.getLogger('T2_PROC')
    t2_params = global_params.t2
    CONTRACT_CODE = spfapi.code
    TRADE_HAND = t2_params.min_trade_volume
    REQUIRED_MARGIN = 100000 * TRADE_HAND
    # 輔助函數 ---------------------------------------------------------#   
    def get_position():                             # 取得持倉狀況
        return utils.global_state.g_position
    def check_margin():                             # 檢查保證金（僅實盤）
        if spfapi.simu:   return True
        account = spfapi.get_account()
        if not account:
            utils.output_msg_log("無法查詢帳戶", logger, logging.ERROR)
            return False
        available = account.get("可用保证金", 0)
        if available < REQUIRED_MARGIN:
            utils.output_msg_log(f"保證金不足 | 需:{REQUIRED_MARGIN} 可用:{available}", logger, logging.WARNING)
            return False
        return True
    def generate_simulated_trade(bs, price):        # 產生模擬成交回報，放入 trade_que 讓 T3 處理
        fake_trade = {
            'bs': bs,
            'code': CONTRACT_CODE,
            'pri': price,
            'qty': TRADE_HAND,
            'id': f"SIM_{int(time.time()*1000)}"
        }
        spfapi.trade_que.put(fake_trade)
        utils.output_msg_log(f"[模擬] 產生模擬成交回報 | {bs} @ {price}", logger)
    def execute_order(action, price):               # 執行下單
        # action: open_long / open_short / close
        # price: 執行價格
        # 回傳: True=下單成功, False=下單失敗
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
    def process_signal(signal,mmm):                 # 處理信號
        action = signal.get("action")
        price  = signal.get("price", 0)
        reason = signal.get("reason", "")
        #t_str  = (signal.get("timestamp", 0)/1000).strftime("%H:%M:%S")
        # 檢查緊急標記
        if utils.global_state.emergency_flag:
            utils.output_msg_log("緊急標記啟動中，跳過信號", logger, logging.WARNING)
            return False
        if not action or price <= 0:
            utils.output_msg_log(f"信號格式錯誤: {signal}", logger, logging.ERROR)
            return False
        # 取得目前持倉狀況
        current_pos = get_position()
        # 開倉前檢查
        if action in ["open_long", "open_short"]:
            if current_pos != 0:
                utils.output_msg_log(f"已有持倉({current_pos})，跳過開倉", logger, logging.WARNING)
                return False
            if not check_margin():
                msg0 = f"❌ 保證金不足"
                utils.output_msg_log(msg0, logger)
                utils.global_state.update_specific_field("T2_mg1", msg0, {"color": "red"})
                return False
        # 平倉前檢查
        if action == "close":
            if current_pos == 0:
                utils.output_msg_log("❌ 無持倉，跳過平倉", logger, logging.WARNING)
                return False
        # 執行下單
        field = "T2_mg2" if signal.get("action", "close") == "close" else "T2_mg3"
        msg0 = f"⚠️ 下單中...|{mmm} "
        utils.output_msg_log(msg0, logger)
        utils.global_state.update_specific_field(field, msg0)
        success = execute_order(action, price)              # 下單
        if success:
            action_display = {
                "open_long": f"開多@{price:.0f}",
                "open_short": f"開空@{price:.0f}",
                "close": f"平倉@{price:.0f}"
            }.get(action, action)
            msg0 = f"📨 下單已送出: {mmm}"
            utils.output_msg_log(msg0, logger)
            utils.global_state.update_specific_field(field, msg0)
        else:
            msg0 = f"❌ 失敗: {mmm}"
            utils.output_msg_log(msg0, logger,logging.ERROR)
            utils.global_state.update_specific_field(field, msg0)       
        return success
    # 主循環 -----------------------------------------------------------#
    t_str =utils.global_state.g_latest_tick_dt0.strftime('%H:%M:%S')
    msg0 = f"✅ T2啟動中({t_str})等待T4交易信號...|合約:{CONTRACT_CODE} 手數:{TRADE_HAND}"                  
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T2_mg1", msg0)
    last_heartbeat = time.time()                    # 心跳日志计数器（每5分钟记录一次）
    while not utils.global_state.flg_close:
        try:
            try:
                signal = utils.global_state.q_t4_to_t2.get(block=True, timeout=1)   # 等待信號（阻塞 1 秒）
                utils.global_state.q_t4_to_t2.task_done()
            except queue.Empty:
                if time.time() - last_heartbeat >= 300:         # 心跳日誌（每 5 分鐘）
                    t_str =utils.global_state.g_latest_tick_dt0.strftime('%H:%M:%S')
                    msg0 = f"💓 T2運行中({t_str})等待T4交易信號..."
                    #utils.output_msg_log(msg0, logger)
                    utils.global_state.update_specific_field("T2_mg1", msg0)
                    last_heartbeat = time.time()
                time.sleep(0.5)
                continue
            action = signal.get("action")
            reason = signal.get("reason", "")
            price  = signal.get("price", 0)
            #t_str  = (signal.get("timestamp", 0)/1000).strftime("%H:%M:%S")
            t_str =utils.global_state.g_latest_tick_dt0.strftime('%H:%M:%S') 
            mmm = f"|{action} |@{price:.0f} |{reason} |{t_str} "
            msg0 = f"📨 T2收到信號 {mmm} "
            utils.output_msg_log(msg0, logger)
            utils.global_state.update_specific_field("T2_mg1", msg0)
            # 處理信號
            process_signal(signal,mmm)       
        except Exception as e:
            msg0 = f"❌ T2 異常: {e}"
            utils.output_msg_log(msg0, logger, logging.ERROR)
            utils.global_state.update_specific_field("T2_mg1", msg0)
            time.sleep(3)
    # 結束
    t_str =utils.global_state.g_latest_tick_dt0.strftime('%H:%M:%S')
    msg0 = f"🛑 T2線程結束{t_str}"
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T2_mg1", msg0)
