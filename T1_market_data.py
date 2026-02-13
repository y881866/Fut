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
def _generate_kline(minute_end_time, ticks, prev_close):    # 生成1分K線
    # Args:
    #    minute_end_time: 該分鐘的結束時間
    #    ticks: 該分鐘內的tick列表 [(ts, price, qty), ...]
    #    prev_close: 前一根K線的收盤價（用於補全空K線）
    # Returns: kline dict 或 None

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
def _getdata_from_db(spfapi, d_str):                        # 從數據表讀取指定日期的分K歷史數據
    utils.global_state.g_prev_close = spfapi.get_y_close(d_str)  # 取得 昨日收盤價   
    df = utils.load_data_from_db(s_date=d_str, e_date=d_str )
    # df:colume  ['dt0','Open','High','Low','Close','Volume'] 
    time_price_pairs = [ (0, 'Open'), (15, 'High'), (30, 'Low'), (45, 'Close')]
    for kline in df.to_dict('records'):
        try:
            time.sleep(0.5)
            qty0 = int(kline['Volume']//4)
            for i, (seconds, price_key) in enumerate(time_price_pairs):
                dt0 = kline['dt0'] + datetime.timedelta(seconds=seconds)
                pri0= kline[price_key]
                tick0 = [dt0, pri0, qty0]
                spfapi.t_que.put(tick0)
        except:
            continue
    return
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
    if global_params.simu:
        d_str = global_params.simu_date.strftime('%Y-%m-%d')    # 從數據表讀取指定日期的分K歷史數據
        _getdata_from_db(spfapi,d_str) 
    t_str =utils.global_state.g_latest_tick_dt0.strftime('%H:%M:%S')
    msg0=f"✅ T1啟動中({t_str})..."
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T1_mg1", msg0)
    t1 = global_params.t1
    t0 = global_params.t0
    logger = logging.getLogger('T1_PROC')
    # 統計變量
    tick_count = 0          # tick總筆數
    qty_minute = 0          # 當分鐘成交量
    qty_total = 0           # 總成交量
    # K線生成相關
    tick_buffer = []        # 當前分鐘的tick緩衝區 [(ts, price, qty), ...]
    last_kline = None       # 上一根K線（用於補全）
    last_close_price = None # 上一根K線收盤價（用於補全空K線）
    # 計算當前分鐘的結束時間點
    now = datetime.datetime.now()
    if spfapi.simu: now = t0.tm_0845 
    if now <= t0.tm_0845:    # 準時啟動程序
        current_minute_end = t0.tm_0845 + datetime.timedelta(minutes=1)
    else:                   # 錯過時間啟動程序 須補上遺失k線數據
        # pass 回補作業 待補上 
        current_minute_end = now.replace(second=0, microsecond=0) + datetime.timedelta(minutes=1)
    t_str =utils.global_state.g_latest_tick_dt0.strftime('%H:%M:%S')
    t_str1=(current_minute_end - datetime.timedelta(minutes=1)).strftime('%H:%M:%S')
    msg0 = f"✅ T1運行中({t_str})... | 首根K線:{t_str1}"                    # 對齊到下一分鐘整點
    utils.output_msg_log(msg0, logger)
    utils.global_state.update_specific_field("T1_mg1", msg0, {"color": "green"})
    if not spfapi.simu: 
        utils.global_state.g_prev_refence = spfapi.get_prev_refence()       # 實盤 取得昨日參考價   
    last_gui_update = t0.tm_0845 - datetime.timedelta(seconds=15)           # GUI更新節流  
    # 主循環
    while not utils.global_state.flg_close:
        if datetime.datetime.now() > t0.tm_t1_end:
            utils.output_msg_log(f"⏰ T1 結束時間已到 ({t0.tm_t1_end.strftime('%H:%M')})，自動結束", logger)
            break
        try:
            # 從tick隊列獲取數據
            tick0 = spfapi.t_que.get(block=True, timeout=0.1)
            #print(tick0)
            dt0, pri0, qty0 = tick0     # dt0 是 datetime.datetime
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
                t_str =utils.global_state.g_latest_tick_dt0.strftime('%H:%M:%S')
                utils.global_state.update_specific_field("T1_mg1", f"💓 T1運行中({t_str})...")
            # 將tick加入當前分鐘緩衝區
            tick_buffer.append((dt0, pri0, qty0))
            # GUI更新（每秒最多更新一次）
            if dt0 - last_gui_update >= datetime.timedelta(seconds=1):
                utils.global_state.update_specific_field("T1_pri", f"pri:{pri0:>6}   Vol:{qty_minute:>6}")
                utils.global_state.update_specific_field("T1_tik", f"tks:{tick_count:>6}   que:{utils.global_state.q_kline.qsize():>6}")
                last_gui_update = dt0
        except queue.Empty:
            # 隊列空時，檢查是否需要補全K線（長時間無tick）
            #now = datetime.datetime.now()
            now = utils.global_state.g_latest_tick_dt0
            if now >= current_minute_end and last_close_price is not None:
                # 超過當前分鐘結束時間且有前收盤價，補全空K線
                current_minute_end, last_close_price = _process_minute_transition(now, tick_buffer, current_minute_end, last_close_price)
            continue
        except Exception as e:
            utils.global_state.update_specific_field("T1_mg1", f"錯誤: {str(e)[:20]}", {"color": "red", "blink": True})
            utils.output_msg_log(f"❌ T1異常：{e}", logger, logging.ERROR)
            import traceback
            traceback.print_exc()
            time.sleep(1)
    # 收盤處理：輸出最後一根K線
    if tick_buffer:
        _flush_kline(current_minute_end, tick_buffer, last_close_price)
    msg0 = f"📌 T1 收盤 | 總tick:{tick_count} | 總成交量:{qty_total} | q_kline:{utils.global_state.q_kline.qsize()}條"
    utils.global_state.update_specific_field("T1_mg1", msg0, {"color": "gray"})
    utils.output_msg_log(msg0, logger)
    return
