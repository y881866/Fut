DISPLAY_CONFIG = {
    # ===== 系統狀態 (2行) =====
    "SYS_CONN": {"panel":"left", "section":"系統狀態", "row":1, "col":0, "label":"連線", "width":380},
    "SYS_TIME": {"panel":"left", "section":"系統狀態", "row":2, "col":0, "label":"時間", "width":380},
    
    # ===== 線程狀態 (4行，每行2欄) =====
    "THR_T1": {"panel":"left", "section":"線程狀態", "row":1, "col":0, "label":"T1", "width":187},
    "THR_T1_DATA": {"panel":"left", "section":"線程狀態", "row":1, "col":1, "label":"", "width":187},
    "THR_T2": {"panel":"left", "section":"線程狀態", "row":2, "col":0, "label":"T2", "width":187},
    "THR_T2_DATA": {"panel":"left", "section":"線程狀態", "row":2, "col":1, "label":"", "width":187},
    "THR_T3": {"panel":"left", "section":"線程狀態", "row":3, "col":0, "label":"T3", "width":187},
    "THR_T3_DATA": {"panel":"left", "section":"線程狀態", "row":3, "col":1, "label":"", "width":187},
    "THR_T4": {"panel":"left", "section":"線程狀態", "row":4, "col":0, "label":"T4", "width":187},
    "THR_T4_DATA": {"panel":"left", "section":"線程狀態", "row":4, "col":1, "label":"", "width":187},
    
    # ===== 即時行情 (2行) =====
    "PRICE_NOW": {"panel":"left", "section":"即時行情", "row":1, "col":0, "label":"現價", "width":380},
    "VOL_INFO": {"panel":"left", "section":"即時行情", "row":2, "col":0, "label":"成交量", "width":380},
    
    # ===== 交易閉環 (4行) =====
    "LOOP_SEND": {"panel":"left", "section":"交易閉環", "row":1, "col":0, "label":"T4發送", "width":380},
    "LOOP_EXEC": {"panel":"left", "section":"交易閉環", "row":2, "col":0, "label":"T2下單", "width":380},
    "LOOP_REPORT": {"panel":"left", "section":"交易閉環", "row":3, "col":0, "label":"T3回報", "width":380},
    "LOOP_CONFIRM": {"panel":"left", "section":"交易閉環", "row":4, "col":0, "label":"T4確認", "width":380},
    
    # ===== 委託成交 (2行) =====
    "LAST_ORDER": {"panel":"left", "section":"委託成交", "row":1, "col":0, "label":"委託", "width":380},
    "LAST_TRADE": {"panel":"left", "section":"委託成交", "row":2, "col":0, "label":"成交", "width":380},
    
    # ===== 策略狀態 (3行) =====
    "STR_OR": {"panel":"left", "section":"策略狀態", "row":1, "col":0, "label":"OR區間", "width":380},
    "STR_POS": {"panel":"left", "section":"策略狀態", "row":2, "col":0, "label":"持倉", "width":187},
    "STR_COST": {"panel":"left", "section":"策略狀態", "row":2, "col":1, "label":"成本", "width":187},
    "STR_STOP": {"panel":"left", "section":"策略狀態", "row":3, "col":0, "label":"止損", "width":187},
    "STR_TARGET": {"panel":"left", "section":"策略狀態", "row":3, "col":1, "label":"目標", "width":187},
}

SECTION_TITLES = {
    "系統狀態": "⚙️ 系統狀態",
    "線程狀態": "🔄 線程狀態",
    "即時行情": "📊 即時行情",
    "交易閉環": "🔄 T4→T2→T3→T4 閉環",
    "委託成交": "📝 最新委託/成交",
    "策略狀態": "🎯 策略狀態",
}