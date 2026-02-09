# 名稱:         T5_trading_gui.py
# 功能:         交易系統監控GUI - 左面板(訊息) + 右面板(專業K線圖)
# 版本:         _03:2026/02/04 (改進：台灣色系、MACD、OR區間、進出場標記)
# 布局:         左面板 1/4 (T0~T4訊息) | 右面板 3/4 (K線+成交量+MACD)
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

# --------------------------------------------------------------------------#
# 配置 matplotlib 支持中文
def setup_matplotlib_chinese():
    system = platform.system()
    if system == 'Windows':
        font_paths = [
            'C:/Windows/Fonts/msyh.ttc',
            'C:/Windows/Fonts/simhei.ttf',
            'C:/Windows/Fonts/simsun.ttc',
        ]
    elif system == 'Darwin':
        font_paths = [
            '/System/Library/Fonts/PingFang.ttc',
            '/System/Library/Fonts/STHeiti Light.ttc',
        ]
    else:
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
                print(f"✅ 成功加載中文字體: {font_name}")
                return
            except:
                continue
    matplotlib.rcParams['font.sans-serif'] = ['DejaVu Sans']
    matplotlib.rcParams['axes.unicode_minus'] = False

setup_matplotlib_chinese()

# --------------------------------------------------------------------------#
class TradingGUI(wx.Frame):
    """交易系統監控中心GUI - 左右面板布局"""
    
    # 固定顯示的 K 線數量
    FIXED_KLINE_COUNT = 300
    
    # 顏色定義（台灣習慣：上漲紅、下跌綠）
    COLOR_UP = '#FF3333'       # 上漲紅色
    COLOR_DOWN = '#00DD00'     # 下跌綠色
    COLOR_MA5 = '#FFFF00'      # MA5 黃色
    COLOR_MA10 = '#FF8800'     # MA10 橙色
    COLOR_MA20 = '#00FFFF'     # MA20 青色
    COLOR_VOL = '#6688AA'      # 成交量 淺灰藍
    COLOR_VOL_MA5 = '#FFFF00'  # 均量5 黃色
    COLOR_VOL_MA10 = '#FF8800' # 均量10 橙色
    COLOR_MACD_DIF = '#FFFF00' # DIF 黃色
    COLOR_MACD_DEA = '#00FFFF' # DEA 青色
    COLOR_MACD_POS = '#FF3333' # MACD柱正 紅色
    COLOR_MACD_NEG = '#00DD00' # MACD柱負 綠色
    COLOR_OR_LINE = '#FF00FF'  # OR區間線 紫色
    COLOR_STOP_LOSS = '#FF0000' # 停損線 紅色
    COLOR_BG = '#141420'       # 背景色
    COLOR_GRID = '#333333'     # 網格色
    COLOR_TEXT = '#AAAAAA'     # 文字色
    
    # 交易標記存儲
    trade_markers = []  # [(index, price, type='buy'/'sell'), ...]
    or_range = None     # (or_high, or_low) OR區間
    stop_loss_price = None  # 停損價
    current_position = 0    # 當前持倉 (1=多, -1=空, 0=無)
    
    def __init__(self, parent, title, auto_close_seconds):
        screen_width, screen_height = wx.DisplaySize()
        window_width = int(screen_width * 0.95)
        window_height = int(screen_height * 0.9)
        style = wx.DEFAULT_FRAME_STYLE | wx.MAXIMIZE_BOX | wx.RESIZE_BORDER
        super(TradingGUI, self).__init__(parent, title=title, size=(window_width, window_height), style=style)
        self.Bind(wx.EVT_CLOSE, self.on_close)
        self.logger = logging.getLogger('GUIproc')
        self.field_displays = {}
        self.last_kline_count = 0
        self.figure = None
        self.canvas = None
        self.chart_panel = None
        self.init_ui()
        self.setup_timers(auto_close_seconds)
        self.Show()

    # --------------------------------------------------------------------------#
    def init_ui(self):
        """初始化UI - 左右面板布局"""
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

    # --------------------------------------------------------------------------#
    def create_top_panel(self, parent):
        """創建頂部欄"""
        top_panel = wx.Panel(parent)
        top_sizer = wx.BoxSizer(wx.HORIZONTAL)
        
        current_date = datetime.datetime.now().strftime("%Y/%m/%d")
        self.date_label = wx.StaticText(top_panel, label=current_date)
        self.date_label.SetFont(wx.Font(14, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
        self.date_label.SetForegroundColour(wx.Colour(0, 100, 200))
        top_sizer.Add(self.date_label, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 15)
        
        sep = wx.StaticText(top_panel, label=" | ")
        sep.SetForegroundColour(wx.LIGHT_GREY)
        top_sizer.Add(sep, 0, wx.ALIGN_CENTER_VERTICAL)
        
        current_time = datetime.datetime.now().strftime("%H:%M:%S")
        self.time_label = wx.StaticText(top_panel, label=current_time)
        self.time_label.SetFont(wx.Font(14, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
        self.time_label.SetForegroundColour(wx.Colour(200, 0, 0))
        top_sizer.Add(self.time_label, 0, wx.ALIGN_CENTER_VERTICAL)
        
        sep2 = wx.StaticText(top_panel, label=" | ")
        sep2.SetForegroundColour(wx.LIGHT_GREY)
        top_sizer.Add(sep2, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 10)
        
        self.symbol_label = wx.StaticText(top_panel, label="MXF------")
        self.symbol_label.SetFont(wx.Font(12, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
        self.symbol_label.SetForegroundColour(wx.Colour(0, 128, 0))
        top_sizer.Add(self.symbol_label, 0, wx.ALIGN_CENTER_VERTICAL)
        
        top_sizer.AddStretchSpacer(1)
        
        self.kline_count_label = wx.StaticText(top_panel, label="K線: 0/300")
        self.kline_count_label.SetFont(wx.Font(10, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL))
        top_sizer.Add(self.kline_count_label, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 20)
        
        self.close_button = wx.Button(top_panel, label="關閉")
        self.close_button.SetFont(wx.Font(10, wx.DEFAULT, wx.NORMAL, wx.BOLD))
        self.close_button.SetBackgroundColour(wx.Colour(220, 80, 80))
        self.close_button.SetForegroundColour(wx.WHITE)
        self.close_button.SetMinSize((80, 30))
        self.close_button.Bind(wx.EVT_BUTTON, self.on_close_button_click)
        top_sizer.Add(self.close_button, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 15)
        
        top_panel.SetSizer(top_sizer)
        return top_panel

    # --------------------------------------------------------------------------#
    def create_left_panel(self, parent):
        """創建左面板 - T0~T4 訊息區"""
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
        
        sections_order = ["系統區", "行情區", "交易區", "回報區", "策略區"]
        for section_id in sections_order:
            section_panel = self.create_section_panel(scroll_window, section_id)
            scroll_sizer.Add(section_panel, 0, wx.EXPAND | wx.ALL, 3)
        
        scroll_window.SetSizer(scroll_sizer)
        left_sizer.Add(scroll_window, 1, wx.EXPAND | wx.ALL, 5)
        left_panel.SetSizer(left_sizer)
        return left_panel

    # --------------------------------------------------------------------------#
    def create_section_panel(self, parent, section_id):
        """創建區塊面板"""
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
                width = min(config.get("width", 200), 380)
                text_ctrl = wx.TextCtrl(
                    inner_panel, value="--",
                    style=wx.TE_READONLY | wx.TE_LEFT | wx.BORDER_SIMPLE,
                    size=(width, 24)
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

    # --------------------------------------------------------------------------#
    def create_right_panel(self, parent):
        """創建右面板 - K線圖區"""
        right_panel = wx.Panel(parent)
        right_panel.SetBackgroundColour(wx.Colour(20, 20, 30))
        right_sizer = wx.BoxSizer(wx.VERTICAL)
        
        chart_title = wx.StaticText(right_panel, label="📈 K線圖 + MACD")
        chart_title.SetFont(wx.Font(12, wx.DEFAULT, wx.NORMAL, wx.BOLD))
        chart_title.SetForegroundColour(wx.WHITE)
        right_sizer.Add(chart_title, 0, wx.ALL, 10)
        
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

    # --------------------------------------------------------------------------#
    def draw_empty_chart(self):
        """繪製空白圖表"""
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

    # --------------------------------------------------------------------------#
    def calculate_macd(self, df, fast=12, slow=26, signal=9):
        """計算 MACD 指標"""
        close = df['Close']
        ema_fast = close.ewm(span=fast, adjust=False).mean()
        ema_slow = close.ewm(span=slow, adjust=False).mean()
        dif = ema_fast - ema_slow
        dea = dif.ewm(span=signal, adjust=False).mean()
        macd_hist = (dif - dea) * 2
        return dif, dea, macd_hist

    # --------------------------------------------------------------------------#
    def draw_kline_chart(self, klines):
        """繪製完整 K 線圖（K線 + 成交量 + MACD）"""
        if not klines or len(klines) < 1:
            return
        try:
            # 轉換為 DataFrame
            df = pd.DataFrame(klines)
            if not all(col in df.columns for col in ['ts', 'o', 'h', 'l', 'c', 'v']):
                return
            
            df['datetime'] = pd.to_datetime(df['ts'], unit='s')
            df.set_index('datetime', inplace=True)
            df = df.rename(columns={'o': 'Open', 'h': 'High', 'l': 'Low', 'c': 'Close', 'v': 'Volume'})
            df = df[['Open', 'High', 'Low', 'Close', 'Volume']]

            if len(df) > self.FIXED_KLINE_COUNT:
                df = df.tail(self.FIXED_KLINE_COUNT)
            
            # 計算技術指標
            df['MA5'] = df['Close'].rolling(window=5).mean()
            df['MA10'] = df['Close'].rolling(window=10).mean()
            df['MA20'] = df['Close'].rolling(window=20).mean()
            df['VOL_MA5'] = df['Volume'].rolling(window=5).mean()
            df['VOL_MA10'] = df['Volume'].rolling(window=10).mean()
            df['DIF'], df['DEA'], df['MACD'] = self.calculate_macd(df)
            
            # 清除舊圖並創建子圖
            self.figure.clear()
            
            # 面板高度分配（從下到上）：
            # - 底部留白 0.08 給時間標籤
            # - MACD: 0.08~0.22 (高度 0.14)
            # - 成交量: 0.24~0.38 (高度 0.14)
            # - K線: 0.40~0.95 (高度 0.55)
            #ax_kline = self.figure.add_axes([0.05, 0.40, 0.92, 0.55])   # K線 (55%)
            #ax_vol = self.figure.add_axes([0.05, 0.24, 0.92, 0.14])     # 成交量 (14%)
            #ax_macd = self.figure.add_axes([0.05, 0.08, 0.92, 0.14])    # MACD (14%)
            ax_kline = self.figure.add_axes([0.04, 0.55, 0.92, 0.40])    # K線 (55%)
            ax_vol   = self.figure.add_axes([0.04, 0.40, 0.92, 0.14])    # 成交量 (14%)
            ax_macd  = self.figure.add_axes([0.04, 0.25, 0.92, 0.14])    # MACD (14%)


            for ax in [ax_kline, ax_vol, ax_macd]:
                ax.set_facecolor(self.COLOR_BG)
            
            # ===== 1. 繪製 K 線 =====
            self.plot_candlestick(ax_kline, df)
            
            # ===== 2. 繪製均線 =====
            x = range(len(df))
            if len(df) >= 5:
                ax_kline.plot(x, df['MA5'].values, color=self.COLOR_MA5, linewidth=1, label='MA5', alpha=0.9)
            if len(df) >= 10:
                ax_kline.plot(x, df['MA10'].values, color=self.COLOR_MA10, linewidth=1, label='MA10', alpha=0.9)
            if len(df) >= 20:
                ax_kline.plot(x, df['MA20'].values, color=self.COLOR_MA20, linewidth=1, label='MA20', alpha=0.9)
            
            # ===== 3. 繪製 OR 區間線 =====
            if self.or_range:
                or_high, or_low = self.or_range
                ax_kline.axhline(y=or_high, color=self.COLOR_OR_LINE, linestyle='--', linewidth=1.5, label=f'OR高:{or_high:.0f}')
                ax_kline.axhline(y=or_low, color=self.COLOR_OR_LINE, linestyle='--', linewidth=1.5, label=f'OR低:{or_low:.0f}')
            
            # ===== 4. 繪製停損線 =====
            if self.stop_loss_price:
                ax_kline.axhline(y=self.stop_loss_price, color=self.COLOR_STOP_LOSS, linestyle='-', linewidth=2, label=f'停損:{self.stop_loss_price:.0f}')
            
            # ===== 5. 繪製進出場標記 =====
            for marker in self.trade_markers:
                idx, price, marker_type = marker
                if idx < len(df):
                    if marker_type == 'buy':
                        ax_kline.annotate('▲', xy=(idx, price), fontsize=12, color='#FF0000', 
                                         ha='center', va='top', fontweight='bold')
                    elif marker_type == 'sell':
                        ax_kline.annotate('▼', xy=(idx, price), fontsize=12, color='#00FF00', 
                                         ha='center', va='bottom', fontweight='bold')
            
            # ===== 6. 繪製成交量 =====
            self.plot_volume(ax_vol, df)
            if len(df) >= 5:
                ax_vol.plot(x, df['VOL_MA5'].values, color=self.COLOR_VOL_MA5, linewidth=1, label='MA5')
            if len(df) >= 10:
                ax_vol.plot(x, df['VOL_MA10'].values, color=self.COLOR_VOL_MA10, linewidth=1, label='MA10')
            
            # ===== 7. 繪製 MACD =====
            self.plot_macd(ax_macd, df)
            
            # ===== 8. 設定 X 軸（固定300格、15分鐘標籤）=====
            for ax in [ax_kline, ax_vol, ax_macd]:
                ax.set_xlim(-1, self.FIXED_KLINE_COUNT)
            
            # 計算時間標籤位置（15分鐘間隔）和整點格線位置
            tick_positions = []
            tick_labels = []
            hour_line_positions = []  # 整點格線位置
            
            for i in range(len(df)):
                dt = df.index[i]
                # 08:45 開盤標記，或每 15 分鐘標記
                if dt.minute % 30 == 0 or (dt.hour == 8 and dt.minute == 45):
                    tick_positions.append(i)
                    tick_labels.append(dt.strftime('%H:%M'))
                    hour_line_positions.append(i)
                # 整點格線（每小時 00 分）
                #if dt.minute == 0:
                #    hour_line_positions.append(i)
            
            # 繪製整點垂直格線（暗灰色）
            for ax in [ax_kline, ax_vol, ax_macd]:
                for pos in hour_line_positions:
                    ax.axvline(x=pos, color='#555555', linestyle='-', linewidth=0.8, alpha=0.6)
            
            # 只在 MACD 面板顯示時間標籤
            ax_kline.set_xticks(tick_positions)
            ax_kline.set_xticklabels([])
            ax_vol.set_xticks(tick_positions)
            ax_vol.set_xticklabels([])
            ax_macd.set_xticks(tick_positions)
            ax_macd.set_xticklabels(tick_labels, fontsize=8, color=self.COLOR_TEXT, rotation=0)
            
            # ===== 9. 設定 Y 軸 =====
            for ax in [ax_kline, ax_vol, ax_macd]:
                ax.yaxis.tick_left()
                ax.yaxis.set_label_position('left')
                ax.tick_params(axis='y', colors=self.COLOR_TEXT, labelsize=9)
                ax.grid(True, linestyle=':', alpha=0.3, color=self.COLOR_GRID)
                ax.set_axisbelow(True)
                for spine in ax.spines.values():
                    spine.set_color('#444444')
            
            # Y 軸範圍
            if len(df) > 0:
                price_min, price_max = df['Low'].min(), df['High'].max()
                price_margin = (price_max - price_min) * 0.05
                ax_kline.set_ylim(price_min - price_margin, price_max + price_margin)
                ax_vol.set_ylim(0, df['Volume'].max() * 1.1)
                macd_max = max(abs(df['MACD'].max()), abs(df['MACD'].min()), 
                              abs(df['DIF'].max()), abs(df['DIF'].min())) * 1.1
                ax_macd.set_ylim(-macd_max, macd_max)
            
            # ===== 10. 設定標題（含 O/H/L/持倉）=====
            latest = df.iloc[-1]
            first = df.iloc[0]
            price_change = latest['Close'] - first['Open']
            change_pct = (price_change / first['Open']) * 100 if first['Open'] > 0 else 0
            color = self.COLOR_UP if price_change >= 0 else self.COLOR_DOWN
            arrow = '▲' if price_change >= 0 else '▼'
            
            # 持倉狀態文字（使用純文字符號，避免 Emoji 相容性問題）
            pos_display = {1: '[多單]', -1: '[空單]', 0: '[空倉]'}.get(self.current_position, '[空倉]')
            
            title = (f" {df.index[0].strftime('%Y-%m-%d')}  最新:{latest['Close']:.0f}  O:{latest['Open']:.0f}  H:{latest['High']:.0f}  L:{latest['Low']:.0f} "
                    f"{arrow}{abs(price_change):.0f}({change_pct:+.2f}%) | "
                    f"K線:{len(df)}/{self.FIXED_KLINE_COUNT} | {pos_display}")
            ax_kline.set_title(title, fontsize=11, color=color, loc='left', pad=8, fontweight='bold')
            
            # 圖例
            ax_kline.legend(loc='upper left', fontsize=7, facecolor='#1E1E2E', 
                           edgecolor='#444444', labelcolor='white', framealpha=0.8, ncol=3)
            ax_vol.legend(loc='upper left', fontsize=7, facecolor='#1E1E2E',
                         edgecolor='#444444', labelcolor='white', framealpha=0.8)
            ax_macd.legend(loc='upper left', fontsize=7, facecolor='#1E1E2E',
                          edgecolor='#444444', labelcolor='white', framealpha=0.8)
            
            # Y 軸標籤
            ax_vol.set_ylabel('Vol', fontsize=8, color=self.COLOR_TEXT)
            ax_macd.set_ylabel('MACD', fontsize=8, color=self.COLOR_TEXT)
            
            # 繪製等待區域分隔線
            if len(df) < self.FIXED_KLINE_COUNT:
                for ax in [ax_kline, ax_vol, ax_macd]:
                    ax.axvline(x=len(df) - 0.5, color='#666666', linestyle='--', linewidth=1, alpha=0.5)
            
            self.canvas.draw()
            
        except Exception as e:
            self.logger.warning(f"繪製K線圖失敗: {e}")
            import traceback
            traceback.print_exc()

    # --------------------------------------------------------------------------#
    def plot_candlestick(self, ax, df):
        """繪製 K 線（台灣習慣：上漲紅、下跌綠）"""
        for i in range(len(df)):
            o, h, l, c = df['Open'].iloc[i], df['High'].iloc[i], df['Low'].iloc[i], df['Close'].iloc[i]
            color = self.COLOR_UP if c >= o else self.COLOR_DOWN
            
            # 繪製影線
            ax.plot([i, i], [l, h], color=color, linewidth=0.8)
            
            # 繪製實體
            body_bottom = min(o, c)
            body_height = abs(c - o)
            if body_height > 0:
                ax.bar(i, body_height, bottom=body_bottom, width=0.6, color=color, edgecolor=color)
            else:
                ax.plot([i-0.3, i+0.3], [c, c], color=color, linewidth=1)

    # --------------------------------------------------------------------------#
    def plot_volume(self, ax, df):
        """繪製成交量（淺灰藍色）"""
        ax.bar(range(len(df)), df['Volume'].values, color=self.COLOR_VOL, alpha=0.7, width=0.6)

    # --------------------------------------------------------------------------#
    def plot_macd(self, ax, df):
        """繪製 MACD 指標"""
        x = range(len(df))
        
        # 繪製 MACD 柱狀圖
        colors = [self.COLOR_MACD_POS if v >= 0 else self.COLOR_MACD_NEG for v in df['MACD'].values]
        ax.bar(x, df['MACD'].values, color=colors, alpha=0.7, width=0.6)
        
        # 繪製 DIF 和 DEA 線
        ax.plot(x, df['DIF'].values, color=self.COLOR_MACD_DIF, linewidth=1, label='DIF')
        ax.plot(x, df['DEA'].values, color=self.COLOR_MACD_DEA, linewidth=1, label='DEA')
        
        # 零軸線
        ax.axhline(y=0, color='#666666', linestyle='-', linewidth=0.5)

    # --------------------------------------------------------------------------#
    # 外部調用接口：設定 OR 區間
    def set_or_range(self, or_high, or_low):
        """設定 OR 區間（供 T4 調用）"""
        self.or_range = (or_high, or_low)
    
    # 外部調用接口：設定停損價
    def set_stop_loss(self, price):
        """設定停損價（供 T4 調用）"""
        self.stop_loss_price = price
    
    # 外部調用接口：新增交易標記
    def add_trade_marker(self, index, price, marker_type='buy'):
        """新增交易標記（供 T4 調用）"""
        self.trade_markers.append((index, price, marker_type))
    
    # 外部調用接口：清除交易標記
    def clear_trade_markers(self):
        """清除所有交易標記"""
        self.trade_markers = []
    
    # 外部調用接口：設定持倉狀態
    def set_position(self, position):
        """設定持倉狀態 (1=多, -1=空, 0=無)"""
        self.current_position = position

    # --------------------------------------------------------------------------#
    def set_widget_color(self, widget, color_name, foreground=True):
        """設置控件顏色"""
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

    # --------------------------------------------------------------------------#
    def setup_timers(self, auto_close_seconds):
        """設置定時器"""
        self.timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.on_timer, self.timer)
        self.timer.Start(100)
        
        if auto_close_seconds > 0:
            self.close_timer = wx.Timer(self)
            self.Bind(wx.EVT_TIMER, self.on_auto_close, self.close_timer)
            self.close_timer.Start(auto_close_seconds * 1000, oneShot=True)
            utils.output_msg_log(f"⏰ GUI自動關閉定時器設置: {auto_close_seconds}秒後關閉", self.logger)
        
        self.kline_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.update_kline_chart, self.kline_timer)
        self.kline_timer.Start(5000)
        
        self.datetime_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.update_datetime_display, self.datetime_timer)
        self.datetime_timer.Start(1000)

    # --------------------------------------------------------------------------#
    def on_timer(self, event):
        """定時器事件"""
        self.process_field_updates()
        if utils.global_state.flg_close:
            self.close()

    # --------------------------------------------------------------------------#
    def update_kline_chart(self, event=None):
        """更新 K 線圖"""
        try:
            klines = utils.global_state.gui_kline_get
            if callable(klines):
                klines = klines()
            current_count = len(klines) if klines else 0
            
            self.kline_count_label.SetLabel(f"K線: {current_count}/{self.FIXED_KLINE_COUNT}")
            
            symbol = utils.global_state.symbol
            if symbol:
                self.symbol_label.SetLabel(str(symbol))
            
            # 更新持倉狀態
            self.current_position = utils.global_state.g_position
            
            if current_count > 0 and current_count != self.last_kline_count:
                self.last_kline_count = current_count
                self.draw_kline_chart(klines)
                
        except Exception as e:
            self.logger.warning(f"K線圖更新失敗: {e}")

    # --------------------------------------------------------------------------#
    def update_datetime_display(self, event):
        """更新日期時間顯示"""
        now = datetime.datetime.now()
        self.date_label.SetLabel(now.strftime("%Y/%m/%d"))
        self.time_label.SetLabel(now.strftime("%H:%M:%S"))
        if now.second % 2 == 0:
            self.time_label.SetForegroundColour(wx.Colour(220, 0, 0))
        else:
            self.time_label.SetForegroundColour(wx.Colour(150, 0, 0))

    # --------------------------------------------------------------------------#
    def process_field_updates(self):
        """處理字段更新隊列"""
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

    # --------------------------------------------------------------------------#
    def apply_display_style(self, display, style):
        """應用顯示樣式"""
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

    # --------------------------------------------------------------------------#
    def on_close(self, event):
        self.close()

    def on_close_button_click(self, event):
        self.close()

    def on_auto_close(self, event):
        utils.output_msg_log(f"⏰ GUI自動關閉時間已到", self.logger)
        self.close()

    def close(self):
        try:
            for timer_name in ['timer', 'close_timer', 'kline_timer', 'datetime_timer']:
                timer = getattr(self, timer_name, None)
                if timer and timer.IsRunning():
                    timer.Stop()
            utils.global_state.flg_close = True
            time.sleep(0.5)
            self.Destroy()
            utils.output_msg_log(f"📌 GUI窗口已關閉", self.logger)
        except Exception as e:
            utils.output_msg_log(f"❌ GUI關閉異常: {e}", self.logger, logging.ERROR)

# --------------------------------------------------------------------------#
# 測試代碼
if __name__ == "__main__":
    import random
    
    def generate_test_klines(count=150):
        klines = []
        base_price = 20000
        base_time = datetime.datetime.now().replace(hour=8, minute=45, second=0) - datetime.timedelta(minutes=count)
        for i in range(count):
            o = base_price + random.randint(-30, 30)
            c = o + random.randint(-25, 25)
            h = max(o, c) + random.randint(0, 15)
            l = min(o, c) - random.randint(0, 15)
            v = random.randint(100, 800)
            kline_time = base_time + datetime.timedelta(minutes=i)
            klines.append({'ts': int(kline_time.timestamp() * 1000), 'o': o, 'h': h, 'l': l, 'c': c, 'v': v})
            base_price = c
        return klines
    
    app = wx.App()
    test_klines = generate_test_klines(150)
    for k in test_klines:
        utils.global_state.gui_kline_append(k)
    utils.global_state.symbol = "MXF202602"
    utils.global_state.g_position = 1  # 測試多單
    
    gui = TradingGUI(None, title="T5 測試 - 專業K線圖", auto_close_seconds=0)
    
    # 測試 OR 區間和停損線
    gui.set_or_range(20050, 19950)
    gui.set_stop_loss(19900)
    gui.add_trade_marker(50, 20000, 'buy')
    gui.add_trade_marker(100, 20030, 'sell')
    
    app.MainLoop()
