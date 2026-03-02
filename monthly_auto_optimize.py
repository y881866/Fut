#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
名稱:         monthly_auto_optimize.py
功能:         每月自動參數優化 (加入淡旺季調整)
版本:         _season_02:2026/03/01 - 修正邊界問題、訓練期間定義、參數選取方式
"""

import os
import sys
import yaml
import pandas as pd
import numpy as np
import datetime
import subprocess
import itertools
import argparse
import random
from multiprocessing import Pool, TimeoutError
import time
import multiprocessing
from backtest import run_backtest_from_dict

# ============================================================
# 配置
# ============================================================
BASE_CONFIG = None 
# 自動偵測CPU核心數，避免寫死
N_PROCESSES = multiprocessing.cpu_count()

# ============================================================
# 📅 淡旺季權重表 (從 monthly_stats.py 的結果得出)
# ============================================================
MONTH_WEIGHTS_0900_0930 = {
    1: {'weight': 1.2, 'mode': 'aggressive', 'desc': '旺季', 'p_min': 8, 'p_max': 92},
    2: {'weight': 0.8, 'mode': 'cautious', 'desc': '特殊月', 'p_min': 10, 'p_max': 90},
    3: {'weight': 0.8, 'mode': 'conservative', 'desc': '普通偏淡', 'p_min': 12, 'p_max': 88},
    4: {'weight': 1.0, 'mode': 'normal', 'desc': '次旺', 'p_min': 10, 'p_max': 90},
    5: {'weight': 1.0, 'mode': 'normal', 'desc': '次旺', 'p_min': 10, 'p_max': 90},
    6: {'weight': 1.0, 'mode': 'normal', 'desc': '次旺', 'p_min': 10, 'p_max': 90},
    7: {'weight': 1.2, 'mode': 'aggressive', 'desc': '旺季', 'p_min': 8, 'p_max': 92},
    8: {'weight': 1.0, 'mode': 'normal', 'desc': '次旺', 'p_min': 10, 'p_max': 90},
    9: {'weight': 0.8, 'mode': 'conservative', 'desc': '普通偏淡', 'p_min': 12, 'p_max': 88},
    10: {'weight': 1.0, 'mode': 'normal', 'desc': '次旺', 'p_min': 10, 'p_max': 90},
    11: {'weight': 1.0, 'mode': 'normal', 'desc': '次旺', 'p_min': 10, 'p_max': 90},
    12: {'weight': 0.6, 'mode': 'rest', 'desc': '淡季', 'p_min': 15, 'p_max': 85}
}

MONTH_WEIGHTS_0845_0915 = {
    1: {'weight': 1.1, 'mode': 'normal', 'desc': '次旺', 'p_min': 10, 'p_max': 90},
    2: {'weight': 1.3, 'mode': 'aggressive', 'desc': '超級旺季', 'p_min': 5, 'p_max': 95},
    3: {'weight': 1.0, 'mode': 'normal', 'desc': '次旺', 'p_min': 10, 'p_max': 90},
    4: {'weight': 0.9, 'mode': 'conservative', 'desc': '普通', 'p_min': 12, 'p_max': 88},
    5: {'weight': 1.1, 'mode': 'normal', 'desc': '次旺', 'p_min': 10, 'p_max': 90},
    6: {'weight': 0.7, 'mode': 'cautious', 'desc': '淡季', 'p_min': 15, 'p_max': 85},
    7: {'weight': 1.2, 'mode': 'aggressive', 'desc': '旺季', 'p_min': 8, 'p_max': 92},
    8: {'weight': 1.3, 'mode': 'aggressive', 'desc': '超級旺季', 'p_min': 5, 'p_max': 95},
    9: {'weight': 0.7, 'mode': 'cautious', 'desc': '淡季', 'p_min': 15, 'p_max': 85},
    10: {'weight': 1.2, 'mode': 'aggressive', 'desc': '旺季', 'p_min': 8, 'p_max': 92},
    11: {'weight': 0.9, 'mode': 'conservative', 'desc': '普通', 'p_min': 12, 'p_max': 88},
    12: {'weight': 0.4, 'mode': 'rest', 'desc': '超級淡季', 'p_min': 20, 'p_max': 80}
}

MONTH_WEIGHTS = MONTH_WEIGHTS_0900_0930

# 敏感度分析參數範圍
SENSITIVITY_RANGES = {
    'buffer_ratio': [0.05, 0.06, 0.07],
    'stop_ratio': [0.24, 0.26, 0.28],
    'ma_activation_base': [10, 12, 14],
    'stage2_offset_mult': [-0.4, -0.5, -0.6],
    'stage3_offset_mult': [-0.7, -0.8, -0.9],
    'stage4_offset_mult': [-1.3, -1.4, -1.5]
}

# 參數優化範圍
OPTIMIZE_RANGES = {
    'buffer_ratio': [0.055, 0.06, 0.065, 0.07],
    'stop_ratio': [0.25, 0.26, 0.27, 0.28],
    'ma_activation_base': [10, 11, 12, 13],
    'stage2_offset_mult': [-0.35, -0.4, -0.45, -0.5],
    'stage3_offset_mult': [-0.6, -0.65, -0.7, -0.75],
    'stage4_offset_mult': [-1.2, -1.25, -1.3, -1.35]
}

# 固定參數
FIXED_PARAMS = {
    'stage1_offset_mult': -0.1
}


# ============================================================
# 步驟1: 計算OR統計 (加入淡旺季調整)
# ============================================================
def calculate_or_stats(s_date, e_date, target_month):
    """
    取近半年數據計算OR統計 - 加入月份調整
    
    Args:
        s_date: 訓練開始日期
        e_date: 訓練截止日期
        target_month: 目標月份 (要交易的月份)
    
    Returns:
        or_params: 參數字典
        daily_or: 每日OR數據
    """
    import Class_utils as utils
    
    # 檢查目標月份是否有效
    if target_month not in MONTH_WEIGHTS:
        print(f"⚠️ 警告：月份 {target_month} 不在權重表中，使用預設值")
        month_config = {'weight': 1.0, 'mode': 'normal', 'desc': '普通', 'p_min': 10, 'p_max': 90}
    else:
        month_config = MONTH_WEIGHTS[target_month]
    
    print(f"\n📊 步驟1: 計算OR統計 (數據起訖日期: {s_date}～{e_date})")
    print(f"   📅 目標月份: {target_month}月 ({month_config['desc']})")
    print(f"   權重: {month_config['weight']}, 模式: {month_config['mode']}")
    print(f"   使用百分位數: P{month_config['p_min']}-P{month_config['p_max']}")

    df = utils.load_data_from_db( s_date.strftime('%Y-%m-%d'),   e_date.strftime('%Y-%m-%d')  )
    
    # 過濾 (08:45-09:15) or (09:00-09:29) (修正邊界問題：只用 < 09:30)
    df['time'] = df['dt0'].dt.time
    mask_0900 = (df['time'] >= datetime.time(9,  0)) & (df['time'] < datetime.time(9, 30))
    mask_0845 = (df['time'] >= datetime.time(8, 45)) & (df['time'] < datetime.time(9, 15))
    mask = mask_0900
    print(f"   OR時間範圍: 09:00:00 ~ 09:29:59")
    df_morning = df[mask].copy()
    
    # 計算每日OR
    df_morning['date'] = df_morning['dt0'].dt.date
    daily_or = df_morning.groupby('date').apply(
        lambda x: x['High'].max() - x['Low'].min()
    ).reset_index()
    daily_or.columns = ['date', 'or_range']
       
    # 取最近 N 個交易日 (按日期排序)
    daily_or = daily_or.sort_values('date')
    or_values = daily_or['or_range'].values
    
    # 根據月份調整百分位數
    p_min = np.percentile(or_values, month_config['p_min'])
    p_max = np.percentile(or_values, month_config['p_max'])

    print(f"   實際交易日數: {len(daily_or)}")
    print(f"   計算結果: min={p_min:.0f}, max={p_max:.0f}")
    
    # 三組OR參數 (保留原本的5%、10%、15%供參考)
    or_params = {
        '5%': {
            'or_min_range': int(np.percentile(or_values, 5)),
            'or_max_range': int(np.percentile(or_values, 95))
        },
        '10%': {
            'or_min_range': int(np.percentile(or_values, 10)),
            'or_max_range': int(np.percentile(or_values, 90))
        },
        '15%': {
            'or_min_range': int(np.percentile(or_values, 15)),
            'or_max_range': int(np.percentile(or_values, 85))
        },
        'season_adjusted': {
            'or_min_range': int(p_min),
            'or_max_range': int(p_max),
            'month': target_month,
            'mode': month_config['mode'],
            'weight': month_config['weight']
        }
    }
    print(f"   📊 參考參數:")
    print(f"    5%: {or_params['5%']['or_min_range']}~{or_params['5%']['or_max_range']}")
    print(f"   10%: {or_params['10%']['or_min_range']}~{or_params['10%']['or_max_range']}")
    print(f"   15%: {or_params['15%']['or_min_range']}~{or_params['15%']['or_max_range']}")
    print(f"   ✅ 本月採用: {or_params['season_adjusted']['or_min_range']}~{or_params['season_adjusted']['or_max_range']}")
    return or_params, daily_or


# ============================================================
# 步驟2: 敏感度分析 (使用均勻分佈選取參數)
# ============================================================
def generate_uniform_samples(combinations, n_samples=8):
    """均勻分佈選取參數組合"""
    if len(combinations) <= n_samples:
        return combinations
    step = len(combinations) // n_samples
    indices = [i * step for i in range(n_samples)]
    return [combinations[i] for i in indices]

def run_sensitivity(or_params, train_start, train_end):
    """執行敏感度分析 - 使用均勻分佈選取參數"""
    print(f"\n📊 步驟2: 敏感度分析 (8參數)  (數據起訖日期: {train_start}～{train_end})")
    start_time = time.time()
    results = []
    # 使用季節調整後的OR參數
    season_params = or_params['season_adjusted']
    print(f"   使用OR參數: {season_params['or_min_range']}~{season_params['or_max_range']}")
    print(f"   模式: {season_params['mode']}, 權重: {season_params['weight']}")
    # 產生所有組合
    combinations = list(itertools.product(
        SENSITIVITY_RANGES['buffer_ratio'],
        SENSITIVITY_RANGES['stop_ratio'],
        SENSITIVITY_RANGES['ma_activation_base'],
        SENSITIVITY_RANGES['stage2_offset_mult'],
        SENSITIVITY_RANGES['stage3_offset_mult'],
        SENSITIVITY_RANGES['stage4_offset_mult']
    ))
    # 均勻選取8組 (修正：從隨機改為均勻分佈)
    test_combinations = generate_uniform_samples(combinations, 8)
    # 準備測試參數
    test_params = []
    for combo in test_combinations:
        params = {
            'or_name': f"season_{season_params['month']}月",
            'or_min_range': season_params['or_min_range'],
            'or_max_range': season_params['or_max_range'],
            'buffer_ratio': combo[0],
            'stop_ratio': combo[1],
            'ma_activation_base': combo[2],
            'stage2_offset_mult': combo[3],
            'stage3_offset_mult': combo[4],
            'stage4_offset_mult': combo[5],
            'stage1_offset_mult': -0.1,
            'month': season_params['month'],
            'mode': season_params['mode'],
            'weight': season_params['weight']
        }
        test_params.append(params)
    # 平行回測 (加入timeout)
    try:
        with Pool(processes=N_PROCESSES) as pool:
            test_args = [(params, train_start, train_end) for params in test_params]
            async_result = pool.starmap_async(run_backtest, test_args)
            batch_results = async_result.get()  # 5分鐘timeout
            results.extend([r for r in batch_results if r is not None])
    except TimeoutError:
        print("❌ 敏感度分析 timeout")
        return pd.DataFrame()
    except Exception as e:
        print(f"❌ 敏感度分析錯誤: {e}")
        return pd.DataFrame()
    # 分析結果
    df = pd.DataFrame(results)
    # 🔥 計算結束時間和耗時
    end_time = time.time()
    end_datetime = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    elapsed = end_time - start_time
    print(f"   📊 敏感度分析結果:")
    print(f"      結束時間: {end_datetime}")
    print(f"      耗時: {elapsed:.1f} 秒 ({elapsed/60:.1f} 分鐘)")
    print(f"      有效測試: {len(df)} 組")
    if not df.empty:  print(f"      最佳夏普: {df['sharpe'].max():.2f}")
    return df


# ============================================================
# 步驟3: 參數優化
# ============================================================
def run_optimize(season_params, train_start, train_end):
    """執行參數優化"""
    print(f"\n🎯 步驟3: 參數優化 (6參數熱區細調)  (數據起訖日期: {train_start}～{train_end})")
    # 🔥 記錄開始時間
    start_time = time.time()
    # 產生所有組合
    combinations = list(itertools.product(
        OPTIMIZE_RANGES['buffer_ratio'],
        OPTIMIZE_RANGES['stop_ratio'],
        OPTIMIZE_RANGES['ma_activation_base'],
        OPTIMIZE_RANGES['stage2_offset_mult'],
        OPTIMIZE_RANGES['stage3_offset_mult'],
        OPTIMIZE_RANGES['stage4_offset_mult']
    ))
    print(f"   總組合數: {len(combinations)}")
    # 準備參數
    test_params = []
    for combo in combinations:
        params = {
            'or_min_range': season_params['or_min_range'],
            'or_max_range': season_params['or_max_range'],
            'buffer_ratio': combo[0],
            'stop_ratio': combo[1],
            'ma_activation_base': combo[2],
            'stage2_offset_mult': combo[3],
            'stage3_offset_mult': combo[4],
            'stage4_offset_mult': combo[5],
            'stage1_offset_mult': -0.1,
            'month': season_params['month'],
            'mode': season_params['mode'],
            'weight': season_params['weight']
        }
        test_params.append(params)
    # 平行回測 (加入timeout)
    try:
        with Pool(processes=N_PROCESSES) as pool:
            test_args = [(params, train_start, train_end) for params in test_params]
            async_result = pool.starmap_async(run_backtest, test_args)
            results = async_result.get()  
    except TimeoutError:
        print("❌ 參數優化 timeout")
        return None
    except Exception as e:
        print(f"❌ 參數優化錯誤: {e}")
        return None
    
    results = [r for r in results if r is not None]
    if not results:
        print("❌ 沒有有效的回測結果")
        return None
    df = pd.DataFrame(results)
    # 找出最佳
    best = df.loc[df['sharpe'].idxmax()]
    # 🔥 計算結束時間和耗時
    end_time = time.time()
    end_datetime = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    elapsed = end_time - start_time
    print(f"   ✨ 最佳參數組合:")
    print(f"      結束時間: {end_datetime}")
    print(f"      耗時: {elapsed:.1f} 秒 ({elapsed/60:.1f} 分鐘)")
    print(f"      or_min_range: {best['or_min_range']}")
    print(f"      or_max_range: {best['or_max_range']}")
    print(f"      buffer_ratio: {best['buffer_ratio']}")
    print(f"      stop_ratio: {best['stop_ratio']}")
    print(f"      ma_activation_base: {best['ma_activation_base']}")
    print(f"      stage2_offset_mult: {best['stage2_offset_mult']}")
    print(f"      stage3_offset_mult: {best['stage3_offset_mult']}")
    print(f"      stage4_offset_mult: {best['stage4_offset_mult']}")
    print(f"      夏普比率: {best['sharpe']:.2f}")
    return best.to_dict()

def save_optimization_report(best_params, month, season_info, train_start, train_end, elapsed):
    """儲存優化報表"""
    report_file = f"optimize_report_{month}.txt"
    
    with open(report_file, 'w', encoding='utf-8') as f:
        f.write("="*60 + "\n")
        f.write("📊 月度參數優化報表\n")
        f.write("="*60 + "\n")
        f.write(f"執行時間: {datetime.datetime.now()}\n")
        f.write(f"目標月份: {month}\n")
        f.write(f"訓練期間: {train_start} ~ {train_end}\n")
        f.write(f"耗時: {elapsed:.1f} 分鐘\n")
        f.write(f"月份模式: {season_info['mode']}\n")
        f.write(f"權重: {season_info['weight']}\n")
        f.write("-"*60 + "\n")
        f.write("最佳參數:\n")
        for key, value in best_params.items():
            f.write(f"  {key}: {value}\n")
        f.write("="*60 + "\n")
    
    print(f"📄 報表已儲存: {report_file}")
    return report_file

# 在 main() 最後呼叫


# ============================================================
# 回測函數 (共用) - 記憶體版本
# ============================================================
def run_backtest(params, train_start, train_end):
    """執行單次回測 - 直接使用記憶體，不寫檔案"""
    try:
        # 載入基礎配置
        with open(BASE_CONFIG, 'r') as f:
            config = yaml.safe_load(f)

        # 更新參數
        config['data']['start_date'] = train_start
        config['data']['end_date'] = train_end
        # 更新策略參數
        for key, value in params.items():
            if key in config['strategy']:
                config['strategy'][key] = value
            elif 'profit_stage' in config['strategy'] and key in config['strategy']['profit_stage']:
                config['strategy']['profit_stage'][key] = value
        # 直接呼叫記憶體版本
        result = run_backtest_from_dict(config)
        if result['success']:
            params['sharpe'] = result['metrics'].get('sharpe_ratio', 0)
            return params
        else:
            return None
    except Exception as e:
        print(f"  回測錯誤: {e}")
        return None

# ============================================================
# 步驟4: 產生本月設定檔 (加入月份備註)
# ============================================================
def generate_monthly_config(best_params, month, season_info):
    """產生本月策略設定檔 - 加入月份資訊"""
    # 載入基礎配置
    with open(BASE_CONFIG, 'r') as f:
        config = yaml.safe_load(f)
    # 更新參數
    for key, value in best_params.items():
        if key in config['strategy']:
            config['strategy'][key] = value
        elif 'profit_stage' in config['strategy'] and key in config['strategy']['profit_stage']:
            config['strategy']['profit_stage'][key] = value
    # 加入月份註解
    config['strategy']['month_info'] = {
        'target_month': month,
        'season_mode': season_info['mode'],
        'season_weight': season_info['weight'],
        'or_adjustment': f"P{season_info['p_min']}-P{season_info['p_max']}"
    }
    # 寫入新設定檔
    output_file = f"config_orb_{month}.yaml"
    with open(output_file, 'w', encoding='utf-8') as f:
        yaml.dump(config, f, allow_unicode=True, sort_keys=False)
    print(f"  ✅ 已儲存: {output_file}")
    return output_file

# ============================================================
# 主程式
# ============================================================
def main():
    global N_PROCESSES, BASE_CONFIG 
    parser = argparse.ArgumentParser(description='月度自動參數優化 (淡旺季調整版)')
    parser.add_argument('--config', '-c', default='config_orb_005.yaml', help='基礎設定檔')
    parser.add_argument('--date', '-d', help='執行日期 (YYYY-MM-DD)，預設今天')
    parser.add_argument('--cores', '-n', type=int, default=N_PROCESSES,  help=f'平行處理核心數 (預設: {N_PROCESSES})')
    
    args = parser.parse_args()
    
    # 設定核心數

    N_PROCESSES = args.cores
    BASE_CONFIG = args.config
    print("="*70)
    print("🚀 月度自動參數優化 (淡旺季調整版)")
    print("="*70)
    
    # 使用指定的日期
    if args.date:
        execute_date = datetime.datetime.strptime(args.date, '%Y-%m-%d')
    else:
        execute_date = datetime.datetime.now()
    
    # 目標月份 = 執行日期的月份 (要交易的那個月)
    target_month = execute_date.month
    target_year = execute_date.year
    # 訓練期間 = 執行日期前N天 ~ 前一天
    train_end   = execute_date - datetime.timedelta(days=1)
    train_start = (train_end - datetime.timedelta(days=180)).replace(day=1)   # 取180天前 將日期調整到當月第一天

    month = execute_date.strftime('%Y%m')
    train_start_str = train_start.strftime('%Y-%m-%d')
    train_end_str   = train_end.strftime('%Y-%m-%d')
    print(f"執行日期: {execute_date.date()}")
    print(f"訓練期間: {train_start_str} ~ {train_end_str}")
    print(f"目標月份: {target_year}年{target_month}月 (要交易的月份)")
    print(f"使用核心數: {N_PROCESSES}")
    start_time = time.time()

    # 步驟1: 計算OR統計 (含淡旺季調整)
    or_params, daily_or = calculate_or_stats(train_start, train_end, target_month)
    # 取得季節調整後的參數
    season_params = or_params['season_adjusted']
    season_info = {
        'month': season_params['month'],
        'mode': season_params['mode'],
        'weight': season_params['weight'],
        'p_min': MONTH_WEIGHTS[season_params['month']]['p_min'],
        'p_max': MONTH_WEIGHTS[season_params['month']]['p_max']
    }
    
    # 步驟2: 敏感度分析
    sensitivity_results = run_sensitivity(or_params, train_start_str, train_end_str)
    if sensitivity_results.empty:
        print("❌ 敏感度分析失敗")
        return
    
    # 步驟3: 參數優化
    best_params = run_optimize(season_params, train_start_str, train_end_str)
    if best_params is None:
        print("❌ 參數優化失敗")
        return
    
    # 步驟4: 產生本月設定檔
    config_file = generate_monthly_config(best_params, month, season_info)
    elapsed = time.time() - start_time
    print(f"\n✅ 完成！耗時: {elapsed/60:.1f} 分鐘")
    print(f"本月策略設定檔: {config_file}")
    
    # 顯示月份建議
    weight = season_info['weight']
    if weight > 1.1:
        print(f"\n🌟 旺季建議: 可以積極操作，倉位可提高至 {weight}倍")
    elif weight < 0.8:
        print(f"\n⭐ 淡季建議: 保守操作，倉位降至 {weight}倍，或考慮休息")
    else:
        print(f"\n⚖️ 正常月份: 正常操作")

    
    report_file = save_optimization_report( best_params, month, season_info, train_start_str, train_end_str, elapsed/60 )    


if __name__ == "__main__":
    main()