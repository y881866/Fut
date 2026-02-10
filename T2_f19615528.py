ck_lock:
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
        "clear_position": lambda data, time, _: handle_clear_position(data, time)
    }
    
    # 心跳日志计数器（每5分钟记录一次）
    heartbeat_counter = 0
    
    # 主循环 --------------------------------------------------------------#
    while not utils.global_state.flg_close:
        try:
            heartbeat_counter += 1
            # 🎯 每60秒記錄一次心跳
            if heartbeat_counter % 60 == 0:
                utils.output_msg_log(f"💓 T2心跳 | 循環次數:{heartbeat_counter} | 隊列大小:{utils.global_state.q_t4_to_t2.qsize()}", logger)
            try:    # 阻塞方式 等待信号
                signal_data = utils.global_state.q_t4_to_t2.get(block=True, timeout=1)
            except queue.Empty:
                continue  # # 🎯 隊列空是正常情況，直接繼續循環  不要記錄錯誤，不要sleep！



                utils.global_state.q_t4_to_t2.task_done()
            
            # 解析信号
            signal_type = signal_data.get("signal_type")
            if not signal_type:
                utils.output_msg_log(f"⚠️ 收到无类型信号:{signal_data}", logger)
                continue
            
            timestamp = signal_data.get("timestamp", int(time.time() * 1000))
            signal_time = datetime.datetime.fromtimestamp(timestamp / 1000).strftime("%Y-%m-%d %H:%M:%S")
            
            utils.output_msg_log(f"📨 收到T4信号 | 类型:{signal_type} | 时间:{signal_time}", logger)
            
            # 显示信号详情
            if signal_type in ["buy", "sell"]:
                entry_price = signal_data.get("entry_price") or signal_data.get("price", 0.0)
                take_profit = signal_data.get("take_profit", 0.0)
                stop_loss = signal_data.get("stop_loss", 0.0)
                utils.output_msg_log(f"📋 信号详情 | 入场:{entry_price:.1f} | 止盈:{take_profit:.1f} | 止损:{stop_loss:.1f}", logger)
            
            # 处理信号
            utils.global_state.update_specific_field("T2_msg", "下单中...", {"color": "orange", "blink": True})
            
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
                
        except queue.Empty:
            # 队列空时检查持仓状态
            if heartbeat_counter % 60 == 0:  # 每分钟检查一次
                with utils.global_state.g_position_lock:
                    position = utils.global_state.g_position
                utils.output_msg_log(f"⏳ T2等待信号 | 当前持仓:{position}", logger)
            continue
            
        except Exception as e:
            utils.output_msg_log(f"❌ T2异常:{str(e)}", logger, logging.ERROR)
            time.sleep(3)
            continue
    
    # 收盘清理
    t2_msg = f"📌 T2 收盘 關停T2線程"
    utils.output_msg_log(t2_msg, logger, logging.INFO)
    utils.global_state.update_specific_field("T2_msg", t2_msg, {"color": "green"})
    return
