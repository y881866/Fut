# 名稱:         T3_proc_callback.py T3回调处理模块
# 功能:         处理 委托/成交回报
# 版本:         _01:2025/12/27(基礎版本)
# 版本:         _02:2026/01/13(修復self.logger引用錯誤和處理邏輯優化)
import threading
import time
import queue
import datetime
import logging
import Class_utils as utils

def T3_proc_callback(spfapi, global_params):  # T3线程：处理委托和成交回报 
    logger = logging.getLogger('T3_PROC')
    msg0=f"✅ T3 線程啟動,運行中...(處理 委託回報/成交回報) " 
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T3_msg", msg0, {"color": "green"})
    utils.global_state.update_specific_field("T3_order", "--")
    utils.global_state.update_specific_field("T3_trade", "--")
    
    order_count = 0
    trade_count = 0
    last_heartbeat_time = time.time()
    
    try:
        while not utils.global_state.flg_close:
            current_time = time.time()
            
            # 處理成交回報
            try:
                td = spfapi.trade_que.get(block=False) 
                trade_count += 1
                
                # 格式化成交信息
                action = "買入" if td['bs'] == "B" else "賣出"
                msg0 = f"✅ 【成交】{action} | 合約:{td['code']} | 價:{td['pri']} | 量:{td['qty']} | 單號:{td['id']}"
                utils.output_msg_log(msg0, logger, logging.INFO)
                utils.global_state.update_specific_field("T3_trade", msg0, {"color": "green"})  
                
                # 根據成交回報更新持倉狀態
                with utils.global_state.g_position_lock:
                    current_pos = utils.global_state.g_position
                    if td['bs'] == "B":  # 買入
                        if current_pos <= 0:  # 空倉或空頭 → 變多頭
                            utils.global_state.g_position = 1
                    else:  # 賣出
                        if current_pos >= 0:  # 空倉或多頭 → 變空頭或平倉
                            utils.global_state.g_position = -1 if current_pos == 0 else 0
                    utils.output_msg_log(f"📊 持倉更新: {current_pos} → {utils.global_state.g_position}", logger) 
                
                # 更新最後成交時間
                utils.global_state.last_trade_time = current_time
                
            except queue.Empty:
                pass   
            except Exception as e:
                # 避免使用未定義的td變量
                error_msg = f"❌ 【成交回報異常】{str(e)}"
                utils.output_msg_log(error_msg, logger, logging.ERROR)
                utils.global_state.update_specific_field("T3_trade", error_msg, {"color": "red"}) 
            
            # 處理委托回報
            try:
                oo = spfapi.order_que.get(block=False) 
                order_count += 1
                
                # 解析委托類型
                order_type_map = {
                    "0": "普通委託",
                    "1": "FOK委託",
                    "2": "FAK委託",
                    "3": "市價委託"
                }
                order_type_desc = order_type_map.get(oo['type'], f"未知({oo['type']})")
                
                action = "買" if oo['bs'] == "B" else "賣"
                status_desc = {
                    "0": "已申報",
                    "1": "已成交",
                    "2": "已撤單",
                    "3": "部成部撤",
                    "4": "部成",
                    "5": "拒單"
                }.get(oo['msg'], f"未知({oo['msg']})")
                
                msg0 = f"📄 【委託】{action}{action} | 合約:{oo['code']} | 價:{oo['pri']} | 量:{oo['qty']} | 單號:{oo['id']}"
                msg0 += f"\n       類型:{order_type_desc} | 狀態:{status_desc}"
                
                utils.output_msg_log(msg0, logger, logging.INFO)
                utils.global_state.update_specific_field("T3_order", msg0, {"color": "green"})   
                
                # 更新最後委託時間
                utils.global_state.last_order_time = current_time
                
            except queue.Empty:
                pass
            except Exception as e:
                # 避免使用未定義的oo變量
                error_msg = f"❌ 【委託回報異常】{str(e)}"
                utils.output_msg_log(error_msg, logger, logging.ERROR)
                utils.global_state.update_specific_field("T3_order", error_msg, {"color": "red"})   
            
            # 心跳監控（每30秒記錄一次）
            '''
            if current_time - last_heartbeat_time >= 30:
                msg0 = f"💓 T3運行中 | 累計委託:{order_count} | 累計成交:{trade_count} | 隊列大小: 委託{spfapi.order_que.qsize()}/成交{spfapi.trade_que.qsize()}"
                utils.output_msg_log(msg0, logger, logging.INFO)
                last_heartbeat_time = current_time
                
                # 檢查隊列積壓警告
                if spfapi.order_que.qsize() > 10 or spfapi.trade_que.qsize() > 10:
                    warn_msg = f"⚠️ 回報隊列積壓 | 委託:{spfapi.order_que.qsize()} | 成交:{spfapi.trade_que.qsize()}"
                    utils.output_msg_log(warn_msg, logger, logging.WARNING)
            '''
            # 動態休眠調整
            # 如果隊列為空，增加休眠時間以節省CPU
            # 如果隊列有數據，減少休眠時間以提高處理速度
            queue_size = spfapi.order_que.qsize() + spfapi.trade_que.qsize()
            if queue_size == 0:
                time.sleep(0.5)  # 50ms休眠（隊列空時））
            else:
                time.sleep(0.05)  # 5ms休眠（數據積壓時）
                
    except Exception as e:
        error_msg = f"❌ T3線程異常: {str(e)}"
        utils.output_msg_log(error_msg, logger, logging.ERROR)
        utils.global_state.update_specific_field("T3_msg", f"錯誤: {str(e)[:50]}", {"color": "red", "blink": True})       
    finally:
        final_msg = f"🛑 T3線程結束 | 總委託:{order_count} | 總成交:{trade_count}"
        utils.output_msg_log(final_msg, logger, logging.INFO)
        utils.global_state.update_specific_field("T3_msg", final_msg, {"color": "gray"})
        utils.global_state.update_specific_field("T3_order", "已停止", {"color": "gray"})
        utils.global_state.update_specific_field("T3_trade", "已停止", {"color": "gray"})