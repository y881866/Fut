# 名稱:         T5_trading_gui.py
# 功能:         交易系統監控GUI - 左面板(訊息) + 右面板(專業K線圖)
# 布局:         左面板 1/4 (T0~T4訊息) | 右面板 3/4 (K線+成交量+MACD)
# 版本:         _03:2026/02/04 (改進：台灣色系、MACD、OR區間、進出場標記)
# 版本:         _04:2026/02/10 (誤刪後重建)
# --------------------------------------------------------------------------#
import wx
import datetime
import queue
import time
import logging
import threading
import numpy as np
import pandas as pd
import os
import platform
import Class_utils as utils
from config_display import DISPLAY_CONFIG, SECTION_TITLES
# matplotlib 相關
import matplotlib
matplotlib.use('WXAgg')
from matplotlib.backends.backend_wxagg import FigureCanvasWxAgg as FigureCanvas
from matplotlib.figure import Figure
import matplotlib.pyplot as plt
logging.getLogger('matplotlib').setLevel(logging.WARNING)

# --------------------------------------------------------------------------#
class TradingGUI(wx.Frame):     # 交易系統監控中心GUI - 左右面板布局 
    FIXED_KLINE_COUNT = 300     # 固定顯示的 K 線數量
    # 顏色定義（台灣習慣：上漲紅、下跌綠）
    COLOR_UP   = '#FF3333'      # 上漲紅色
    COLOR_DOWN = '#00DD00'      # 下跌綠色
    COLOR_MA5  = '#FFFF00'      # MA5 黃色
    COLOR_MA10 = '#FF8800'      # MA10 橙色
    COLOR_MA20 = '#00FFFF'      # MA20 青色
    COLOR_VOL  = '#00FFFF'      # 成交量 青色
    COLOR_VOL_MA5   = '#FFFF00' # 均量5 黃色
    COLOR_VOL_MA10  = '#FF8800' # 均量10 橙色
    COLOR_MACD_DIF  = '#FFFF00' # DIF 黃色
    COLOR_MACD_DEA  = '#00FFFF' # DEA 青色
    COLOR_MACD_POS  = '#FF3333' # MACD柱正 紅色
    COLOR_MACD_NEG  = '#00DD00' # MACD柱負 綠色
    COLOR_OR_LINE   = '#FF00FF' # OR區間線 紫色
    COLOR_STOP_LOSS = '#FF0000' # 停損線 紅色
    COLOR_BG   = '#141420'       # 背景色
    COLOR_GRID = '#333333'     # 網格色
    COLOR_TEXT = '#AAAAAA'     # 文字色
    # 交易標記存儲
    trade_markers = []  # [(index, price, type='buy'/'sell'), ...]
    or_range = None     # (or_high, or_low) OR區間
    stop_loss_price = None  # 停損價
    current_position = 0    # 當前持倉 (1=多, -1=空, 0=無)
    
    def __init__(self, parent, title, auto_close_seconds):          # GUI 繪圖實例初始化
        screen_width, screen_height = wx.DisplaySize()
        window_width = int(screen_width * 0.95)
        window_height = int(screen_height * 0.9)
        style = wx.DEFAULT_FRAME_STYLE | wx.MAXIMIZE_BOX | wx.RESIZE_BORDER
        super(TradingGUI, self).__init__(parent, title=title, size=(window_width, window_height), style=style)
        self.Bind(wx.EVT_CLOSE, self.on_close)
        self.logger = logging.getLogger('GUIproc')
        self.logger.setLevel(logging.INFO) 
        self.setup_matplotlib_chinese()  # 安裝中文字型
        self.field_displays = {}
        self.last_kline_count = 0
        self.y_pri = 0
        self.df = None
        self.figure = None
        self.canvas = None
        self.chart_panel = None
        self.market_open_time = None 
        self.init_ui()
        self.setup_timers(auto_close_seconds)
        self.Show()
    def setup_matplotlib_chinese(self):                             # 配置 matplotlib 支持中文
        font_paths = [
                '/usr/share/fonts/truetype/wqy/wqy-microhei.ttc',
                '/usr/share/fonts/truetype/arphic/uming.ttc',
                '/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc',
            ]
        for font_path in font_paths:
            if os.path.exists(font_path):
                try:
                    matplotlib.font_manager.fontManager.addfont(font_path)
                    font_name = matplotlib.font_manager.FontProperties(fname=font_path).get_name()
                    matplotlib.rcParams['font.sans-serif'] = [font_name, 'DejaVu Sans']
                    matplotlib.rcParams['axes.unicode_minus'] = False
                    utils.output_msg_log(f"✅ 成功加載中文字體: {font_name}", self.logger, logging.INFO) 
                    return
                except:
                    continue
        matplotlib.rcParams['font.sans-serif'] = ['DejaVu Sans']
        matplotlib.rcParams['axes.unicode_minus'] = False
    def init_ui(self):                                              # 初始化UI - 左右面板布局
        main_panel = wx.Panel(self)
        main_sizer = wx.BoxSizer(wx.VERTICAL)
        
        top_panel = self.create_top_panel(main_panel)
        main_sizer.Add(top_panel, 0, wx.EXPAND | wx.ALL, 5)
        
        line = wx.StaticLine(main_panel, style=wx.LI_HORIZONTAL)
        main_sizer.Add(line, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)
        
        content_sizer = wx.BoxSizer(wx.HORIZONTAL)
        left_panel = self.create_left_panel(main_panel)
        content_sizer.Add(left_panel, 1, wx.EXPAND | wx.ALL, 5)
        
        vline = wx.StaticLine(main_panel, style=wx.LI_VERTICAL)
        content_sizer.Add(vline, 0, wx.EXPAND | wx.TOP | wx.BOTTOM, 10)
        
        right_panel = self.create_right_panel(main_panel)
        content_sizer.Add(right_panel, 3, wx.EXPAND | wx.ALL, 5)
        
        main_sizer.Add(content_sizer, 1, wx.EXPAND)
        main_panel.SetSizer(main_sizer)
        self.Layout()
        
        self.status_bar = self.CreateStatusBar()
        self.status_bar.SetStatusText("系統運行中 | K線圖每5秒更新")
    def create_top_panel(self, parent):                             # 創建頂部欄
        top_panel = wx.Panel(parent)
        top_sizer = wx.BoxSizer(wx.HORIZONTAL)
        # ===== 保留 StaticText（不變或只在 GUI 更新） =====       
        # 日期欄位 (StaticText)
        current_date = datetime.datetime.now().strftime("%Y/%m/%d")
        self.date_label = wx.StaticText(top_panel, label=current_date)
        self.date_label.SetFont(wx.Font(14, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
        self.date_label.SetForegroundColour(wx.Colour(0, 100, 200))
        top_sizer.Add(self.date_label, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 15)
        # 分隔符號 (StaticText)
        sep = wx.StaticText(top_panel, label=" | ")
        sep.SetForegroundColour(wx.LIGHT_GREY)
        top_sizer.Add(sep, 0, wx.ALIGN_CENTER_VERTICAL)
        # 時間欄位 (StaticText) - GUI線程更新
        current_time = datetime.datetime.now().strftime("%H:%M:%S")
        self.time_label = wx.StaticText(top_panel, label=current_time)
        self.time_label.SetFont(wx.Font(14, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
        self.time_label.SetForegroundColour(wx.Colour(200, 0, 0))
        top_sizer.Add(self.time_label, 0, wx.ALIGN_CENTER_VERTICAL)
        # 分隔符號 (StaticText)
        sep2 = wx.StaticText(top_panel, label=" | ")
        sep2.SetForegroundColour(wx.LIGHT_GREY)
        top_sizer.Add(sep2, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 10)

        # ===== 以下改為 TextCtrl（加入 field_displays） =====
        # 商品代號 (TextCtrl)
        self.symbol_ctrl = wx.TextCtrl(top_panel, value="MXF------",
            style=wx.TE_READONLY | wx.TE_LEFT | wx.BORDER_SIMPLE, size=(120, 24) )
        self.symbol_ctrl.SetFont(wx.Font(12, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
        self.symbol_ctrl.SetForegroundColour(wx.Colour(0, 128, 0))
        self.symbol_ctrl.SetBackgroundColour(wx.Colour(250, 250, 250))
        top_sizer.Add(self.symbol_ctrl, 0, wx.ALIGN_CENTER_VERTICAL| wx.LEFT, 15)
        self.field_displays["TOP_SYMBOL"] = self.symbol_ctrl
        # 現價欄位 (TextCtrl)
        self.price_ctrl = wx.TextCtrl(top_panel, value=f"現價:-",  
            style=wx.TE_READONLY | wx.TE_LEFT | wx.BORDER_SIMPLE, size=(120, 24))
        self.price_ctrl.SetFont(wx.Font(11, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
        self.price_ctrl.SetForegroundColour(wx.Colour(255, 0, 0))
        self.price_ctrl.SetBackgroundColour(wx.Colour(250, 250, 250))
        top_sizer.Add(self.price_ctrl, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 5)
        self.field_displays["TOP_PRICE"] = self.price_ctrl
        # 漲跌欄位 (TextCtrl)
        self.change_ctrl = wx.TextCtrl(top_panel, value="漲跌:-",
            style=wx.TE_READONLY | wx.TE_LEFT | wx.BORDER_SIMPLE, size=(140, 24))
        self.change_ctrl.SetFont(wx.Font(11, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
        self.change_ctrl.SetBackgroundColour(wx.Colour(250, 250, 250))
        top_sizer.Add(self.change_ctrl, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 5)
        self.field_displays["TOP_CHANGE"] = self.change_ctrl
        # 最高欄位 (TextCtrl)
        self.high_ctrl = wx.TextCtrl(top_panel, value="高:-",
            style=wx.TE_READONLY | wx.TE_LEFT | wx.BORDER_SIMPLE, size=(100, 24))
        self.high_ctrl.SetFont(wx.Font(11, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
        self.high_ctrl.SetForegroundColour(wx.Colour(225, 150, 0))
        self.high_ctrl.SetBackgroundColour(wx.Colour(250, 250, 250))
        top_sizer.Add(self.high_ctrl, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 5)
        self.field_displays["TOP_HIGH"] = self.high_ctrl
        # 最低欄位 (TextCtrl)
        self.low_ctrl = wx.TextCtrl(top_panel, value="低:-",
            style=wx.TE_READONLY | wx.TE_LEFT | wx.BORDER_SIMPLE, size=(100, 24))
        self.low_ctrl.SetFont(wx.Font(11, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
        self.low_ctrl.SetForegroundColour(wx.Colour(0, 180, 0))
        self.low_ctrl.SetBackgroundColour(wx.Colour(250, 250, 250))
        top_sizer.Add(self.low_ctrl, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 5)
        self.field_displays["TOP_LOW"] = self.low_ctrl
        # 開盤欄位 (TextCtrl)
        self.open_ctrl = wx.TextCtrl(top_panel, value="開:-",
                style=wx.TE_READONLY | wx.TE_LEFT | wx.BORDER_SIMPLE, size=(100, 24) )
        self.open_ctrl.SetFont(wx.Font(11, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
        self.open_ctrl.SetForegroundColour(wx.Colour(0, 0, 200))
        self.open_ctrl.SetBackgroundColour(wx.Colour(250, 250, 250))
        top_sizer.Add(self.open_ctrl, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 5)
        self.field_displays["TOP_OPEN"] = self.open_ctrl
        # 昨收欄位 (TextCtrl)
        self.ref_ctrl = wx.TextCtrl(top_panel, value="昨:-",
            style=wx.TE_READONLY | wx.TE_LEFT | wx.BORDER_SIMPLE, size=(100, 24) )
        self.ref_ctrl.SetFont(wx.Font(11, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
        self.ref_ctrl.SetForegroundColour(wx.Colour(0, 0, 200))
        self.ref_ctrl.SetBackgroundColour(wx.Colour(250, 250, 250))
        top_sizer.Add(self.ref_ctrl, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 5)
        self.field_displays["TOP_REF"] = self.ref_ctrl
        # 總量欄位 (TextCtrl)
        self.volume_ctrl = wx.TextCtrl( top_panel, value="量:-",
            style=wx.TE_READONLY | wx.TE_LEFT | wx.BORDER_SIMPLE, size=(120, 24))
        self.volume_ctrl.SetFont(wx.Font(11, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
        self.volume_ctrl.SetForegroundColour(wx.Colour(0, 0, 255))
        self.volume_ctrl.SetBackgroundColour(wx.Colour(250, 250, 250))
        top_sizer.Add(self.volume_ctrl, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 5)
        self.field_displays["TOP_VOLUME"] = self.volume_ctrl
        # 持倉欄位 (TextCtrl)
        self.pos_ctrl = wx.TextCtrl( top_panel, value="持倉:-",
            style=wx.TE_READONLY | wx.TE_LEFT | wx.BORDER_SIMPLE, size=(80, 24))
        self.pos_ctrl.SetFont(wx.Font(11, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
        self.pos_ctrl.SetForegroundColour(wx.Colour(0, 0, 255))
        self.pos_ctrl.SetBackgroundColour(wx.Colour(250, 250, 250))
        top_sizer.Add(self.pos_ctrl, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 25)
        self.field_displays["TOP_POS"] = self.pos_ctrl

        top_sizer.AddStretchSpacer(1)
        
        # K線數量欄位 (StaticText) - GUI線程更新
        self.kline_count_label = wx.StaticText(top_panel, label="K線: 0/300")
        self.kline_count_label.SetFont(wx.Font(10, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL))
        top_sizer.Add(self.kline_count_label, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 20)
        # 關閉按鈕 (Button)
        self.close_button = wx.Button(top_panel, label="關閉")
        self.close_button.SetFont(wx.Font(10, wx.DEFAULT, wx.NORMAL, wx.BOLD))
        self.close_button.SetBackgroundColour(wx.Colour(220, 80, 80))
        self.close_button.SetForegroundColour(wx.WHITE)
        self.close_button.SetMinSize((80, 30))
        self.close_button.Bind(wx.EVT_BUTTON, self.on_close_button_click)
        top_sizer.Add(self.close_button, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 15)
        top_panel.SetSizer(top_sizer)
        return top_panel
    def create_left_panel(self, parent):                            # 創建左面板 - T0~T4 訊息區
        left_panel = wx.Panel(parent)
        left_panel.SetBackgroundColour(wx.Colour(245, 245, 250))
        left_sizer = wx.BoxSizer(wx.VERTICAL)
        
        title = wx.StaticText(left_panel, label="📊 交易監控")
        title.SetFont(wx.Font(12, wx.DEFAULT, wx.NORMAL, wx.BOLD))
        title.SetForegroundColour(wx.Colour(50, 50, 100))
        left_sizer.Add(title, 0, wx.ALL, 10)
        
        scroll_window = wx.ScrolledWindow(left_panel, style=wx.VSCROLL)
        scroll_window.SetScrollRate(0, 20)
        scroll_sizer = wx.BoxSizer(wx.VERTICAL)
        sections_order = list(SECTION_TITLES.keys())
        #sections_order = ["系統區", "行情區", "交易區", "回報區", "策略區"]
        for section_id in sections_order:
            section_panel = self.create_section_panel(scroll_window, section_id)
            scroll_sizer.Add(section_panel, 0, wx.EXPAND | wx.ALL, 3)
        
        scroll_window.SetSizer(scroll_sizer)
        left_sizer.Add(scroll_window, 1, wx.EXPAND | wx.ALL, 5)
        left_panel.SetSizer(left_sizer)
        return left_panel
    def create_section_panel(self, parent, section_id):             # 創建區塊面板
        section_title = SECTION_TITLES.get(section_id, section_id)
        static_box = wx.StaticBox(parent, label=section_title)
        static_box.SetFont(wx.Font(10, wx.DEFAULT, wx.NORMAL, wx.BOLD))
        section_sizer = wx.StaticBoxSizer(static_box, wx.VERTICAL)
        
        inner_panel = wx.Panel(parent)
        inner_panel.SetBackgroundColour(wx.Colour(255, 255, 255))
        vbox = wx.BoxSizer(wx.VERTICAL)
        
        section_fields = []
        for field_id, config in DISPLAY_CONFIG.items():
            if config.get("section") == section_id and config.get("panel") == "left":
                section_fields.append((field_id, config))
        
        rows = {}
        for field_id, config in section_fields:
            row = config.get("row", 0)
            if row not in rows:
                rows[row] = []
            rows[row].append((field_id, config))
        
        for row_num in sorted(rows.keys()):
            row_fields = rows[row_num]
            row_fields.sort(key=lambda x: x[1].get("col", 0))
            row_sizer = wx.BoxSizer(wx.HORIZONTAL)
            
            for field_id, config in row_fields:
                if config.get("font") == "title":
                    continue
                width = min(config.get("width", 180), 380)
                # ✅ 修改這裡：根據 height_multiplier 設定高度
                height_multiplier = config.get("height_multiplier", 1)
                height = 24 * height_multiplier  # 基礎高度 24，乘以倍數
                # 如果是多行欄位，使用 TE_MULTILINE 樣式
                style = wx.TE_READONLY | wx.TE_LEFT | wx.BORDER_SIMPLE
                if height_multiplier > 1:
                    style |= wx.TE_MULTILINE | wx.TE_WORDWRAP
                text_ctrl = wx.TextCtrl(
                    inner_panel, value="--",
                    style=style,
                    size=(width, height)
                )
                text_ctrl.SetFont(wx.Font(9, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL))
                color_name = config.get("color", "black")
                self.set_widget_color(text_ctrl, color_name, foreground=True)
                text_ctrl.SetBackgroundColour(wx.Colour(250, 250, 250))
                row_sizer.Add(text_ctrl, 0, wx.RIGHT | wx.BOTTOM, 3)
                self.field_displays[field_id] = text_ctrl
            
            if row_sizer.GetItemCount() > 0:
                vbox.Add(row_sizer, 0, wx.EXPAND | wx.LEFT, 5)
        
        inner_panel.SetSizer(vbox)
        section_sizer.Add(inner_panel, 0, wx.EXPAND | wx.ALL, 5)
        return section_sizer
    def create_right_panel(self, parent):                           # 創建右面板 - K線圖區
        right_panel = wx.Panel(parent)
        right_panel.SetBackgroundColour(wx.Colour(20, 20, 30))
        right_sizer = wx.BoxSizer(wx.VERTICAL)
        
        chart_title = wx.StaticText(right_panel, label="📈 K線圖 + MACD")
        chart_title.SetFont(wx.Font(12, wx.DEFAULT, wx.NORMAL, wx.BOLD))
        chart_title.SetForegroundColour(wx.WHITE)
        right_sizer.Add(chart_title, 0, wx.ALL, 3)
        
        self.chart_panel = wx.Panel(right_panel)
        self.chart_panel.SetBackgroundColour(wx.Colour(20, 20, 30))
        
        self.figure = Figure(figsize=(14, 10), dpi=100, facecolor=self.COLOR_BG)
        self.canvas = FigureCanvas(self.chart_panel, -1, self.figure)
        
        chart_sizer = wx.BoxSizer(wx.VERTICAL)
        chart_sizer.Add(self.canvas, 1, wx.EXPAND)
        self.chart_panel.SetSizer(chart_sizer)
        
        right_sizer.Add(self.chart_panel, 1, wx.EXPAND | wx.ALL, 5)
        right_panel.SetSizer(right_sizer)
        
        self.draw_empty_chart()
        return right_panel
    def draw_empty_chart(self):                                     # 繪製空白圖表
        self.figure.clear()
        ax = self.figure.add_subplot(111)
        ax.set_facecolor(self.COLOR_BG)
        ax.text(0.5, 0.5, '等待K線數據...', 
                horizontalalignment='center', verticalalignment='center',
                transform=ax.transAxes, fontsize=16, color='white')
        ax.set_xticks([])
        ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_visible(False)
        self.canvas.draw()
    def set_widget_color(self, widget, color_name, foreground=True):# 設置控件顏色
        color_map = {
            "green": wx.Colour(0, 180, 0),
            "red": wx.Colour(220, 50, 50),
            "blue": wx.Colour(50, 100, 220),
            "orange": wx.Colour(255, 140, 0),
            "purple": wx.Colour(150, 50, 150),
            "gray": wx.Colour(128, 128, 128),
            "black": wx.Colour(30, 30, 30),
            "yellow": wx.Colour(200, 180, 0),
            "cyan": wx.Colour(0, 180, 180),
            "white": wx.Colour(240, 240, 240),
        }
        color = color_map.get(color_name, wx.BLACK)
        if foreground:
            widget.SetForegroundColour(color)
        else:
            widget.SetBackgroundColour(color)
    def setup_timers(self, auto_close_seconds):                     # 設置定時器
        # 時間顯示刷新 1秒
        self.timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.on_timer, self.timer)  
        self.timer.Start(1000)       
        # 設定 時間到(13:46) 自動關閉GUI   (暫時停用) 
        #if auto_close_seconds > 0:
        #    self.close_timer = wx.Timer(self)
        #    self.Bind(wx.EVT_TIMER, self.on_auto_close, self.close_timer)
        #    self.close_timer.Start(auto_close_seconds * 1000, oneShot=True)
        #    utils.output_msg_log(f"⏰ GUI自動關閉定時器設置: {auto_close_seconds}秒後關閉", self.logger)
        # 右面板顯示刷新 5秒
        self.kline_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.update_kline_chart, self.kline_timer)
        self.kline_timer.Start(5000)
        # 左面板顯示刷新 1秒
        self.datetime_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.update_datetime_display, self.datetime_timer)
        self.datetime_timer.Start(1000)
        # 顯示距離開盤秒數
        self.countdown_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.on_countdown_timer, self.countdown_timer)
        self.countdown_timer.Start(1000)  # 每秒更新
    def on_timer(self, event):                                      # 定時器事件
        self.process_field_updates()
        if utils.global_state.flg_close:
            self.close()
    def set_market_open_time(self, open_time):                      # 由 T0 呼叫，設定開盤時間
        self.market_open_time = open_time
        self.on_countdown_timer(None)
    def on_countdown_timer(self, event):                            # 每秒更新開盤倒數
        if not self.market_open_time:                return
        if utils.global_state.global_params.simu:    return
        now = datetime.datetime.now()
        if now < self.market_open_time:
            remaining = (self.market_open_time - now).seconds
            # 格式化顯示
            if remaining >= 60:
                minutes = remaining // 60
                seconds = remaining % 60
                display = f"⏰ 距離開盤 {minutes}分{seconds:02d}秒"
            else:
                display = f"⏰ 距離開盤 {remaining:2d}秒"
            # 更新 GUI 欄位
            if "T0_mg2" in self.field_displays:
                self.field_displays["T0_mg2"].SetValue(display)
        else:
            # 開盤時間到
            if "T0_mg2" in self.field_displays:
                self.field_displays["T0_mg2"].SetValue("⏰ 開盤時間到")
            # 可選擇停止定時器節省資源
            self.countdown_timer.Stop()
    def update_kline_chart(self, event=None):                       # 更新 K 線圖 - 使用增強版資料 + 疊加未完成K線
        try:
            # 1. 優先使用增強版K線
            klines = None
            if hasattr(utils.global_state, 'gui_kline_enhanced'):
                klines = utils.global_state.gui_kline_enhanced
                if klines:
                    self.logger.debug(f"使用增強版K線，共 {len(klines)} 筆")
            current_count = len(klines) if klines else 0
            self.kline_count_label.SetLabel(f"K線: {current_count}/{self.FIXED_KLINE_COUNT}")
            # 更新持倉狀態
            self.current_position = utils.global_state.g_position
            # 只有當K線數量變化時才重繪完整圖表
            if current_count > 0 and (self.last_kline_count == 0 or current_count != self.last_kline_count):
                self.last_kline_count = current_count
                self.draw_kline_chart(klines)
            # ===== 畫未完成K線（疊加） =====
            if hasattr(utils.global_state, 'current_kline') and len(self.figure.axes) >= 3:
                current = utils.global_state.current_kline
                ax = self.figure.axes[2]  # K線圖是第三個 axes
                if current is not None:
                    # 清除舊的未完成K線（用 _is_live 標記）
                    for artist in list(ax.patches) + list(ax.lines):
                        if hasattr(artist, '_is_live') and artist._is_live:
                            artist.remove()
                    # 位置在完整K線後面
                    idx = current_count
                    # 決定顏色
                    is_up = current['Close'] >= current['Open']
                    color = self.COLOR_UP if is_up else self.COLOR_DOWN
                    # 畫影線
                    line = ax.plot([idx, idx], [current['Low'], current['High']], 
                                color=color, linewidth=1)[0]
                    line._is_live = True
                    # 畫實體
                    if is_up:
                        bottom, height = current['Open'], current['Close'] - current['Open']
                    else:
                        bottom, height = current['Close'], current['Open'] - current['Close']
                    
                    bar = ax.bar([idx], [height], bottom=[bottom], width=0.6,
                            color=color, edgecolor=color)[0]
                    bar._is_live = True
                    
                    self.canvas.draw_idle()
                else:
                    # current_kline 是 None，清除舊的未完成K線
                    for artist in list(ax.patches) + list(ax.lines):
                        if hasattr(artist, '_is_live') and artist._is_live:
                            artist.remove()
                    self.canvas.draw_idle()
            # ===== 未完成K線畫完了 =====
        except Exception as e:
            self.logger.warning(f"K線圖更新失敗: {e}")
            import traceback
            traceback.print_exc()
    def update_datetime_display(self, event):                       # 更新日期時間顯示
        if utils.global_state.global_params.simu:
            now = utils.global_state.g_latest_tick_dt0
        else:
            now = datetime.datetime.now()
        self.date_label.SetLabel(now.strftime("%Y/%m/%d"))
        self.time_label.SetLabel(now.strftime("%H:%M:%S"))
        if now.second % 2 == 0:
            self.time_label.SetForegroundColour(wx.Colour(220, 0, 0))
        else:
            self.time_label.SetForegroundColour(wx.Colour(150, 0, 0))
    def process_field_updates(self):                                # 處理字段更新隊列
        max_updates = 50
        processed = 0
        while processed < max_updates:
            try:
                update = utils.global_state.gui_field_queue.get_nowait()
                field_id = update['field_id']
                if field_id in self.field_displays:
                    display = self.field_displays[field_id]
                    display.SetValue(update['value'])
                    if update.get('style'):
                        self.apply_display_style(display, update['style'])
                    processed += 1
            except queue.Empty:
                break
    def apply_display_style(self, display, style):                  # 應用顯示樣式
        if 'color' in style:
            self.set_widget_color(display, style['color'], foreground=True)
        if style.get('blink'):
            current_bg = display.GetBackgroundColour()
            if current_bg == wx.Colour(250, 250, 250):
                display.SetBackgroundColour(wx.Colour(255, 255, 200))
            else:
                display.SetBackgroundColour(wx.Colour(250, 250, 250))
            display.Refresh()
        if style.get('bold'):
            font = display.GetFont()
            font.SetWeight(wx.FONTWEIGHT_BOLD)
            display.SetFont(font)
    def on_close(self, event):                                      # 關閉窗口事件_add_legends
        self.close()
    def on_close_button_click(self, event):                         # 關閉按鈕
        utils.output_msg_log(f"📌 GUI窗口 手動關閉", self.logger) 
        self.close()
    def on_auto_close(self, event):                                 # 自動關閉事件
        utils.output_msg_log(f"⏰ GUI自動關閉時間已到", self.logger)
        #self.close()
    def close(self):                                                # 關閉GUI 銷毀窗口
        try:
            for timer_name in ['timer', 'close_timer', 'kline_timer', 'datetime_timer', 'countdown_timer']:
                timer = getattr(self, timer_name, None)
                if timer and timer.IsRunning():
                    timer.Stop()
            utils.global_state.flg_close = True
            time.sleep(0.5)
            self.Destroy()
            utils.output_msg_log(f"📌 GUI窗口已關閉", self.logger)
        except Exception as e:
            utils.output_msg_log(f"❌ GUI關閉異常: {e}", self.logger, logging.ERROR)
    # ------------------------------------------------------------------------------------------------------
    def _prepare_data(self, klines):                                # 準備K線資料 - 直接使用 T1 的增強版K線
        # T1 提供的增強版K線格式：
        #   - 時間: 'Time' (datetime)
        #   - 價格: 'Open', 'High', 'Low', 'Close' (int)
        #   - 成交量: 'Volume' (int)
        #   - 技術指標: 'MA5', 'MA10', 'MA20', 'VOL_MA5', 'VOL_MA10', 'DIF', 'DEA', 'MACD'
        # Args:     klines: 增強版K線資料列表，每個元素為dict
        # Returns:  DataFrame or None: 處理好的DataFrame

        # 1. 基本驗證
        if not klines:
            self.logger.debug("_prepare_data: klines 為空")
            return None
        if len(klines) == 0:
            self.logger.debug("_prepare_data: klines 長度為0")
            return None
        # 2. 轉換為DataFrame
        try:
            df = pd.DataFrame(klines)
        except Exception as e:
            self.logger.warning(f"_prepare_data: DataFrame轉換失敗 - {e}")
            return None
        # 3. 檢查必要欄位（使用標準名稱）
        required_cols = ['Time', 'Open', 'High', 'Low', 'Close', 'Volume']
        missing_cols = [col for col in required_cols if col not in df.columns]
        if missing_cols:
            self.logger.warning(f"_prepare_data: 缺少必要欄位 {missing_cols}")
            return None
        # 4. 設定時間索引
        df = df.set_index('Time')
        # 5. 限制顯示數量
        if len(df) > self.FIXED_KLINE_COUNT:
            df = df.tail(self.FIXED_KLINE_COUNT)
            self.logger.debug(f"_prepare_data: 限制為最近 {self.FIXED_KLINE_COUNT} 筆K線")
        # 6. 檢查技術指標是否存在（來自 T1）
        indicator_cols = ['MA5', 'MA10', 'MA20', 'VOL_MA5', 'VOL_MA10', 'DIF', 'DEA', 'MACD']
        missing_cols = [col for col in indicator_cols if col not in df.columns]
        if missing_cols:
            self.logger.warning(f"_prepare_data: 缺少必要欄位 {missing_cols}")
            return None
        return df
    def _setup_axes(self):                                          # 建立並初始化三個子圖
        #   面板高度分配（從下到上）：
        #   - MACD:      0.20~0.34 (高度 0.14)
        #   - 成交量:     0.35~0.49 (高度 0.14)
        #   - K線:       0.50~0.78 (高度 0.28)
        #   - 頂部留白:   0.79~1.00 (高度 0.21) 給標題
        # Returns:      tuple: (ax_macd, ax_vol, ax_kline) 三個子圖物件
        # 建立三個子圖
        ax_macd  = self.figure.add_axes([0.04, 0.20, 0.92, 0.14])   # MACD
        ax_vol   = self.figure.add_axes([0.04, 0.35, 0.92, 0.14])   # 成交量
        ax_kline = self.figure.add_axes([0.04, 0.50, 0.92, 0.28])   # K線       
        # 設定所有圖表共同屬性
        for ax in [ax_kline, ax_vol, ax_macd]:
            ax.set_facecolor(self.COLOR_BG)              # 背景色
            ax.set_xlim(-1, self.FIXED_KLINE_COUNT)      # 固定 X 軸範圍（300格）
            ax.set_axisbelow(True)                       # 格線在資料下方
        self.logger.debug(f"_setup_axes: 建立三個子圖完成")
        return ax_macd, ax_vol, ax_kline
    def plot_volume(self, ax, df):                                  # 繪製成交量（淺灰藍色）
        ax.bar(range(len(df)), df['Volume'].values, color=self.COLOR_VOL, alpha=0.7, width=0.6)
    def plot_macd(self, ax, df):                                    # 繪製 MACD 指標
        x = range(len(df))
        
        # 繪製 MACD 柱狀圖
        colors = [self.COLOR_MACD_POS if v >= 0 else self.COLOR_MACD_NEG for v in df['MACD'].values]
        ax.bar(x, df['MACD'].values, color=colors, alpha=0.7, width=0.6)
        
        # 繪製 DIF 和 DEA 線
        ax.plot(x, df['DIF'].values, color=self.COLOR_MACD_DIF, linewidth=1, label='DIF')
        ax.plot(x, df['DEA'].values, color=self.COLOR_MACD_DEA, linewidth=1, label='DEA')
        
        # 零軸線
        ax.axhline(y=0, color='#666666', linestyle='-', linewidth=0.5)
    def _calculate_time_ticks(self, df):                            # 計算時間標籤和整點格線位置
        # Args:       df: DataFrame with Time index
        # Returns:    tuple: (tick_positions, tick_labels, hour_line_positions)
        tick_positions = []
        tick_labels = []
        hour_line_positions = []
        for i, dt in enumerate(df.index):
            # 08:45 開盤標記，或每 30 分鐘標記
            if dt.minute % 30 == 0 or (dt.hour == 8 and dt.minute == 45):
                tick_positions.append(i)
                tick_labels.append(dt.strftime('%H:%M'))
                hour_line_positions.append(i)
        return tick_positions, tick_labels, hour_line_positions
    def _configure_axes(self, ax_kline, ax_vol, ax_macd, df):       # 設定座標軸屬性
        # Args:
        #    ax_kline: K線圖的子圖
        #    ax_vol: 成交量子圖
        #    ax_macd: MACD子圖
        #    df: 包含所有資料的 DataFrame
        # 1. 計算時間標籤位置和整點格線位置
        tick_positions, tick_labels, hour_line_positions = self._calculate_time_ticks(df)
        # 2. 繪製整點垂直格線（暗灰色）
        for ax in [ax_kline, ax_vol, ax_macd]:
            for pos in hour_line_positions:
                ax.axvline(x=pos, color='#555555', linestyle='-', linewidth=0.8, alpha=0.6)
        # 3. 設定 X 軸刻度
        ax_kline.set_xticks(tick_positions)
        ax_kline.set_xticklabels([])  # K線圖不顯示時間標籤
        ax_vol.set_xticks(tick_positions)
        ax_vol.set_xticklabels([])     # 成交量圖不顯示時間標籤
        ax_macd.set_xticks(tick_positions)
        ax_macd.set_xticklabels(tick_labels, fontsize=8, color=self.COLOR_TEXT, rotation=0)
        # 4. 設定 Y 軸共同屬性
        for ax in [ax_kline, ax_vol, ax_macd]:
            ax.yaxis.tick_left()                          # Y軸刻度在左邊
            ax.yaxis.set_label_position('left')           # Y軸標籤在左邊
            ax.tick_params(axis='y', colors=self.COLOR_TEXT, labelsize=9)
            ax.grid(True, linestyle=':', alpha=0.3, color=self.COLOR_GRID)
            ax.set_axisbelow(True)                        # 格線在資料下方
            # 設定邊框顏色
            for spine in ax.spines.values():
                spine.set_color('#444444')
        # 5. 設定各子圖的 Y 軸範圍
        if len(df) > 0:
            # 基礎價格範圍
            price_min = df['Low'].min()
            price_max = df['High'].max()
            # 收集所有重要價格參考線
            reference_prices = []
            # 昨收參考價
            if utils.global_state.g_prev_refence > 0:
                reference_prices.append(utils.global_state.g_prev_refence)
            # OR區間
            if self.or_range:
                or_high, or_low = self.or_range
                reference_prices.extend([or_high, or_low])
            # 停損線
            if self.stop_loss_price:
                reference_prices.append(self.stop_loss_price)
            # 進出場標記的價格 
            if self.trade_markers:
                for marker in self.trade_markers:
                    reference_prices.append(marker['price'])
            # 擴展範圍包含所有參考價格
            if reference_prices:
                price_min = min(price_min, min(reference_prices))
                price_max = max(price_max, max(reference_prices))
            # 預留空間（可以稍微加大，讓參考線不要貼邊）
            price_margin = (price_max - price_min) * 0.12  #12% 空間
            ax_kline.set_ylim(price_min - price_margin, price_max + price_margin)
            # 成交量 Y 軸範圍
            ax_vol.set_ylim(0, df['Volume'].max() * 1.1)
            # MACD Y 軸範圍
            macd_values = pd.concat([df['MACD'], df['DIF'], df['DEA']])
            macd_max = macd_values.abs().max() * 1.1
            if macd_max < 0.001:  # 幾乎為零
                ax_macd.set_ylim(-1, 1)
            else:
                ax_macd.set_ylim(-macd_max, macd_max)
        # 6. 設定 Y 軸標籤
        ax_vol.set_ylabel('Vol', fontsize=8, color=self.COLOR_TEXT)
        ax_macd.set_ylabel('MACD', fontsize=8, color=self.COLOR_TEXT)
        # 7. 繪製等待區域分隔線（如果資料不足300根）
        if len(df) < self.FIXED_KLINE_COUNT:
            for ax in [ax_kline, ax_vol, ax_macd]:
                ax.axvline(x=len(df) - 0.5, color='#666666', 
                        linestyle='--', linewidth=1, alpha=0.5)
        self.logger.debug(f"_configure_axes: 座標軸設定完成")
    def _set_chart_title(self, ax_kline, df):                       # 設定圖表標題（含最新價、漲跌、持倉）
        latest = df.iloc[-1]
        first = df.iloc[0]
        # 取得參考價
        self.y_pri = utils.global_state.g_prev_refence
        if self.y_pri == 0:
            self.y_pri = latest['Close']
        # 計算漲跌
        price_change = latest['Close'] - self.y_pri
        change_pct = (price_change / self.y_pri * 100) if self.y_pri > 0 else 0
        color = self.COLOR_UP if price_change >= 0 else self.COLOR_DOWN
        arrow = '▲' if price_change >= 0 else '▼'
        # 持倉狀態
        pos_map = {1: '[多單]', -1: '[空單]', 0: '[空倉]'}
        pos_text = pos_map.get(self.current_position, '[空倉]')
        # 組裝標題字串
        #dt_str = df.index[-1].strftime('%Y-%m-%d %H:%M:%S')
        #open_str = f"{latest['Open']:6.0f}/{first['Open']:6.0f}"
        #high_str = f"{latest['High']:6.0f}/{df['High'].max():6.0f}"
        #low_str = f"{latest['Low']:6.0f}/{df['Low'].min():6.0f}"
        #close_str = f"{latest['Close']:6.0f}"
        #vol_str = f"{latest['Volume']:.0f}/{df['Volume'].sum():.0f}"
        #diff_str = f"{arrow}{abs(price_change):.0f}({change_pct:+.2f}%)"
        #title = (f" {dt_str}      C:{close_str} {diff_str}  O:{open_str}  H:{high_str}  L:{low_str} V:{vol_str}  pC:{self.y_pri} | POS:{pos_text}")
        #ax_kline.set_title(title, fontsize=11, color=color, loc='left', pad=8, fontweight='bold')
    def _add_legends(self, ax_kline, ax_vol, ax_macd):              # 為三個子圖分別添加圖例
        legend_kwargs = {
            'loc': 'upper left',
            'fontsize': 7,
            'facecolor': '#1E1E2E',
            'edgecolor': '#444444',
            'labelcolor': 'white',
            'framealpha': 0.8    }
        # K線圖圖例（可多列顯示）
        if ax_kline.get_legend_handles_labels()[1]:  ax_kline.legend(ncol=8, **legend_kwargs)
        # 成交量圖圖例
        if ax_vol.get_legend_handles_labels()[1]:    ax_vol.legend(ncol=4, **legend_kwargs)
        # MACD圖圖例
        if ax_macd.get_legend_handles_labels()[1]:   ax_macd.legend(ncol=4, **legend_kwargs)    
    def _add_annotations(self, ax_kline, ax_vol, ax_macd, df):      # 加入標題、圖例、交易標記等註釋
        # Args: ax_kline: K線圖的子圖
        #       ax_vol: 成交量子圖
        #       ax_macd: MACD子圖
        #       df: 包含所有資料的 DataFrame
        #
        # 繪製昨日收盤價參考線
        if self.y_pri > 0: 
            ax_kline.axhline(y=self.y_pri, color='#FFFF00', linestyle='-', linewidth=1.0, alpha=0.8, label=f'昨收:{self.y_pri:6.0f}')
            xlim = ax_kline.get_xlim()
            right_x = xlim[1] - 5  # 右邊界往內縮一點
            ax_kline.text(right_x, self.y_pri, '昨', fontsize=10, fontweight='bold', color='black',
                bbox=dict(boxstyle='round,pad=0.3', facecolor='#FFFF00', edgecolor='#FFAA00', alpha=0.9))
        # 1. 繪製 OR 區間線
        if self.or_range:
            or_high, or_low = self.or_range
            ax_kline.axhline(y=or_high, color=self.COLOR_OR_LINE, linestyle='--', linewidth=1.2, label=f'OR高:{or_high:.0f}')
            ax_kline.axhline(y=or_low, color=self.COLOR_OR_LINE, linestyle='--',  linewidth=1.2, label=f'OR低:{or_low:.0f}')
        # 2. 繪製停損線
        if self.stop_loss_price:
            ax_kline.axhline(y=self.stop_loss_price, color=self.COLOR_STOP_LOSS, linestyle='-', linewidth=1, label=f'停損:{self.stop_loss_price:.0f}')
            xlim = ax_kline.get_xlim()
            right_x = xlim[1] - 5  # 右邊界往內縮一點
            ax_kline.text(right_x, self.stop_loss_price, '停', fontsize=10, fontweight='bold', color='white',
                bbox=dict(boxstyle='round,pad=0.3', facecolor='#FF0000', edgecolor='#990000', alpha=0.9))
        # 3. 設定圖表標題（含最新價、漲跌、持倉）
        self._set_chart_title(ax_kline, df)
        # 4. 繪製進出場標記（使用原有的 _draw_trade_markers 方法）
        self._draw_trade_markers(ax_kline, ax_vol, ax_macd)
        # 5. 加入圖例
        self._add_legends(ax_kline, ax_vol, ax_macd)
        self.logger.debug("_add_annotations: 註釋加入完成")
    def draw_kline_chart(self, klines):                             # 繪製完整 K 線圖（K線 + 成交量 + MACD）
        # 1. 準備資料
        df = self._prepare_data(klines)
        if df is None or len(df) < 1:    return
        try:
            self.df = df  # 保存 DataFrame 供 trade marker 使用
            # 2. 清除舊圖並創建子圖
            self.figure.clear()
            ax_macd, ax_vol, ax_kline = self._setup_axes()
            # 3. 繪製所有元件
            self._plot_all_components(ax_kline, ax_vol, ax_macd, df)
            # 4. 設定座標軸
            self._configure_axes(ax_kline, ax_vol, ax_macd, df)
            # 5. 加入標註
            self._add_annotations(ax_kline, ax_vol, ax_macd, df)
            # 6. 繪製
            self.canvas.draw()
        except Exception as e:
            self.logger.warning(f"繪製K線圖失敗: {e}")
            import traceback
            traceback.print_exc()
    def plot_candlestick_optimized(self, ax, df):                   # 優化版 K 線繪圖 - 使用集合繪圖減少迴圈
        n = len(df)
        if n == 0:      return
        # 獲取資料陣列
        opens = df['Open'].values
        highs = df['High'].values
        lows = df['Low'].values
        closes = df['Close'].values
        # 區分上漲和下跌
        up_mask = closes >= opens
        down_mask = ~up_mask
        # 1. 先畫影線（所有K線一起畫）
        # 影線是從最低到最高，這部分是正確的，保持不變
        for i in range(n):
            color = self.COLOR_UP if up_mask[i] else self.COLOR_DOWN
            ax.plot([i, i], [lows[i], highs[i]], 
                    color=color, linewidth=0.8, alpha=0.7)
        # 2. 畫上漲K線實體（從開盤價到收盤價）
        if up_mask.any():
            up_x = [i for i in range(n) if up_mask[i]]
            up_bottom = [opens[i] for i in up_x]           # ✅ 從開盤價開始
            up_height = [closes[i] - opens[i] for i in up_x]  # 正數
            ax.bar(up_x, up_height, bottom=up_bottom, 
                width=0.6, color=self.COLOR_UP, 
                edgecolor=self.COLOR_UP, align='edge', alpha=0.9)
        # 3. 畫下跌K線實體（從收盤價到開盤價）- ✅ 修正版
        if down_mask.any():
            down_x = [i for i in range(n) if down_mask[i]]
            down_bottom = [closes[i] for i in down_x]      # ✅ 從收盤價開始（不是高點！）
            down_height = [opens[i] - closes[i] for i in down_x]  # 正數
            ax.bar(down_x, down_height, bottom=down_bottom, 
                width=0.6, color=self.COLOR_DOWN, 
                edgecolor=self.COLOR_DOWN, align='edge', alpha=0.9)
        # 4. 處理實體為0的情況（十字線）
        zero_body_mask = (closes == opens)
        if zero_body_mask.any():
            zero_x = [i for i in range(n) if zero_body_mask[i]]
            for i in zero_x:
                color = self.COLOR_UP if i in up_x else self.COLOR_DOWN
                # 畫一條水平線表示十字線
                ax.plot([i-0.3, i+0.3], [closes[i], closes[i]], 
                        color=color, linewidth=1.5)
        self.logger.debug(f"plot_candlestick_optimized: 繪製 {n} 根K線完成")
    def _plot_all_components(self, ax_kline, ax_vol, ax_macd, df):  # 繪製所有圖表元件（使用優化版K線繪圖）
        x = range(len(df))
        # 1. 繪製 K 線（使用優化版方法）
        self.plot_candlestick_optimized(ax_kline, df)
        # 2. 繪製移動平均線
        if len(df) >= 5:
            ax_kline.plot(x, df['MA5'].values,  color=self.COLOR_MA5, linewidth=1, label='MA5', alpha=0.9)
        if len(df) >= 10:
            ax_kline.plot(x, df['MA10'].values, color=self.COLOR_MA10, linewidth=1, label='MA10', alpha=0.9)
        if len(df) >= 20:
            ax_kline.plot(x, df['MA20'].values, color=self.COLOR_MA20, linewidth=1, label='MA20', alpha=0.9)
        # 3. 繪製成交量
        self.plot_volume(ax_vol, df)
        # 4. 繪製均量線
        if len(df) >= 5:
            ax_vol.plot(x, df['VOL_MA5'].values, color=self.COLOR_VOL_MA5, linewidth=1, label='VOL_MA5')
        if len(df) >= 10:
            ax_vol.plot(x, df['VOL_MA10'].values, color=self.COLOR_VOL_MA10, linewidth=1, label='VOL_MA10')
        # 5. 繪製 MACD
        self.plot_macd(ax_macd, df)
        self.logger.debug(f"_plot_all_components: 繪製完成，共 {len(df)} 筆K線")
    # 外部調用接口 -------------------------------------------------- #
    def set_or_range(self, or_high, or_low):                        # 設定OR區間  (供 T4 調用)
        self.or_range = (or_high, or_low)
    def set_stop_loss(self, price):                                 # 設定停損價  (供 T4 調用)
        self.stop_loss_price = price
    def add_trade_marker(self, bar_index:datetime.datetime, price:int, marker_type:str):      # 新增交易標記
        # 參數: bar_index: K線索引 ; price: 成交價格; marker_type: 'buy' 或 'sell'
        if isinstance(bar_index, (int, float)):
            if self.df is not None and 0 <= bar_index < len(self.df):
                bar_index = self.df.index[int(bar_index)]   # 統一轉換為 datetime
            else:
                return  # 無效索引，不加入
        self.trade_markers.append({
            'index': bar_index, # 一律存 datetime！
            'price': price,
            'type': marker_type  })
    def _draw_trade_markers(self, ax_kline, ax_vol, ax_macd):       # 繪製交易標記（垂直虛線 + 價格標籤 + 底部標記）        
        if self.df is None: return
        for m in self.trade_markers:
            idx_dt = m['index']
            try:
                idx = self.df.index.get_loc(idx_dt)
            except KeyError as e:
                continue
            price = m['price']
            marker_type = m['type']
            if marker_type == 'buy':
                color = '#FF0000'      # 紅色（台灣習慣：買=紅）
                label = '進'
                marker = '^'
            else:
                color = '#00DD00'      # 綠色（台灣習慣：賣=綠）
                label = '出'
                marker = 'v'         
            # 1. 垂直虛線（貫穿三個面板）
            for ax in [ax_kline, ax_vol, ax_macd]:
                ax.axvline(x=idx, color=color, linestyle='--', linewidth=1.0, alpha=0.6)
            # 2. K線圖上的價格標籤
            ax_kline.annotate(
                f'{label}{price:.0f}',
                xy=(idx, price),
                xytext=(8, 0),
                textcoords='offset points',
                fontsize=9,
                color=color,
                fontweight='bold',
                bbox=dict(boxstyle='round,pad=0.2', facecolor='white', edgecolor=color, alpha=0.8)
            )
            # 3. MACD 底部的三角形標記
            ylim = ax_macd.get_ylim()
            y_pos = ylim[0] + (ylim[1] - ylim[0]) * 0.1  # 底部 10% 位置
            ax_macd.scatter(idx, y_pos, marker=marker, s=120, color=color, zorder=10, edgecolors='white', linewidths=0.5)
    def clear_trade_markers(self):                                  # 清除所有交易標記"""
        self.trade_markers = []
    def set_position(self, position):                               # 設定持倉狀態 (1=多, -1=空, 0=無)
        self.current_position = position
    # --------------------------------------------------------------------------#
# 測試代碼
if __name__ == "__main__":
    import random
    def generate_test_klines(count=300):
        klines = []
        base_price = 20000
        base_time = datetime.datetime.now().replace(hour=8, minute=45, second=0) 
        for i in range(count):
            o = base_price + random.randint(-30, 30)
            c = o + random.randint(-25, 25)
            h = max(o, c) + random.randint(0, 15)
            l = min(o, c) - random.randint(0, 15)
            v = random.randint(100, 800)
            t = base_time + datetime.timedelta(minutes=i)
            
            # 建立增強版K線（包含指標）
            kline = {
                'Time': t, 
                'Open': o, 
                'High': h, 
                'Low': l, 
                'Close': c, 
                'Volume': v,
                # 加入模擬的指標
                'MA5': c - 5,
                'MA10': c - 8,
                'MA20': c - 12,
                'VOL_MA5': v * 0.8,
                'VOL_MA10': v * 0.7,
                'DIF': 2.5,
                'DEA': 1.8,
                'MACD': 0.7
            }
            klines.append(kline)
            base_price = c
        return klines

    app = wx.App()
    test_klines = generate_test_klines()
    
    # 直接設定增強版K線
    utils.global_state.gui_kline_enhanced = test_klines
    utils.global_state.symbol = "MXF202602"
    utils.global_state.g_position = 1
    
    gui = TradingGUI(None, title="T5 測試 - 專業K線圖", auto_close_seconds=0)    
    gui.set_or_range(20050, 19950)
    gui.set_stop_loss(19900)
    gui.add_trade_marker(50, 20000, 'buy')
    gui.add_trade_marker(100, 20030, 'sell')
    
    app.MainLoop()
