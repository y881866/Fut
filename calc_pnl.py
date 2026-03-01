# 名稱:         calc_pnl.py
# 功能:         交易盈虧計算模組 - 支援損益計算、交易成本、多空雙向
# 版本:         _01:2026/02/25

import logging
import datetime
from typing import List, Dict, Optional, Tuple
import pandas as pd
import numpy as np

# 交易成本設定 -------------------------------------------------------#
class TradingCostConfig:                                            # 交易成本設定
    # 小台指期貨交易成本 (單位: 台幣/每口)
    TAX_RATE    = 0.00002           # 交易稅率 十萬分之二 (期貨)
    MULTIPLIER  = 50                # 小台指每點價值(元)
    BROKERAGE_PER_CONTRACT = 16     # 手續費 16元/口 (可調整)
    # 保證金相關
    MARGIN_PER_CONTRACT = 46000     # 小台指原始保證金 (約46000元)
    @classmethod
    def get_tax(cls, price: float, quantity: int) -> float:         # 計算交易稅
        return price * cls.MULTIPLIER * quantity * cls.TAX_RATE
    @classmethod
    def get_brokerage(cls, quantity: int) -> float:                 # 計算手續費
        return cls.BROKERAGE_PER_CONTRACT * quantity
    @classmethod
    def get_total_cost(cls, price: float, quantity: int) -> float:  # 計算單筆交易總成本 (稅 + 手續費)
        return cls.get_tax(price, quantity) + cls.get_brokerage(quantity)

# 交易記錄類別 -------------------------------------------------------# 
class Trade:                                                        # 單筆交易記錄
    def __init__(self, 
                 trade_id: str,
                 action: str,           # 'open_long', 'open_short', 'close_long', 'close_short'
                 price: float,
                 quantity: int = 1,
                 timestamp: Optional[datetime.datetime] = None,
                 commission: float = 0.0,
                 tax: float = 0.0):
        self.trade_id = trade_id
        self.action = action
        self.price = price
        self.quantity = quantity
        self.timestamp = timestamp or datetime.datetime.now()
        self.commission = commission
        self.tax = tax      
    def get_total_cost(self) -> float:                              # 取得此筆交易總成本
        return self.commission + self.tax
    def __repr__(self) -> str:
        return f"Trade({self.action} @ {self.price:.2f} x{self.quantity})"

