# 名稱:         Class_SPFAPI.py  完整支援永豐證券/期貨 API 接口，使用 (Sinotrade/Shioaji) version: 1.2.5 (2024-10-01)
# 功能:         涵蓋 連接與登入、行情數據、交易下單、即時回報、帳戶管理/庫存查詢、交易輔助 等功能
# 限制:         Python(3.10.5 64-bit)          
# 版本:         _01:20250515 (新建)
#               _03:20250619 (完成 即時行情/下單/刪單/委託回報/成交回報 測試); 
#               _04:20250801 (新增 期交所相關公用子函數 及 透過永豐API下載歷史數據-轉成1分K線OHLCV);
# --------------------------------------------------------------------------#
import logging
import datetime
import time
import os
import sys
import json
import queue
from typing import Literal
import pandas as pd 
import numpy  as np  
from contextlib import redirect_stdout, redirect_stderr   
import shioaji as sj                   
import Class_utils as utils
logging.getLogger('filelock').setLevel(logging.WARNING)
logging.getLogger("shioaji").setLevel(logging.ERROR)
def silence_shioaji():
    """徹底靜音 shioaji"""
    import logging
    logger = logging.getLogger("shioaji")
    logger.setLevel(logging.CRITICAL + 100)
    logger.handlers.clear()
    logger.propagate = False
    logger.addFilter(lambda record: False)
    # 也處理可能的子 logger
    for name in logging.root.manager.loggerDict:
        if name.startswith("shioaji"):
            logging.getLogger(name).disabled = True

silence_shioaji()

