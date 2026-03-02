#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
名稱:         backtest.py
功能:         ORB策略回測主程式 - 使用回測專用策略類別，移除所有 queue/GUI 操作
版本:         _09:2026/02/27 - 加入時間戳記和報表儲存
"""

import os
import sys
import argparse
import yaml
import pandas as pd
import numpy as np
import datetime
import matplotlib.pyplot as plt
import logging
import time
import queue
import warnings
# 使用你原有的模組
import Class_utils as utils
from Class_utils import BaseStrategy, StrategyContext, GlobalParams, global_state
from strategies.strategy_orb import ORBStrategy

warnings.filterwarnings('ignore')

# ========== 設定中文字型 ==========
plt.rcParams['font.sans-serif'] = ['WenQuanYi Micro Hei', 'SimHei', 'Microsoft YaHei', 'Arial Unicode MS']
plt.rcParams['axes.unicode_minus'] = False
# ============================================================
# 回測專用的 ORBStrategy - 移除所有 queue/GUI 操作
# ============================================================
class BacktestORBStrategy(ORBStrategy):
    """回測專用的 ORBStrategy - 移除所有 GUI/Queue 相關操作"""
    
    def update_or_status(self, message):
        # 🔥 回測時不需要更新 GUI，直接忽略
        pass
    
    def update_signal_message(self, field, message, color="blue"):
        # 🔥 回測時不需要更新 GUI
        pass
    
    def wait_for_position_confirm(self, expected_pos, timeout_sec, action_desc):
        # 🔥 回測時不需要等待，直接回傳成功
        self.logger.info(f"回測模式：跳過持倉確認")
        return True
    
    def _calculate_or(self):
        """覆蓋原方法，移除 queue 操作"""
        self.or_high = max(k['High'] for k in self.or_klines)
        self.or_low = min(k['Low'] for k in self.or_klines)
        self.or_range = self.or_high - self.or_low
        self.or_volume_avg = sum(k['Volume'] for k in self.or_klines) / len(self.or_klines)
        
        if self.or_min_range <= self.or_range <= self.or_max_range:
            self.or_valid = True
            # 🔥 移除 queue 操作！
            msg0 = f"✅ OR有效 | R:{self.or_range} H:{self.or_high} L:{self.or_low} "
        else:
            self.or_valid = False
            self.trading_enabled = False
            reason = "太窄" if self.or_range < self.or_min_range else "太寬"
            msg0 = f"⚠️ OR無效({reason} [{self.or_min_range},{self.or_max_range}] ) | R:{self.or_range} H:{self.or_high} L:{self.or_low}"
        
        self.logger.info(msg0)
        # 🔥 移除 GUI 更新
        
        # 計算動態緩衝區（如果有）
        if hasattr(self, 'buffer_ratio') and self.buffer_ratio:
            self.dynamic_buffer = int(self.or_range * self.buffer_ratio)
            self.dynamic_buffer = max(self.dynamic_buffer, self.buffer_min)
            self.dynamic_buffer = min(self.dynamic_buffer, self.buffer_max)
            self.logger.info(f"📊 動態緩衝區: {self.dynamic_buffer}點 (OR: {self.or_range}點 * {self.buffer_ratio*100}%)")
        
        # 計算動態停損（如果有）
        if hasattr(self, 'stop_ratio') and self.stop_ratio:
            self.dynamic_stop = int(self.or_range * self.stop_ratio)
            self.dynamic_stop = max(self.dynamic_stop, self.stop_min)
            self.dynamic_stop = min(self.dynamic_stop, self.stop_max)
            self.logger.info(f"🛑 動態停損: {self.dynamic_stop}點 (OR: {self.or_range}點 * {self.stop_ratio*100}%)")
        
        # 計算動態觀察期（如果有）
        if hasattr(self, 'ma_activation_base') and self.ma_activation_base:
            avg_or = 187
            adjustment = self.or_range / avg_or
            self.dynamic_activation_bars = int(self.ma_activation_base * adjustment)
            self.dynamic_activation_bars = max(self.dynamic_activation_bars, self.ma_activation_min)
            self.dynamic_activation_bars = min(self.dynamic_activation_bars, self.ma_activation_max)
            self.ma_activation_bars = self.dynamic_activation_bars
            self.logger.info(f"⏱️ 動態觀察期: {self.ma_activation_bars}根K線")
        
        self.or_calculated = True

# ============================================================
# 回測配置管理
# ============================================================
class BacktestConfig:
    def __init__(self, config_path: str):
        self.config_path = config_path 
        with open(config_path, 'r', encoding='utf-8') as f:
            self.config = yaml.safe_load(f)
        
        # 數據設定
        self.db_path = self.config['data']['db_path']
        self.table_name = self.config['data']['table_name']
        self.start_date = self.config['data']['start_date']
        self.end_date = self.config['data']['end_date']
        
        # 策略參數
        self.strategy_params = self.config['strategy']
        
        # 交易成本
        self.commission = self.config['costs']['commission']
        self.tax_rate = self.config['costs']['tax_rate']
        self.slippage = self.config['costs']['slippage']
        self.multiplier = self.config['contract']['multiplier']

# ============================================================
# 數據載入器 - 直接使用你的 load_data_from_db
# ============================================================
class DataLoader:
    def __init__(self, config: BacktestConfig):
        self.config = config
        
    def load_data(self) -> pd.DataFrame:
        #print(f"📥 載入數據: {self.config.start_date} ~ {self.config.end_date}")
        
        # 直接使用你原有的函數
        df = utils.load_data_from_db(self.config.start_date, self.config.end_date)
        
        # 添加需要的欄位
        df['date'] = df['dt0'].dt.date
        df['time'] = df['dt0'].dt.time
        
        #print(f"✅ 載入 {len(df)} 筆數據, {df['date'].nunique()} 個交易日")
        return df

# ============================================================
# 回測引擎 - 使用回測專用策略
# ============================================================
class BacktestEngine:
    def __init__(self, config: BacktestConfig, data: pd.DataFrame):
        self.config = config
        self.data = data
        
        # 建立 GlobalParams
        self.global_params = GlobalParams()
        self.global_params.simu = True  # 回測當作模擬盤
        
        # 建立 StrategyContext
        logger = logging.getLogger('Backtest')
        self.context = StrategyContext(logger, self.global_params)
        
        # 🔥 使用回測專用的策略類別！
        self.strategy = BacktestORBStrategy(self.context)
        
        # 設定策略參數
        self.strategy.set_params(config.strategy_params)
        
        # 交易紀錄
        self.trades = []
        self.current_pos = 0  # 0=空倉, 1=多單, -1=空單
        self.current_trade = None
        
    def run(self) -> pd.DataFrame:
        #print(f"\n🚀 開始回測...")
        
        current_date = None
        trade_records = []
        
        for idx, row in self.data.iterrows():
            kline = {
                'Time': row['dt0'],      # 你的策略用 'Time'
                'Open': row['Open'],
                'High': row['High'],
                'Low': row['Low'],
                'Close': row['Close'],
                'Volume': row['Volume']
            }
            
            # 新的一天，重置策略
            if current_date != row['date']:
                if current_date is not None and self.current_trade:
                    # 處理跨日未平倉
                    self._settle_trade(current_date)
                    
                self.strategy.reset()
                current_date = row['date']
                ##print(f"\n📅 {current_date}")
            
            # 直接呼叫你原有的 on_kline 方法
            signal = self.strategy.on_kline(kline, self.current_pos)
            
            if signal:
                action = signal['action']
                
                if action in ['open_long', 'open_short']:
                    # 開倉
                    self.current_trade = {
                        'date': current_date,
                        'entry_time': kline['Time'],
                        'entry_price': signal['price'],
                        'side': action,
                        'stop': signal.get('stop'),
                        'reason': signal['reason'],
                        'entry_idx': signal.get('bar_index', idx)
                    }
                    
                    # 更新持倉
                    self.current_pos = 1 if action == 'open_long' else -1
                    
                    # 通知策略成交
                    self.strategy.on_confirm_success(signal)
                    
                    ##print(f"    ✅ 開倉 @ {signal['price']} | {signal['reason']}")
                    
                elif action == 'close' and self.current_trade:
                    # 平倉
                    trade = self.current_trade.copy()
                    trade['exit_time'] = kline['Time']
                    trade['exit_price'] = signal['price']
                    trade['exit_reason'] = signal['reason']
                    trade['exit_idx'] = idx
                    
                    # 計算損益
                    if trade['side'] == 'open_long':
                        trade['pnl_points'] = trade['exit_price'] - trade['entry_price']
                    else:
                        trade['pnl_points'] = trade['entry_price'] - trade['exit_price']
                    
                    trade['pnl_ntd'] = trade['pnl_points'] * self.config.multiplier
                    
                    trade_records.append(trade)
                    
                    # 更新持倉
                    self.current_pos = 0
                    self.current_trade = None
                    
                    # 通知策略成交
                    self.strategy.on_confirm_success(signal)
                    
                    pnl_str = f"{trade['pnl_points']:+.1f}點"
                    ##print(f"    🔚 平倉 @ {signal['price']} | {signal['reason']} | {pnl_str}")
        
        # 最後一天的結算
        if self.current_trade:
            self._settle_trade(current_date)
            if self.current_trade:
                trade_records.append(self.current_trade)
        
        self.trades = pd.DataFrame(trade_records) if trade_records else pd.DataFrame()
        ##print(f"\n✅ 回測完成！總交易次數: {len(self.trades)}")
        return self.trades
    
    def _settle_trade(self, date):
        """結算未平倉交易"""
        if not self.current_trade:
            return
            
        # 找當日最後一根K線
        last_kline = self.data[self.data['date'] == date].iloc[-1]
        
        trade = self.current_trade.copy()
        trade['exit_time'] = last_kline['dt0']
        trade['exit_price'] = last_kline['Close']
        trade['exit_reason'] = '收盤結算'
        
        if trade['side'] == 'open_long':
            trade['pnl_points'] = trade['exit_price'] - trade['entry_price']
        else:
            trade['pnl_points'] = trade['entry_price'] - trade['exit_price']
        
        trade['pnl_ntd'] = trade['pnl_points'] * self.config.multiplier
        
        self.current_trade = trade
        print(f"    📍 收盤結算 @ {trade['exit_price']} | 損益:{trade['pnl_points']:+.1f}點")

# ============================================================
# 績效分析
# ============================================================
class PerformanceAnalyzer:
    def __init__(self, trades: pd.DataFrame, config: BacktestConfig):
        self.trades = trades
        self.config = config
    
    def calculate_metrics(self) -> dict:
        if self.trades.empty:
            return {
                'total_trades': 0, 'winning_trades': 0, 'losing_trades': 0,
                'win_rate': 0, 'avg_win': 0, 'avg_loss': 0, 'profit_factor': 0,
                'total_pnl_points': 0, 'total_pnl_ntd': 0,
                'max_consecutive_losses': 0, 'sharpe_ratio': 0, 'avg_pnl_per_trade': 0
            }
        
        total_trades = len(self.trades)
        winning_trades = self.trades[self.trades['pnl_points'] > 0]
        losing_trades = self.trades[self.trades['pnl_points'] < 0]
        
        win_rate = len(winning_trades) / total_trades * 100
        avg_win = winning_trades['pnl_points'].mean() if len(winning_trades) > 0 else 0
        avg_loss = losing_trades['pnl_points'].mean() if len(losing_trades) > 0 else 0
        profit_factor = abs(winning_trades['pnl_points'].sum() / losing_trades['pnl_points'].sum()) if len(losing_trades) > 0 else float('inf')
        
        total_pnl_points = self.trades['pnl_points'].sum()
        total_pnl_ntd = self.trades['pnl_ntd'].sum()
        
        # 最大連續虧損
        max_consecutive_losses = 0
        current_consecutive = 0
        for pnl in self.trades['pnl_points']:
            if pnl < 0:
                current_consecutive += 1
                max_consecutive_losses = max(max_consecutive_losses, current_consecutive)
            else:
                current_consecutive = 0
        
        # 夏普比率
        returns = self.trades['pnl_ntd'].values
        sharpe = np.mean(returns) / np.std(returns) * np.sqrt(252) if len(returns) > 1 and np.std(returns) > 0 else 0
        
        return {
            'total_trades': total_trades,
            'winning_trades': len(winning_trades),
            'losing_trades': len(losing_trades),
            'win_rate': win_rate,
            'avg_win': avg_win,
            'avg_loss': abs(avg_loss) if avg_loss != 0 else 0,
            'profit_factor': profit_factor,
            'total_pnl_points': total_pnl_points,
            'total_pnl_ntd': total_pnl_ntd,
            'max_consecutive_losses': max_consecutive_losses,
            'sharpe_ratio': sharpe,
            'avg_pnl_per_trade': total_pnl_points / total_trades if total_trades > 0 else 0
        }
    
    def print_report(self):
        metrics = self.calculate_metrics()
        or_min = self.config.strategy_params.get('or_min_range', 'N/A')
        or_max = self.config.strategy_params.get('or_max_range', 'N/A')

        print("\n" + "="*60)
        print("📊 績效報表")
        print("="*60)
        print(f"回測期間:    {self.config.start_date} ~ {self.config.end_date}")
        print(f"輸入參數檔名: {os.path.basename(self.config.config_path)}")
        print(f"OR min/max: ({or_min},{or_max})")  
        print("-"*60)
        print(f"總交易次數:       {metrics['total_trades']}")
        print(f"獲利交易次數:     {metrics['winning_trades']}")
        print(f"虧損交易次數:     {metrics['losing_trades']}")
        print(f"勝率:            {metrics['win_rate']:.2f}%")
        print(f"平均獲利:        {metrics['avg_win']:.2f} 點")
        print(f"平均虧損:        {metrics['avg_loss']:.2f} 點")
        print(f"獲利因子:        {metrics['profit_factor']:.2f}")
        print(f"總損益:          {metrics['total_pnl_points']:.2f} 點 ({metrics['total_pnl_ntd']:,.0f} NTD)")
        print(f"每筆平均損益:    {metrics['avg_pnl_per_trade']:.2f} 點")
        print(f"最大連續虧損:    {metrics['max_consecutive_losses']} 次")
        print(f"夏普比率:        {metrics['sharpe_ratio']:.2f}")
        print("="*60)
        
        return metrics
    
    def save_trades(self, output_path: str):
        if not self.trades.empty:
            self.trades.to_csv(output_path, index=False, encoding='utf-8-sig')
            print(f"💾 交易紀錄已儲存: {output_path}")
        else:
            # 建立空的 CSV 檔案
            pd.DataFrame().to_csv(output_path, index=False, encoding='utf-8-sig')
            print(f"💾 空交易紀錄已儲存: {output_path}")
    
    def plot_equity_curve(self, output_path: str = None):
        if self.trades.empty:
            print("⚠️ 無交易紀錄，無法繪製權益曲線")
            return
        
        cumulative = self.trades['pnl_ntd'].cumsum()
        
        plt.figure(figsize=(12, 6))
        plt.plot(cumulative.values, label='權益曲線', linewidth=2)
        plt.fill_between(range(len(cumulative)), 0, cumulative.values, alpha=0.3)
        plt.title('權益曲線')
        plt.xlabel('交易次數')
        plt.ylabel('累積損益 (NTD)')
        plt.grid(True, alpha=0.3)
        plt.legend()
        
        if output_path:
            plt.savefig(output_path, dpi=150, bbox_inches='tight')
            print(f"💾 圖表已儲存: {output_path}")
        plt.show()


# 報表儲存函數
def save_report(metrics: dict, config: BacktestConfig, output_prefix: str):
    """儲存績效報表到文字檔"""
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    report_file = f"{output_prefix}_{timestamp}.txt"
    or_min = config.strategy_params.get('or_min_range', 'N/A')
    or_max = config.strategy_params.get('or_max_range', 'N/A')
    
    with open(report_file, 'w', encoding='utf-8') as f:
        f.write("\n" + "="*60 + "\n")
        f.write("📊 績效報表\n")
        f.write("="*60 + "\n")
        f.write(f"回測期間:    {config.start_date} ~ {config.end_date}\n")
        f.write(f"輸入參數檔名: {os.path.basename(config.config_path)}\n")
        f.write(f"OR min/max: ({or_min},{or_max})\n")        
        f.write("-"*60 + "\n")
        f.write(f"總交易次數:       {metrics['total_trades']}\n")
        f.write(f"獲利交易次數:     {metrics['winning_trades']}\n")
        f.write(f"虧損交易次數:     {metrics['losing_trades']}\n")
        f.write(f"勝率:            {metrics['win_rate']:.2f}%\n")
        f.write(f"平均獲利:        {metrics['avg_win']:.2f} 點\n")
        f.write(f"平均虧損:        {metrics['avg_loss']:.2f} 點\n")
        f.write(f"獲利因子:        {metrics['profit_factor']:.2f}\n")
        f.write(f"總損益:          {metrics['total_pnl_points']:.2f} 點 ({metrics['total_pnl_ntd']:,.0f} NTD)\n")
        f.write(f"每筆平均損益:    {metrics['avg_pnl_per_trade']:.2f} 點\n")
        f.write(f"最大連續虧損:    {metrics['max_consecutive_losses']} 次\n")
        f.write(f"夏普比率:        {metrics['sharpe_ratio']:.2f}\n")
        f.write("="*60 + "\n")
    
    print(f"💾 績效報表已儲存: {report_file}")
    return report_file
# 記憶體回測函數 (供其他程式直接呼叫)
def run_backtest_from_dict(config_dict, start_date=None, end_date=None):
    """
    直接從字典執行回測，不透過檔案
    
    Args:
        config_dict: 策略參數字典
        start_date: 開始日期 (可覆蓋 config 中的設定)
        end_date: 結束日期 (可覆蓋 config 中的設定)
    
    Returns:
        dict: 包含交易紀錄和績效指標的字典
    """
    try:
        # 建立配置物件（但從 dict 讀取）
        class DictBacktestConfig:
            def __init__(self, config_dict):
                self.config = config_dict
                self.db_path = config_dict['data']['db_path']
                self.table_name = config_dict['data']['table_name']
                self.start_date = config_dict['data']['start_date']
                self.end_date = config_dict['data']['end_date']
                self.strategy_params = config_dict['strategy']
                self.commission = config_dict['costs']['commission']
                self.tax_rate = config_dict['costs']['tax_rate']
                self.slippage = config_dict['costs']['slippage']
                self.multiplier = config_dict['contract']['multiplier']
                self.config_path = 'memory'  # 標記來源
        
        # 建立配置
        config = DictBacktestConfig(config_dict)
        
        # 覆蓋日期（如果有指定）
        if start_date:
            config.start_date = start_date
        if end_date:
            config.end_date = end_date
        
        # 載入數據
        loader = DataLoader(config)
        data = loader.load_data()
        
        # 執行回測
        engine = BacktestEngine(config, data)
        trades = engine.run()
        
        # 分析績效
        analyzer = PerformanceAnalyzer(trades, config)
        metrics = analyzer.calculate_metrics()
        
        # 回傳結果
        return {
            'trades': trades,
            'metrics': metrics,
            'success': True
        }
        
    except Exception as e:
        print(f"❌ 回測錯誤: {e}")
        return {
            'trades': pd.DataFrame(),
            'metrics': {},
            'success': False,
            'error': str(e)
        }

# ============================================================
# 主程式
# ============================================================
def main():
    parser = argparse.ArgumentParser(description='ORB策略回測')
    parser.add_argument('--config', '-c', required=True, help='YAML配置檔案路徑')
    parser.add_argument('--output', '-o', default='trades.csv', help='輸出檔案路徑')
    parser.add_argument('--plot', action='store_true', help='是否繪製圖表')
    parser.add_argument('--start', help='開始日期 (YYYY-MM-DD)')
    parser.add_argument('--end', help='結束日期 (YYYY-MM-DD)')
    
    args = parser.parse_args()
    
    try:
        # 1. 載入配置
        config = BacktestConfig(args.config)
        # 🔥 如果命令列有指定日期，覆蓋 config 中的日期
        if args.start:     config.start_date = args.start
        if args.end:       config.end_date = args.end
        
        # 2. 載入數據
        loader = DataLoader(config)
        data = loader.load_data()
        
        # 3. 執行回測
        engine = BacktestEngine(config, data)
        trades = engine.run()
        
        # 4. 分析績效
        analyzer = PerformanceAnalyzer(trades, config)
        metrics = analyzer.print_report()
        
        # 5. 儲存交易紀錄（加上時間戳）
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        
        # 處理輸出檔案路徑
        if args.output == 'trades.csv':
            # 如果是預設值，直接加上時間戳
            output_file = f"report_{timestamp}.csv"
        else:
            # 如果使用者有指定，在檔名中加入時間戳
            base, ext = os.path.splitext(args.output)
            output_file = f"{base}_{timestamp}{ext}"
        
        ##analyzer.save_trades(output_file)
        
        # 6. 儲存績效報表
        report_prefix = 'report' if args.output == 'trades.csv' else args.output.replace('.csv', '')
        #save_report(metrics, config, report_prefix)
        
        # 7. 繪製圖表
        if args.plot:
            plot_path = output_file.replace('.csv', '.png')
            analyzer.plot_equity_curve(plot_path)
        
    except Exception as e:
        print(f"❌ 錯誤: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    main()