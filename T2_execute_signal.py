# 名稱:         T2_execute_signal.py
# 功能:         T2 交易執行模組（精簡版）
# 職責:         收信號 → 執行下單（不負責持倉管理）
# 版本:         _04 2026/02/19 優化 新增 active_order 記錄正在處理的訂單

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
from Class_utils import StrategyConstants as Const

def T2_execute_signal(spfapi, global_params):   # 2: 收信號 → 執行下單（不處理回報，不回傳結果） 
    logger = logging.getLogger('T2_PROC')
    t0 = global_params.t0
    t2_params = global_params.t2
    CONTRACT_CODE = spfapi.code
    TRADE_HAND = t2_params.min_trade_volume
    REQUIRED_MARGIN = 100000 * TRADE_HAND
    # 輔助函數 ---------------------------------------------------------#   
    def get_position():                             # 取得持倉狀況
        return utils.global_state.g_position
    def check_margin():                             # 檢查保證金（僅實盤）
        if global_params.simu:   return True
        account = spfapi.get_account()
        if not account:
            utils.output_msg_log("無法查詢帳戶", logger, logging.ERROR)
            return False
        available = account.get("可用保證金", 0)
        if available < REQUIRED_MARGIN:
            utils.output_msg_log(f"保證金不足 | 需:{REQUIRED_MARGIN} 可用:{available}", logger, logging.WARNING)
            return False
        return True
    def generate_simulated_trade(bs, price):        # 產生模擬成交回報，放入 trade_que 讓 T3 處理
        # 成交單格式:
        #                    trd = { "t_id": msg.get('trade_id'),            # 成交單號        '9c6ae2eb'
        #                            "o_no": msg.get('ordno'),               #*委託號碼        'IN497'  
        #                            "code": msg.get('code'),                # 商品代號        'MXF202603'
        #                            "bs"  : msg.get('action'),              # 交易方向        'Buy' or 'Sell'
        #                            "pri" : msg.get('price'),               # 成交價格         23888 
        #                            "qty" : msg.get('quantity'),            # 成交數量         1  
        #                           }         
        fake_trade = {
            't_id'   : '9c6ae2eb',
            'o_no'   : 'IN497',
            'code'   : CONTRACT_CODE,
            'bs'     : bs,
            'pri'    : price,
            'qty'    : TRADE_HAND,
            'ts'     : utils.global_state.g_latest_tick_dt0.timestamp()
            }

        spfapi.trade_que.put(fake_trade)
        utils.output_msg_log(f"[模擬] 產生模擬成交回報 | {bs} @ {price}", logger)
    def execute_order(action, price, signal):       # 執行下單
        # action: open_long / open_short / close
        # price: 執行價格
        # 回傳: True=下單成功, False=下單失敗
        current_pos = get_position()
        # 決定買賣方向
        if action == "open_long":
            bs = "Buy"
        elif action == "open_short":
            bs = "Sell"
        elif action == "close":
            bs = "Sell" if current_pos == 1 else "Buy"
        else:
            utils.output_msg_log(f"未知動作: {action}", logger, logging.ERROR)
            return False
        # 執行下單
        if global_params.simu:
            # 模擬盤：產生模擬成交回報，由 T3 統一更新持倉
            generate_simulated_trade(bs, price)
            utils.global_state.set_active_order(f"SIM_{int(time.time()*1000)}", signal)
            utils.output_msg_log(f"[模擬] {action} @ {price:.0f} | 等待T3更新持倉", logger)
            return True
        else:
            # 實盤：調用 API
            order_id = spfapi.proc_send_order(bs=bs, pri=int(price), qty=TRADE_HAND)
            if order_id:
                utils.output_msg_log(f"[實盤] {action} @ {price:.0f} | 委託單:{order_id}", logger)
                utils.global_state.set_active_order(order_id, signal)       # 建立紀錄(目前處理訂單) 提供給 T3 參考
                return True
            else:
                utils.output_msg_log(f"[實盤] 下單失敗 | {action} @ {price:.0f}", logger, logging.ERROR)
                return False
    def process_signal(signal,mmm):                 # 處理信號
        action = signal.get("action")
        price  = int(signal.get("price", 0))
        reason = signal.get("reason", "")
        if not action or price <= 0:    raise utils.SignalError(f"信號格式錯誤: {signal}")
        # 檢查緊急標記
        if utils.global_state.emergency_flag:
            utils.output_msg_log(f"⚠️ 緊急標記啟動中，跳過信號: {mmm}", logger, logging.WARNING)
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
        color = "orange" if signal.get("action", "close") == "close" else "blue"
        msg0 = f"⚠️ 下單中...|{mmm} "
        utils.output_msg_log(msg0, logger)
        utils.global_state.update_specific_field("T2_mg2", msg0,{"color": color})
        success = execute_order(action, price, signal)              # 下單
        if not success :
            msg0 = f"❌ 下單失敗:{mmm}"
            utils.output_msg_log(msg0, logger,logging.ERROR)
            utils.global_state.update_specific_field("T2_mg2", msg0, {"color": "red"}) 
            raise utils.OrderExecutionError(msg0)
        action_display = {
            "open_long": f"開多@{price:.0f}",
            "open_short": f"開空@{price:.0f}",
            "close": f"平倉@{price:.0f}"
        }.get(action, action)
        msg0 = f"📨 下單成功: {mmm}"
        utils.output_msg_log(msg0, logger)
        utils.global_state.update_specific_field("T2_mg2", msg0)   
        return success
    # 主循環 -----------------------------------------------------------#
    msg0 = f"✅ T2啟動中({utils.get_tstr(global_params)})等待T4交易信號..."                  
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T2_mg1", msg0)
    last_heartbeat = time.time()                    # 心跳日志计数器（每5分钟记录一次）
    while not utils.global_state.flg_close:
        if utils.get_current_time(global_params) > t0.tm_t2_end:
            msg0 = "⏰ 時間已到, 自動結束"
            break
        if not utils.global_state.trading_allowed:
            msg0 = "🛑 OR無效, 停止交易"
            break
        # 心跳
        if time.time() - last_heartbeat >= Const.HEARTBEAT_INTERVAL:
            msg0 = f"💓 T2運行中({utils.get_tstr(global_params)})... | 等待T4交易信號..."
            logger.info(msg0)
            utils.global_state.update_specific_field("T2_mg1", msg0)
            last_heartbeat = time.time()
        try:
            try:
                signal = utils.global_state.q_t4_to_t2.get(block=True, timeout=1)   # 等待信號（阻塞 1 秒）
                utils.global_state.q_t4_to_t2.task_done()
            except queue.Empty:
                time.sleep(0.1)
                continue
            action = signal.get("action")
            reason = signal.get("reason", "")
            price  = signal.get("price", 0)
            mmm = f"|{action} |@{price:.0f} |{reason} |{utils.get_tstr(global_params)} "
            msg0 = f"📨 T2收到信號 {mmm} "
            utils.output_msg_log(msg0, logger)
            utils.global_state.update_specific_field("T2_mg2", msg0)
            # 處理信號
            process_signal(signal,mmm)  
        except utils.SignalError as e:                  # 信號格式錯誤
            msg0 = f"⚠️ 信號錯誤: {e}"
            utils.output_msg_log(msg0, logger, logging.WARNING)
            utils.global_state.update_specific_field("T2_mg2", msg0, {"color": "orange"})
        except utils.OrderExecutionError as e:          # 下單執行錯誤
            msg0 = f"❌ 下單錯誤: {e}"
            utils.output_msg_log(msg0, logger, logging.ERROR)
            utils.global_state.update_specific_field("T2_mg2", msg0, {"color": "red"})
        except Exception as e:
            msg0 = f"❌ T2 異常: {e}"
            utils.output_msg_log(msg0, logger, logging.ERROR)
            utils.global_state.update_specific_field("T2_mg2", msg0)
            time.sleep(3)
    # 結束
    msg1 = f"📌 T2線程結束({utils.get_tstr(global_params)}) | {msg0}"
    utils.output_msg_log(msg1, logger)
    utils.global_state.update_specific_field("T2_mg1", msg1, {"color": "gray"})
