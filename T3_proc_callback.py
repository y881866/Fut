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
from   Class_utils import StrategyConstants as Const
import calc_pnl
def T3_proc_callback(spfapi, global_params):    # T3线程：处理委托和成交回报 
    logger = logging.getLogger('T3_PROC')
    # 建立計算器
    calculator = calc_pnl.PnLCalculator()       # 實例
    t0 = global_params.t0
    cnt = 0                                     # 交易次數
    op_type_map  = {"New":'新單', "Cancel":'刪單', "UpdatePrice":'改價', "UpdateQty":'改量' }  
    # 輔助函數 ---------------------------------------------------------#
    def get_position():                         # 取得持倉狀況
        return utils.global_state.g_position
    def put_position(pos: int):                 # 更新持倉狀況
        utils.global_state.g_position = pos
    def notify_t4(report_type, status, data, order_no=None):    # 通知T4回報結果
        report = {
            'type': report_type,        # 'deal' 或 'order'
            'status': status,            # 'filled', 'failed', 'cancelled'
            'data': data,
            'order_no': order_no,
            'timestamp': time.time()
        }
        try:
            utils.global_state.q_t3_to_t4.put(report, timeout=0.1)
            logger.debug(f"📨 通知T4 | {status}")
        except queue.Full:
            logger.error("❌ q_t3_to_t4 已滿，回報通知遺失！")
    # 主循環 -----------------------------------------------------------#
    msg0=f"✅ T3啟動中({utils.get_tstr(global_params)}) | 當前持倉:{get_position()} " 
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T3_mg1", msg0)
    last_heartbeat = time.time()                            # 心跳日志计数器（每5分钟记录一次）
    msg_trd = None
    msg_ord = None
    while not utils.global_state.flg_close:
        try:
            if utils.get_current_time(global_params) > t0.tm_t3_end:  
                msg0 = "⏰ 時間已到, 自動結束"
                break
            if not utils.global_state.trading_allowed:
                msg0 = "🛑 OR無效, 停止交易"
                break
            # 心跳
            if time.time() - last_heartbeat >= Const.HEARTBEAT_INTERVAL:
                msg0 = f"💓 T3運行中({utils.get_tstr(global_params)})... | 當前持倉:{get_position()}"
                logger.info(msg0)
                utils.global_state.update_specific_field("T3_mg1", msg0)
                last_heartbeat = time.time()
            # 處理成交回報
            try: 
                trd = spfapi.trade_que.get(block=False)     # 取得 成交單內容
                cnt +=1
                current_pos = get_position()                # 取得當前持倉狀況
                action_map = {  (0, "Buy"):  (1, "多單新倉", "open_long"),  (0, "Sell"): (-1, "空單新倉","open_short"),
                                (1, "Sell"): (0, "多單平倉", "close_long"), (-1, "Buy"):  (0, "空單平倉","close_short") }
                new_pos, reason,direct = action_map[(current_pos, trd['bs'])] 
                pri0 = trd['pri']
                qty0 = trd['qty']
                dt0  = datetime.datetime.fromtimestamp(trd['ts'])
                msg0 = f"✅【成交】{reason}|{trd['bs']} @:{pri0} V:{qty0}|{trd['t_id']}/{trd['o_no']}"
                msg1 = f"{dt0.strftime('%Y-%m-%d %H:%M:%S')} {reason} {trd['bs']:4s} @{pri0} *{qty0} "
                calculator.add_trade_simple(direct, pri0, qty0) 
                cnt_map ={1: 'R5_mg1',2: 'R5_mg2',3: 'R5_mg3',4: 'R5_mg4'}
                field = cnt_map[cnt]  
                utils.global_state.update_specific_field(field, msg1)
                utils.output_msg_log(trd, logger)
                msg_trd = msg0 if msg_trd is None else f"{msg_trd}\n{msg0}"
                utils.global_state.update_specific_field("T3_trd", msg_trd ) 
                put_position(new_pos)               # 更新持倉  
                notify_t4('deal', 'filled', trd, trd.get('o_no'))  
                pos0 =  get_position()     
                msg0 = f"💓 T3運行中({utils.get_tstr(global_params)})... | 持倉更新: {current_pos} → {pos0} " 
                utils.output_msg_log(msg0, logger)
                utils.global_state.update_specific_field("T3_mg1", msg0)
                utils.global_state.update_specific_field("TOP_POS", f'持倉:{pos0}') 
                result_dict = calculator.calculate_net_pnl()  # 返回字典
                custom_text = (
                    f"總損益:  {result_dict['total_pnl_money']:>12,.0f} 元\n"
                    f"淨損益:  {result_dict['net_pnl_money']:>12,.0f} 元\n"
                    f"成本:    {result_dict['total_cost']:>12,.0f} 元\n"
                    f"手續費:  {result_dict['total_commission']:>12,.0f} 元\n"
                    f"交易稅:  {result_dict['total_tax']:>12,.0f} 元\n"
                    f"交易次數: {result_dict['trade_count']:>12,d} 次\n"
                    f"未平倉:  {result_dict['open_positions_count']:>12,d} 口"
                )
                utils.global_state.update_specific_field("X6_mg1", custom_text)        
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
                msg0 = f"{msg1}|{reason}| {ord['o_id']}/{ord['o_no']}"
                utils.output_msg_log(ord, logger)
                utils.global_state.update_specific_field("T3_mg2", msg0 )              
                msg0 = f"✅【委託】{reason}|{ord['bs']} @:{ord['pri']} V:{ord['qty']}|{ord['o_id']}/{ord['o_no']}"
                utils.output_msg_log(msg0,    logger)
                msg_ord = msg0 if msg_ord is None else f"{msg_ord}\n{msg0}"
                utils.global_state.update_specific_field("T3_ord", msg_ord) 
                if ord['op_code'] == '00':  # 委託成功（但 IOC 還不確定成交與否，不通知）
                    pass
                else:                       # 委託失敗 → 通知T4未成交
                    notify_t4('order', 'failed', ord, ord.get('o_no'))
            except queue.Empty:
                time.sleep(0.1)
                pass
            except Exception as e:
                msg0 = f"❌ 【委託回報異常】{str(e)}"
                utils.output_msg_log(msg0, logger, logging.ERROR)
                utils.global_state.update_specific_field("T3_mg1", msg0, {"color": "red"}) 
            time.sleep(0.5)  # 50ms休眠（隊列空時））
        except Exception as e:
            msg0 = f"❌ T3線程異常({utils.get_tstr(global_params)})... {str(e)}"
            utils.output_msg_log(msg0, logger, logging.ERROR)
            utils.global_state.update_specific_field("T3_mg1", msg0, {"color": "red", "blink": True})       
    msg1 = f"📌 T3線程結束({utils.get_tstr(global_params)}) | {msg0}"
    utils.output_msg_log(msg1, logger, logging.INFO)
    utils.global_state.update_specific_field("T3_mg1", msg1, {"color": "gray"})
