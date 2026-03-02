#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
名稱:         optimize_30min.py
功能:         30分鐘 OR 參數優化 (在敏感度分析的熱區細調)
參數:         buffer, stop, ma, s2, s3, s4
組合數:       4×4×4×4×4×4 = 4,096 組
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
BASE_CONFIG = 'config_orb_30min_10percent.yaml'  # 用 10% OR 範圍
TRAIN_START = '2025-08-01'
TRAIN_END = '2026-01-31'
OUTPUT_DIR = 'optimize_30min'
N_PROCESSES = 8

# 固定參數
FIXED_PARAMS = {
    'or_min_range': 82,      # 10% 範圍
    'or_max_range': 300,     # 10% 範圍
    'stage1_offset_mult': -0.1
}

# 參數優化範圍 (在熱區細調)
OPT_RANGES = {
    'buffer_ratio': [0.055, 0.06, 0.065, 0.07],
    'stop_ratio': [0.25, 0.26, 0.27, 0.28],
    'ma_activation_base': [10, 11, 12, 13],
    'stage2_offset_mult': [-0.35, -0.4, -0.45, -0.5],
    'stage3_offset_mult': [-0.6, -0.65, -0.7, -0.75],
    'stage4_offset_mult': [-1.2, -1.25, -1.3, -1.35]
}

def run_backtest(params_dict):
    """執行單次回測"""
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    
    with open(BASE_CONFIG, 'r') as f:
        config = yaml.safe_load(f)
    
    # 更新固定參數
    for key, value in FIXED_PARAMS.items():
        if key in config['strategy']:
            config['strategy'][key] = value
        elif 'profit_stage' in config['strategy'] and key in config['strategy']['profit_stage']:
            config['strategy']['profit_stage'][key] = value
    
    # 更新優化參數
    for key, value in params_dict.items():
        if key in config['strategy']:
            config['strategy'][key] = value
        elif 'profit_stage' in config['strategy'] and key in config['strategy']['profit_stage']:
            config['strategy']['profit_stage'][key] = value
    
    config['data']['start_date'] = TRAIN_START
    config['data']['end_date'] = TRAIN_END
    
    # 產生檔名
    filename = (f"b{params_dict['buffer_ratio']}_"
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
    b, s, m, s2, s3, s4 = params_tuple
    params = {
        'buffer_ratio': b,
        'stop_ratio': s,
        'ma_activation_base': m,
        'stage2_offset_mult': s2,
        'stage3_offset_mult': s3,
        'stage4_offset_mult': s4
    }
    return run_backtest(params)

def analyze_results(df):
    """分析優化結果"""
    print("\n" + "="*70)
    print("📊 參數熱區分析 (top20)")
    print("="*70)
    
    top20 = df.nlargest(20, 'sharpe')
    
    for param in ['buffer_ratio', 'stop_ratio', 'ma_activation_base', 
                  'stage2_offset_mult', 'stage3_offset_mult', 'stage4_offset_mult']:
        print(f"\n{param} 最佳範圍:")
        values = top20[param].value_counts().sort_index()
        for val, count in values.items():
            print(f"  {val}: {count}次")
    
    # 找出最佳組合
    best = df.loc[df['sharpe'].idxmax()]
    print("\n" + "="*70)
    print("✨ 最佳參數組合")
    print("="*70)
    print(f"buffer_ratio: {best['buffer_ratio']}")
    print(f"stop_ratio: {best['stop_ratio']}")
    print(f"ma_activation_base: {best['ma_activation_base']}")
    print(f"stage2_offset_mult: {best['stage2_offset_mult']}")
    print(f"stage3_offset_mult: {best['stage3_offset_mult']}")
    print(f"stage4_offset_mult: {best['stage4_offset_mult']}")
    print(f"夏普比率: {best['sharpe']:.2f}")
    print(f"勝率: {best['win_rate']:.1f}%")
    print(f"總損益: {best['total_pnl']:,.0f} NTD")
    
    return best

def main():
    print("="*70)
    print("🚀 30分鐘 OR 參數優化 (熱區細調)")
    print(f"OR 範圍: 10% (min=82, max=300)")
    print(f"參數範圍:")
    print(f"  buffer_ratio: {OPT_RANGES['buffer_ratio']}")
    print(f"  stop_ratio: {OPT_RANGES['stop_ratio']}")
    print(f"  ma_activation_base: {OPT_RANGES['ma_activation_base']}")
    print(f"  stage2_offset_mult: {OPT_RANGES['stage2_offset_mult']}")
    print(f"  stage3_offset_mult: {OPT_RANGES['stage3_offset_mult']}")
    print(f"  stage4_offset_mult: {OPT_RANGES['stage4_offset_mult']}")
    print(f"組合數: 4×4×4×4×4×4 = 4,096 組")
    print(f"使用 {N_PROCESSES} 核心平行運算")
    print("="*70)
    
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    
    # 產生所有組合
    all_combinations = list(itertools.product(
        OPT_RANGES['buffer_ratio'],
        OPT_RANGES['stop_ratio'],
        OPT_RANGES['ma_activation_base'],
        OPT_RANGES['stage2_offset_mult'],
        OPT_RANGES['stage3_offset_mult'],
        OPT_RANGES['stage4_offset_mult']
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
    df.to_csv(f"{OUTPUT_DIR}/optimize_results.csv", index=False)
    
    # 顯示最佳前20名
    print("\n" + "="*70)
    print("🏆 最佳前20名組合")
    print("="*70)
    top20 = df.nlargest(20, 'sharpe')
    for i, (idx, row) in enumerate(top20.iterrows(), 1):
        print(f"{i:2d}. b={row['buffer_ratio']:.3f}, s={row['stop_ratio']:.2f}, m={row['ma_activation_base']:.0f}, "
              f"s2={row['stage2_offset_mult']:.2f}, s3={row['stage3_offset_mult']:.2f}, s4={row['stage4_offset_mult']:.2f} "
              f"→ 夏普={row['sharpe']:.2f}, 勝率={row['win_rate']:.1f}%, 損益={row['total_pnl']:,.0f}")
    
    # 分析結果
    best = analyze_results(df)
    
    # 儲存最佳參數
    with open(f"{OUTPUT_DIR}/best_params.txt", 'w') as f:
        f.write("30分鐘 OR 最佳參數 (優化結果):\n\n")
        f.write(f"OR 範圍: 10% (82-300)\n\n")
        f.write(f"buffer_ratio: {best['buffer_ratio']}\n")
        f.write(f"stop_ratio: {best['stop_ratio']}\n")
        f.write(f"ma_activation_base: {best['ma_activation_base']}\n")
        f.write(f"stage2_offset_mult: {best['stage2_offset_mult']}\n")
        f.write(f"stage3_offset_mult: {best['stage3_offset_mult']}\n")
        f.write(f"stage4_offset_mult: {best['stage4_offset_mult']}\n")
        f.write(f"stage1_offset_mult: -0.1 (固定)\n\n")
        f.write(f"夏普比率: {best['sharpe']:.2f}\n")
        f.write(f"勝率: {best['win_rate']:.1f}%\n")
        f.write(f"總損益: {best['total_pnl']:,.0f} NTD\n")
    
    elapsed = time.time() - start_time
    print(f"\n✅ 參數優化完成！耗時: {elapsed/60:.1f} 分鐘")
    print(f"結果已儲存至 {OUTPUT_DIR}/")

if __name__ == "__main__":
    main()