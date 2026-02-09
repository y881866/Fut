# 名稱:         T2_execute_signal.py T2交易执行模块
# 功能:         信号解析+下单/止盈/止损/清仓（单一线程全流程）
# 版本:         _02:2025/12/27(从y_RT_trade_02.py拆分，全局变量迁移到GlobalState)
# 版本:         _03:2026/01/04 (重构优化精简：使用字典映射替代复杂if-elif,保证金校验函数,通用下单函数)
# 版本:         _04:2026/01/07 (优化心跳日志，改为每5分钟记录一次)
# 版本:         _05:2026/01/08 (修复信号解析问题，增强健壮性: 信号解析兼容性)
# 版本:         _06:2026/01/13 (修复信号处理流程和持仓状态管理问题)
import logging
import time
import queue
import datetime
import Class_utils as utils

def T2_execute_signal(spfapi, global_params):  # T2: 信号解析+下单/止盈/止损/清仓（修复信号处理流程）
    # 初始化显示
    t2_params = global_params.t2
    CONTRACT_CODE = spfapi.code
    TRADE_HAND = t2_params.min_trade_volume
    REQUIRED_MARGIN_PER_HAND = 100000
    logger = logging.getLogger('T2_PROC')
    msg0=f"✅ T2 線程啟動,運行中...(執行T4產生的交易訊號) " 
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T2_msg", msg0, {"color": "green"})
    utils.global_state.update_specific_field("T2_ot", "--")
    utils.global_state.update_specific_field("T2_oo", "--")
    
    # 辅助函数 --------------------------------------------------------------#
    def check_margin(account_info, signal_time, position_type):
        """保证金校验"""
        if not account_info:
            utils.output_msg_log(f"❌ {position_type}开仓失败 | 时间:{signal_time} | 无法查询账户", logger)
            return False
        
        required_margin = REQUIRED_MARGIN_PER_HAND * TRADE_HAND
        if account_info.get("可用保证金", 0) < required_margin:
            utils.output_msg_log(f"❌ {position_type}开仓失败 | 时间:{signal_time} | 保证金不足 | 需要:{required_margin} | 可用:{account_info.get('可用保证金', 0)}", logger)
            return False
        
        utils.output_msg_log(f"💰 保证金检查通过 | 需要:{required_margin} | 可用:{account_info.get('可用保证金', 0)}", logger)
        return True
    
    def parse_signal_price(signal_data, signal_type):
        """统一解析信号价格（兼容新旧格式）"""
        if signal_type in ["buy", "sell"]:
            # 尝试多种可能的字段名
            price = (signal_data.get("entry_price") or 
                    signal_data.get("price") or 
                    signal_data.get("Price", 0.0))
        elif signal_type in ["take_profit", "stop_loss"]:
            price = (signal_data.get("close_price") or 
                    signal_data.get("price") or 
                    signal_data.get("Price", 0.0))
        else:
            price = 0.0
        
        if price == 0.0:
            utils.output_msg_log(f"⚠️ 信号价格解析失败 | 类型:{signal_type} | 数据:{signal_data}", logger)
        
        return float(price)
    
    def execute_order(bs, price, signal_time, action_type, position_str=None):
        """通用下单函数（增强错误处理）"""
        if price <= 0:
            utils.output_msg_log(f"❌ 无效下单价格:{price}", logger)
            return False
        
        try:
            # 记录下单详情
            action_desc = {
                "buy": "多头开仓",
                "sell": "空头开仓", 
                "take_profit": "自动止盈",
                "stop_loss": "自动止损",
                "clear_position": "强制清仓"
            }.get(action_type, action_type)
            
            utils.output_msg_log(
                f"📋 准备下单 | {action_desc} | 方向:{bs} | 价格:{price:.1f} | 手数:{TRADE_HAND}",
                logger
            )
            
            order_id = spfapi.proc_send_order(bs=bs, pri=int(price), qty=TRADE_HAND)
            
            if order_id:
                emoji = {
                    "buy": "📈",
                    "sell": "📉",
                    "take_profit": "🎉",
                    "stop_loss": "🚨",
                    "clear_position": "🔒"
                }.get(action_type, "📊")
                
                success_msg = f"{emoji} {action_desc}成功 | 时间:{signal_time} | 合约:{CONTRACT_CODE} | 价格:{price:.1f} | 手数:{TRADE_HAND}"
                
                # 更新持仓状态（需要加锁）
                #with utils.global_state.g_position_lock:
                #    if action_type in ["buy", "sell"]:
                #        utils.global_state.g_position = 1 if action_type == "buy" else -1
                #        utils.output_msg_log(f"✅ 持仓状态更新为: {'多头' if action_type == 'buy' else '空头'}", logger)
                #    else:
                #        utils.global_state.g_position = 0
                #        utils.output_msg_log(f"✅ 持仓状态更新为: 空仓", logger)
                #utils.output_msg_log(success_msg, logger)
                utils.output_msg_log(f"✅ 下單已送出，等待成交回報確認持倉", logger)
                # 查询账户状态（仅平仓操作后）
                if action_type in ["take_profit", "stop_loss", "clear_position"]:
                    time.sleep(1)  # 等待结算
                    if not spfapi.simu:
                        final_account = spfapi.get_account()
                        if final_account:
                            utils.output_msg_log(f"📊 账户状态 | 净值:{final_account.get('账户净值', 'N/A')} | 可用保证金:{final_account.get('可用保证金', 'N/A')}", logger)
                
                return True
            else:
                utils.output_msg_log(f"❌ {action_desc}下单失败 | API返回无效订单ID", logger)
                return False
                
        except Exception as e:
            utils.output_msg_log(f"❌ 下单异常:{str(e)}", logger)
            return False
    
    # 信号处理函数 ----------------------------------------------------------#
    def handle_open_position(signal_data, signal_time, account_info, action_type):
        """开仓信号处理（增强状态检查）"""
        with utils.global_state.g_position_lock:
            current_position = utils.global_state.g_position
        
        if current_position != 0:
            position_str = "多头" if current_position == 1 else "空头"
            utils.output_msg_log(f"⚠️ 当前已有{position_str}持仓，跳过开仓信号", logger)
            return False
        
        entry_price = parse_signal_price(signal_data, action_type)
        if entry_price <= 0:
            utils.output_msg_log(f"❌ 开仓价格无效:{entry_price}", logger)
            return False
        
        position_str = "多头" if action_type == "buy" else "空头"
        
        # 获取止盈止损价格（用于记录）
        take_profit = signal_data.get("take_profit", 0.0)
        stop_loss = signal_data.get("stop_loss", 0.0)
        
        utils.output_msg_log(f"📋 开仓信号详情 | 类型:{position_str} | 入场价:{entry_price:.1f} | 止盈:{take_profit:.1f} | 止损:{stop_loss:.1f}", logger)
        
        if not check_margin(account_info, signal_time, position_str):
            return False
        
        bs = "B" if action_type == "buy" else "S"
        return execute_order(bs, entry_price, signal_time, action_type, position_str)
    
    def handle_close_position(signal_data, signal_time, action_type):
        """平仓信号处理（增强状态检查）"""
        with utils.global_state.g_position_lock:
            current_position = utils.global_state.g_position
        
        if current_position == 0:
            utils.output_msg_log(f"⚠️ 当前为空仓状态，跳过{action_type}信号", logger)
            return False
        
        close_price = parse_signal_price(signal_data, action_type)
        if close_price <= 0:
            utils.output_msg_log(f"⚠️ {action_type}信号缺少有效价格，使用最新价", logger)
            with utils.global_state.g_tick_lock:
                close_price = utils.global_state.g_latest_tick_price
        
        if close_price <= 0:
            utils.output_msg_log(f"❌ 无法获取有效平仓价格", logger)
            return False
        
        position_str = "多头" if current_position == 1 else "空头"
        action_desc = "止盈" if action_type == "take_profit" else "止损"
        bs = "S" if current_position == 1 else "B"
        
        utils.output_msg_log(f"📋 平仓信号详情 | 类型:{position_str}{action_desc} | 价格:{close_price:.1f}", logger)
        
        return execute_order(bs, close_price, signal_time, action_type, position_str)
    
    def handle_clear_position(signal_data, signal_time):
        """强制清仓信号处理"""
        with utils.global_state.g_position_lock:
            current_position = utils.global_state.g_position
        
        if current_position == 0:
            utils.output_msg_log(f"⚠️ 当前为空仓状态，无需清仓", logger)
            return False
        
        position_str = "多头" if current_position == 1 else "空头"
        bs = "S" if current_position == 1 else "B"
        
        # 使用当前最新价格
        with utils.global_state.g_tick_lock:
            clear_price = utils.global_state.g_latest_tick_price
        
        if clear_price <= 0:
            utils.output_msg_log(f"⚠️ 无法获取最新价格，使用信号价格", logger)
            clear_price = signal_data.get("price", 0.0)
        
        if clear_price <= 0:
            utils.output_msg_log(f"❌ 无法获取有效清仓价格", logger)
            return False
        
        utils.output_msg_log(f"📋 强制清仓信号 | 持仓:{position_str} | 清仓价:{clear_price:.1f}", logger)
        
        return execute_order(bs, clear_price, signal_time, "clear_position", position_str)
    
    # 信号处理映射 ----------------------------------------------------------#
    signal_handlers = {
        "buy": lambda data, time, acc: handle_open_position(data, time, acc, "buy"),
        "sell": lambda data, time, acc: handle_open_position(data, time, acc, "sell"),
        "take_profit": lambda data, time, _: handle_close_position(data, time, "take_profit"),
        "stop_loss": lambda data, time, _: handle_close_position(data, time, "stop_loss"),
        "clear_position": lambda data, time, _: handle_clear_position(data, time)    }
    
    heartbeat_counter = 0    # 心跳日志计数器（每5分钟记录一次）
    
    # 主循环 --------------------------------------------------------------#
    while not utils.global_state.flg_close:
        time.sleep(1)
        try:
            try:    # 阻塞方式 等待信号
                signal_data = utils.global_state.q_t4_to_t2.get(block=True, timeout=1)
                utils.global_state.q_t4_to_t2.task_done()
            except queue.Empty:
                continue     #  隊列空是正常情況，直接繼續循環  不要記錄錯誤，不要sleep！
            utils.output_msg_log(f"🎯 T2收到T4信號！", logger) 
            # 解析信号
            signal_type = signal_data.get("signal_type")
            if not signal_type:
                utils.output_msg_log(f"⚠️ 收到无类型信号:{signal_data}", logger)
                continue            
            timestamp = signal_data.get("timestamp", int(time.time() * 1000))
            signal_time = datetime.datetime.fromtimestamp(timestamp / 1000).strftime("%Y-%m-%d %H:%M:%S")            
            utils.output_msg_log(f"📨 T2收到T4信号 | 类型:{signal_type} | 时间:{signal_time}", logger)
            
            # 显示信号详情
            if signal_type in ["buy", "sell"]:
                entry_price = signal_data.get("entry_price") or signal_data.get("price", 0.0)
                take_profit = signal_data.get("take_profit", 0.0)
                stop_loss = signal_data.get("stop_loss", 0.0)
                utils.output_msg_log(f"📋 信号详情 | 入场:{entry_price:.1f} | 止盈:{take_profit:.1f} | 止损:{stop_loss:.1f}", logger)
            
            # 处理信号
            utils.global_state.update_specific_field("T2_msg", "下单中...", {"color": "orange", "blink": True})
            
            if not spfapi.simu:
                # 开仓信号需要账户信息
                account_info = None
                if signal_type in ["buy", "sell"]:
                    account_info = spfapi.get_account()
                    if not account_info:
                        utils.output_msg_log(f"❌ 无法获取账户信息，跳过{signal_type}信号", logger)
                        continue
                # 获取对应的处理器
                handler = signal_handlers.get(signal_type)
                if not handler:
                    utils.output_msg_log(f"⚠️ 未知信号类型:{signal_type}", logger)
                    continue
                # 执行信号处理
                success = handler(signal_data, signal_time, account_info)
            else:                       # 模擬盤  模擬下單成功
                sussess = True         
                
            if success:
                utils.output_msg_log(f"✅ 信号处理成功", logger)
                utils.global_state.update_specific_field("T2_msg", "✅ 下单成功", {"color": "green"})
                
                # 更新显示状态
                with utils.global_state.g_position_lock:
                    position = utils.global_state.g_position
                position_display = {1: "🟢多头", -1: "🔴空头", 0: "⚪空仓"}.get(position, "❓未知")
                utils.global_state.update_specific_field("T2_ot", position_display)
            else:
                utils.output_msg_log(f"❌ 信号处理失败", logger)
                utils.global_state.update_specific_field("T2_msg", "❌ 下单失败", {"color": "red"})
            
            # 心跳日志（每5分钟）
            heartbeat_counter += 1
            if heartbeat_counter >= 300:  # 5分钟（300秒）
                with utils.global_state.g_position_lock:
                    position = utils.global_state.g_position
                position_str = {1: "多头", -1: "空头", 0: "空仓"}.get(position, "未知")
                utils.output_msg_log(f"💓 T2运行中 | 持仓:{position_str} | 信号队列:{utils.global_state.q_t4_to_t2.qsize()}", logger)
                heartbeat_counter = 0
                           
        except Exception as e:
            utils.output_msg_log(f"❌ T2异常:{str(e)}", logger, logging.ERROR)
            time.sleep(3)
            continue
    
    # 收盘清理
    t2_msg = f"📌 T2 收盘 關停T2線程"
    utils.output_msg_log(t2_msg, logger, logging.INFO)
    utils.global_state.update_specific_field("T2_msg", t2_msg, {"color": "green"})
    return