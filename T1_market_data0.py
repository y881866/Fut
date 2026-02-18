# 名稱:         T1_market_data.py T1数据获取模块 
# 功能:         日盘即时行情tick + 分K生成 + 向T4传送数据(Queue)
# 版本:         _02:2025/12/27 (从y_RT_trade_02.py拆分，全局变量迁移到GlobalState)
#              _03:2026/01/04 (精简代码，合并日志)
#              _04:2026/01/06 (修复夜盘K线获取失败问题)
#              _05:2026/01/06 (修复永丰金API时间戳处理，纳秒转秒)
#              _06:2026/01/06 (夜盤數據 增加向前搜索逻辑，处理周一和放假日后交易日)
#              _07:2026/01/07 (除錯 加入t_dequ.append(tick0))
#              _08:2026/01/20 (重寫proc_tick函數，修正K線生成邏輯)
#              _09:2026/02/04 (增加回補K線功能)
# 版本:         _10:2026/02/11 註記 (幸運未被刪除)
import logging
import collections
import datetime
import time
import queue
import sys
import os
import Class_utils as utils
logger = logging.getLogger('T1_PROC')
# 輔助函數 ------------------------------------------------------------------#
def _generate_simulated_ticks(spfapi, d_str):               # 從數據表讀取指定日期的分K歷史數據,產生模擬 tick 的 generator
    df = utils.load_data_from_db(s_date=d_str, e_date=d_str)
    if df.empty:
        raise utils.DataError(f"模擬數據為空: {d_str}")
    time_price_pairs = [(0, 'Open'), (15, 'High'), (30, 'Low'), (45, 'Close')]   
    for kline in df.to_dict('records'):
        if not all(k in kline for k in ['dt0', 'Volume', 'Open', 'High', 'Low', 'Close']):
            raise utils.DataError(f"K線資料缺少必要欄位: {kline}")
        qty0 = int(kline['Volume'] // 4)
        for seconds, price_key in time_price_pairs:
            dt0 = kline['dt0'] + datetime.timedelta(seconds=seconds)
            pri0 = kline[price_key]
            yield [dt0, pri0, qty0]  
def _generate_historical_ticks(spfapi, s_time, e_time):     # 產生歷史 tick 的 generator（實盤回補用）
    today_str = s_time.strftime('%Y-%m-%d')
    # 用 api.ticks 取得歷史資料
    ticks = spfapi.api.ticks(
        contract=spfapi.api.Contracts.Futures.MXF[spfapi.code],
        date=today_str,
        query_type=sj.constant.TicksQueryType.RangeTime,
        time_start=s_time.strftime('%H:%M:%S'),
        time_end  =e_time.strftime('%H:%M:%S')    )    
    for i in range(len(ticks.ts)):
        tick_time = pd.to_datetime(ticks.ts[i], unit='ns').to_pydatetime()
        tick_data = [tick_time, int(ticks.close[i]), ticks.volume[i]]
        yield tick_data
def _generate_kline(minute_end_time, ticks, prev_close):    # 生成1分K線
    # Args:
    #    minute_end_time: 該分鐘的結束時間
    #    ticks: 該分鐘內的tick列表 [(ts, price, qty), ...]
    #    prev_close: 前一根K線的收盤價（用於補全空K線）
    # Returns: kline dict 或 None
    if ticks is None:
        raise utils.DataError("ticks 為 None")
    # K線時間標誌= 這分鐘開始時間（例如 08:45:00 代表 08:45:00~08:45:59 的K線）
    minute_start_time = minute_end_time - datetime.timedelta(minutes=1)
    dt0 =  minute_start_time
    # ts_seconds = int(minute_start_time.timestamp())
    if ticks and len(ticks) > 0:
        # 有tick數據：正常生成K線
        prices = [t[1] for t in ticks]
        volumes = [t[2] for t in ticks]
        kline = {
            't' : dt0,                  # 時間(datetime.datetime)
            'o' : prices[0],            # 開盤價 = 第一筆tick價格
            'h' : max(prices),          # 最高價
            'l' : min(prices),          # 最低價
            'c' : prices[-1],           # 收盤價 = 最後一筆tick價格
            'v' : sum(volumes)          # 成交量
        }
    elif prev_close is not None:
        # 無tick數據但有前一根K線：補全空K線
        kline = {
            't' : dt0,
            'o' : prev_close,           # 開高低收都等於前收盤價
            'h' : prev_close,
            'l' : prev_close,
            'c' : prev_close,
            'v' : 0                     # 成交量為0
        }
    else:
        # 無tick也無前一根K線：無法生成
        return None
    return kline
# --------------------------------------------------------------------------#
def T1_get_market_data(spfapi, global_params):              # T1主函數：即時行情tick接收 + 1分K生成 + 向T4傳送數據
    def _flush_kline(minute_end_time, ticks, prev_close):   # 輸出K線到隊列並更新狀態
        # Returns:  新的 last_close_price
        nonlocal last_kline
        minute_start_time = minute_end_time - datetime.timedelta(minutes=1)
        kline = _generate_kline(minute_end_time, ticks, prev_close)
        if kline is None:
            time_str = minute_start_time.strftime('%H:%M:%S')
            utils.output_msg_log(f"⚠️ 無法生成K線 | 時間:{time_str} | 無tick且無前收盤價", logger, logging.WARNING)
            return prev_close
        # 輸出到隊列
        if utils.global_state.q_kline.full():
            time_str = minute_start_time.strftime('%H:%M:%S')
            utils.output_msg_log(f"⚠️ q_kline已滿，丟棄K線:{time_str}", logger, logging.WARNING)
        else:
            try:
                utils.global_state.q_kline.put(kline, timeout=0.5)  # 加入到 q_kline   提供給 T4
                utils.global_state.gui_kline_append(kline)          # 加入到 gui_kline 提供給 T5
                time_str = minute_start_time.strftime('%H:%M')
                #is_empty = " *補全" if kline['v'] == 0 else ""
                msg0 = f"📊 {time_str}|開:{kline['o']} 高:{kline['h']} 低:{kline['l']} 收:{kline['c']} 量:{kline['v']}"
                utils.output_msg_log(msg0, logger)
                utils.global_state.update_specific_field("T1_1mk", msg0)
            except queue.Full:
                utils.output_msg_log(f"⚠️ q_kline放入超時", logger, logging.WARNING)
        last_kline = kline.copy()
        return kline['c']  # 返回新的收盤價
    def _process_minute_transition(dt0, tick_buffer, current_minute_end, last_close_price):
        # 處理分鐘切換：可能需要生成多根K線（處理跳空情況）
        # Args:
        #    dt0: 當前tick的時間 (datetime.datetime)
        #    tick_buffer: 當前緩衝區的ticks
        #    current_minute_end: 當前分鐘的結束時間
        #    last_close_price: 上一根K線收盤價
        # Returns: (new_minute_end, new_last_close_price)

        new_close = last_close_price
        # 生成所有需要的K線（包括中間跳過的空K線）
        while dt0 >= current_minute_end:
            # 如果tick在當前分鐘結束後，先輸出當前分鐘的K線
            new_close = _flush_kline(current_minute_end, tick_buffer, new_close)
            tick_buffer.clear()  # 清空緩衝區
            # 移動到下一分鐘
            current_minute_end += datetime.timedelta(minutes=1)
            # 檢查是否需要結束
            if utils.global_state.flg_close:
                break
        return current_minute_end, new_close
    #-----------------------------------------------------------------------
    # 判斷是否從 檔案讀取歷史數據
    t1 = global_params.t1
    t0 = global_params.t0  
    logger = logging.getLogger('T1_PROC')
    # 統計變量
    tick_count = 0          # tick總筆數
    qty_minute = 0          # 當分鐘成交量
    qty_total  = 0           # 總成交量
    last_pri   = 0
    last_qty_minute  = 0
    last_tick_count  = 0
    last_stat_update = t0.tm_0845
    last_gui_update  = t0.tm_0845 - datetime.timedelta(seconds=15) 
    # K線生成相關
    tick_buffer = []        # 當前分鐘的tick緩衝區 [(ts, price, qty), ...]
    last_kline = None       # 上一根K線（用於補全）
    last_close_price = None # 上一根K線收盤價（用於補全空K線）
    # 設定 當前分鐘的結束時間點
    current_minute_end = t0.tm_0845 + datetime.timedelta(minutes=1)
    msg0=f"✅ T1啟動中({utils.get_tstr(global_params)})..."
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T1_mg1", msg0)
    # ✅ 新增：資料來源模式
    use_hist = False      # 是否正在回補歷史
    hist_gen = None       # 歷史回補 generator
    tick_gen = None       # 模擬盤 歷史數據

    if global_params.simu:                                              # 模擬盤  載入歷史分K數據
        d_str = global_params.simu_date.strftime('%Y-%m-%d') 
        utils.global_state.g_prev_refence = spfapi.get_y_close(d_str)   # 取得 昨日收盤價
        tick_gen = _generate_simulated_ticks(spfapi, d_str)             # 建立 generator 
    else:
        utils.global_state.g_prev_refence = spfapi.get_prev_refence()   # 實盤 取得昨日參考價
        now=datetime.datetime.now()
        if  now > t0.tm_0845:           # 正式盤 數據回補
            msg0 = f"🔄 回補歷史資料 {t0.tm_0845.strftime('%H:%M')} ~ {now.strftime('%H:%M')}"
            utils.output_msg_log(msg0, logger)
            utils.global_state.update_specific_field("T1_mg1", msg0)
            hist_gen = _generate_historical_ticks(spfapi, t0.tm_0845, now)
            use_hist = True             # 先從歷史開始
    last_processed_time = t0.tm_0845
    # 主循環
    while not utils.global_state.flg_close:
        if utils.get_current_time(global_params) > t0.tm_t1_end:
            msg0 = f"⏰ T1 結束時間已到 ({t0.tm_t1_end.strftime('%H:%M')})，自動結束"
            utils.output_msg_log(msg0, logger)
            utils.global_state.update_specific_field("T1_mg1", msg0)
            break
        try: 
            # 取得 tick0
            if use_hist:                        # 先處理歷史回補（如果有）
                try:
                    tick0 = next(hist_gen)      # 回補數據 tick 
                except StopIteration:           # 歷史取完了，切換到即時
                    logger.info("✅ 歷史資料回補完成，切換至即時行情")
                    use_hist = False
                    continue
            else:                               # 沒有歷史回補，正常從隊列取
                if global_params.simu:          # 模擬盤
                    try:
                        tick0 = next(tick_gen)
                        time.sleep(0.05)
                    except StopIteration:
                        msg0 = "🏁 模擬數據播放完畢"
                        utils.global_state.update_specific_field("T1_1mk", msg0)
                        utils.output_msg_log(msg0, logger)
                        break
                else:
                    # 實盤即時行情
                    tick0 = spfapi.t_que.get(block=True, timeout=0.1)            
            # 格式檢查 tick0
            if not isinstance(tick0, (list, tuple)) or len(tick0) != 3:
                raise utils.DataError(f"tick 格式錯誤: {tick0}")
            # 拆解 tick0
            dt0, pri0, qty0 = tick0
            if not isinstance(dt0, datetime.datetime):      # 時間格式檢查
                raise utils.DataError(f"tick 時間格式錯誤: {type(dt0)}")
            if dt0 <= last_processed_time:                  # 時間重複檢查（最後一道防線）
                continue     # 如果是重複的 tick，跳過
            # last_processed_time = dt0 
            if not isinstance(pri0, (int, float)) or pri0 <= 0:  # 價格檢查（可以容錯）
                utils.output_msg_log(f"⚠️ tick 價格異常: {pri0}，跳過", logger, logging.WARNING)
                continue  # 跳過這個 tick，不 raise
            # 數量檢查（可以容錯）
            if not isinstance(qty0, (int, float)) or qty0 < 0:
                utils.output_msg_log(f"⚠️ tick 數量異常: {qty0}，跳過", logger, logging.WARNING)
                continue  # 跳過這個 tick，不 raise
            # 更新統計
            tick_count += 1
            qty_minute += qty0
            qty_total += qty0
            # 更新全局最新tick（供T4使用）
            utils.global_state.g_latest_tick_dt0 = dt0
            utils.global_state.g_latest_tick_price = pri0
            if pri0 > utils.global_state.g_latest_tick_pri_h :  utils.global_state.g_latest_tick_pri_h = pri0 
            if pri0 < utils.global_state.g_latest_tick_pri_l :  utils.global_state.g_latest_tick_pri_l = pri0 
            # 檢查是否跨分鐘
            if dt0 >= current_minute_end:
                # 跨分鐘：處理分鐘切換
                current_minute_end, last_close_price = _process_minute_transition(dt0, tick_buffer, current_minute_end, last_close_price)
                qty_minute = qty0  # 重置分鐘成交量
                utils.global_state.update_specific_field("T1_mg1", f"💓 T1運行中({utils.get_tstr(global_params)})...")
            # 將tick加入當前分鐘緩衝區
            tick_buffer.append((dt0, pri0, qty0))
            # GUI更新（每秒最多更新一次）
            if dt0 - last_gui_update >= datetime.timedelta(seconds=1):
                # 只在數值有變化時才更新
                if pri0 != last_pri or qty_minute != last_qty_minute:
                    utils.global_state.update_specific_field("T1_pri", f"現價:{pri0:>6}  量:{qty_minute:>4}")
                    last_pri = pri0
                    last_qty_minute = qty_minute
                # 每 5 秒更新一次 tick 統計（變化較慢）
                if tick_count - last_tick_count >= 100 or (dt0 - last_stat_update).seconds >= 5:
                    utils.global_state.update_specific_field("T1_tik", f"tks:{tick_count:>6}  que:{utils.global_state.q_kline.qsize():>3}")
                    last_tick_count = tick_count
                    last_stat_update = dt0
        except queue.Empty:
            # 隊列空時，檢查是否需要補全K線（長時間無tick）
            #now = datetime.datetime.now()
            now = utils.global_state.g_latest_tick_dt0
            if now >= current_minute_end and last_close_price is not None:
                # 超過當前分鐘結束時間且有前收盤價，補全空K線
                current_minute_end, last_close_price = _process_minute_transition(now, tick_buffer, current_minute_end, last_close_price)
            continue
        except utils.DataError as e:                # ✅ 新增：數據錯誤處理
            utils.output_msg_log(f"⚠️ 數據錯誤: {e}", logger, logging.WARNING)
            utils.global_state.update_specific_field("T1_mg1", f"數據錯誤", {"color": "orange"})
            time.sleep(0.1)
            continue
        except utils.APIInitializationError as e:   # ✅ 新增：API錯誤處理
            utils.output_msg_log(f"❌ API錯誤: {e}", logger, logging.ERROR)
            utils.global_state.update_specific_field("T1_mg1", f"API錯誤", {"color": "red", "blink": True})
            utils.global_state.flg_close = True
            break
        except Exception as e:                       # ✅ 新增：未知錯誤時停止
            utils.global_state.update_specific_field("T1_mg1", f"錯誤: {str(e)[:20]}", {"color": "red", "blink": True})
            utils.output_msg_log(f"❌ T1異常：{e}", logger, logging.ERROR)
            import traceback
            traceback.print_exc()
            utils.global_state.flg_close = True
            break
    # 收盤處理：輸出最後一根K線
    if tick_buffer:
        _flush_kline(current_minute_end, tick_buffer, last_close_price)
    msg0 = f"📌 T1線程結束({utils.get_tstr(global_params)}) |總tick:{tick_count}|總成交量:{qty_total}|q_kline:{utils.global_state.q_kline.qsize()}條"
    utils.global_state.update_specific_field("T1_mg1", msg0, {"color": "gray"})
    utils.output_msg_log(msg0, logger)
    return
