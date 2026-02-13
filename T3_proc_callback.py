# 名稱:         T3_proc_callback.py T3回调处理模块
# 功能:         处理 委托/成交回报
# 版本:         _01:2025/12/27 基礎版本
# 版本:         _02:2026/01/13 修復self.logger引用錯誤和處理邏輯優化
# 版本:         _03:2026/02/11 誤刪後 重建
# -------------------------------------------------------------------------#
# 成交單格式:
#                    trd = { "t_id": msg.get('trade_id'),            # 成交單號        '9c6ae2eb'
#                            "o_no": msg.get('ordno'),               #*委託號碼        'IN497'  
#                            "code": msg.get('code'),                # 商品代號        'MXF202603'
#                            "bs"  : msg.get('action'),              # 交易方向        'Buy' or 'Sell'
#                            "pri" : msg.get('price'),               # 成交價格         23888 
#                            "qty" : msg.get('quantity'),            # 成交數量         1  
#                    }                
# 委託單格式:
#                    ord = { "o_id"  :  msg['order']['id'],          # 委託單號        '97b63e2f'
#                            "o_no"  :  msg['order']['ordno'],       #*委託號碼        'IN497'          
#                            "bs"    :  msg['order']['action'],      # 交易方向        'Buy' or 'Sell'        
#                            "pri"   :  msg['order']['price'],       # 委託價格         23888             
#                            "qty"   :  msg['order']['quantity'],    # 委託數量         1                              
#                            "code"  :  msg['contract']['code'],     # 商品代號         'MXF202603'       
#                            "op_type": msg['operation']['op_type'], # 委託型態         'New'          
#                            "op_code": msg['operation']['op_code'], # 委託型態碼       '00'           
#                            "op_msg" : msg['operation']['op_msg'],  # 委託型態訊息說明  ''                    
#                    }
# -------------------------------------------------------------------------#
import threading
import time
import queue
import datetime
import logging
import Class_utils as utils

def T3_proc_callback(spfapi, global_params):    # T3线程：处理委托和成交回报 
    logger = logging.getLogger('T3_PROC')
    t0 = global_params.t0
    # 輔助函數 ---------------------------------------------------------#
    def get_position():                         # 取得持倉狀況
        return utils.global_state.g_position
    def put_position(pos: int):                 # 更新持倉狀況
        utils.global_state.g_position = pos
    # 主循環 -----------------------------------------------------------#
    t_str =utils.global_state.g_latest_tick_dt0.strftime('%H:%M:%S')
    msg0=f"✅ T3啟動中({t_str}) (處理委託/成交回報) | 當前持倉:{get_position()} " 
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T3_mg1", msg0)
    last_heartbeat_time = time.time()                            # 心跳日志计数器（每5分钟记录一次）
    msg_trd = None
    msg_ord = None
    try:
        while not utils.global_state.flg_close:
            if datetime.datetime.now() > t0.tm_t3_end:
                utils.output_msg_log(f"⏰ T3 結束時間已到 ({t0.tm_t3_end.strftime('%H:%M')})，自動結束", logger)
                break
            current_time = time.time()
            # 處理成交回報
            try:
                trd = spfapi.trade_que.get(block=False)     # 取得 成交單內容
                current_pos = get_position()                # 取得當前持倉狀況
                action_map = {  (0, "Buy"):  (1, "多單新倉"), (0,  "Sell"): (-1, "空單新倉"),
                                (1, "Sell"): (0, "多單平倉"), (-1, "Buy"):  (0,  "空單平倉") }
                new_pos, reason = action_map[(current_pos, trd['bs'])]                
                msg0 = f"✅【成交】{reason}|{trd['bs']} @:{trd['pri']} V:{trd['qty']}|{trd['t_id']}/{trd['o_no']}"
                msg_trd = msg0 if msg_trd is None else f"{msg_trd}\n{msg0}"
                utils.output_msg_log(msg_trd, logger)
                utils.output_msg_log(trd, logger)
                utils.global_state.update_specific_field("T3_trd", msg_trd ) 
                put_position(new_pos)               # 更新持倉  
                t_str =utils.global_state.g_latest_tick_dt0.strftime('%H:%M:%S')           
                msg0 = f"💓 T3運行中({t_str})... | 持倉更新: {current_pos} → {get_position()} " 
                utils.output_msg_log(msg0, logger)
                utils.global_state.update_specific_field("T3_mg1", msg0)               
            except queue.Empty:
                pass   
            except Exception as e:
                msg0 = f"❌ 【成交回報異常】{str(e)}"
                utils.output_msg_log(msg0, logger, logging.ERROR)
                utils.global_state.update_specific_field("T3_mg1", msg0, {"color": "red"}) 
            # 處理委托回報
            try:
                ord = spfapi.order_que.get(block=False) 
                msg1 = '✅【委託成功】' if ord['op_code'] == '00' else f"❌【委託失敗】|{ord['op_msg']}"
                reason = op_type_map.get(ord['op_type'],'未知')
                op_type_map  = {"New":'新單', "Cancel":'刪單', "UpdatePrice":'改價', "UpdateQty":'改量' }                
                msg0 = f"{msg1}|{reason}| {ord['o_id']}/{ord['o_no']}"
                utils.output_msg_log(msg0, logger)
                utils.output_msg_log(ord, logger)
                utils.global_state.update_specific_field("T3_mg2", msg0 )              
                msg0 = f"✅【成交】{reason}|{ord['bs']} @:{ord['pri']} V:{ord['qty']}|{ord['o_id']}/{ord['o_no']}"
                msg_ord = msg0 if msg_ord is None else f"{msg_ord}\n{msg0}"
                utils.output_msg_log(msg_ord, logger)
                utils.global_state.update_specific_field("T3_ord", msg_ord)   
            except queue.Empty:
                pass
            except Exception as e:
                msg0 = f"❌ 【委託回報異常】{str(e)}"
                utils.output_msg_log(msg0, logger, logging.ERROR)
                utils.global_state.update_specific_field("T3_mg1", msg0, {"color": "red"}) 
            # 心跳監控（每300秒記錄一次）
            if current_time - last_heartbeat_time >= 300:
                t_str =utils.global_state.g_latest_tick_dt0.strftime('%H:%M:%S')
                msg0 = f"💓 T3運行中({t_str})... | 當前持倉:{get_position()}"
                #utils.output_msg_log(msg0, logger)
                last_heartbeat_time = current_time
            time.sleep(0.5)  # 50ms休眠（隊列空時））
    except Exception as e:
        t_str =utils.global_state.g_latest_tick_dt0.strftime('%H:%M:%S')
        error_msg = f"❌ T3線程異常({t_str})... {str(e)}"
        utils.output_msg_log(error_msg, logger, logging.ERROR)
        utils.global_state.update_specific_field("T3_mg1", f"錯誤: {str(e)[:50]}", {"color": "red", "blink": True})       
    finally:
        t_str =utils.global_state.g_latest_tick_dt0.strftime('%H:%M:%S')
        final_msg = f"🛑 T3線程結束({t_str}) "
        utils.output_msg_log(final_msg, logger, logging.INFO)
        utils.global_state.update_specific_field("T3_mg1", final_msg, {"color": "gray"})