# 損益計算類別 -------------------------------------------------------#
class PnLCalculator:                                                # 損益計算器 - 管理所有交易並計算盈虧
    # 小台指每點價值 (台幣)
    POINT_VALUE = 50  # 小台指每點 50 元
    def __init__(self, point_value: int = 50):
        self.point_value = point_value
        self.trades: List[Trade] = []          # 所有交易記錄
        self.positions: List[Dict] = []        # 持倉記錄 (開倉+平倉配對)
        self.logger = logging.getLogger('PnL')
    def add_trade(self, trade: Trade):                              # 添加一筆交易記錄
        self.trades.append(trade)
        self.logger.debug(f"新增交易: {trade}")
    def add_trade_simple(self, action: str, price: float, quantity: int = 1, include_cost: bool = True) -> Trade:
        # 簡易添加交易（自動計算成本）
        # Args: action: 'open_long', 'open_short', 'close_long', 'close_short'
        #       price: 成交價
        #       quantity: 口數
        #       include_cost: 是否自動計算交易成本
        commission = 0.0
        tax = 0.0
        if include_cost:
            # 平倉才計算交易成本（開倉通常不計成本，或可視需要調整）
            #if 'close' in action:
            commission = TradingCostConfig.get_brokerage(quantity)
            tax = TradingCostConfig.get_tax(price, quantity)
        trade = Trade(
            trade_id=f"T{len(self.trades)+1:04d}",
            action=action,
            price=price,
            quantity=quantity,
            commission=commission,
            tax=tax
        )
        self.add_trade(trade)
        return trade
    def calculate_pnl(self) -> Dict:                                # 計算所有交易的損益（不含成本）
        total_pnl_points = 0.0
        total_pnl_money = 0.0
        self.positions = []
        open_positions = []  # 存放未平倉部位 [(price, quantity, action)]
        for trade in self.trades:
            action = trade.action
            price = trade.price
            qty = trade.quantity
            if 'open' in action:
                # 開倉
                direction = 1 if 'long' in action else -1
                open_positions.append({
                    'price': price,
                    'qty': qty,
                    'direction': direction,
                    'trade_id': trade.trade_id,
                    'timestamp': trade.timestamp
                })
                self.logger.debug(f"開倉: {action} @ {price}")
            elif 'close' in action and open_positions:
                # 平倉 - 使用先進先出法 (FIFO)
                direction = -1 if 'long' in action else 1
                remaining_qty = qty
                while remaining_qty > 0 and open_positions:
                    pos = open_positions.pop(0)  # 取最早開倉的部位
                    # 計算此部位可平倉口數
                    close_qty = min(remaining_qty, pos['qty'])
                    # 計算損益點數
                    if pos['direction'] == 1:  # 多單平倉
                        pnl_points = (price - pos['price']) * close_qty
                    else:  # 空單平倉
                        pnl_points = (pos['price'] - price) * close_qty
                    pnl_money = pnl_points * self.point_value
                    # 記錄此筆平倉
                    position_record = {
                        'open_trade_id': pos['trade_id'],
                        'close_trade_id': trade.trade_id,
                        'open_price': pos['price'],
                        'close_price': price,
                        'quantity': close_qty,
                        'direction': 'long' if pos['direction'] == 1 else 'short',
                        'pnl_points': pnl_points,
                        'pnl_money': pnl_money,
                        'open_time': pos['timestamp'],
                        'close_time': trade.timestamp
                    }
                    self.positions.append(position_record)
                    total_pnl_points += pnl_points
                    total_pnl_money += pnl_money
                    remaining_qty -= close_qty
                    # 如果原部位有剩餘口數，放回列表
                    if pos['qty'] > close_qty:
                        pos['qty'] -= close_qty
                        open_positions.insert(0, pos)  # 插回最前面
                self.logger.debug(f"平倉: {action} @ {price}, 損益: {pnl_points:.2f}點")
        return {
            'total_pnl_points': round(total_pnl_points, 2),
            'total_pnl_money': round(total_pnl_money, 0),
            'positions': self.positions,
            'open_positions_count': len(open_positions),
            'open_positions': open_positions
        }  
    def calculate_net_pnl(self) -> Dict:                            # 計算淨損益（含交易成本）
        # 先計算基本損益
        result = self.calculate_pnl()
        # 計算總交易成本
        total_commission = sum(t.commission for t in self.trades)
        total_tax = sum(t.tax for t in self.trades)
        total_cost = total_commission + total_tax
        # 計算淨損益
        net_pnl_money = result['total_pnl_money'] - total_cost
        result.update({
            'total_commission': round(total_commission, 0),
            'total_tax': round(total_tax, 0),
            'total_cost': round(total_cost, 0),
            'net_pnl_money': round(net_pnl_money, 0),
            'cost_per_trade': round(total_cost / max(len(self.trades), 1), 0),
            'trade_count': len(self.trades) 
        })
        return result    
    def get_summary(self) -> str:                                   # 取得交易總結文字
        result = self.calculate_net_pnl()
        lines = []
        lines.append("=" * 60)
        lines.append("📊 交易盈虧總結")
        lines.append("=" * 60)
        lines.append(f"交易總筆數: {len(self.trades)}")
        lines.append(f"完成交易: {len(self.positions)} 筆")
        lines.append(f"未平倉部位: {result['open_positions_count']} 筆")
        lines.append("-" * 40)
        lines.append(f"損益 (未扣成本): {result['total_pnl_points']:>8.2f} 點")
        lines.append(f"               {result['total_pnl_money']:>10,.0f} 元")
        lines.append("-" * 40)
        lines.append(f"交易手續費:     {result['total_commission']:>10,.0f} 元")
        lines.append(f"交易稅:         {result['total_tax']:>10,.0f} 元")
        lines.append(f"交易成本合計:   {result['total_cost']:>10,.0f} 元")
        lines.append("-" * 40)
        lines.append(f"淨損益 (含成本): {result['net_pnl_money']:>10,.0f} 元")
        lines.append("=" * 60)
        return "\n".join(lines)
    def to_dataframe(self) -> pd.DataFrame:                         # 將交易記錄轉為 DataFrame
        if not self.positions:
            return pd.DataFrame()
        df = pd.DataFrame(self.positions)
        df['return_pct'] = (df['pnl_money'] / (df['open_price'] * df['quantity'] * self.point_value / 50)) * 100
        return df   
    def reset(self):                                                # 重置所有記錄
        self.trades.clear()
        self.positions.clear()

# 簡易使用函數 -------------------------------------------------------#
def calculate_trade_pnl(open_price: float, close_price: float, direction: str = 'long', quantity: int = 1, include_cost: bool = True) -> Dict:
    # 計算單筆交易損益
    # Args:
    #    open_price: 開倉價
    #    close_price: 平倉價
    #    direction: 'long' 或 'short'
    #    quantity: 口數
    #    include_cost: 是否包含交易成本
    # Returns:  包含損益點數、金額、成本的字典
    point_value = 50  # 小台指每點50元
    if direction == 'long':
        pnl_points = (close_price - open_price) * quantity
    else:
        pnl_points = (open_price - close_price) * quantity
    pnl_money = pnl_points * point_value
    result = {
        'pnl_points': round(pnl_points, 2),
        'pnl_money': round(pnl_money, 0),
        'open_price': open_price,
        'close_price': close_price,
        'direction': direction,
        'quantity': quantity   }
    if include_cost:
        commission = TradingCostConfig.get_brokerage(quantity) * 2      # 開倉+平倉
        tax1       = TradingCostConfig.get_tax(close_price, quantity)   # 平倉交易稅
        tax2       = TradingCostConfig.get_tax(open_price, quantity)    # 平倉交易稅
        tax        = tax1 +tax2
        total_cost = commission + tax
        result.update({
            'commission': commission,
            'tax': tax,
            'total_cost': total_cost,
            'net_pnl_money': round(pnl_money - total_cost, 0)
        })
    return result

# 使用範例 ----------------------------------------------------------#
if __name__ == "__main__":
    # 設定 logging
    logging.basicConfig(level=logging.INFO)
    # 建立計算器
    calculator = PnLCalculator()
    # 模擬交易
    calculator.add_trade_simple('open_long', 17500, 2)      # 開2口多單
    calculator.add_trade_simple('open_short', 17600, 1)     # 開1口空單
    calculator.add_trade_simple('close_long', 17650, 2)     # 平2口多單 (賺150點)
    calculator.add_trade_simple('close_short', 17550, 1)    # 平1口空單 (賺50點)
    # 顯示結果
    print(calculator.get_summary())
    # 單筆交易計算
    single = calculate_trade_pnl(17500, 17650, 'long', 2)
    print(f"\n單筆交易: {single}")