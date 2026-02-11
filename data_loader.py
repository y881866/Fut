import pandas as pd
import numpy as np
import datetime  # ✅ 改為 import datetime
import sqlite3
import pytz
import logging

logger = logging.getLogger(__name__)

def load_data_from_db(db_path, table_name, start_date, end_date):   # 從SQLite數據庫載入原始數據
    try:
        conn = sqlite3.connect(db_path)
        query = f"""
        SELECT ts, o, h, l, c, v
        FROM {table_name}
        WHERE ts >= ? AND ts <= ?
        ORDER BY ts ASC
        """
        start_ts = int(pd.Timestamp(start_date).timestamp() * 1000)
        end_ts = int(pd.Timestamp(end_date).timestamp() * 1000)
        df = pd.read_sql_query(query, conn, params=(start_ts, end_ts))
        conn.close()
        if df.empty:
            raise ValueError(f"數據庫中無數據：{start_date} 到 {end_date}")
        df['datetime'] = pd.to_datetime(df['ts'], unit='ms')
        df['datetime'] = df['datetime'].dt.tz_localize('UTC').dt.tz_convert('Asia/Taipei')
        df.set_index('datetime', inplace=True)
        df.sort_index(inplace=True)
        df = df[['o', 'h', 'l', 'c', 'v']]
        df.columns = ['open', 'high', 'low', 'close', 'volume']
        logger.info(f"✅ 載入 {len(df)} 筆原始數據")
        logger.info(f"📅 時間範圍: {df.index[0]} 到 {df.index[-1]}")
        return df
    except Exception as e:
        logger.error(f"❌ 載入數據失敗: {e}")
        raise

def create_data_feed(df, name='MXF'):                               # 將DataFrame轉換為Backtrader數據源  
    from backtrader.feeds import PandasData
    class CustomData(PandasData):
        lines = ('volume',)
        params = (
            ('datetime', None),
            ('open', 'open'),
            ('high', 'high'),
            ('low', 'low'),
            ('close', 'close'),
            ('volume', 'volume'),
            ('openinterest', None),
        )
    data = CustomData(dataname=df, name=name)
    return data

def resample_dataframe(df, timeframe):                              # 重採樣DataFrame到指定時間框架
    timeframe_map = {
        '1min': '1min',      
        '5min': '5min',      
        '15min': '15min',    
        '30min': '30min',    
        '1h': '1h',
        '4h': '4h',
        '1d': '1D'
    }
    if timeframe not in timeframe_map:
        raise ValueError(f"不支持的時間框架: {timeframe}")
    resample_rule = timeframe_map[timeframe]
    resampled = df.resample(resample_rule).agg({
        'open': 'first',
        'high': 'max',
        'low': 'min',
        'close': 'last',
        'volume': 'sum'
    }).dropna()
    logger.info(f"✅ 重採樣為 {timeframe}: {len(resampled)} 筆數據")
    return resampled

def load_multi_timeframe_data(config):                              # 載入三重時間框架數據 
    logger.info("📊 開始載入三重時間框架數據...")
    df_m1 = load_data_from_db(
        db_path=config['data']['db_path'],
        table_name=config['data']['table_name'],
        start_date=config['data']['start_date'],
        end_date=config['data']['end_date']
    )
    df_m5 = resample_dataframe(df_m1, '5min')
    df_m15 = resample_dataframe(df_m1, '15min')
    data_m1 = create_data_feed(df_m1, name='MXF_M1')
    data_m5 = create_data_feed(df_m5, name='MXF_M5')
    data_m15 = create_data_feed(df_m15, name='MXF_M15')
    logger.info("✅ 三重時間框架數據載入完成")
    return data_m1, data_m5, data_m15

def load_single_timeframe_data(config):                             # 載入單一時間框架數據（用於原始策略）"""
    logger.info("📊 開始載入單一時間框架數據...")
    df_m1 = load_data_from_db(
        db_path=config['data']['db_path'],
        table_name=config['data']['table_name'],
        start_date=config['data']['start_date'],
        end_date=config['data']['end_date']
    )
    data_m1 = create_data_feed(df_m1, name='MXF_M1')
    logger.info("✅ 單一時間框架數據載入完成")
    return data_m1

def test_data_loading():
    """測試數據載入功能"""
    test_config = {
        'data': {
            'db_path': 'data/fut01.db',
            'table_name': 'MXF01K',
            'start_date': '2023-01-01',
            'end_date': '2023-12-31',
                }
    }
    try:
        data_m1, data_m5, data_m15 = load_multi_timeframe_data(test_config)
        print("✅ 三重時間框架測試通過")
        print(f"  1分鐘數據: {len(data_m1)} 筆")
        print(f"  5分鐘數據: {len(data_m5)} 筆")
        print(f"  15分鐘數據: {len(data_m15)} 筆")
        return True
    except Exception as e:
        print(f"❌ 測試失敗: {e}")
        return False

if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    success = test_data_loading()
    if success:
        print("🎉 數據載入模組測試完成")
    else:
        print("❌ 數據載入模組測試失敗")