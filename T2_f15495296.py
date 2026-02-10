                  }.get(action_type, action_type)
                    
                    utils.output_msg_log(
                        f"\n{emoji} {action_desc}成功 | 时间:{signal_time} | "
                        f"合约:{CONTRACT_CODE} | 价格:{price:.1f}",
                        logger
                    )
                    utils.global_state.g_position = 0
                    
                    # 查询最终账户状态
                    if action_type in ["take_profit", "stop_loss"]:
                        final_account = spfapi.get_account()
                        if final_account:
                            utils.output_msg_log(f"📊 账户净值:{final_account['账户净值']}", logger)
                
                return True
            else:
                utils.output_msg_log(f"❌ {position_str or action_type}下单失败", logger)
                return False
                
        except Exception as e:
            utils.output_msg_log(f"❌ 下单异常:{str(e)}", logger)
            return False
    
    # 信号处理函数 ----------------------------------------------------------#
    def handle_open_position(signal_data, signal_time, account_info, action_type):
        """开仓信号处理（兼容新旧格式）"""
        if utils.global_state.g_position != 0:
            utils.output_msg_log(f"⚠️ 非空仓状态，跳过开仓信号", logger)
            return False
        
        entry_price = parse_signal_price(signal_data, action_type)
        if entry_price == 0.0:
            return False
        
        position_str = "多头" if action_type == "buy" else "空头"
        
        if not check_margin(account_info, signal_time, position_str):
            return False
        
        bs = "B" if action_type == "buy" else "S"
        return execute_order(bs, entry_price, signal_time, action_type, position_str)
    
    def handle_close_position(signal_data, signal_time, action_type):
        """平仓信号处理（兼容新旧格式）"""
        if utils.global_state.g_position == 0:
            utils.output_msg_log(f"⚠️ 空仓状态，跳过{action_type}信号", logger)
            return False
        
        close_price = parse_signal_price(signal_data, action_type)
        if close_price == 0.0:
            utils.output_msg_log(f"⚠️ {action_type}信号缺少有效价格", logger)
            return False
        
        position_str = "多头" if utils.global_state.g_position == 1 else "空头"
        bs = "S" if utils.global_state.g_position == 1 else "B"
        
        return execute_order(bs, close_price, signal_time, action_type, position_str)
    
    def handle_clear_position(signal_data, signal_time):
        """强制清仓信号处理"""
        if utils.global_state.g_position == 0:
            utils.output_msg_log(f"⚠️ 已是空仓状态，无需清仓", logger)
            return False
        
        position_str = "多头" if utils.global_state.g_position == 1 else "空头"
        bs = "S" if utils.global_state.g_position == 1 else "B"
        
        # 使用当前最新价格
        with utils.global_state.g_tick_lock:
            clear_price = utils.global_state.g_latest_tick_price
        
        if clear_price == 0.0:
            utils.output_msg_log(f"⚠️ 无法获取有效价格，使用最后价格", logger)
            clear_price = utils.global_state.g_latest_tick_price
        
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
            # 阻塞等待信号
            signal_data = utils.global_state.q_t4_to_t2.get(block=True, timeout=5)
            utils.global_state.q_t4_to_t2.task_done()
            
            # 解析信号
            signal_type = signal_data.get("signal_type")
            if not signal_type:
                utils.output_msg_log(f"⚠️ 收到无类型信号:{signal_data}", logger)
                continue
            
            timestamp = signal_data.get("timestamp", int(time.time() * 1000))
            signal_time = datetime.datetime.fromtimestamp(timestamp / 1000).strftime("%Y-%m-%d %H:%M:%S")
            
            utils.output_msg_log(f"📨 收到信号 | 类型:{signal_type} | 时间:{signal_time}", logger)
            
            # 处理信号
            with utils.global_state.g_position_lock:
                # 开仓信号需要账户信息
                account_info = None
                if signal_type in ["buy", "sell"]:
                    account_info = spfapi.get_account()
                
                handler = signal_handlers.get(signal_type)
                utils.global_state.update_specific_field("T2_msg", "下单中...", {"color": "orange", "blink": True})
                if handler:
                    success = handler(signal_data, signal_time, account_info)
                    if success:
                        utils.output_msg_log(f"✅ 信号处理成功", logger)
                        utils.global_state.update_specific_field("T2_msg", "✅ 下单成功",{"color": "green"})
                    else:
                        utils.output_msg_log(f"❌ 信号处理失败", logger)
                        utils.global_state.update_specific_field("T2_msg", "❌ 下单失败",{"color": "red"})
                else:
                    utils.output_msg_log(f"⚠️ 未知信号类型:{signal_type}", logger)
            
            # 心跳日志（每5分钟）
            heartbeat_counter += 1
            if heartbeat_counter >= 300:  # 5分钟（300秒）
                with utils.global_state.g_position_lock:
                    position = utils.global_state.g_position
                position_str = {1: "多头", -1: "空头", 0: "空仓"}.get(position, "未知")
                utils.output_msg_log(f"💓 T2运行中 | 持仓:{position_str} | 队列大小:{utils.global_state.q_t4_to_t2.qsize()}", logger)
                heartbeat_counter = 0
                
        except queue.Empty:
            # 队列空时检查持仓状态（用于调试）
            if heartbeat_counter % 60 == 0:  # 每分钟检查一次
                with utils.global_state.g_position_lock:
                    position = utils.global_state.g_position
                # utils.output_msg_log(f"⏳ T2等待信号 | 当前持仓:{position}", logger)
            continue
            
        except Exception as e:
            utils.output_msg_log(f"❌ T2异常:{str(e)}", logger, logging.ERROR)
            time.sleep(3)
            continue
    
    # 收盘清理
    t2_msg = f"📌 T2 收盘 關停T2線程"
    utils.output_msg_log(t2_msg, logger, logging.INFO)
    return    
