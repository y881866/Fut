#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
名稱:         sensitivity_30min_8params.py
功能:         30分鐘 OR 敏感度分析 (含 OR 範圍 3 組)
參數:         buffer, stop, ma, s2, s3, s4, or_min, or_max
組合數:       3×3×3×3×3×3×3 = 2,187 組 (因為 or_min 和 or_max 綁定)
"""

import os
import subprocess
import pandas as pd
import yaml
import itertools
from multiprocessing import Pool
import time
from datetime import datetime

# ============================================================
# 配置
# ============================================================
BASE_CONFIG = 'config_orb_30min.yaml'
TRAIN_START = '2025-08-01'
TRAIN_END = '2026-01-31'
OUTPUT_DIR = 'sensitivity_30min_8params'
N_PROCESSES = 8

# 固定 stage1_offset_mult
FIXED_STAGE1 = -0.1

# OR 範圍選項 (3組)
OR_OPTIONS = [
    {'name': '5%',  'min': 72, 'max': 332},
    {'name': '10%', 'min': 82, 'max': 300},
    {'name': '15%', 'min': 92, 'max': 270}
]

# 其他參數範圍 (每個 3 個值)
TEST_RANGES = {
    'buffer_ratio': [0.05, 0.06, 0.07],
    'stop_ratio': [0.24, 0.26, 0.28],
    'ma_activation_base': [10, 12, 14],
    'stage2_offset_mult': [-0.4, -0.5, -0.6],
    'stage3_offset_mult': [-0.7, -0.8, -0.9],
    'stage4_offset_mult': [-1.3, -1.4, -1.5]
}

def run_backtest(params_dict):
    """執行單次回測"""
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    
    with open(BASE_CONFIG, 'r') as f:
        config = yaml.safe_load(f)
    
    # 更新 OR 範圍
    config['strategy']['or_min_range'] = params_dict['or_min']
    config['strategy']['or_max_range'] = params_dict['or_max']
    
    # 更新其他參數
    for key in TEST_RANGES.keys():
        if key in params_dict:
            config['strategy'][key] = params_dict[key]
        elif key in config['strategy']['profit_stage'] and key in params_dict:
            config['strategy']['profit_stage'][key] = params_dict[key]
    
    # 固定 stage1
    config['strategy']['profit_stage']['stage1_offset_mult'] = FIXED_STAGE1
    config['data']['start_date'] = TRAIN_START
    config['data']['end_date'] = TRAIN_END
    
    # 產生檔名
    filename = (f"or{params_dict['or_name']}_"
                f"b{params_dict['buffer_ratio']}_"
                f"s{params_dict['stop_ratio']}_"
                f"m{params_dict['ma_activation_base']}_"
                f"s2{params_dict['stage2_offset_mult']}_"
                f"s3{params_dict['stage3_offset_mult']}_"
                f"s4{params_dict['stage4_offset_mult']}")
    
    temp_config = f"{OUTPUT_DIR}/{filename}.yaml"
    output_file = f"{OUTPUT_DIR}/{filename}.csv"
    
    with open(temp_config, 'w') as f:
        yaml.dump(config, f)
    
    cmd = f"python backtest.py --config {temp_config} --output {output_file}"
    
    try:
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=180)
        
        # 解析結果
        sharpe = 0
        win_rate = 0
        trades = 0
        total_pnl = 0
        
        for line in result.stdout.split('\n'):
            if '夏普比率:' in line:
                try:
                    sharpe = float(line.split(':')[1].strip())
                except: pass
            elif '勝率:' in line:
                try:
                    win_rate = float(line.split(':')[1].strip().replace('%', ''))
                except: pass
            elif '總交易次數:' in line:
                try:
                    trades = int(line.split(':')[1].strip())
                except: pass
            elif '總損益:' in line:
                try:
                    parts = line.split('(')
                    if len(parts) > 1:
                        pnl_str = parts[1].replace('NTD)', '').replace(',', '').strip()
                        total_pnl = float(pnl_str)
                except: pass
        
        if sharpe != 0:
            result_dict = params_dict.copy()
            result_dict.update({
                'sharpe': sharpe,
                'win_rate': win_rate,
                'trades': trades,
                'total_pnl': total_pnl
            })
            return result_dict
    except Exception as e:
        print(f"錯誤: {e}")
    finally:
        for f in [temp_config, output_file]:
            if os.path.exists(f):
                os.remove(f)
    
    return None

def run_single_test(params_tuple):
    """單一測試 (給平行運算用)"""
    or_idx, b, s, m, s2, s3, s4 = params_tuple
    
    or_option = OR_OPTIONS[or_idx]
    
    params = {
        'or_name': or_option['name'],
        'or_min': or_option['min'],
        'or_max': or_option['max'],
        'buffer_ratio': b,
        'stop_ratio': s,
        'ma_activation_base': m,
        'stage2_offset_mult': s2,
        'stage3_offset_mult': s3,
        'stage4_offset_mult': s4
    }
    return run_backtest(params)

def analyze_results(df):
    """分析結果"""
    print("\n" + "="*70)
    print("📊 各 OR 範圍表現")
    print("="*70)
    
    # 各 OR 範圍的最佳夏普
    for or_name in ['5%', '10%', '15%']:
        subset = df[df['or_name'] == or_name]
        if not subset.empty:
            best = subset.loc[subset['sharpe'].idxmax()]
            print(f"\n{or_name} 範圍 (min={best['or_min']:.0f}, max={best['or_max']:.0f}):")
            print(f"  最佳夏普: {best['sharpe']:.2f}")
            print(f"  最佳組合: b={best['buffer_ratio']}, s={best['stop_ratio']}, m={best['ma_activation_base']}")
    
    # 找出總最佳
    best = df.loc[df['sharpe'].idxmax()]
    print("\n" + "="*70)
    print("✨ 總最佳組合")
    print("="*70)
    print(f"OR 範圍: {best['or_name']} (min={best['or_min']:.0f}, max={best['or_max']:.0f})")
    print(f"buffer_ratio: {best['buffer_ratio']}")
    print(f"stop_ratio: {best['stop_ratio']}")
    print(f"ma_activation_base: {best['ma_activation_base']}")
    print(f"stage2_offset_mult: {best['stage2_offset_mult']}")
    print(f"stage3_offset_mult: {best['stage3_offset_mult']}")
    print(f"stage4_offset_mult: {best['stage4_offset_mult']}")
    print(f"stage1_offset_mult: {FIXED_STAGE1} (固定)")
    print(f"夏普比率: {best['sharpe']:.2f}")
    print(f"勝率: {best['win_rate']:.1f}%")
    print(f"總損益: {best['total_pnl']:,.0f} NTD")
    
    return best

def main():
    print("="*70)
    print("🚀 30分鐘 OR 8參數敏感度分析")
    print(f"OR 範圍選項: 3組")
    print(f"其他參數: 3×3×3×3×3×3 = 729 組")
    print(f"總組合數: 3 × 729 = 2,187 組")
    print(f"使用 {N_PROCESSES} 核心平行運算")
    print("="*70)
    
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    
    # 產生所有組合
    all_combinations = list(itertools.product(
        range(len(OR_OPTIONS)),  # 0,1,2 對應三種 OR 範圍
        TEST_RANGES['buffer_ratio'],
        TEST_RANGES['stop_ratio'],
        TEST_RANGES['ma_activation_base'],
        TEST_RANGES['stage2_offset_mult'],
        TEST_RANGES['stage3_offset_mult'],
        TEST_RANGES['stage4_offset_mult']
    ))
    
    print(f"\n開始時間: {datetime.now().strftime('%H:%M:%S')}")
    start_time = time.time()
    
    # 平行運算
    with Pool(processes=N_PROCESSES) as pool:
        results = pool.map(run_single_test, all_combinations)
    
    # 過濾有效結果
    results = [r for r in results if r is not None]
    
    if not results:
        print("❌ 沒有有效結果")
        return
    
    df = pd.DataFrame(results)
    df.to_csv(f"{OUTPUT_DIR}/sensitivity_results.csv", index=False)
    
    # 顯示各 OR 範圍的前5名
    print("\n" + "="*70)
    print("🏆 各 OR 範圍最佳前5名")
    print("="*70)
    
    for or_name in ['5%', '10%', '15%']:
        subset = df[df['or_name'] == or_name]
        if not subset.empty:
            print(f"\n📊 {or_name} 範圍:")
            top5 = subset.nlargest(5, 'sharpe')
            for i, (idx, row) in enumerate(top5.iterrows(), 1):
                print(f"  {i}. b={row['buffer_ratio']:.2f}, s={row['stop_ratio']:.2f}, m={row['ma_activation_base']:.0f} "
                      f"→ 夏普={row['sharpe']:.2f}")
    
    # 分析結果
    best = analyze_results(df)
    
    # 儲存最佳參數
    with open(f"{OUTPUT_DIR}/best_params.txt", 'w') as f:
        f.write("30分鐘 OR 最佳參數:\n\n")
        f.write(f"OR 範圍: {best['or_name']}\n")
        f.write(f"or_min_range: {best['or_min']:.0f}\n")
        f.write(f"or_max_range: {best['or_max']:.0f}\n\n")
        f.write(f"buffer_ratio: {best['buffer_ratio']}\n")
        f.write(f"stop_ratio: {best['stop_ratio']}\n")
        f.write(f"ma_activation_base: {best['ma_activation_base']}\n")
        f.write(f"stage2_offset_mult: {best['stage2_offset_mult']}\n")
        f.write(f"stage3_offset_mult: {best['stage3_offset_mult']}\n")
        f.write(f"stage4_offset_mult: {best['stage4_offset_mult']}\n")
        f.write(f"stage1_offset_mult: {FIXED_STAGE1} (固定)\n\n")
        f.write(f"夏普比率: {best['sharpe']:.2f}\n")
        f.write(f"勝率: {best['win_rate']:.1f}%\n")
        f.write(f"總損益: {best['total_pnl']:,.0f} NTD\n")
    
    elapsed = time.time() - start_time
    print(f"\n✅ 敏感度分析完成！耗時: {elapsed/60:.1f} 分鐘")
    print(f"結果已儲存至 {OUTPUT_DIR}/")

if __name__ == "__main__":
    main()