# 檔案名稱: config_display.py
# 版本: _02:2026/01/22 (配合新版 T5_trading_gui.py 左右面板布局)
# 說明: 左面板顯示 T0~T4 訊息，右面板顯示 mplfinance K線圖

# 顯示配置說明：
# - field_id: 欄位唯一標識，在執行緒中呼叫 update_specific_field 時使用
# - section:  介面分區 (系統區、行情區、交易區、回報區、策略區)
# - row/col:  在網格中的行列位置 (從0開始)
# - label:    顯示標籤（用於識別，實際顯示為值）
# - color:    文字顏色
# - width:    顯示寬度(像素)
# - panel:    面板歸屬 (left:左側訊息面板)

DISPLAY_CONFIG = { 
    # ===== 頂部欄位 =====
    "TOP_SYMBOL": {"panel":"top", "section":"頂部欄","row":0, "col":0, "label":"商品", "width":120}, 
    "TOP_PRICE":  {"panel":"top", "section":"頂部欄","row":0, "col":1, "label":"現價", "width":120},
    "TOP_CHANGE": {"panel":"top", "section":"頂部欄","row":0, "col":2, "label":"漲跌", "width":140},
    "TOP_HIGH":   {"panel":"top", "section":"頂部欄","row":0, "col":3, "label":"最高", "width":100},
    "TOP_LOW":    {"panel":"top", "section":"頂部欄","row":0, "col":4, "label":"最低", "width":100},
    "TOP_OPEN":   {"panel":"top", "section":"頂部欄","row":0, "col":5, "label":"開盤", "width":100},
    "TOP_REF":    {"panel":"top", "section":"頂部欄","row":0, "col":6, "label":"昨收", "width":100},
    "TOP_VOLUME": {"panel":"top", "section":"頂部欄","row":0, "col":7, "label":"總量", "width":120},
    "TOP_POS":    {"panel":"top", "section":"頂部欄","row":0, "col":8, "label":"總量", "width":120},
    # ========== T0:系統狀態 ==========
    "T0_mg1": {"panel":"left", "section":"系統區", "row":1, "col":0, "label":"狀態", "color":"green", "width":380},
    "T0_mg2": {"panel":"left", "section":"系統區", "row":2, "col":0, "label":"連線", "color":"green", "width":380},
    # ========== T1:行情資料 ==========
    "T1_mg1": {"panel":"left", "section":"行情區", "row":1, "col":0, "label":"狀態", "color":"green", "width":380},
    "T1_1mk": {"panel":"left", "section":"行情區", "row":2, "col":0, "label":"分K", "color": "cyan",  "width":380},
    # ========== T2:交易執行 ==========
    "T2_mg1": {"panel":"left", "section":"交易區", "row":1, "col":0, "label":"狀態", "color":"green", "width":380},
    "T2_mg2": {"panel":"left", "section":"交易區", "row":2, "col":0, "label":"接收", "color":"orange","width":380},
    # ========== T3:回報處理 ==========
    "T3_mg1": {"panel":"left", "section":"回報區", "row":1, "col":0, "label":"狀態", "color":"green", "width":380},
    "T3_ord": {"panel":"left", "section":"回報區", "row":3, "col":0, "label":"委託", "color":"blue" , "width":380},
    "T3_trd": {"panel":"left", "section":"回報區", "row":4, "col":0, "label":"成交", "color":"red",   "width":380},
    # ========== T4:策略訊號 ==========
    "T4_mg1": {"panel":"left", "section":"策略區", "row":1, "col":0, "label":"狀態", "color":"green", "width":380},
    "T4_mg2": {"panel":"left", "section":"策略區", "row":2, "col":0, "label":"訊息", "color":"orange","width":380},
    "T4_mg31":{"panel":"left", "section":"策略區", "row":3, "col":0, "label":"信號", "color":"blue", "width":280},
    "T4_mg32":{"panel":"left", "section":"策略區", "row":3, "col":1, "label":"信號", "color":"blue", "width":100},
    # ========== R5:交易記錄 ==========
    "R5_mg1": {"panel":"left", "section":"記錄區", "row":1, "col":0, "label":"001", "color":"blue", "width":380},
    "R5_mg2": {"panel":"left", "section":"記錄區", "row":2, "col":0, "label":"002", "color":"blue", "width":380},
    "R5_mg3": {"panel":"left", "section":"記錄區", "row":3, "col":0, "label":"003", "color":"blue", "width":380},
    "R5_mg4": {"panel":"left", "section":"記錄區", "row":4, "col":0, "label":"004", "color":"blue", "width":380},
    # ========== X6:損益盈虧 ==========
    "X6_mg1": {"panel":"left", "section":"損益區", "row":1, "col":0, "label":"損益", "color":"green", "width":380, "height_multiplier": 4},

}

# 分區標題對映
SECTION_TITLES = {
    "系統區": "T0 系統狀態",
    "行情區": "T1 行情資料",
    "交易區": "T2 交易執行",
    "回報區": "T3 回報處理",
    "策略區": "T4 ORB策略",
    "記錄區": "R5 交易記錄",
    "損益區": "X6 損益盈虧",
}

# 顏色對映表
COLOR_MAP = {
    "black"  :  "#1E1E1E",
    "white"  :  "#F0F0F0",
    "red"    :  "#FF4444",
    "green"  :  "#00DD00",
    "blue"   :  "#4488FF",
    "yellow" :  "#FFDD00",
    "orange" :  "#FF8800",
    "gray"   :  "#888888",
    "cyan"   :  "#00DDDD",
    "magenta":  "#FF00FF",
    "purple" :  "#AA44FF",
}

# 字型配置
FONT_CONFIG = {
    "title" : {"family": "Microsoft YaHei", "size": 11, "weight": "bold"},
    "normal": {"family": "Microsoft YaHei", "size": 9},
    "small" : {"family": "Microsoft YaHei", "size": 8},
    "mono"  : {"family": "Consolas", "size": 9},
}

# --------------------------------------------------------------------------#
# 輔助函數

def get_field_config(field_id):         # 獲取欄位配置"
    return DISPLAY_CONFIG.get(field_id, {})
def get_section_fields(section_name):   # 獲取指定分區的所有欄位
    fields = []
    for field_id, config in DISPLAY_CONFIG.items():
        if config.get("section") == section_name:
            fields.append((field_id, config))
    return fields
def get_panel_fields(panel_name):       # 獲取指定面板的所有欄位
    fields = []
    for field_id, config in DISPLAY_CONFIG.items():
        if config.get("panel") == panel_name:
            fields.append((field_id, config))
    return fields
def get_all_field_ids():                # 獲取所有欄位ID列表
    return list(DISPLAY_CONFIG.keys())

# --------------------------------------------------------------------------#
# 測試
if __name__ == "__main__":
    print("=== config_display.py 測試 ===")
    print(f"總欄位數: {len(DISPLAY_CONFIG)}")
    print(f"分區數: {len(SECTION_TITLES)}")
    
    print("\n左側面板欄位:")
    left_fields = get_panel_fields("left")
    for field_id, config in left_fields:
        print(f"  {field_id}: {config.get('label', 'N/A')}")
    
    print("\n分區統計:")
    for section in SECTION_TITLES.keys():
        fields = get_section_fields(section)
        print(f"  {section}: {len(fields)} 個欄位")
    
    print("\n配置載入完成!")