# --------------------------------------------------------------------------#
class SPFAPI:
    def __init__(self,global_params):
        self.logger = logging.getLogger('SPF_API')                          # 建立日誌 SPF_API
        self.order_callback_binded = False 
        self.t_que = queue.Queue()                                          # 即時行情佇列
        self.order_que = queue.Queue()                                      # 委託單 佇列
        self.trade_que = queue.Queue()                                      # 成交單 佇列
        self.global_params = global_params
        self.simu=global_params.simu                                        # 模擬盤參數
        self.contract = None
        self.api = sj.Shioaji(simulation=self.simu)                         # 建立 api 連線 (True 模擬環境 / False 正式環境)
    # 登入(帳號/密碼/憑證/密鑰--------------------------------------------------#
    def proc_login(self):                               # 登入作業  讀取配置數據文件/(CA),(密鑰)   
        CONF_FN = 'confut_001.json'
        path0 = os.path.dirname(os.path.abspath(__file__))                   # 程式所在當前目錄
        config_path = os.path.join(path0, CONF_FN)                           # 全路徑與檔名
        #msg0 = '❌ API 帳號登入作業 失敗. '
        try:
            with open(config_path, "r", encoding="utf-8") as f:              # 讀取CONFIG檔案 
                cnf=json.load(f)
                # 1. 读取密钥（模拟盘仅需api_key + secret_key）
                api_key      = cnf.get("api_key",    "")
                secret_key   = cnf.get("secret_key", "")
                self.db_path = cnf.get("db_path", path0)                            
                ca_passwd    = cnf.get("ca_passwd",  "")
                # 2. 校验核心密钥（模拟盘/正式盘都需要）
                if not secret_key or not api_key:
                    raise utils.ConfigError("配置文件缺少 api_key 或 secret_key")           
                # 临时重定向stdout和stderr以捕获API直接输出的网络连接信息
                with open(os.devnull, 'w') as d, redirect_stdout(d), redirect_stderr(d):
                # 3. 执行登录（模拟盘/正式盘通用）
                    self.accounts = self.api.login(api_key = api_key, secret_key= secret_key, subscribe_trade=True)
                    time.sleep(5)
                # 4. 仅正式盘执行CA激活（模拟盘跳过）
                if not self.simu:                                         
                    ca_path = os.path.join(self.db_path, 'Sinopac.pfx')
                    if not os.path.exists(ca_path):
                        raise utils.ConfigError(f"CA證書文件不存在: {ca_path}")
                    if not ca_passwd:
                        raise utils.ConfigError("正式盤環境缺少 ca_passwd 配置")
                    rtn=self.api.activate_ca(ca_path   = ca_path, ca_passwd = ca_passwd, )
                    if not rtn:  raise utils.APIInitializationError("CA激活失敗")
                    return "✅ API 帳號登入作業(正式盤) 成功"
                else:
                    return "✅ API 登入作業(模擬盤) 成功"
        except utils.TradingSystemError:
            raise
        except Exception as e:
            raise utils.APIInitializationError(f"API登入失敗: {str(e)}")
    def proc_logout(self):                              # 登出作業 (流程)
        self.unsubscribe_MXFcode()        # 解除訂閱  小台指近月商品代號
        time.sleep(5) 
        tick_count = 0
        while not self.t_que.empty():
            try:
                self.t_que.get_nowait()
                tick_count += 1
            except queue.Empty:
                break
        if tick_count > 0:
            utils.output_msg_log(f"🔄 清空了 {tick_count} 個未處理的tick", self.logger, logging.INFO)
        self.unbind_quote_callback()      # 解綁回調函數 (即時行情)
        self.unbind_order_callbacks()     # 解綁回調函數 (委託/成交回報)
        self.api.logout()                 # 登出
        utils.output_msg_log(f"✅ 登出作業 成功",self.logger,logging.INFO)  
    # (即時行情) 取得小台指近月商品代號/訂閱商品代號/綁定回調函數 ---------------------#
    def get_ccode(self):                                # 取得商品代號
        try:
            # 模擬盤-歷史數據 
            if self.simu and self.global_params.simu_date:  # 模擬盤-歷史數據
                today_str = self.global_params.simu_date.strftime('%Y-%m-%d')
                contract  = self.api.Contracts.Futures.MXF.MXFR1
            else:   # 實盤
                today_str = datetime.date.today().strftime('%Y/%m/%d')
                valid_contracts = [ x for x in self.api.Contracts.Futures.MXF  
                                    if (x.code[-2:] not in ["R1", "R2"]) and (x.delivery_date > today_str) ]
                contract = min(valid_contracts, key=lambda x: x.delivery_date)  # 小台指近月 
            self.contract = contract
            self.code=contract.symbol                   # 商品代號(小台指近月)
            utils.global_state.symbol = self.code 
            pri_reference=self.get_prev_reference()     # 在此取得 參考價/昨收價
            utils.output_msg_log(f"✅ 取得 參考價/昨收價 {pri_reference}", self.logger, logging.INFO)
            return(f"✅ 取得 商品代號 成功. {self.code}")
        except utils.TradingSystemError:
            raise
        except Exception as e:
            raise utils.APIInitializationError(f"取得小台指商品代號失敗: {str(e)}")
    def subscribe_MXFcode(self):                        # 訂閱小台指近月商品代號 
        try:
            if self.simu  : return("✅ 模擬盤 不需要訂閱商品檔")
            if self.contract is None : return("✅ 沒有合約 不需要訂閱商品檔")
            with open(os.devnull, 'w') as d, redirect_stdout(d), redirect_stderr(d):
                self.api.quote.subscribe(self.api.Contracts.Futures.MXF[self.code],quote_type = sj.constant.QuoteType.Tick,version = sj.constant.QuoteVersion.v1,)  # 訂閱商品代號 
                time.sleep(3)      
            return f"✅ 訂閱 商品檔 成功. {self.code} "
        except utils.TradingSystemError:
            raise
        except Exception as e:
            raise utils.APIInitializationError(f"❌ 訂閱商品檔 失敗: {str(e)}")
    def unsubscribe_MXFcode(self):                      # 取消訂閱小台指近月商品代號 
        with open(os.devnull, 'w') as d, redirect_stdout(d), redirect_stderr(d):
            self.api.quote.unsubscribe(self.api.Contracts.Futures.MXF[self.code])
            self.api.set_order_callback(lambda stat, msg: None)
            time.sleep(3)
        msg0=f"✅ 取消訂閱商品代號 成功. {self.code} "
        utils.output_msg_log(msg0, self.logger, logging.INFO) 
        return msg0
    def bind_quote_callback(self):                      # 綁定回調函數 (即時行情) 
        if self.simu: return "⏭️ 模擬盤模式，無需綁定行情回調"                                                                       
        def quote_callback(exchange:sj.Exchange, tick:sj.TickFOPv1):    # 回調函數 (即時行情) 
            if self.simu: return
            if (tick.simtrade == 1): return  # 試搓           
            tick_data = [tick.datetime, int(tick.close), tick.volume]   # 閹割了許多功能(其他欄位)
            self.t_que.put(tick_data)                                   # tick.datetime 資料型態是 datetime.datetime
        # 临时重定向stdout和stderr以捕获API直接输出的网络连接信息
        with open(os.devnull, 'w') as d, redirect_stdout(d), redirect_stderr(d):         
            try:       
                self.api.quote.set_on_tick_fop_v1_callback(quote_callback)      # 綁定回調函數
                time.sleep(3)
                return "✅ 綁定 回調函數 (即時行情) 成功."
            except Exception as e:
                raise utils.APIInitializationError(f"綁定即時行情回調失敗: {str(e)}")
    def unbind_quote_callback(self):                    # 解綁回調函數 (即時行情)
        try: 
            with open(os.devnull, 'w') as d, redirect_stdout(d), redirect_stderr(d):      
                self.api.quote.set_on_tick_fop_v1_callback(None)      # 解綁回調函數
                time.sleep(3)
            utils.output_msg_log(f"✅ 解綁回調函數 (即時行情) 成功.", self.logger, logging.INFO)
        except Exception as e:
            utils.output_msg_log(f"❌ 解綁回調函數 (即時行情) 失敗 | 錯誤：{str(e)}",self.logger,logging.ERROR)
    # 下單--------------------------------------------------------------------#
    def proc_send_order(self, bs:Literal['B', 'S'], pri:int, qty:int):      
        contract=self.api.Contracts.Futures.MXF[self.code]   # 交易對象(小台指近月)
        if (pri <= 0) or (qty <= 0): 
            utils.output_msg_log(f'❌ 下單交易價格或數量 錯誤: {self.code}, {bs}, {pri}, {qty} ', self.logger, logging.ERROR)
            return None       
        try:            
            action = {'B': sj.constant.Action.Buy, 'S': sj.constant.Action.Sell}.get(bs)                          
            order = self.api.Order(
                action=action,
                price=pri,
                quantity=qty,
                price_type=sj.constant.FuturesPriceType.LMT,  # 默认使用限价
                order_type=sj.constant.OrderType.IOC,         # 默认使用IOC   ROD
                octype=sj.constant.FuturesOCType.Auto,        # 默认使用自动开平
                account=self.api.futopt_account               # 使用期货期权账户
            )                                                 # 建構訂單
            trade=self.api.place_order(contract, order)       # 下單           
            if self.simu:                                     # 模擬盤：無論 trade 返回什麼，都產生模擬成交回報
                #time.sleep(0.3)
                order_id = trade.order.id if trade else f"SIM_{int(time.time()*1000)}"
                simulated_trade = {
                    "id": order_id,
                    "code": self.code,
                    "bs": bs,
                    "pri": pri,
                    "qty": qty
                }
                self.trade_que.put_nowait(simulated_trade)
                utils.output_msg_log(f"🧪 [模擬盤] 成交回報: {bs} {pri} x {qty} | 單號:{order_id}", self.logger, logging.INFO)
                return order_id
            else:                                               # 正式盤：
                if trade:
                    self.api_msg_send_order=f'✅ 下單成功: {self.code}, {bs}, {pri}, {qty}, {trade.order.id} '
                else:
                    self.api_msg_send_order=f'❌ 下單失敗: {self.code}, {bs}, {pri}, {qty} '
                utils.output_msg_log(self.api_msg_send_order, self.logger, logging.INFO) 
                return trade.order.id if trade else None                                      
        except Exception as e:
            utils.output_msg_log(f'❌ 下單(失敗): {self.code}, {bs}, {pri}, {qty} {str(e)}', self.logger, logging.ERROR)
            return None
    # 刪單--------------------------------------------------------------------#
    def proc_cancel_order(self, id: str):                                   
        try:
            trades = self.proc_update_status()
            trade = next((t for t in trades if t.order.id == id), None)
            if trade:
                if str(trade.status.status) in ['Filled', 'Cancelled']:
                    utils.output_msg_log(f'❌ 訂單已處於 {trade.status.status.name} 狀態: {id}', self.logger, logging.INFO)
                    return False
                else: 
                    utils.output_msg_log(f'✅ 準備刪單: {id}, ({self.code}, {trade.order.price}, {trade.order.action}, {trade.order.quantity}) ', self.logger, logging.INFO)
                    self.api.cancel_order(trade)                    # 刪單
                    return True
            else:
                utils.output_msg_log(f'❌ 刪單(無此訂單號): {id}', self.logger, logging.ERROR)
                return False      
        except Exception as e:
            utils.output_msg_log(f'❌ 刪單(錯誤): {id}, {str(e)}', self.logger, logging.ERROR)
            return False
    # 更新狀態 (返回所有交易訂單)------------------------------------------------#
    def proc_update_status(self):                                           
        time.sleep(1)
        self.api.update_status(self.api.futopt_account)
        trades = self.api.list_trades()
        return trades
    # 查詢賬戶資金信息----------------------------------------------------------#
    def get_account(self):                              # 透過api接口 获取期货账户基础信息 + 保证金资金数据
        try:
            time.sleep(1)
            self.api.update_status(self.api.futopt_account)
            # 1. 筛选期货账户（仅保留核心筛选逻辑）
            fut_account = next((acc for acc in self.api.list_accounts() if acc.account_type == "F"), None)
            if not fut_account:
                utils.output_msg_log(f'❌ 未找到期货账户: {self.api.futopt_account} ', self.logger, logging.ERROR)
                return None
            # 2. 调用API规格要求的保证金查询接口
            margin_data = self.api.margin(self.api.futopt_account)
            if not margin_data:
                utils.output_msg_log(f'❌ 保证金数据查询失败: {self.api.futopt_account} ', self.logger, logging.ERROR)
                return None
            # 3. 精简整合核心字段（保留交易关键的保证金数据，剔除冗余）
            account_info = {
                # 基础账户信息（仅保留必要项）
                "账户ID": fut_account.account_id,
                # 核心保证金字段（匹配API规格，聚焦交易风控关键指标）
                "可用保证金": round(margin_data.available_margin, 2),
                "账户净值": round(margin_data.equity, 2),
                "原始保证金": round(margin_data.initial_margin, 2),
                "维持保证金": round(margin_data.maintenance_margin, 2),
                "风险指标": round(margin_data.risk_indicator, 2),
                "今日结算损益": round(margin_data.today_settle_profitloss, 2),
                "昨日余额": round(margin_data.yesterday_balance, 2)
            }
            utils.output_msg_log(f'✅ 保证金账户查询成功/可用保证金: {round(margin_data.available_margin, 2)}', self.logger, logging.INFO)

            # 格式化输出（精简打印内容，突出核心数据）
            print("\n======= 【保证金账户查询结果】=======")
            print(json.dumps(account_info, ensure_ascii=False, indent=2))
            print("======================================\n")
            return account_info
        except Exception as e:
            utils.output_msg_log(f'❌ 保证金查询报错: {self.api.futopt_account}, {str(e)}', self.logger, logging.ERROR)
            return None      
    def get_position(self, fut_code):                   # 查詢持仓信
        # 适配永丰金官方API规格的期货持仓查询（单合约专用）
        # 参数：
        #     fut_code (str): 期货合约代码（如mxf202601、txfa3）
        # 功能：查询指定单合约的持仓信息及未实现损益
        # 返回：字典格式持仓信息（含DataFrame）/ None（失败时）
        try:
            # 按官方要求，查询前更新账户状态
            self.api.update_status(self.api.futopt_account)        
            # 1. 调用官方持仓查询接口
            positions = self.api.list_positions(self.api.futopt_account)
            if not positions:
                print("⚠️ 目前無任何期货持仓")
                return None        
            # 2. 筛选指定合约的持仓（取第一个匹配结果，因仅一个品种）
            target_pos = next((pos for pos in positions if pos.code == fut_code), None)
            if not target_pos:
                print(f"⚠️ 无{fut_code}合约的持仓")
                return None       
            # 3. 整合单个持仓的核心信息（移除列表，直接赋值）
            pos_info = {
                "持仓id": target_pos.id,
                "合约代码": target_pos.code,
                "持仓方向": "多（buy）" if target_pos.direction == "Buy" else "空（sell）",
                "持仓手数": target_pos.quantity,
                "开仓均价": round(target_pos.price, 2),
                "最新价格": target_pos.last_price,
                "未实现损益": round(target_pos.pnl, 2)
            }       
            # 4. 转成单条数据的DataFrame（保留官方格式，适配数据处理）
            pos_df = pd.DataFrame([target_pos.__dict__])        
            # 打印精简后的查询结果
            print(f"\n======= 【{fut_code}持仓信息（官方接口返回）】=======")
            print(json.dumps(pos_info, ensure_ascii=False, indent=2))
            print("\n======= 【持仓数据dataframe格式】=======")
            print(pos_df[["id", "code", "direction", "quantity", "price", "pnl"]])
            print("===============================================\n")
            # 返回单个持仓信息（移除列表，直接返回字典+DataFrame）
            return {
                "持仓信息": pos_info,
                "持仓dataframe": pos_df
            }
        except Exception as e:
            print(f"\n❌ {fut_code}持仓查询报错: {str(e)}")
            return None
    # 委託/成交回報 回調函數 綁定/解绑--------------------------------------------------#
    def bind_order_callbacks(self):                     # 綁定 回调函数 (委托回報/成交回报)        
        def _proc_order_callback(stat, msg):            # 核心：永豐規格對應的回報解析函數
            try:
                # 成交回報/成交單格式: 
                if "trade_id" in msg and msg.get("security_type") in ["FUT", "OPT"]:   
                    trd = { "t_id": msg.get('trade_id'),            # 成交單號      '9c6ae2eb'
                            "o_no": msg.get('ordno'),               # 委託號碼      'IN497'  
                            "code": msg.get('code'),                # 商品代號      'MXF202603'
                            "bs"  : msg.get('action'),              # 交易方向      'Buy' 
                            "pri" : msg.get('price'),               # 成交價格      23888 
                            "qty" : msg.get('quantity'),            # 成交數量      1  
                    }                
                    self.trade_que.put_nowait(trd)
                # 委託回報/委託單格式:
                elif "operation" in msg and "market_type" in msg.get("order", {}):
                    ord = { "o_id"  :  msg['order']['id'],          # 委託單號      '97b63e2f'
                            "o_no"  :  msg['order']['ordno'],       # 委託單號      'IN497'          
                            "bs"    :  msg['order']['action'],      # 交易方向      'B' or 'S'        
                            "pri"   :  msg['order']['price'],       # 委託價格      23888             
                            "qty"   :  msg['order']['quantity'],    # 委託數量      1                              
                            "code"  :  msg['contract']['code'],     # 商品代號      'MXF202603'       
                            "op_type": msg['operation']['op_type'], # 委託型態      'New'          
                            "op_code": msg['operation']['op_code'], # 委託型態碼    '00'           
                            "op_msg" : msg['operation']['op_msg'],  # 訊息說明      ''                    
                    }
                    self.order_que.put_nowait(ord)
            except Exception as e:
                msg0 = f"⚠️【回報解析異常】委託/成交回報解析出錯 | 錯誤：{str(e)}"
                utils.output_msg_log(msg0, self.logger, logging.ERROR)
                return msg0
        # --------------------------------------
        try:
            if self.order_callback_binded: 
                msg0 = "ℹ️【回報綁定】委託/成交回報函數已處於綁定狀態，跳過重複綁定" 
                # utils.output_msg_log(msg0, self.logger) 
                return msg0
            self.api.set_order_callback(_proc_order_callback)   # 透過 api接口 綁定 回調函數(委託回報/成交回報)
            self.order_callback_binded = True                   # 狀態標記為已綁定
            time.sleep(0.5)
            msg0 = "✅【回報綁定】委託/成交回報函數綁定 成功，開始接收所有回報"
            # utils.output_msg_log(msg0, self.logger)             
            return msg0
        except Exception as e:
            msg0 = f"❌【回報綁定】委託/成交回報函數綁定 失敗 | 錯誤：{str(e)}"
            utils.output_msg_log(msg0, self.logger)   
            raise utils.APIInitializationError(msg0)
    def unbind_order_callbacks(self):                   # 解绑/關閉 回调函数 (委托回報/成交回报)
        try:
            if not self.order_callback_binded:
                msg0 = "ℹ️【回報解綁】委託/成交回報函數未綁定，解綁跳過 "
                utils.output_msg_log(msg0,self.logger,logging.INFO)
                return  msg0                            
            self.api.unsubscribe_order()  # 永豐官方標準解綁 - 註銷訂閱，徹底停止接收回報 (優選)
            self.api.set_order_callback(lambda stat, msg: None)
            self.order_callback_binded = False # 狀態標記為未綁定
            time.sleep(1)
            msg0= "✅【回報解綁】委託/成交回報函數解綁 成功，停止接收所有回報"
        except Exception as e:
            msg0= f"❌【回報解綁】委託/成交回報函數解綁 失敗 | 錯誤：{str(e)}"
        finally:
            #utils.output_msg_log(msg0,self.logger,logging.INFO)
            return msg0         
    # --歷史行情數據--------------------------------------------------------------#
    def get_Kbars(self, date:datetime.date, ccode:str): # 取得指定日期的小台指 1分K線數據
        try:
            date_str = date.strftime('%Y-%m-%d')
            contract = self.api.Contracts.Futures.MXF[ccode]
            kbars = self.api.kbars(contract=contract, start=date_str, end=date_str, timeout=30000)
            if not (kbars and hasattr(kbars, 'ts') and len(kbars.ts) > 0):
                utils.output_msg_log(f"⚠️ {date_str}無K線數據", self.logger, logging.WARNING)
                return None
            valid_klines = []
            for i in range(len(kbars.ts)):
                ts_millis = int(kbars.ts[i] / 1e6)
                valid_klines.append({
                    'ts': ts_millis,
                    'o': int(kbars.Open[i]),
                    'h': int(kbars.High[i]),
                    'l': int(kbars.Low[i]),
                    'c': int(kbars.Close[i]),
                    'v': int(kbars.Volume[i])
                })
            if not valid_klines:
                utils.output_msg_log(f"⚠️ {date_str}無符合條件的K線數據", self.logger, logging.WARNING)
                return None
            utils.output_msg_log(f"✅ 成功取得{date_str}的K線數據，共{len(valid_klines)}條", self.logger, logging.INFO)
            return valid_klines
        except Exception as e:
            utils.output_msg_log(f"❌ 取得{date_str}分K數據失敗: {str(e)}", self.logger, logging.ERROR)
            return None
    def get_1mk(self, s_str, e_str) -> pd.DataFrame:    # 下載某一日期區段的 1分k線數據 (日盤數據)  
        try:
            contract = self.api.Contracts.Futures.MXF.MXFR1   # 指定近月小台指
            kbars = self.api.kbars(contract=contract, start=s_str, end=e_str, timeout=30000)       
            if not kbars or not hasattr(kbars, 'ts') or len(kbars.ts) == 0:  return pd.DataFrame()
            df = pd.DataFrame({
                'ts': np.array(kbars.ts) // 1_000_000_000,          # 納秒轉秒，整數除法
                'o' : np.array(kbars.Open, dtype=np.int32),
                'h' : np.array(kbars.High, dtype=np.int32),
                'l' : np.array(kbars.Low, dtype=np.int32),
                'c' : np.array(kbars.Close, dtype=np.int32),
                'v' : np.array(kbars.Volume, dtype=np.int32)  })
            df = df.drop_duplicates(subset=['ts'], keep='first')    # 除去重複
            df = df.sort_values('ts')                               # 排序
            df['dt'] = pd.to_datetime(df['ts'], unit='s')
            df['time_str'] = df['dt'].dt.strftime('%H:%M:%S')
            # 4. 過濾條件: 只保留日盤 (08:45-13:45)
            df9 = df[(df['time_str'] >= '08:45:00') & (df['time_str'] <= '13:45:00')].copy()  
            if len(df9)== 0: return pd.DataFrame()  
            utils.output_msg_log(f"✅ 成功取得{s_str}~{e_str} 分K數據, 共{len(df9)}條", self.logger, logging.INFO)      
            return df9
        except Exception as e:
            utils.output_msg_log(f"❌ 取得{s_str}~{e_str} 分K數據失敗: {str(e)}", self.logger, logging.ERROR)
            return pd.DataFrame()
    def get_y_close(self):                              # 模擬盤用 取得上一日收盤價   
        dt = self.global_params.simu_date
        s_str = (dt- datetime.timedelta(days=6)).strftime('%Y-%m-%d')
        e_str = (dt - datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        df = self.get_1mk(s_str, e_str)
        date0 = df['dt'].iloc[-1].strftime('%Y-%m-%d')
        y_close = df['c'].iloc[-1]
        utils.output_msg_log(f"✅ 成功取得{date0} 收盤價={y_close}", self.logger, logging.INFO)  
        return(y_close)
    def get_prev_reference(self):                       # 取得參考價 (上一日結算價)
        if utils.global_state.g_prev_refence > 0 :
            return utils.global_state.g_prev_refence
        if self.contract is not None and  self.code != 'MXFR1':
            utils.global_state.g_prev_refence = self.contract.reference
            return self.contract.reference
        y_close=self.get_y_close()
        utils.global_state.g_prev_refence = y_close
        return y_close

#===========================================================================#