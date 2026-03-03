#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
名稱:         opt_00.py
功能:         (analyze_or_30min)  取半年歷史數據 計算 5% 10% 15% 的 OR min/max 
輸出:         報表
"""

import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import datetime
import os
import warnings
import argparse

import Class_utils as utils
# ========== 設定中文字型 ==========
plt.rcParams['font.sans-serif'] = ['WenQuanYi Micro Hei', 'SimHei', 'Microsoft YaHei', 'Arial Unicode MS']
plt.rcParams['axes.unicode_minus'] = False
warnings.filterwarnings('ignore')

# ============================================================
# 配置
# ============================================================
START_DATE = '2025-12-01'
END_DATE =   '2025-12-31'
OUTPUT_DIR = '/home/yar/Python/Fut/or_stats'

# OR 時間區間
OR30_START = datetime.time(9, 0, 0)
OR30_END = datetime.time(9, 30, 0)


def load_data(b_date:str, e_date:str):
    """載入數據"""
    print(f"📥 載入數據: {b_date} ~ {e_date}")
    df = utils.load_data_from_db(b_date, e_date)
    df['date'] = df['dt0'].dt.date
    df['time'] = df['dt0'].dt.time
    print(f"✅ 載入 {len(df)} 筆數據")
    return df

def calculate_or(df, start_time, end_time, name):
    """計算指定時間區間的 OR"""
    print(f"📊 計算 {name} OR ({start_time}~{end_time})...")
    
    results = []
    for date, group in df.groupby('date'):
        mask = (group['time'] >= start_time) & (group['time'] <= end_time)
        period = group[mask]
        
        expected = (end_time.hour - start_time.hour) * 60 + (end_time.minute - start_time.minute)
        if len(period) < expected - 2:
            continue
            
        or_range = period['High'].max() - period['Low'].min()
        results.append({'date': date, 'or_range': or_range})
    
    df_result = pd.DataFrame(results)
    print(f"✅ 有效交易日: {len(df_result)} 天")
    return df_result

def analyze_percentiles(df, name):
    """分析分位數"""
    percentiles = [5, 10, 15, 20, 25, 50, 75, 80, 85, 90, 95]
    print(f"\n📊 {name} OR 分位數統計:")
    print("-" * 50)
    print(f"{'百分位':<8} {'數值':<8}")
    print("-" * 50)
    
    results = {}
    for p in percentiles:
        value = df['or_range'].quantile(p/100)
        results[p] = value
        print(f"{p:2d}%:{value:>10.0f} 點")
    
    return results

def save_report(df, name, results, output_dir):
    """儲存報表"""
    filename = f"{output_dir}/{name}_stats.txt"
    
    with open(filename, 'w', encoding='utf-8') as f:
        f.write("="*60 + "\n")
        f.write(f"{name} OR 統計分析報告\n")
        f.write("="*60 + "\n\n")
        
        f.write("📈 基本統計:\n")
        f.write(f"  交易日天數: {len(df)}\n")
        f.write(f"  平均 OR: {df['or_range'].mean():.1f}\n")
        f.write(f"  中位數: {df['or_range'].median():.1f}\n")
        f.write(f"  標準差: {df['or_range'].std():.1f}\n")
        f.write(f"  最小值: {df['or_range'].min():.1f}\n")
        f.write(f"  最大值: {df['or_range'].max():.1f}\n\n")
        
        f.write("📊 分位數統計:\n")
        for p in [5, 10, 15, 20, 25, 50, 75, 80, 85, 90, 95]:
            f.write(f"  {p}%: {results[p]:.0f} 點\n")
        
        f.write("\n📋 OR 範圍建議:\n")
        filters = [5, 10, 15]
        for f_rate in filters:
            min_val = results[f_rate]
            max_val = results[100-f_rate]
            retain = 100 - 2*f_rate
            f.write(f"  上下 {f_rate}%: min={min_val:.0f}, max={max_val:.0f} (保留 {retain}% 交易日)\n")
    
    #print(f"💾 報表已儲存: {filename}")

def main():
    parser = argparse.ArgumentParser(description='ORB策略回測')
    #parser.add_argument('--config', '-c', required=True, help='YAML配置檔案路徑')
    #parser.add_argument('--output', '-o', default='trades.csv', help='輸出檔案路徑')
    parser.add_argument('--start', help='開始日期 (YYYY-MM-DD)')
    parser.add_argument('--end', help='結束日期 (YYYY-MM-DD)')
    args = parser.parse_args()

    b_date = '2025-09-01'
    e_date = '2026-02-28'
    if args.start:     b_date = args.start
    if args.end:       e_date = args.end

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    
    print("="*70)
    print("🚀 OR 統計分析")
    print("="*70)
    
    # 1. 載入數據
    df = load_data(b_date,e_date)
    
    # 2. 計算 30分鐘 OR
    df30 = calculate_or(df, OR30_START, OR30_END, "30分鐘")
    #df30.to_csv(f'{OUTPUT_DIR}/or_30min.csv', index=False)
    
    # 4. 分析分位數
    results30 = analyze_percentiles(df30, "30分鐘")
    
    # 5. 儲存報表
    #save_report(df30, "30min", results30, OUTPUT_DIR)
    
     
    # 7. 輸出建議總結
    print("\n" + "="*70)
    print("📋 最終建議 OR 範圍")
    print("="*70)
    print(f"平均 OR: {df30['or_range'].mean():.1f} 點")
    print(f"中位數: {df30['or_range'].median():.1f} 點")
    print(f"標準差: {df30['or_range'].std():.1f} 點")
    print(f"最小值: {df30['or_range'].min():.1f} 點")
    print(f"最大值: {df30['or_range'].max():.1f} 點")

    print(f"{'過濾比例(30分)':<12}   {'min':>6}     {'max':>6} ")
    print("-" * 50)
    
    for f in [5, 10, 15]:
        print(f"上下 {f:2d}%       {results30[f]:>10.0f}  {results30[100-f]:>10.0f}      ")
    
    print(f"\n✅ 分析完成！結果已儲存至 {OUTPUT_DIR}/")

if __name__ == "__main__":
    main()