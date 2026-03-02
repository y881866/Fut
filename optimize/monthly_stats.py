#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
名稱:         monthly_stats.py
功能:         按月統計分析 OR 數據，找出淡旺季規律
說明:         用歷史 1分K 數據，統計每個月的交易日數、OR值、波動特性
"""

import os
import sys
import datetime
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import Class_utils as utils

# 設定中文字型
plt.rcParams['font.sans-serif'] = ['WenQuanYi Micro Hei', 'SimHei', 'Microsoft YaHei']
plt.rcParams['axes.unicode_minus'] = False

def load_all_data():
    """載入所有歷史數據"""
    print("\n📥 載入歷史數據 2020-03-23 ~ 2026-02-26...")
    
    df = utils.load_data_from_db('2020-03-23', '2026-02-26')
    
    # 過濾 08:45-09:15 或 09:00-09:30 的數據
    df['time'] = df['dt0'].dt.time
    mask_0900 = (df['time'] >= datetime.time(9, 0)) & (df['time'] <= datetime.time(9, 30))
    mask_0845 = (df['time'] >= datetime.time(8,45)) & (df['time'] < datetime.time(9, 15))
    mask = mask_0845
    df_morning = df[mask].copy()
    
    # 計算每日 OR
    df_morning['date'] = df_morning['dt0'].dt.date
    daily_or = df_morning.groupby('date').agg({
        'High': 'max',
        'Low': 'min'
    }).reset_index()
    daily_or['or_range'] = daily_or['High'] - daily_or['Low']
    daily_or['month'] = pd.to_datetime(daily_or['date']).dt.month
    daily_or['year'] = pd.to_datetime(daily_or['date']).dt.year
    daily_or['year_month'] = pd.to_datetime(daily_or['date']).dt.to_period('M')
    
    print(f"✅ 總交易日數: {len(daily_or)} 天")
    print(f"   OR範圍: {daily_or['or_range'].min():.0f} ~ {daily_or['or_range'].max():.0f}")
    
    return daily_or

def analyze_by_month(daily_or):
    """按月統計分析"""
    print("\n" + "="*80)
    print("📊 各月份統計分析 (2020-2026)")
    print("="*80)
    
    results = []
    
    for month in range(1, 13):
        month_data = daily_or[daily_or['month'] == month]
        
        if len(month_data) == 0:
            continue
        
        # 統計指標
        stats = {
            '月份': month,
            '年份數': month_data['year'].nunique(),
            '總交易日': len(month_data),
            '平均交易日/年': len(month_data) / month_data['year'].nunique(),
            'OR最小值': month_data['or_range'].min(),
            'OR最大值': month_data['or_range'].max(),
            'OR平均值': month_data['or_range'].mean(),
            'OR中位數': month_data['or_range'].median(),
            'OR標準差': month_data['or_range'].std(),
            'P10': month_data['or_range'].quantile(0.1),
            'P25': month_data['or_range'].quantile(0.25),
            'P50': month_data['or_range'].quantile(0.5),
            'P75': month_data['or_range'].quantile(0.75),
            'P90': month_data['or_range'].quantile(0.9),
        }
        
        results.append(stats)
    
    df_results = pd.DataFrame(results)
    df_results = df_results.set_index('月份')
    
    # 顯示表格
    print("\n📈 各月份OR統計 (點數):")
    print(df_results[['平均交易日/年', 'OR平均值', 'OR中位數', 'OR標準差', 'P10', 'P90']].round(1).to_string())
    
    return df_results

def classify_months(df_results):
    """分類淡旺季"""
    print("\n" + "="*80)
    print("🎯 淡旺季分類結果")
    print("="*80)
    
    # 計算總平均
    avg_or = df_results['OR平均值'].mean()
    avg_days = df_results['平均交易日/年'].mean()
    
    classifications = []
    
    for month in df_results.index:
        row = df_results.loc[month]
        
        # 評分機制
        score = 0
        reasons = []
        
        # 交易日數
        if row['平均交易日/年'] > avg_days * 1.1:
            score += 1
            reasons.append("交易日多")
        elif row['平均交易日/年'] < avg_days * 0.9:
            score -= 1
            reasons.append("交易日少")
        
        # 波動大小
        if row['OR平均值'] > avg_or * 1.1:
            score += 2
            reasons.append("波動大")
        elif row['OR平均值'] < avg_or * 0.9:
            score -= 1
            reasons.append("波動小")
        
        # P90-P10區間寬度 (代表行情區間)
        range_width = row['P90'] - row['P10']
        avg_width = (df_results['P90'] - df_results['P10']).mean()
        
        if range_width > avg_width * 1.1:
            score += 1
            reasons.append("區間大")
        elif range_width < avg_width * 0.9:
            score -= 1
            reasons.append("區間小")
        
        # 分類
        if score >= 2:
            season = "🌟🌟🌟 旺季"
            desc = "波動大、機會多"
        elif score >= 0:
            season = "🌟🌟 次旺"
            desc = "正常行情"
        elif score >= -1:
            season = "🌟 普通"
            desc = "盤整偏多"
        else:
            season = "⭐ 淡季"
            desc = "量縮盤整"
        
        classifications.append({
            '月份': month,
            '評分': score,
            '分類': season,
            '說明': desc,
            '理由': ', '.join(reasons) if reasons else '一般'
        })
    
    df_class = pd.DataFrame(classifications)
    df_class = df_class.set_index('月份')
    
    # 顯示分類
    for month in range(1, 13):
        if month in df_class.index:
            row = df_class.loc[month]
            print(f"{month:2d}月: {row['分類']} (評分:{row['評分']}) - {row['說明']}")
            if row['理由'] != '一般':
                print(f"     理由: {row['理由']}")
    
    return df_class

def plot_monthly_stats(df_results):
    """繪製統計圖表"""
    fig, axes = plt.subplots(2, 2, figsize=(15, 12))
    
    months = df_results.index
    month_names = ['1月','2月','3月','4月','5月','6月',
                   '7月','8月','9月','10月','11月','12月']
    
    # 1. 平均OR
    ax = axes[0, 0]
    bars = ax.bar(months, df_results['OR平均值'], color='steelblue')
    ax.axhline(y=df_results['OR平均值'].mean(), color='red', linestyle='--', label='總平均')
    ax.set_xlabel('月份')
    ax.set_ylabel('平均OR (點)')
    ax.set_title('各月份平均OR')
    ax.set_xticks(months)
    ax.set_xticklabels(month_names)
    ax.legend()
    ax.grid(True, alpha=0.3)
    
    # 在長條上標數值
    for bar, val in zip(bars, df_results['OR平均值']):
        ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 5,
                f'{val:.0f}', ha='center', va='bottom', fontsize=9)
    
    # 2. 交易日數
    ax = axes[0, 1]
    bars = ax.bar(months, df_results['平均交易日/年'], color='coral')
    ax.axhline(y=df_results['平均交易日/年'].mean(), color='red', linestyle='--', label='總平均')
    ax.set_xlabel('月份')
    ax.set_ylabel('平均交易日/年')
    ax.set_title('各月份平均交易日數')
    ax.set_xticks(months)
    ax.set_xticklabels(month_names)
    ax.legend()
    ax.grid(True, alpha=0.3)
    
    for bar, val in zip(bars, df_results['平均交易日/年']):
        ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.3,
                f'{val:.1f}', ha='center', va='bottom', fontsize=9)
    
    # 3. OR分布 (P10/P50/P90)
    ax = axes[1, 0]
    ax.plot(months, df_results['P10'], 'bo-', label='P10', linewidth=2)
    ax.plot(months, df_results['P50'], 'go-', label='P50', linewidth=2)
    ax.plot(months, df_results['P90'], 'ro-', label='P90', linewidth=2)
    ax.fill_between(months, df_results['P10'], df_results['P90'], alpha=0.2, color='gray')
    ax.set_xlabel('月份')
    ax.set_ylabel('OR (點)')
    ax.set_title('各月份OR分布 (P10/P50/P90)')
    ax.set_xticks(months)
    ax.set_xticklabels(month_names)
    ax.legend()
    ax.grid(True, alpha=0.3)
    
    # 4. 波動區間寬度 (P90-P10)
    ax = axes[1, 1]
    width = df_results['P90'] - df_results['P10']
    bars = ax.bar(months, width, color='purple')
    ax.axhline(y=width.mean(), color='red', linestyle='--', label='平均區間')
    ax.set_xlabel('月份')
    ax.set_ylabel('區間寬度 (點)')
    ax.set_title('各月份波動區間寬度 (P90-P10)')
    ax.set_xticks(months)
    ax.set_xticklabels(month_names)
    ax.legend()
    ax.grid(True, alpha=0.3)
    
    for bar, val in zip(bars, width):
        ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 3,
                f'{val:.0f}', ha='center', va='bottom', fontsize=9)
    
    plt.tight_layout()
    plt.savefig('monthly_stats.png', dpi=150, bbox_inches='tight')
    plt.show()
    
    print("\n💾 圖表已儲存: monthly_stats.png")

def main():
    print("="*80)
    print("🚀 按月統計分析工具")
    print("="*80)
    
    # 載入數據
    daily_or = load_all_data()
    
    # 按月統計
    df_stats = analyze_by_month(daily_or)
    
    # 分類淡旺季
    df_class = classify_months(df_stats)
    
    # 繪圖
    plot_monthly_stats(df_stats)
    
    # 儲存結果
    df_stats.to_csv('monthly_stats.csv', encoding='utf-8-sig')
    df_class.to_csv('monthly_classification.csv', encoding='utf-8-sig')
    
    print("\n💾 統計結果已儲存:")
    print("   - monthly_stats.csv (詳細數據)")
    print("   - monthly_classification.csv (淡旺季分類)")
    print("   - monthly_stats.png (統計圖表)")

if __name__ == "__main__":
    main()