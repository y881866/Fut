# 名稱:         T4_strategy.py  
# 功能:         T4 策略執行引擎（類別版）
# 版本:         _07:20260219 (重構為類別，支援策略抽換/AI接口/回測匯出)
# -------------------------------------------------------------------------#

import logging
import time
import queue
import datetime
import os
import yaml
import importlib
import pandas as pd
import Class_utils as utils
from Class_utils import StrategyConstants as Const

class T4Engine:                 # T4 策略執行引擎
    # 三大目標：
    #       1. 策略抽換 - 可傳入不同策略類別
    #       2. AI 接口預留 - 可插拔 AI 模組
    #       3. 回測轉移 - 可匯出交易記錄供 backtrader 優化   
    def __init__(self, global_params, gui, strategy_class=None, config_path=None):      # 初始化 T4 引擎
        # Args: global_params: 全域參數
        #       gui: GUI 實例
        #       strategy_class: 策略類別（可選，若無則從 config 載入）
        #       config_path: 設定檔路徑（可選，預設為 strategies/config_orb.yaml）
        self.logger = logging.getLogger('T4_PROC')
        self.global_params = global_params
        self.gui = gui
        self.context = utils.StrategyContext(self.logger, global_params)
        # 載入策略（支援動態傳入）
        self.strategy = self._load_strategy(strategy_class, config_path)
        # 策略狀態
        self.last_open_action = None
        #self.last_heartbeat = time.time()
        # ===== 目標2：AI 接口預留 =====
        self.ai_module = None
        self.news_analyzer = None
        self.warning_system = None
        # ===== 目標3：回測資料收集 =====
        self.trade_history = []      # 所有交易記錄
        self.equity_curve = []       # 淨值曲線（每根K線記錄一次）
        self.logger.info(f"✅ T4Engine 初始化完成 | 策略:{self.strategy.name}")
    # 1. 策略載入
    def _load_strategy(self, strategy_class=None, config_path=None):                    # 載入策略（支援直接傳入類別或從設定檔載入）
        # 情況1：直接傳入策略類別
        if strategy_class is not None:
            self.logger.info(f"📥 使用傳入的策略類別: {strategy_class.__name__}")
            return strategy_class(self.context)
        # 情況2：從設定檔載入（預設行為）
        if config_path is None:
            config_path = self.global_params.yaml
            #config_path = os.path.join(os.path.dirname(__file__), 'strategies', 'config_orb.yaml')
        self.logger.info(f"📥 從設定檔載入策略: {config_path}")
        return self._load_strategy_from_config(config_path)
    def _load_strategy_from_config(self, config_path):                                  # 從 YAML 設定檔載入策略（原 load_strategy_from_config 函數搬過來）"""
        # 1. 讀取 YAML
        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                config = yaml.safe_load(f)
        except Exception as e:
            self.logger.error(f"❌ 讀取設定檔失敗: {e}")
            raise
        # 2. 檢查必要區塊
        if 'strategy_loader' not in config:
            raise KeyError("❌ 設定檔缺少 'strategy_loader' 區塊")
        if 'strategy' not in config:
            raise KeyError("❌ 設定檔缺少 'strategy' 區塊")
        # 3. 取得 loader 資訊
        loader = config['strategy_loader']
        module_path = loader.get('module')
        class_name = loader.get('class')
        if not module_path or not class_name:
            raise ValueError("❌ 'strategy_loader' 必須包含 module 和 class")
        # 4. 動態導入策略類別
        try:
            module = importlib.import_module(module_path)
            strategy_class = getattr(module, class_name)
            self.logger.info(f"✅ 動態導入成功: {module_path}.{class_name}")
        except (ImportError, AttributeError) as e:
            self.logger.error(f"❌ 導入策略失敗: {e}")
            raise
        # 5. 建立策略實例
        try:
            strategy = strategy_class(self.context)
            self.logger.info(f"✅ 策略實例建立: {getattr(strategy, 'name', class_name)}")
        except Exception as e:
            self.logger.error(f"❌ 建立策略實例失敗: {e}")
            raise
        # 6. 設定參數
        strategy_params = config['strategy']
        strategy.set_params(strategy_params)
        self.logger.info(f"✅ 參數已透過 set_params 設定完成")
        return strategy
    # 2. AI 接口（目標2）
    def enable_ai(self, ai_config):                                                     # 啟用 AI 模組（預留接口）
        self.logger.info("🤖 AI 模組啟用（預留接口）")
        # TODO: 實作 AI 整合
        # self.ai_module = DeepSeekModule(ai_config)
        # self.news_analyzer = NewsSentimentAnalyzer(ai_config)
        # self.warning_system = StrategyWarningSystem(ai_config)
        pass
    def _get_ai_signal(self, kline):                                                    # 取得 AI 輔助信號（預留）
        if self.ai_module:
            # return self.ai_module.analyze(kline)
            pass
        return None
    # 3. 回測資料匯出（目標3）
    def export_for_backtest(self):                                                      # 匯出交易記錄供 backtrader 參數優化
        self.logger.info("📊 匯出交易記錄供回測使用")
        return {
            'trades': pd.DataFrame(self.trade_history) if self.trade_history else pd.DataFrame(),
            'parameters': self.strategy.get_params(),
            'equity_curve': pd.DataFrame(self.equity_curve) if self.equity_curve else pd.DataFrame(),
            'strategy_name': self.strategy.name
        }
    def _record_trade(self, signal, success, actual_price=None):                        # 記錄交易（供回測使用）
        trade_record = {
            'timestamp': signal.get('timestamp'),
            'datetime': datetime.datetime.fromtimestamp(signal.get('timestamp', 0)/1000),
            'action': signal.get('action'),
            'signal_price': signal.get('price'),
            'actual_price': actual_price or signal.get('price'),
            'reason': signal.get('reason'),
            'success': success
        }
        self.trade_history.append(trade_record)
    # 4. 核心功能（原輔助函數搬過來）
    def _wait_for_order_result(self, expected_pos, timeout=10):                         # 等待下單結果（原 wait_for_order_result 函數）
        logger = self.logger
        start_time = time.time()
        logger.info(f"⏳ 等待下單結果 | 預期持倉:{expected_pos}")        
        while time.time() - start_time < timeout:
            try:
                report = utils.global_state.q_t3_to_t4.get(timeout=0.1)
                if report['status'] == 'filled':
                    elapsed = time.time() - start_time
                    logger.info(f"✅ 收到成交確認 | 耗時:{elapsed:.2f}秒")
                    return True, '成交', report
                elif report['status'] in ['failed', 'cancelled']:
                    elapsed = time.time() - start_time
                    reason = '委託失敗' if report['status'] == 'failed' else 'IOC未成交'
                    logger.info(f"❌ 收到{reason} | 耗時:{elapsed:.2f}秒")
                    return False, reason, report
                else:
                    logger.debug(f"收到其他回報: {report.get('status')}")
            except queue.Empty:
                current_pos = utils.global_state.g_position
                if current_pos == expected_pos:
                    logger.info(f"✅ 持倉已變更（可能錯過回報）")
                    return True, '持倉已變(備援)', None
                continue    
        logger.error(f"🚨 嚴重異常：下單後{timeout}秒無任何回報！")
        return False, '無回報異常', None
    def _trigger_emergency(self, reason):                                               # 觸發緊急標記（原 _trigger_emergency 函數）
        utils.global_state.emergency_flag = True
        msg = f"🚨 緊急標記啟動 | {reason} | 請人工介入！"
        self.logger.critical(msg)
        utils.global_state.update_specific_field("T0_mg1", msg, {"color": "red", "blink": True})
        utils.global_state.update_specific_field("T0_mg2", "🚫 交易已停止，等待人工處理", {"color": "red"})
        with open("emergency.log", "a") as f:
            f.write(f"{datetime.datetime.now()}: {reason}\n")
    def _handle_signal(self, signal, current_idx, kline_time):                          # 處理信號
        logger = self.strategy.logger
        expected_pos = 1 if signal['action'] == 'open_long' else (-1 if signal['action'] == 'open_short' else 0) 
        # 1. 立即顯示信號
        if signal['action'] in ['open_long', 'open_short']:
            stop_str = f"|止損:{signal['stop']}" if 'stop' in signal else ""
            msg = f"📶 信號:{signal['reason']}|進場:{signal['price']}{stop_str}"
            utils.global_state.update_specific_field("T4_mg31", msg, {"color": "blue"})
        elif signal['action'] == 'close':
            msg = f"📶 信號:{signal['reason']}|出場:{signal['price']}"
            utils.global_state.update_specific_field("T4_mg31", msg, {"color": "blue"})
        # 2. 發送給 T2
        try:
            utils.global_state.q_t4_to_t2.put(signal, block=False)
            logger.info(f"📤 信號發送 | {signal['action']} @ {signal['price']}")
        except queue.Full:
            logger.error("❌ q_t4_to_t2 已滿，信號遺失")
            return self.last_open_action
        # 3. 等待結果
        timeout = getattr(self.global_params, 'order_timeout', 10)
        success, reason, data = self._wait_for_order_result(expected_pos, timeout)
        # 4. 根據結果處理
        #bar_dt = datetime.datetime.fromtimestamp(signal['timestamp'] / 1000)
        if success:
            # ✅ 成交！呼叫策略回呼
            if 'bar_index' not in signal and current_idx is not None:
                signal['bar_index'] = current_idx
            self.strategy.on_confirm_success(signal)
            # 記錄交易（供回測）
            actual_price = data.get('data', {}).get('pri', signal['price']) if data else signal['price']
            self._record_trade(signal, True, actual_price)
            # 更新 GUI
            if signal['action'] in ['open_long', 'open_short']:
                pos_str = "多單" if signal['action'] == 'open_long' else "空單"
                #msg = f"✅ 已建倉|{pos_str}@{signal['price']}"
                msg = f"✅建倉|{pos_str}"
                utils.global_state.update_specific_field("T4_mg32", msg, {"color": "blue"})
                bs = 'buy' if signal['action'] == 'open_long' else 'sell'
                self.gui.add_trade_marker(bar_index=kline_time, price=signal['price'], marker_type=bs)
                
                if data and data.get('data'):
                    actual_price = data['data'].get('pri', signal['price'])
                    logger.info(f"實際成交價: {actual_price}")
                return signal['action']  # 更新 last_open_action
            elif signal['action'] == 'close':
                #msg = f"✅ 已平倉|空倉@{signal['price']}"
                msg = f"✅平倉|空倉"
                utils.global_state.update_specific_field("T4_mg32", msg, {"color": "blue"})
                bs = 'sell' if self.last_open_action == 'open_long' else 'buy'
                self.gui.add_trade_marker(bar_index=kline_time, price=signal['price'], marker_type=bs)
                return self.last_open_action
        else:
            # ❌ 未成交或異常
            self._record_trade(signal, False)
            if reason in ['委託失敗', 'IOC未成交']:
                logger.info(f"📭 {reason} @ {signal['price']}")
                if signal['action'] in ['open_long', 'open_short']:
                    utils.global_state.update_specific_field("T4_mg32", f"❌ 未成交@{signal['price']}", {"color": "gray"})
                else:
                    utils.global_state.update_specific_field("T4_mg32", f"❌ 平倉未成交@{signal['price']}", {"color": "gray"})
            elif reason == '無回報異常':
                error_msg = f"🚨 異常/下單無回報 | {signal['action']}@{signal['price']}"
                utils.global_state.update_specific_field("T4_mg1", error_msg)
                logger.critical(error_msg)
                self._trigger_emergency(f"下單{timeout}秒無回報 | {signal['action']}@{signal['price']}")
            return self.last_open_action
    def _show_summary(self):                                                            # 顯示交易總結（原 _show_summary 函數）
        if hasattr(self.strategy, 'trade_history') and self.strategy.trade_history:
            self.logger.info("="*50)
            self.logger.info("📊 當日交易記錄")
            for i, t in enumerate(self.strategy.trade_history, 1):
                self.logger.info(f"  #{i} | {t['time']} | {t['direction']} | 進:{t['entry']} 出:{t['exit']} | {t['pnl_points']}點")
    def _check_or_queue(self):                                                          # 檢查 OR queue 是否有新值
        try:
            while True:  # 一次把所有累積的 OR 都處理掉
                or_data = utils.global_state.or_queue.get_nowait()
                
                # 不管有效無效，都傳給 GUI（無效的話可以清掉舊線）
                if hasattr(self, 'gui') and self.gui:
                    if or_data.get('valid', False):
                        self.gui.set_or_range(or_data['high'], or_data['low'])
                        self.logger.info(f"📊 OR有效: {or_data}")   
                    else:
                        # 如果無效，可以傳 None 讓 GUI 清掉線
                        self.gui.set_or_range(None, None)
                        self.logger.info(f"📊 OR無效: {or_data}")
                
        except queue.Empty:
            pass
    # 5. 主循環
    def run(self):                                                                      # T4 主循環
        # 顯示啟動訊息
        strategy_name = getattr(self.strategy, 'name', 'Unknown')
        or_start = getattr(self.strategy, 'or_start', 'N/A')
        or_end = getattr(self.strategy, 'or_end', 'N/A')
        self.global_params.yaml
        utils.global_state.update_specific_field("T4_mg1", f"✅ T4啟動中... | 策略:{self.global_params.yaml} " )
        msg0=''
        self.last_open_action = None
        self.last_heartbeat = time.time()
        while not utils.global_state.flg_close:
            # 檢查緊急標記
            if utils.global_state.emergency_flag:
                msg0 = "🚨 緊急標記啟動，T4停止"
                #self.logger.warning(msg0)
                break
            # 檢查結束時間
            if utils.get_current_time(self.global_params) > self.context.t0.tm_t4_end:
                msg0 = f"⏰ T4結束時間到"
                #self.logger.info(msg0)
                break
            # 檢查OR無效
            if not self.strategy.is_trading_enabled():
                msg0 = "🛑 OR無效，停止交易"
                #self.logger.info(msg0)
                #utils.global_state.update_specific_field("T4_mg1", msg0)
                utils.global_state.trading_allowed = False      # 設定全域交易旗標為 False
                break
            # 心跳
            if time.time() - self.last_heartbeat >= Const.HEARTBEAT_INTERVAL:
                msg0 = f"💓 T4運行中({utils.get_tstr(self.global_params)})... | 策略:{self.global_params.yaml} "
                self.logger.info(msg0)
                utils.global_state.update_specific_field("T4_mg1", msg0)
                self.last_heartbeat = time.time()
            # 檢查 OR queue
            self._check_or_queue()
            try:
                # 取得K線
                kline = utils.global_state.q_kline.get(timeout=1)
                utils.global_state.q_kline.task_done()
                # 取得當前持倉
                current_pos = utils.global_state.g_position
                current_idx = len(self.strategy.history_klines) + 1
                # 可選：AI 輔助分析
                ai_signal = self._get_ai_signal(kline)
                if ai_signal:
                    # TODO: 整合 AI 信號與策略信號
                    pass
                # 呼叫策略
                signal = self.strategy.on_kline(kline, current_pos)
                # 處理信號
                if signal:
                    self.last_open_action = self._handle_signal(signal, current_idx, kline['Time']) 
                    if 'stop' in signal:
                        self.gui.set_stop_loss(signal['stop'])
                    # 記錄淨值（供回測）
                    self.equity_curve.append({
                        'timestamp': kline['Time'],
                        'position': current_pos,
                        'price': kline['Close']
                    })
            except queue.Empty:
                continue
            except Exception as e:
                msg0 = f"❌ T4異常: {e}"
                self.logger.error(msg0)
                time.sleep(3)
        # 結束處理
        self._show_summary()
        msg1 = f"📌 T4線程結束({utils.get_tstr(self.global_params)} | {msg0})"
        utils.output_msg_log(msg1, self.logger, logging.INFO)
        utils.global_state.update_specific_field("T4_mg1", msg1, {"color": "gray"})


# ---------------------------------------------------------------------
# 6. 保留原有函數式入口（向後相容）
# ---------------------------------------------------------------------
def T4_strategy(global_params, gui):                                                # 原有函數式入口（向後相容）
    engine = T4Engine(global_params, gui)
    engine.run()
    # 持倉:<function T3_proc_callback.<locals>.get_position at 0x794c6d6406