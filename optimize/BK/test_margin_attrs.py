#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
測試永豐API margin_data 的所有屬性
"""

import logging
import json
import sys
import os
from datetime import datetime

# 設定日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger('MARGIN_TEST')

# 加入您的專案路徑
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import Class_utils as utils
import Class_SPFAPI

def test_margin_attributes():
    """測試 margin_data 的所有屬性"""
    
    logger.info("="*60)
    logger.info("開始測試 margin_data 屬性")
    logger.info("="*60)
    
    try:
        # 1. 初始化全局參數
        global_params = utils.GlobalParams()
        global_params.simu = False  # 正式盤
        global_params.init_t0()
        
        # 2. 建立 API 實例
        api = Class_SPFAPI.SPFAPI(global_params)
        
        # 3. 登入
        logger.info("步驟 1: 登入API...")
        login_result = api.proc_login()
        logger.info(f"登入結果: {login_result}")
        
        # 4. 取得商品代號（需要先取得合約）
        logger.info("步驟 2: 取得商品代號...")
        contract_result = api.get_ccode()
        logger.info(f"商品代號: {api.code}")
        
        # 5. 查詢保證金
        logger.info("步驟 3: 查詢保證金...")
        margin_data = api.api.margin(api.api.futopt_account)
        
        if not margin_data:
            logger.error("❌ 無法取得 margin_data")
            return
        
        logger.info("✅ 成功取得 margin_data")
        logger.info(f"margin_data 類型: {type(margin_data)}")
        
        # 6. 列出所有屬性
        logger.info("\n" + "="*60)
        logger.info("margin_data 所有屬性一覽")
        logger.info("="*60)
        
        attributes = []
        for attr in dir(margin_data):
            if not attr.startswith('_'):  # 跳過私有屬性
                try:
                    value = getattr(margin_data, attr)
                    # 如果是方法或內建函數，跳過
                    if callable(value):
                        continue
                    attributes.append((attr, value))
                except Exception as e:
                    attributes.append((attr, f"<讀取錯誤: {e}>"))
        
        # 排序後輸出
        for attr, value in sorted(attributes):
            logger.info(f"  {attr:30s} = {value}")
        
        # 7. 特別關注常用的屬性
        logger.info("\n" + "="*60)
        logger.info("常用屬性對照")
        logger.info("="*60)
        
        common_attrs = [
            'yesterday_balance', 'today_balance', 'available_margin',
            'equity', 'initial_margin', 'maintenance_margin',
            'risk_indicator', 'future_settle_profitloss',
            'option_settle_profitloss', 'future_open_position',
            'option_open_position', 'margin_call'
        ]
        
        for attr in common_attrs:
            if hasattr(margin_data, attr):
                value = getattr(margin_data, attr)
                logger.info(f"  {attr:30s} = {value}")
            else:
                logger.info(f"  {attr:30s} = ❌ 不存在")
        
        # 8. 整理成字典格式（您需要的）
        logger.info("\n" + "="*60)
        logger.info("建議的 account_info 格式")
        logger.info("="*60)
        
        account_info = {}
        
        # 嘗試取得各種可能的屬性
        possible_mappings = {
            "账户ID": ("account_id", None),  # 這個可能要另外取得
            "可用保证金": ("available_margin", None),
            "账户净值": ("equity", None),
            "原始保证金": ("initial_margin", None),
            "维持保证金": ("maintenance_margin", None),
            "风险指标": ("risk_indicator", None),
            "昨日余额": ("yesterday_balance", None),
            "今日余额": ("today_balance", None),
            "期貨平倉損益": ("future_settle_profitloss", None),
            "選擇權平倉損益": ("option_settle_profitloss", None),
            "未沖銷期貨損益": ("future_open_position", None),
            "未沖銷選擇權損益": ("option_open_position", None),
            "追繳保證金": ("margin_call", None),
        }
        
        for display_name, (attr_name, _) in possible_mappings.items():
            if hasattr(margin_data, attr_name):
                value = getattr(margin_data, attr_name)
                account_info[display_name] = round(value, 2) if isinstance(value, (int, float)) else value
            else:
                account_info[display_name] = "❌ 不存在"
        
        # 格式化輸出
        logger.info(json.dumps(account_info, ensure_ascii=False, indent=2))
        
        # 9. 如果有帳戶資訊，也取得 account_id
        try:
            if hasattr(api, 'api') and hasattr(api.api, 'futopt_account'):
                fut_account = api.api.futopt_account
                if fut_account:
                    account_info["账户ID"] = fut_account.account_id
                    logger.info(f"\n✅ 取得 account_id: {fut_account.account_id}")
        except Exception as e:
            logger.warning(f"無法取得 account_id: {e}")
        
        return margin_data, account_info
        
    except Exception as e:
        logger.error(f"❌ 測試過程中發生錯誤: {e}")
        import traceback
        traceback.print_exc()
        return None, None
    
    finally:
        # 登出
        try:
            logger.info("\n步驟 4: 登出API...")
            api.proc_logout()
            logger.info("✅ 登出完成")
        except:
            pass

if __name__ == "__main__":
    margin_data, account_info = test_margin_attributes()
    
    if account_info:
        print("\n" + "="*60)
        print("最終 account_info 結果")
        print("="*60)
        print(json.dumps(account_info, ensure_ascii=False, indent=2))