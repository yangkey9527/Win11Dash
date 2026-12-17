# -*- coding: utf-8 -*-
"""
Win11 Dash — 五连表桌面悬浮仪表盘（帕拉梅拉摆放，发光弧线风格）
横版（620x210）: 左→右: CPU温度(小,开口朝右) | GPU占用(中,开口朝右) | CPU占用(大,内嵌内存血槽)
                 | NPU占用(中,开口朝左) | GPU温度(小,开口朝左)
竖版（210x660）: 上→下同样五表纵向层叠，左上四行数据槽（C/D盘、WiFi、电量）
支持：横/竖布局切换、三套主题（暗黑/浅色/琥珀）、矢量无级缩放、配置持久化
"""
import calendar
import ctypes
import datetime
import math
import os
import subprocess
import sys
import time
from PySide6.QtWidgets import (QApplication, QWidget, QSystemTrayIcon, QMenu,
                               QDialog, QVBoxLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton)
import quotes
from PySide6.QtCore import Qt, QTimer, QRectF, QPointF, Property
from PySide6.QtCore import QPropertyAnimation, QAbstractAnimation, QEasingCurve
from PySide6.QtGui import (
    QPainter, QColor, QFont, QFontMetricsF, QLinearGradient, QConicalGradient,
    QRadialGradient, QPen, QBrush, QAction, QIcon, QPixmap, QPainterPath,
    QIntValidator
)

from config import load_config, save_config
from sensor import create_reader


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

def C(spec) -> QColor:
    """(r, g, b[, a]) 或 QColor -> QColor（幂等）"""
    return spec if isinstance(spec, QColor) else QColor(*spec)


def temp_color(t, th) -> QColor:
    if t is None:
        return C(th["text_none"])
    for lim, rgb in th["temp"]:
        if t < lim:
            return C(rgb)


def make_temp_icon(temp, th) -> QIcon:
    """托盘温度图标（圆角方块 + 温度数字），配色跟随主题"""
    S = 64
    pm = QPixmap(S, S)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(C(th["icon_bg"]))
    p.setPen(QPen(C(th["icon_border"]), 2))
    p.drawRoundedRect(1, 1, S - 2, S - 2, 12, 12)
    txt = "--" if temp is None else f"{temp:.0f}"
    col = temp_color(temp, th)
    fs = 34 if len(txt) <= 2 else 26
    p.setFont(QFont("Segoe UI", fs, QFont.Weight.Bold))
    p.setPen(col)
    p.drawText(QRectF(0, -4, S, S), Qt.AlignCenter, txt)
    p.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
    p.setPen(C(th["icon_unit"]))
    p.drawText(QRectF(0, S - 22, S, 20), Qt.AlignCenter, "°C")
    p.end()
    return QIcon(pm)


def lerp_color(c1: QColor, c2: QColor, t: float) -> QColor:
    return QColor(
        int(c1.red() + (c2.red() - c1.red()) * t),
        int(c1.green() + (c2.green() - c1.green()) * t),
        int(c1.blue() + (c2.blue() - c1.blue()) * t))


def fmt_rate(mb):
    """磁盘速率格式化：MB/s 数值 -> 紧凑文本"""
    if mb is None:
        return "--"
    if mb >= 1000:
        return f"{mb / 1000:.1f}GB/s"
    if mb >= 10:
        return f"{mb:.0f}MB/s"
    if mb >= 1:
        return f"{mb:.1f}MB/s"
    return f"{mb * 1024:.0f}KB/s"


def rate_parts(mb):
    """速率拆成 (数值文本, 单位)，便于数字与单位分开排版"""
    if mb is None:
        return "--", ""
    if mb >= 1000:
        return f"{mb / 1000:.1f}", "GB/s"
    if mb >= 10:
        return f"{mb:.0f}", "MB/s"
    if mb >= 1:
        return f"{mb:.1f}", "MB/s"
    return f"{mb * 1024:.0f}", "KB/s"


# ---------------------------------------------------------------------------
# 主题：暗黑（现款霓虹）/ 浅色 / 琥珀赛车
# 值为 (r,g,b[,a]) 元组，绘制时经 C() 转 QColor
# ---------------------------------------------------------------------------

THEMES = {
    "dark": {
        "label": "暗黑",
        "win_grad": ((13, 17, 23, 200), (22, 27, 34, 200)),
        "win_border": (48, 54, 61, 160),
        "glass": (20, 24, 32, 150),
        "ring_edge": (255, 255, 255, 26),
        "tick_hi": (255, 255, 255, 70),
        "tick_lo": (255, 255, 255, 40),
        "track_arc": (255, 255, 255, 22),
        "track_pen": (255, 255, 255, 40),
        "track_fill": (255, 255, 255, 18),
        "text_main": (240, 244, 248),
        "text_num": (240, 240, 240),
        "text_sub": (255, 255, 255, 150),
        "text_pct": (255, 255, 255, 140),
        "text_mem": (255, 220, 120),
        "text_none": (255, 255, 255, 120),
        "temp": ((60, (0, 242, 234)), (75, (255, 200, 0)),
                 (90, (255, 107, 0)), (10 ** 9, (255, 45, 85))),
        "disk_grad": ((0.0, (0, 242, 234)), (0.6, (255, 200, 0)),
                      (1.0, (255, 45, 85))),
        "side_on": (0, 242, 234),
        "side_off": (255, 255, 255, 45),
        "bat": ((20, (255, 45, 85)), (50, (255, 200, 0)),
                (10 ** 9, (0, 230, 118))),
        "ok_green": (0, 230, 118),
        "stroke": (255, 255, 255, 90),
        "dial_win": (6, 9, 13, 200),   # 指针表底部读数窗
        "needle_hub": (235, 240, 246),
        "icon_bg": (13, 17, 23, 240),
        "icon_border": (48, 54, 61),
        "icon_unit": (255, 255, 255, 140),
        "gauges": {
            "cpu_temp": ((0, 242, 234), (255, 45, 85)),
            "gpu_load": ((168, 85, 247), (255, 45, 85)),
            "cpu_load": ((0, 242, 234), (0, 120, 255)),
            "npu_load": ((0, 220, 255), (150, 110, 255)),
            "npu_gpu_temp": ((0, 242, 234), (255, 45, 85)),
        },
    },
    "light": {
        "label": "浅色",
        "win_grad": ((249, 251, 254, 248), (233, 239, 247, 248)),
        "win_border": (148, 158, 172, 235),
        "glass": (255, 255, 255, 175),
        "ring_edge": (20, 28, 40, 80),
        "tick_hi": (20, 28, 40, 165),
        "tick_lo": (20, 28, 40, 95),
        "track_arc": (20, 28, 40, 50),
        "track_pen": (20, 28, 40, 90),
        "track_fill": (20, 28, 40, 32),
        "text_main": (12, 16, 24),
        "text_num": (8, 12, 20),
        "text_sub": (20, 28, 40, 205),
        "text_pct": (20, 28, 40, 195),
        "text_mem": (130, 82, 0),
        "text_none": (20, 28, 40, 150),
        "temp": ((60, (0, 132, 145)), (75, (185, 122, 0)),
                 (90, (205, 65, 0)), (10 ** 9, (210, 25, 75))),
        "disk_grad": ((0.0, (0, 132, 145)), (0.6, (200, 130, 0)),
                      (1.0, (210, 35, 80))),
        "side_on": (0, 122, 138),
        "side_off": (20, 28, 40, 85),
        "bat": ((20, (210, 35, 80)), (50, (190, 125, 0)),
                (10 ** 9, (0, 140, 80))),
        "ok_green": (0, 140, 80),
        "stroke": (20, 28, 40, 155),
        "dial_win": (252, 253, 255, 235),
        "needle_hub": (30, 38, 50),
        "icon_bg": (250, 252, 254, 250),
        "icon_border": (145, 155, 168),
        "icon_unit": (20, 28, 40, 190),
        # 立体浮雕：上缘内阴影 / 底缘高光 / 主弧投影；盘面同心圆蚀刻纹
        "shadow_arc": (20, 28, 40, 60),
        "hi_arc": (255, 255, 255, 210),
        "arc_shadow": (20, 28, 40, 55),
        "texture": (20, 28, 40, 30),
        "gauges": {
            "cpu_temp": ((0, 132, 145), (210, 30, 80)),
            "gpu_load": ((108, 38, 200), (210, 30, 80)),
            "cpu_load": ((0, 118, 190), (0, 58, 205)),
            "npu_load": ((0, 128, 188), (92, 58, 212)),
            "npu_gpu_temp": ((0, 132, 145), (210, 30, 80)),
        },
    },
    "amber": {
        "label": "琥珀",
        "win_grad": ((36, 25, 13, 228), (54, 38, 19, 228)),
        "win_border": (138, 103, 52, 195),
        "glass": (46, 32, 15, 190),
        "ring_edge": (255, 205, 130, 45),
        "tick_hi": (255, 212, 140, 115),
        "tick_lo": (255, 212, 140, 60),
        "track_arc": (255, 205, 130, 30),
        "track_pen": (255, 205, 130, 55),
        "track_fill": (255, 205, 130, 20),
        "text_main": (255, 228, 172),
        "text_num": (255, 232, 180),
        "text_sub": (255, 212, 145, 190),
        "text_pct": (255, 212, 145, 175),
        "text_mem": (255, 190, 105),
        "text_none": (255, 222, 165, 145),
        "temp": ((60, (255, 200, 90)), (75, (255, 145, 35)),
                 (90, (255, 82, 30)), (10 ** 9, (255, 32, 58))),
        "disk_grad": ((0.0, (255, 205, 100)), (0.6, (255, 130, 40)),
                      (1.0, (255, 52, 50))),
        "side_on": (255, 176, 78),
        "side_off": (255, 210, 145, 60),
        "bat": ((20, (255, 45, 62)), (50, (255, 150, 32)),
                (10 ** 9, (255, 202, 84))),
        "ok_green": (255, 200, 88),
        "stroke": (255, 212, 145, 125),
        "dial_win": (28, 18, 8, 205),
        "needle_hub": (255, 214, 150),
        "icon_bg": (36, 25, 12, 248),
        "icon_border": (138, 103, 52),
        "icon_unit": (255, 212, 145, 165),
        # 立体浮雕 + 氖光全盘背光透射（参考老式仪表背光改装）
        "shadow_arc": (30, 16, 4, 120),
        "hi_arc": (255, 225, 170, 75),
        "arc_shadow": (18, 10, 2, 130),
        "neon": (255, 190, 90),
        "gauges": {
            "cpu_temp": ((255, 202, 92), (255, 88, 40)),
            "gpu_load": ((255, 168, 58), (255, 70, 40)),
            "cpu_load": ((255, 212, 112), (255, 118, 30)),
            "npu_load": ((255, 188, 78), (255, 90, 50)),
            "npu_gpu_temp": ((255, 202, 92), (255, 88, 40)),
        },
    },
    "glow": {
        "label": "荧光绿",
        "win_grad": ((4, 11, 12, 228), (8, 19, 20, 228)),
        "win_border": (32, 98, 92, 200),
        "glass": (8, 20, 22, 195),
        "ring_edge": (80, 255, 220, 40),
        "tick_hi": (90, 255, 225, 115),
        "tick_lo": (90, 255, 225, 55),
        "track_arc": (80, 255, 220, 26),
        "track_pen": (80, 255, 220, 50),
        "track_fill": (80, 255, 220, 18),
        "text_main": (170, 255, 238),
        "text_num": (185, 255, 242),
        "text_sub": (95, 255, 215, 185),
        "text_pct": (95, 255, 215, 170),
        "text_mem": (150, 255, 205),
        "text_none": (95, 255, 215, 140),
        "temp": ((60, (64, 255, 218)), (75, (185, 255, 90)),
                 (90, (255, 200, 60)), (10 ** 9, (255, 80, 58))),
        "disk_grad": ((0.0, (64, 255, 218)), (0.6, (150, 255, 130)),
                      (1.0, (255, 90, 50))),
        "side_on": (64, 255, 218),
        "side_off": (95, 255, 215, 50),
        "bat": ((20, (255, 80, 58)), (50, (200, 255, 90)),
                (10 ** 9, (64, 255, 218))),
        "ok_green": (64, 255, 218),
        "stroke": (95, 255, 215, 120),
        "dial_win": (3, 10, 11, 205),
        "needle_hub": (170, 255, 238),
        "icon_bg": (6, 14, 15, 248),
        "icon_border": (32, 110, 98),
        "icon_unit": (95, 255, 215, 160),
        "gauges": {
            "cpu_temp": ((64, 255, 218), (255, 90, 60)),
            "gpu_load": ((0, 255, 205), (170, 255, 100)),
            "cpu_load": ((64, 255, 218), (0, 175, 225)),
            "npu_load": ((0, 240, 200), (90, 220, 255)),
            "npu_gpu_temp": ((64, 255, 218), (255, 90, 60)),
        },
    },
}


# ---------------------------------------------------------------------------
# 布局规格：横版 / 竖版
# 表盘元组: (key, cx, cy, r, vmin, vmax, label, unit, a0, span)
#   a0   = 0 值所在数学角（度，0=正右，逆时针为正）
#   span = 满量程扫掠角（带符号：负=顺时针，正=逆时针）
# 开口（缺口）藏入相邻表盘的遮挡区：
#   横版：左侧两表开口朝右，右侧两表开口朝左，中表开口朝下（内存血槽）
#   竖版：上两表开口朝下，下两表开口朝上，中表开口朝下（内存血槽）
# ---------------------------------------------------------------------------

GAUGES_H = [
    ("cpu_temp", 92, 133, 56, 30, 110, "CPU 温度", "°C", 285, -210),
    ("gpu_load", 192, 120, 70, 0, 100, "GPU 占用", "%", 285, -210),
    ("cpu_load", 310, 105, 92, 0, 100, "CPU 占用", "%", 225, -270),
    ("npu_load", 428, 120, 70, 0, 100, "NPU 占用", "%", 255, 210),
    ("npu_gpu_temp", 528, 133, 56, 30, 110, "GPU 温度", "°C", 255, 210),
]

GAUGES_V = [
    ("cpu_temp", 105, 118, 50, 30, 110, "CPU 温度", "°C", 195, -210),
    ("gpu_load", 105, 214, 60, 0, 100, "GPU 占用", "%", 195, -210),
    ("cpu_load", 105, 342, 80, 0, 100, "CPU 占用", "%", 225, -270),
    ("npu_load", 105, 470, 60, 0, 100, "NPU 占用", "%", 15, -210),
    ("npu_gpu_temp", 105, 558, 46, 30, 110, "GPU 温度", "°C", 15, -210),
]

LAYOUTS = {
    "h": {"label": "横版", "w": 620, "h": 210, "gauges": GAUGES_H},
    "v": {"label": "竖版", "w": 210, "h": 658, "gauges": GAUGES_V},
}

# 摸鱼金额条高度（开启后在仪表下方加一条，横竖版行高不同；
# 标语与金额共 2 行（横版：标语右对齐到第二行末尾，省独立一行）；
# 竖版空间窄才额外加一行给标语）
def moyu_strip_height(layout_key):
    if layout_key == "h":
        return 54   # 2 行，标语右对齐第二行
    return 74       # 3 行，标语独立一行（gap 18 + quote_fs 11 需 2 行金额+标语独立）


def _month_workdays(y, m):
    """当月工作日天数（周一~五，不考虑法定节假日调休）"""
    return sum(
        1 for d in range(1, calendar.monthrange(y, m)[1] + 1)
        if datetime.date(y, m, d).weekday() < 5) or 22


def moyu_amount(salary, now=None):
    """今日摸鱼金额：日薪 = 月薪/当月工作日天数（周一~五），
    每天 9:00~18:00 线性累计到日薪（8 小时工作 + 1 小时午休也算在岗），
    非工作日 / 上班前为 0，下班后封顶日薪。"""
    if now is None:
        now = datetime.datetime.now()
    if now.weekday() >= 5:
        return 0.0
    wd = _month_workdays(now.year, now.month)
    t = now.hour * 3600 + now.minute * 60 + now.second + now.microsecond / 1e6
    frac = max(0.0, min(1.0, (t - 9 * 3600) / (9 * 3600)))
    return salary / wd * frac


def moyu_month(salary, now=None):
    """本月累计摸鱼金额：今天之前的工作日按整天计 + 今日实时"""
    if now is None:
        now = datetime.datetime.now()
    day_sal = salary / _month_workdays(now.year, now.month)
    total = sum(day_sal for d in range(1, now.day)
                if datetime.date(now.year, now.month, d).weekday() < 5)
    return total + moyu_amount(salary, now)

# 菜单用：仪表 key -> 显示名
GAUGE_LABELS = {g[0]: f"{g[6]} {g[7]}" for g in LAYOUTS["h"]["gauges"]}

SCALE_MIN, SCALE_MAX, SCALE_STEP = 0.5, 3.0, 0.05


# ---------------------------------------------------------------------------
# 开机自启（exe 带管理员清单，Run 注册表会被 Windows 拦截 → 用任务计划）
# ---------------------------------------------------------------------------

TASK_NAME = "Win11Dash"


def _autostart_cmd():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "main.py")
    pyw = sys.executable.replace("python.exe", "pythonw.exe")
    if not os.path.exists(pyw):
        pyw = sys.executable
    return f'"{pyw}" "{script}"'


def _no_window():
    """GUI 子系统程序里拉控制台程序时必须加这个，否则会额外开一个控制台窗口，
    既闪黑框又慢（实测 schtasks 查询从 0.05s 变成 0.5s+）"""
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def is_autostart():
    r = subprocess.run(["schtasks", "/query", "/tn", TASK_NAME],
                       capture_output=True, creationflags=_no_window())
    return r.returncode == 0


def set_autostart(on):
    if on:
        subprocess.run(["schtasks", "/create", "/tn", TASK_NAME,
                        "/tr", _autostart_cmd(), "/sc", "onlogon",
                        "/rl", "highest", "/f"], capture_output=True,
                       creationflags=_no_window())
    else:
        subprocess.run(["schtasks", "/delete", "/tn", TASK_NAME, "/f"],
                       capture_output=True, creationflags=_no_window())


def arc_rect(cx, cy, r):
    return QRectF(cx - r, cy - r, r * 2, r * 2)


# ---------------------------------------------------------------------------
# 五连表控件
# ---------------------------------------------------------------------------

class ClusterWidget(QWidget):
    def __init__(self, parent, layout_key, theme_key, scale,
                 needle=None, net_mode=False):
        super().__init__(parent)
        self._layout_key = layout_key
        self._theme_key = theme_key
        self._scale = scale
        self._th = THEMES[theme_key]
        self._gauges = LAYOUTS[layout_key]["gauges"]
        self._cur = {g[0]: None for g in self._gauges}   # None = 尚无数据
        self._tgt = {g[0]: 0.0 for g in self._gauges}
        self.extra = {"mem_used_gb": None, "mem_load": None,
                      "disk_c_rate": None, "disk_d_rate": None,
                      "wifi_pct": None, "battery_pct": None,
                      "battery_state": None,
                      "has_wifi_device": False, "has_battery_device": False}
        # 磁盘速率自适应峰值（血槽比例尺，缓慢衰减）
        self._disk_peak = {"C": 50.0, "D": 50.0}
        # 指针样式：{仪表 key: True}
        self._needle = dict(needle or {})
        # 第 4 表切换为网络速度
        self._net_mode = bool(net_mode)
        # 摸鱼金额
        self._moyu = False
        self._salary = 10000.0
        # 摸鱼标语（第三行）
        self._quote = quotes.pick_quote(True, set())
        self._quote_recent = {self._quote}
        self._quote_next = time.time() + 120   # 每 120 秒换一次
        self._net_cur = {"down": None, "up": None}
        self._net_tgt = {"down": 0.0, "up": 0.0}
        self._net_peak = {"down": 2.0, "up": 1.0}
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(30)
        # 3D 翻转：cluster（仪表盘）/ moyu（摸鱼面板）
        self._flip_state = "cluster"       # 当前稳定态
        self._flip_progress = 0.0           # 动画进度 0→1
        self._flip_content = "cluster"      # 动画期间实际画什么（DashWindow 在中间点切换）

    # QProperty：flip_progress（用于 QPropertyAnimation）
    @Property(float)
    def flip_progress(self):
        return self._flip_progress

    @flip_progress.setter
    def flip_progress(self, v):
        self._flip_progress = v
        self.update()

    def set_flip_content(self, state):
        """动画中间点由 DashWindow 调用，切换实际绘制内容"""
        self._flip_content = state
        self.update()

    def set_appearance(self, layout_key, theme_key, scale):
        """布局/主题/缩放变化时由 DashWindow 调用"""
        if layout_key != self._layout_key:
            self._layout_key = layout_key
            self._gauges = LAYOUTS[layout_key]["gauges"]
        self._theme_key = theme_key
        self._th = THEMES[theme_key]
        self._scale = scale
        self.update()

    def set_modes(self, needle, net_mode):
        """指针样式 / 第4表网络模式切换"""
        self._needle = dict(needle or {})
        self._net_mode = bool(net_mode)
        self.update()

    def set_moyu(self, on, salary):
        """摸鱼金额显示开关与月薪"""
        self._moyu = bool(on)
        self._salary = float(salary)
        self.update()

    def set_net(self, down, up):
        """网络下行/上行速率（MB/s）"""
        for k, v in (("down", down), ("up", up)):
            if v is None:
                continue
            v = float(v)
            if math.isnan(v) or math.isinf(v):
                continue
            self._net_tgt[k] = max(0.0, v)
            if self._net_cur[k] is None:
                self._net_cur[k] = self._net_tgt[k]
            # 自适应峰值：缓慢衰减，让速率条对突发流量敏感
            self._net_peak[k] = max(0.5, self._net_peak[k] * 0.97,
                                    self._net_tgt[k])

    def set_value(self, key, v):
        if v is not None and key in self._tgt:
            v = float(v)
            if math.isnan(v):
                return
            # 钳到量程内（LHM 传感器值偶发超界）
            for g in self._gauges:
                if g[0] == key:
                    v = max(g[4], min(g[5], v))
                    break
            self._tgt[key] = v
            if self._cur[key] is None:
                self._cur[key] = v  # 首次直接置位

    def set_extra(self, mem_used_gb, mem_load=None, disk_c_rate=None,
                  disk_d_rate=None, wifi_pct=None, battery_pct=None,
                  battery_state=None,
                  has_wifi_device=False, has_battery_device=False):
        self.extra["mem_used_gb"] = mem_used_gb
        self.extra["mem_load"] = mem_load
        self.extra["disk_c_rate"] = disk_c_rate
        self.extra["disk_d_rate"] = disk_d_rate
        self.extra["wifi_pct"] = wifi_pct
        self.extra["battery_pct"] = battery_pct
        self.extra["battery_state"] = battery_state
        self.extra["has_wifi_device"] = has_wifi_device
        self.extra["has_battery_device"] = has_battery_device
        # 峰值缓慢衰减，让血槽对突发速率敏感
        for L, v in (("C", disk_c_rate), ("D", disk_d_rate)):
            if v is not None:
                self._disk_peak[L] = max(
                    50.0, self._disk_peak[L] * 0.98, float(v))

    def _tick(self):
        # 标语每 120 秒刷新一次
        if time.time() >= self._quote_next:
            is_workday = datetime.datetime.now().weekday() < 5
            q = quotes.pick_quote(is_workday, self._quote_recent)
            self._quote = q
            self._quote_recent.add(q)
            if len(self._quote_recent) > quotes._MIN_POOL:
                # 超过去重窗口大小，随机丢一个最老的
                self._quote_recent.clear()
                self._quote_recent.add(q)
            self._quote_next = time.time() + 120
            self.update()
        dirty = False
        for k, cur in self._cur.items():
            if cur is None:
                continue
            d = self._tgt[k] - cur
            if abs(d) > 0.002:
                self._cur[k] += d * 0.15
                dirty = True
        for k, cur in self._net_cur.items():
            if cur is None:
                continue
            d = self._net_tgt[k] - cur
            if abs(d) > 0.002:
                self._net_cur[k] += d * 0.18
                dirty = True
        if dirty or self.extra.get("battery_state") in (
                "charging", "discharging") or self._moyu:
            self.update()   # 充放电流光 / 摸鱼金额需要持续重绘

    # -- 绘制 -------------------------------------------------------------

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        # --- 3D 翻转：绕 X 轴旋转，用 Y 方向 scale 模拟上下翻 ---
        prog = self._flip_progress
        if prog < 0.5:
            # 退场阶段：当前 state 的内容逐渐向下翻走
            angle = prog * 180                     # 0→90°
            sy = math.cos(math.radians(angle))     # 1→0
            opacity = 1.0 - prog * 2               # 1→0
        else:
            # 进场阶段：新 state 的内容逐渐向下翻正
            angle = (1.0 - prog) * 180             # 90°→0
            sy = math.cos(math.radians(angle))     # 0→1
            opacity = (prog - 0.5) * 2              # 0→1

        # 以中心为锚点做 Y 方向缩放（上下翻）
        w = self.width()
        h = self.height()
        p.translate(w / 2, h / 2)
        p.scale(1.0, sy)
        p.translate(-w / 2, -h / 2)
        p.setOpacity(opacity)

        p.scale(self._scale, self._scale)   # 矢量缩放：逻辑坐标绘制

        if self._flip_content == "cluster":
            self._paint_cluster(p)
        else:
            self._paint_moyu_panel(p)

        p.end()

    def _paint_cluster(self, p):
        """仪表盘视图（5 个 gauge + 侧栏，摸鱼内容在 flip 后的 moyu 面板）"""
        for idx in (0, 4, 1, 3, 2):
            key, cx, cy, r, vmin, vmax, label, unit, a0, span \
                = self._gauges[idx]
            ca, cb = (C(c) for c in self._th["gauges"][key])
            if key == "npu_load" and self._net_mode:
                self._draw_net_gauge(p, cx, cy, r, a0, span, ca, cb)
                continue
            cur = self._cur[key]
            ratio = 0.0 if cur is None else max(
                0.0, min(1.0, (cur - vmin) / (vmax - vmin)))
            self._draw_gauge(p, key, cx, cy, r, vmin, vmax, ca, cb, label,
                             unit, a0, span, ratio, cur)
            if key == "cpu_load":
                self._draw_center_digits(p, cx, cy, r)
        if self._th.get("neon") is not None:
            self._draw_neon_overhead(p)
        if self._layout_key == "h":
            self._draw_side_widgets_h(p)
        else:
            self._draw_side_widgets_v(p)

    def _paint_moyu_panel(self, p):
        """摸鱼面板视图（两版独立排版，严格像素定位）：
        横版（620×210）：横向三段式布局，不做竖排
        竖版（210×658）：传统中文竖排（逐字符上下排布）"""
        th = self._th
        key = self._layout_key
        L = LAYOUTS[key]
        logic_w, logic_h = L["w"], L["h"]

        dim = C(th["text_sub"])
        gold = C(th["text_mem"])
        stroke = C(th["stroke"])

        today_raw = moyu_amount(self._salary)
        month_raw = moyu_month(self._salary)
        today_num = f"￥{today_raw:.3f}"
        month_num = f"￥{month_raw:.2f}"

        now = datetime.datetime.now()
        if now.weekday() < 5:
            t_sec = now.hour * 3600 + now.minute * 60 + now.second
            hours = max(0.0, min(9.0, (t_sec - 9 * 3600) / 3600))
        else:
            hours = 0.0

        # ========================================================
        # 横版（620×210）——严格像素定位，绝不重叠
        # ========================================================
        if key == "h":
            big_fs = 56    # 大字略缩小（滚动时太抢眼）
            pre_fs = 18
            sub_fs = 17
            quote_fs = 19

            # 整体再上移，y_top 6→2
            y_top = 2

            # 1. 小前缀
            pre_f = QFont("Microsoft YaHei", -1)
            pre_f.setPixelSize(pre_fs)
            fm_pre = QFontMetricsF(pre_f)
            pre_text = "今日摸鱼已入账"
            p.setPen(QPen(dim, 1))
            p.setFont(pre_f)
            p.drawText(QPointF((logic_w - fm_pre.horizontalAdvance(pre_text)) / 2,
                               y_top + pre_fs), pre_text)

            # 2. 巨大发光金额
            big_f = QFont("Consolas", -1)
            big_f.setPixelSize(big_fs)
            big_f.setBold(True)
            p.setFont(big_f)
            fm_big = QFontMetricsF(big_f)
            w_big = fm_big.horizontalAdvance(today_num)
            cy_big = y_top + pre_fs + big_fs * 0.6 + big_fs   # 行基线

            glow_col = QColor(gold)
            glow_col.setAlpha(50)
            p.setPen(QPen(glow_col, 1))
            p.drawText(QPointF((logic_w - w_big) / 2 + 2, cy_big + 1), today_num)
            p.setPen(QPen(gold, 1))
            p.drawText(QPointF((logic_w - w_big) / 2, cy_big), today_num)

            # 3. 分隔线
            sep_y = cy_big + big_fs * 0.28
            p.setPen(QPen(stroke, 1, Qt.DashLine))
            p.drawLine(QPointF(80, sep_y), QPointF(logic_w - 80, sep_y))

            # 4. 标语（分隔线下，金色加粗带引号）—— 位置上移替换本月
            quote_f = QFont("Microsoft YaHei", -1)
            quote_f.setPixelSize(quote_fs)
            quote_f.setBold(True)
            p.setFont(quote_f)
            fm_q = QFontMetricsF(quote_f)
            q_text = f"「{self._quote}」"
            w_q = fm_q.horizontalAdvance(q_text)
            cy_q = sep_y + quote_fs * 1.6
            p.setPen(QPen(gold, 1))
            p.drawText(QPointF((logic_w - w_q) / 2, cy_q), q_text)

            # 5. 本月 + 时长（同一行，底部）
            sub_f = QFont("Microsoft YaHei", -1)
            sub_f.setPixelSize(sub_fs)
            p.setFont(sub_f)
            fm_sub = QFontMetricsF(sub_f)
            month_text = f"本月已赚 {month_num}"
            hour_text = f"已摸 {hours:.1f} 小时"
            w_month = fm_sub.horizontalAdvance(month_text)
            w_hour = fm_sub.horizontalAdvance(hour_text)
            gap = 30
            total_w = w_month + gap + w_hour
            cy_sub = logic_h - 8   # 底距 8px
            p.setPen(QPen(dim, 1))
            x0 = (logic_w - total_w) / 2
            p.drawText(QPointF(x0, cy_sub), month_text)
            p.drawText(QPointF(x0 + w_month + gap, cy_sub), hour_text)

        # ========================================================
        # 竖版（210×658）—— 多列竖排（古籍风）
        # 列内：字符从上到下；列间：从左到右
        # 3 列布局：左=今日+大额、中=本月+时长、右=标语
        # ========================================================
        else:
            margin_lr = 8
            col_gap = 4
            n_cols = 3
            usable_w = logic_w - margin_lr * 2 - col_gap * (n_cols - 1)
            col_w = usable_w // n_cols
            top_pad = 10
            bot_pad = 10
            avail_h = logic_h - top_pad - bot_pad

            # 3 列内容：每列 = [(chars_list, color, is_consolas, glow_on, bold, max_fs), ...]
            # 列内多段之间空 20px
            today_text = "今日摸鱼已入账"
            month_text = f"本月已赚{month_num}"
            hour_text = f"已摸{hours:.1f}h"
            quote_chars = list("「" + self._quote + "」")

            columns = [
                # 左列：标签 + 大额
                [(list(today_text), dim, False, False, False, 16),
                 (list(today_num), gold, True, True, True, 22)],
                # 中列：标语（金色加粗，满列高）
                [(quote_chars, gold, False, False, True, 15)],
                # 右列：本月 + 时长
                [(list(month_text), dim, False, False, False, 14),
                 (list(hour_text), dim, False, False, False, 13)],
            ]

            for col_idx, col_sections in enumerate(columns):
                # 列的左边界
                col_x = margin_lr + col_idx * (col_w + col_gap)
                col_cx = col_x + col_w / 2

                # 每段先按比例分配高度，再自适应字号
                total_chars_in_col = sum(len(s[0]) for s in col_sections)
                section_gap = 20   # 列内段间距

                # 可用高度减去段间 gap
                n_sections = len(col_sections)
                gap_total = section_gap * (n_sections - 1)
                usable_h_col = avail_h - gap_total

                y_cursor = top_pad
                for sec_idx, (chars, color, is_consolas, glow_on, bold, max_fs) in enumerate(col_sections):
                    # 本段分配高度
                    sec_h = max(30, int(len(chars) / max(1, total_chars_in_col) * usable_h_col))

                    # 选字体
                    if is_consolas:
                        f = QFont("Consolas", -1)
                    else:
                        f = QFont("Microsoft YaHei", -1)
                    f.setBold(bold)
                    f.setPixelSize(max_fs)
                    p.setFont(f)
                    fm = QFontMetricsF(f)
                    line_h = fm.lineSpacing()

                    # 自适应缩小到 fits
                    while line_h * len(chars) > sec_h and f.pixelSize() > 7:
                        f.setPixelSize(f.pixelSize() - 1)
                        p.setFont(f)
                        fm = QFontMetricsF(f)
                        line_h = fm.lineSpacing()

                    # 本段内垂直居中
                    total_text_h = line_h * len(chars)
                    y_start = y_cursor + (sec_h - total_text_h) / 2 + fm.ascent()

                    # 发光叠层
                    if glow_on:
                        glow = QColor(color)
                        glow.setAlpha(50)
                        p.setPen(QPen(glow, 1))
                        for i, ch in enumerate(chars):
                            ch_w = fm.horizontalAdvance(ch)
                            p.drawText(QPointF(col_cx - ch_w / 2 + 1, y_start + i * line_h + 1), ch)

                    # 正常绘制
                    p.setPen(QPen(color, 1))
                    for i, ch in enumerate(chars):
                        ch_w = fm.horizontalAdvance(ch)
                        p.drawText(QPointF(col_cx - ch_w / 2, y_start + i * line_h), ch)

                    y_cursor += sec_h + section_gap

                # 列间竖向虚线（画在两列之间的间隙中央）
                if col_idx < n_cols - 1:
                    sep_x = col_x + col_w + col_gap / 2
                    p.setPen(QPen(stroke, 1, Qt.DashLine))
                    p.drawLine(QPointF(sep_x, top_pad + 20),
                               QPointF(sep_x, logic_h - bot_pad - 20))

    def _draw_moyu_strip(self, p):
        """底部摸鱼金额条：
        横版：2 行（今日居中 + 本月居中，标语右对齐第二行末尾）
        竖版：3 行（今日 + 本月 + 标语独立居中）
        颜色取自主题：金额=text_mem、文字/标语=text_sub、分隔线=stroke。"""
        th = self._th
        key = self._layout_key
        base_h = LAYOUTS[key]["h"]
        w = LAYOUTS[key]["w"]
        strip_h = moyu_strip_height(key)
        y0 = base_h
        # 分隔线
        p.setPen(QPen(C(th["stroke"]), 1))
        p.drawLine(QPointF(18, y0), QPointF(w - 18, y0))

        if key == "h":
            fs, gap = 13, 21
            quote_fs = 13   # 横版标语同金额行字号，一眼可见
            right_pad = 14  # 标语距右边框
            mid_gap = 10    # 标语距金额尾部
        else:
            fs, gap = 10, 18
            quote_fs = 11
        lines = [
            ("您今天已经摸鱼赚到了：", f"￥{moyu_amount(self._salary):.4f}", "元"),
            ("这个月已经赚了：", f"￥{moyu_month(self._salary):.2f}", "元"),
        ]
        dim = C(th["text_sub"])
        gold = C(th["text_mem"])

        # 预计算横版第二行右侧标语的位置和宽度
        quote_region_end = None
        if key == "h":
            f_q = QFont("Microsoft YaHei", -1)
            f_q.setPixelSize(quote_fs)
            p.setFont(f_q)
            fm_q = QFontMetricsF(p.font())
            q_w = fm_q.horizontalAdvance(self._quote)
            # 标语从右边缘往左排
            q_x = w - right_pad - q_w
            quote_region_end = q_x - mid_gap   # 金额尾部不能超过这个 x
        else:
            f_q = None
            fm_q = None
            q_x = 0

        for i, (prefix, num, suffix) in enumerate(lines):
            cy = y0 + 20 + i * gap + fs * 0.36
            f_pre = QFont("Microsoft YaHei", -1)
            f_pre.setPixelSize(fs)
            f_num = QFont("Microsoft YaHei", -1)
            f_num.setPixelSize(int(fs * 1.25))
            f_num.setBold(True)
            p.setFont(f_pre)
            w_pre = QFontMetricsF(p.font()).horizontalAdvance(prefix)
            p.setFont(f_num)
            fm_num = QFontMetricsF(p.font())
            w_num = fm_num.horizontalAdvance(num)
            w_suf = fm_num.horizontalAdvance(suffix)
            amount_total_w = w_pre + w_num + w_suf

            if key == "h" and i == 1 and quote_region_end is not None:
                # 第二行横版：金额居中到「左边界 ~ quote_region_end」范围内
                # 取这个可用区间的中心
                avail_left = 18    # 左边距
                avail_right = quote_region_end
                avail_w = avail_right - avail_left
                # 如果金额本身就比可用区间还宽（极端情况：标语 + 金额都超长）
                # 那就退化为全宽居中，标语会被画到金额后面一点点（可接受）
                if amount_total_w <= avail_w:
                    x = avail_left + (avail_w - amount_total_w) / 2
                else:
                    x = (w - amount_total_w) / 2
            else:
                x = (w - amount_total_w) / 2

            p.setPen(QPen(dim, 1))
            p.setFont(f_pre)
            p.drawText(QPointF(x, cy), prefix)
            p.setPen(QPen(gold, 1))
            p.setFont(f_num)
            p.drawText(QPointF(x + w_pre, cy), num)
            p.setFont(f_pre)
            p.drawText(QPointF(x + w_pre + w_num, cy), suffix)

            # 横版第二行末尾右对齐标语
            if key == "h" and i == 1:
                p.setPen(QPen(dim, 1))
                p.setFont(f_q)
                p.drawText(QPointF(q_x, cy), self._quote)

        # 竖版：标语独立第三行，居中
        if key == "v":
            f_q = QFont("Microsoft YaHei", -1)
            f_q.setPixelSize(quote_fs)
            p.setFont(f_q)
            fm_q = QFontMetricsF(p.font())
            w_q = fm_q.horizontalAdvance(self._quote)
            # 标语字底离 strip 底 3px，确保字顶不碰第二行金额字底
            cy_q = y0 + strip_h - quote_fs - 3
            p.setPen(QPen(dim, 1))
            p.drawText(QPointF((w - w_q) / 2, cy_q), self._quote)

    def _draw_neon_overhead(self, p):
        """氖光光源：横版=第二/第四表上方向下扇形辐射；
        竖版=第二/第四表右方向左扇形辐射。
        加法混合，光从光源点发射、随距离逐渐变暗。"""
        gs = self._gauges
        vertical = self._layout_key == "v"
        p.setPen(Qt.NoPen)
        p.setCompositionMode(QPainter.CompositionMode_Plus)
        for i, idx in enumerate((1, 3)):        # 第二、第四表
            _, cx, cy, r, *_ = gs[idx]
            # 光束垂直（横版向下/竖版向左），靠光源位置外移拉开间距
            sep = r * 0.55
            if i == 0:
                sep = -sep
            if vertical:
                lx, ly = cx + r + 12, cy + sep  # 光源在表右方，纵向错开
                base_deg, half = 180.0, 36.0    # 向左辐射（±36°）
            else:
                lx, ly = cx + sep, cy - r - 12  # 光源在表上方，横向错开
                base_deg, half = -90.0, 46.0    # 向下辐射：两扇面恰在底部中央相交
            fan_r = 550.0
            fan = QPainterPath()
            fan.moveTo(lx, ly)
            fan.arcTo(QRectF(lx - fan_r, ly - fan_r, fan_r * 2, fan_r * 2),
                      base_deg - half, half * 2)
            fan.closeSubpath()
            col = QColor(*self._th["neon"])
            grad = QRadialGradient(lx, ly, fan_r)
            col.setAlpha(30)
            grad.setColorAt(0.0, col)
            col.setAlpha(16)
            grad.setColorAt(0.16, col)
            col.setAlpha(5)
            grad.setColorAt(0.32, col)
            col.setAlpha(0)
            grad.setColorAt(0.5, col)           # 一半距离即基本熄灭
            p.setBrush(QBrush(grad))
            p.drawPath(fan)
            # 灯泡：完整亮芯小球 + 仅下半部光晕（上半不发光，
            # 光只向下发射，左右两束形态完全一致）
            br = max(7.0, r * 0.18)             # 灯泡半径
            p.save()
            clip = QPainterPath()
            if vertical:
                clip.addRect(lx - br * 3, ly - br * 3, br * 3, br * 6)
            else:
                clip.addRect(lx - br * 3, ly - 1, br * 6, br * 3 + 1)
            p.setClipPath(clip)                 # 光晕只留在光束发射侧
            halo = QRadialGradient(lx, ly, br * 2.2)
            col.setAlpha(150)
            halo.setColorAt(0.0, col)           # 贴近灯泡最亮
            col.setAlpha(70)
            halo.setColorAt(0.32, col)
            col.setAlpha(20)
            halo.setColorAt(0.62, col)
            col.setAlpha(0)
            halo.setColorAt(1.0, col)
            p.setBrush(QBrush(halo))
            p.drawEllipse(QPointF(lx, ly), br * 2.2, br * 2.2)
            p.restore()
            core = QRadialGradient(lx, ly, br)
            col.setAlpha(235)
            core.setColorAt(0.0, col)           # 灯丝亮芯
            col.setAlpha(120)
            core.setColorAt(0.55, col)
            col.setAlpha(0)
            core.setColorAt(1.0, col)
            p.setBrush(QBrush(core))
            p.drawEllipse(QPointF(lx, ly), br, br)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)

    def _mini_bar(self, p, x, y, w, h, ratio, grad=None, color=None):
        """小横槽：x,y 为中心线起点，ratio 0~1"""
        th = self._th
        by = y - h / 2
        p.setPen(QPen(C(th["track_pen"]), 1))
        p.setBrush(C(th["track_fill"]))
        p.drawRoundedRect(QRectF(x, by, w, h), h / 2, h / 2)
        if ratio is None:
            return
        fw = w * max(0.0, min(1.0, ratio))
        if fw <= 1:
            return
        p.setPen(Qt.NoPen)
        if grad:
            g = QLinearGradient(x, 0, x + w, 0)
            for t, c in grad:
                g.setColorAt(t, C(c))
            p.setBrush(QBrush(g))
        else:
            p.setBrush(color or C(th["ok_green"]))
        p.drawRoundedRect(QRectF(x, by, fw, h), h / 2, h / 2)

    def _seg_bar(self, p, x, y, w, h, ratio, color):
        """方块分格槽：x,y 为中心线起点，点亮的格数随 ratio 增加"""
        th = self._th
        by = y - h / 2
        gap, seg_w = 2.5, 8.0
        n = max(1, int((w + gap) / (seg_w + gap)))
        lit = 0 if ratio is None else int(
            round(max(0.0, min(1.0, ratio)) * n))
        for i in range(n):
            sx = x + i * (seg_w + gap)
            if sx + seg_w > x + w + 0.5:
                break
            if i < lit:
                p.setPen(Qt.NoPen)
                p.setBrush(color)
            else:
                p.setPen(QPen(C(th["track_pen"]), 1))
                p.setBrush(C(th["track_fill"]))
            p.drawRoundedRect(QRectF(sx, by, seg_w, h), 2, 2)

    def _bat_seg(self, p, x, y, w, h, pct, color, state):
        """电量槽（经典充电宝式 5 格）：
        0~20→第1格 21~40→第2格 41~60→第3格 61~80→第4格 81~100→第5格；
        之前电量格常亮，当前电量格慢闪烁；插电满电（>=99.5%）全亮常亮"""
        th = self._th
        by = y - h / 2
        seg_w, gap, n = 10.0, 2.5, 5
        now = time.time()
        blink_on = int(now * 1.25) % 2 == 0   # 慢闪烁：0.8s 亮 / 0.8s 灭
        if state == "full" or (pct is not None and pct >= 99.5):
            steady_n, blink_idx = n, None     # 满电：全亮常亮
        else:
            # 97% 落在 81~100 → 第 5 格闪，1-4 常亮
            bucket = 1 if pct is None else min(
                n, max(1, int(math.ceil(pct / 20.0))))
            steady_n, blink_idx = bucket - 1, bucket - 1
        for i in range(n):
            sx = x + i * (seg_w + gap)
            if blink_idx is None:
                on = i < steady_n
            else:
                on = i < steady_n or (i == blink_idx and blink_on)
            if on:
                p.setPen(Qt.NoPen)
                p.setBrush(color)
            else:
                p.setPen(QPen(C(th["track_pen"]), 1))
                p.setBrush(C(th["track_fill"]))
            p.drawRoundedRect(QRectF(sx, by, seg_w, h), 2, 2)

    def _draw_plug(self, p, cx, cy, s=1.0):
        """插电标识：插头图标（两脚朝上 + 机身 + 线缆）"""
        col = C(self._th["ok_green"])
        p.setPen(QPen(col, 1.6 * s))
        p.drawLine(QPointF(cx - 2.2 * s, cy - 5.5 * s),
                   QPointF(cx - 2.2 * s, cy - 1.8 * s))
        p.drawLine(QPointF(cx + 2.2 * s, cy - 5.5 * s),
                   QPointF(cx + 2.2 * s, cy - 1.8 * s))
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(cx - 3.8 * s, cy - 1.8 * s,
                                 7.6 * s, 4.6 * s), 1.5, 1.5)
        p.setPen(QPen(col, 1.4 * s))
        p.drawLine(QPointF(cx, cy + 2.8 * s), QPointF(cx, cy + 6.5 * s))

    def _disk_grad(self):
        return [(t, C(c)) for t, c in self._th["disk_grad"]]

    def _bat_color(self, bat):
        if bat is None:
            return C(self._th["ok_green"])
        for lim, rgb in self._th["bat"]:
            if bat < lim:
                return C(rgb)

    def _draw_side_widgets_h(self, p):
        """横版：左上 C:/D: 磁盘速率横槽（C 长 D 短）；
        右上 WiFi / 电量横槽（与左侧对称，小图标作标签，数字在右）"""
        th = self._th
        disk_grad = self._disk_grad()
        # --- 左上：磁盘速率行（数字紧跟槽后；D 行下移贴合表盘留白） ---
        rows = [("C:", self.extra.get("disk_c_rate"), 100),
                ("D:", self.extra.get("disk_d_rate"), 60)]
        y = 23
        for label, val, bw in rows:
            if val is None and label == "D:":
                continue  # 无 D 盘跳过
            p.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
            p.setPen(C(th["text_sub"]))
            p.drawText(QRectF(28, y - 8, 18, 16),
                       Qt.AlignLeft | Qt.AlignVCenter, label)
            ratio = None
            if val is not None:
                ratio = val / self._disk_peak[label[0]]
            self._mini_bar(p, 46, y, bw, 7, ratio, grad=disk_grad)
            p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            p.setPen(C(th["text_main"]))
            p.drawText(QRectF(46 + bw + 5, y - 8, 58, 16),
                       Qt.AlignLeft | Qt.AlignVCenter, fmt_rate(val))
            y += 25

        # --- 右上：WiFi / 电量横槽 ---
        # has_wifi_device=False → 无 WiFi 网卡 → 跳过
        # has_battery_device=False → 台式机无电池 → 跳过
        has_wifi = self.extra.get("has_wifi_device", False)
        has_bat = self.extra.get("has_battery_device", False)
        wifi_pct = self.extra.get("wifi_pct", 0) or 0
        bat_pct = self.extra.get("battery_pct", 0) or 0
        on_c = C(th["side_on"])
        off_c = C(th["side_off"])

        right_rows = []
        if has_wifi:
            right_rows.append(("wifi", wifi_pct))
        if has_bat:
            right_rows.append(("bat", bat_pct))

        y_cur = 23
        for kind, val in right_rows:
            if kind == "wifi":
                # WiFi 小图标等级
                lv = 0 if val is None else (
                    3 if val >= 70 else 2 if val >= 40 else 1)
                wgx, wgy = 581, y_cur + 4
                p.setPen(Qt.NoPen)
                p.setBrush(on_c if lv >= 1 else off_c)
                p.drawEllipse(QPointF(wgx, wgy), 1.5, 1.5)
                for i, rr in enumerate((4.0, 7.5)):
                    p.setPen(QPen(on_c if lv >= i + 2 else off_c, 1.6,
                                  Qt.SolidLine, Qt.RoundCap))
                    p.setBrush(Qt.NoBrush)
                    p.drawArc(arc_rect(wgx, wgy, rr), 50 * 16, 80 * 16)
                self._seg_bar(p, 474, y_cur, 100, 7, val / 100.0, on_c)
                p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
                p.setPen(C(th["text_main"]))
                p.drawText(QRectF(411, y_cur - 8, 56, 16),
                           Qt.AlignRight | Qt.AlignVCenter, f"{val}%")
            else:  # battery
                bat_col = self._bat_color(val)
                bstate = self.extra.get("battery_state")
                self._bat_seg(p, 514, y_cur, 60, 7, val, bat_col, bstate)
                bgx, bgy, bgw, bgh = 578, y_cur - 4.5, 18, 9
                p.setPen(QPen(C(th["stroke"]), 1.1))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(QRectF(bgx, bgy, bgw, bgh), 2.5, 2.5)
                p.setPen(Qt.NoPen)
                p.setBrush(C(th["stroke"]))
                p.drawRoundedRect(QRectF(bgx + bgw + 1, bgy + 2.5, 2.5, 4), 1, 1)
                fw = (bgw - 3) * max(0.0, min(1.0, val / 100.0))
                if fw > 0.5:
                    p.setBrush(bat_col)
                    p.drawRoundedRect(QRectF(bgx + 1.5, bgy + 1.5, fw, bgh - 3),
                                      1.5, 1.5)
                if bstate in ("charging", "full"):
                    self._draw_plug(p, bgx + bgw + 12, bgy + bgh / 2)
                p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
                p.setPen(C(th["text_main"]))
                p.drawText(QRectF(452, y_cur - 8, 55, 16),
                           Qt.AlignRight | Qt.AlignVCenter, f"{val}%")
            y_cur += 25

    def _draw_side_widgets_v(self, p):
        """竖版：顶部两行 WiFi/电量，底部两行 C:/D: 磁盘速率"""
        th = self._th
        disk_grad = self._disk_grad()
        on_c = C(th["side_on"])
        off_c = C(th["side_off"])

        # --- 顶部 WiFi / 电量行，动态跳过无设备 ---
        has_wifi = self.extra.get("has_wifi_device", False)
        has_bat = self.extra.get("has_battery_device", False)
        wifi_pct = self.extra.get("wifi_pct", 0) or 0
        bat_pct = self.extra.get("battery_pct", 0) or 0

        top_rows = []
        if has_wifi:
            top_rows.append(("wifi", wifi_pct))
        if has_bat:
            top_rows.append(("bat", bat_pct))

        y_cur = 16
        for kind, val in top_rows:
            if kind == "wifi":
                lv = 0 if val is None else (
                    3 if val >= 70 else 2 if val >= 40 else 1)
                wgx, wgy = 174, y_cur + 4
                p.setPen(Qt.NoPen)
                p.setBrush(on_c if lv >= 1 else off_c)
                p.drawEllipse(QPointF(wgx, wgy), 1.5, 1.5)
                for i, rr in enumerate((4.0, 7.5)):
                    p.setPen(QPen(on_c if lv >= i + 2 else off_c, 1.6,
                                  Qt.SolidLine, Qt.RoundCap))
                    p.setBrush(Qt.NoBrush)
                    p.drawArc(arc_rect(wgx, wgy, rr), 50 * 16, 80 * 16)
                self._seg_bar(p, 62, y_cur, 96, 7, val / 100.0, on_c)
                p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
                p.setPen(C(th["text_main"]))
                p.drawText(QRectF(8, y_cur - 8, 48, 16),
                           Qt.AlignRight | Qt.AlignVCenter, f"{val}%")
            else:  # battery
                bat_col = self._bat_color(val)
                bstate = self.extra.get("battery_state")
                self._bat_seg(p, 62, y_cur, 60, 7, val, bat_col, bstate)
                bgx, bgy, bgw, bgh = 128, y_cur - 4.5, 18, 9
                p.setPen(QPen(C(th["stroke"]), 1.1))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(QRectF(bgx, bgy, bgw, bgh), 2.5, 2.5)
                p.setPen(Qt.NoPen)
                p.setBrush(C(th["stroke"]))
                p.drawRoundedRect(QRectF(bgx + bgw + 1, bgy + 2.5, 2.5, 4), 1, 1)
                fw = (bgw - 3) * max(0.0, min(1.0, val / 100.0))
                if fw > 0.5:
                    p.setBrush(bat_col)
                    p.drawRoundedRect(QRectF(bgx + 1.5, bgy + 1.5, fw, bgh - 3),
                                      1.5, 1.5)
                if bstate in ("charging", "full"):
                    self._draw_plug(p, bgx + bgw + 12, bgy + bgh / 2)
                p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
                p.setPen(C(th["text_main"]))
                p.drawText(QRectF(8, y_cur - 8, 48, 16),
                           Qt.AlignRight | Qt.AlignVCenter, f"{val}%")
            y_cur += 22

        # --- 磁盘行 y=618 / 640（仪表最下方） ---
        rows = [("C:", self.extra.get("disk_c_rate"), 96),
                ("D:", self.extra.get("disk_d_rate"), 96)]
        y = 618
        for label, val, bw in rows:
            if val is None and label == "D:":
                continue  # 无 D 盘跳过
            p.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
            p.setPen(C(th["text_sub"]))
            p.drawText(QRectF(10, y - 8, 18, 16),
                       Qt.AlignLeft | Qt.AlignVCenter, label)
            ratio = None
            if val is not None:
                ratio = val / self._disk_peak[label[0]]
            self._mini_bar(p, 30, y, bw, 7, ratio, grad=disk_grad)
            p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            p.setPen(C(th["text_main"]))
            p.drawText(QRectF(30 + bw + 5, y - 8, 62, 16),
                       Qt.AlignLeft | Qt.AlignVCenter, fmt_rate(val))
            y += 22

    def _draw_dial_face(self, p, cx, cy, r):
        """表盘底：玻璃盘 + 同心圆蚀刻纹 + 浮雕立体 + 外圈边"""
        th = self._th
        p.setPen(Qt.NoPen)
        p.setBrush(C(th["glass"]))
        p.drawEllipse(QPointF(cx, cy), r, r)

        tex = th.get("texture")
        if tex is not None:
            p.setBrush(Qt.NoBrush)
            tc = QColor(*tex)
            rr = r * 0.24
            while rr < r - 5:
                p.setPen(QPen(tc, 1))
                p.drawEllipse(QPointF(cx, cy), rr, rr)
                rr += 3.5

        # 浮雕立体感：上缘内阴影 + 底缘高光（顶光假设）
        sh = th.get("shadow_arc")
        if sh is not None:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(C(sh), 3, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(arc_rect(cx, cy, r - 2), 30 * 16, 120 * 16)
            p.setPen(QPen(C(th["hi_arc"]), 2, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(arc_rect(cx, cy, r - 2), 210 * 16, 120 * 16)

        p.setPen(QPen(C(th["ring_edge"]), 1))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(cx, cy), r - 1, r - 1)

    def _draw_arc_value(self, p, cx, cy, arc_r, a0_deg, span_deg, ratio,
                        pen_w, ca, cb):
        """轨道暗弧 + 前景分段渐变弧（含投影与发光层）"""
        th = self._th
        start_q = int(a0_deg * 16)
        span_q = int(span_deg * 16)
        p.setPen(QPen(C(th["track_arc"]), pen_w, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(arc_rect(cx, cy, arc_r), start_q, span_q)
        if ratio <= 0.003:
            return
        segs = 40
        span_total = span_deg * ratio
        # 投影层（主弧下移 2px 暗弧，凸起立体感）
        arc_sh = th.get("arc_shadow")
        if arc_sh is not None:
            p.setPen(QPen(C(arc_sh), pen_w, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(QRectF(cx - arc_r, cy - arc_r + 2, arc_r * 2,
                             arc_r * 2), start_q, int(16 * span_total))
        # 发光层
        glow_pen = QPen(QColor(0, 0, 0, 0), pen_w + 5, Qt.SolidLine,
                        Qt.RoundCap)
        for i in range(segs):
            t0 = i / segs
            t1 = (i + 1) / segs
            col = lerp_color(ca, cb, t0)
            col.setAlpha(46)
            glow_pen.setColor(col)
            p.setPen(glow_pen)
            aq0 = start_q + int(16 * span_total * t0)
            aq1 = int(16 * span_total * (t1 - t0))
            if aq1 == 0:
                aq1 = 1 if span_total > 0 else -1
            p.drawArc(arc_rect(cx, cy, arc_r), aq0, aq1)
        # 主弧
        main_pen = QPen(QColor(0, 0, 0), pen_w, Qt.SolidLine, Qt.RoundCap)
        for i in range(segs):
            t0 = i / segs
            t1 = (i + 1) / segs
            main_pen.setColor(lerp_color(ca, cb, t0))
            p.setPen(main_pen)
            aq0 = start_q + int(16 * span_total * t0)
            aq1 = int(16 * span_total * (t1 - t0))
            if aq1 == 0:
                aq1 = 1 if span_total > 0 else -1
            p.drawArc(arc_rect(cx, cy, arc_r), aq0, aq1)

    def _draw_gauge(self, p, key, cx, cy, r, vmin, vmax, ca, cb, label, unit,
                    a0_deg, span_deg, ratio, raw):
        th = self._th
        if self._needle.get(key):
            # 中央大表指针模式下读数窗上移，避开下方内存血槽
            win_cy = cy + r * 0.30 if key == "cpu_load" else None
            self._draw_needle_gauge(p, key, cx, cy, r, vmin, vmax, ca, cb,
                                    label, unit, raw, win_cy=win_cy)
            return
        arc_r = r - 8
        pen_w = max(5.0, r * 0.11)

        self._draw_dial_face(p, cx, cy, r)

        # 刻度点（沿扇区均匀分布）
        n = 12
        for i in range(n + 1):
            a_deg = a0_deg + span_deg * i / n
            a = math.radians(a_deg)
            r_out = r - 2
            r_in = r - (7 if i % 3 == 0 else 5)
            p.setPen(QPen(C(th["tick_hi"] if i % 3 == 0 else th["tick_lo"]),
                          1.4 if i % 3 == 0 else 1))
            p.drawLine(QPointF(cx + r_in * math.cos(a), cy - r_in * math.sin(a)),
                       QPointF(cx + r_out * math.cos(a), cy - r_out * math.sin(a)))

        # 轨道 + 前景渐变弧
        self._draw_arc_value(p, cx, cy, arc_r, a0_deg, span_deg, ratio,
                             pen_w, ca, cb)

        # 尖端亮点
        if ratio > 0.003:
            tip_deg = a0_deg + span_deg * ratio
            a = math.radians(tip_deg)
            tx, ty = cx + arc_r * math.cos(a), cy - arc_r * math.sin(a)
            tip_col = lerp_color(ca, cb, ratio)
            p.setPen(Qt.NoPen)
            p.setBrush(tip_col)
            p.drawEllipse(QPointF(tx, ty), pen_w * 0.55, pen_w * 0.55)
            halo = QColor(tip_col)
            halo.setAlpha(70)
            p.setBrush(halo)
            p.drawEllipse(QPointF(tx, ty), pen_w * 0.95, pen_w * 0.95)

        # 中心读数（中央大表数字区单独画）
        if key != "cpu_load":
            if unit == "°C":
                vtxt = "--" if raw is None else f"{raw:.0f}"
                vcol = temp_color(raw, th)
            else:
                vtxt = "--" if raw is None else f"{raw:.0f}"
                vcol = C(th["text_num"])
            fs = max(11, int(r * 0.34))
            p.setFont(QFont("Segoe UI", fs, QFont.Weight.Bold))
            p.setPen(vcol)
            # 墨迹包围盒（tightBoundingRect）中心对齐：排除 bearing 空隙
            # 与缩放 hinting 造成的视觉偏移
            fm = p.fontMetrics()
            tbr = fm.tightBoundingRect(vtxt)
            num_cy = cy + r * 0.055      # 数字墨迹中心目标点
            p.drawText(QPointF(cx - (tbr.left() + tbr.right()) / 2,
                               num_cy - (tbr.top() + tbr.bottom()) / 2),
                       vtxt)
            p.setFont(QFont("Microsoft YaHei", max(7, int(r * 0.12)),
                            QFont.Weight.Bold))
            p.setPen(C(th["text_sub"]))
            lab = f"{label} {unit}"
            fm2 = p.fontMetrics()
            tbr2 = fm2.tightBoundingRect(lab)
            lab_cy = cy + r * 0.47
            p.drawText(QPointF(cx - (tbr2.left() + tbr2.right()) / 2,
                               lab_cy - (tbr2.top() + tbr2.bottom()) / 2),
                       lab)

    # --- 指针样式（模拟摆动指针） ------------------------------------------

    # 量程刻度：225°(左下) → -45°(右下)，顺时针扫过 270°（经典模拟表）
    NEEDLE_A0 = 225.0
    NEEDLE_SPAN = -270.0

    def _draw_needle(self, p, cx, cy, tip_r, ang_deg, color):
        """从轴心画一根指针（尾配重 + 锥形针身）"""
        ang = math.radians(ang_deg)
        ux, uy = math.cos(ang), -math.sin(ang)
        px, py = -uy, ux
        w = max(1.3, tip_r * 0.07)
        tail_r = tip_r * 0.20
        tipx, tipy = cx + ux * tip_r, cy + uy * tip_r
        bx, by = cx - ux * tail_r, cy - uy * tail_r
        path = QPainterPath()
        path.moveTo(bx + px * w * 0.55, by + py * w * 0.55)
        path.lineTo(tipx, tipy)
        path.lineTo(bx - px * w * 0.55, by - py * w * 0.55)
        path.closeSubpath()
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawPath(path)

    def _draw_readout(self, p, cx, cy, r, txt, col, sub=None, sub_col=None,
                      win_cy=None, font_k=0.26):
        """指针表底部读数窗（真实仪表的数字窗）"""
        th = self._th
        fs = max(10, int(r * font_k))
        p.setFont(QFont("Segoe UI", fs, QFont.Weight.Bold))
        fm = p.fontMetrics()
        tbr = fm.tightBoundingRect(txt)
        win_w = max(tbr.width() + 12, r * 0.40)
        win_h = fs * 1.5
        wy = cy + r * 0.52 if win_cy is None else win_cy
        p.setPen(Qt.NoPen)
        p.setBrush(C(th.get("dial_win", (0, 0, 0, 150))))
        p.drawRoundedRect(QRectF(cx - win_w / 2, wy - win_h / 2,
                                  win_w, win_h), 3, 3)
        p.setPen(col)
        p.drawText(QPointF(cx - (tbr.left() + tbr.right()) / 2,
                           wy - (tbr.top() + tbr.bottom()) / 2), txt)
        if sub:
            fs2 = max(7, int(r * 0.13))
            p.setFont(QFont("Segoe UI", fs2, QFont.Weight.Bold))
            fm2 = p.fontMetrics()
            tbr2 = fm2.tightBoundingRect(sub)
            p.setPen(sub_col or C(th["text_sub"]))
            sy = wy + win_h / 2 + fs2 * 1.45
            p.drawText(QPointF(cx - (tbr2.left() + tbr2.right()) / 2,
                               sy - (tbr2.top() + tbr2.bottom()) / 2), sub)

    def _draw_dial_label(self, p, cx, cy, r, lab, ly_k=0.60):
        """指针表顶部表名（带底色衬托，指针划过仍可读）"""
        th = self._th
        p.setFont(QFont("Microsoft YaHei", max(7, int(r * 0.13)),
                        QFont.Weight.Bold))
        fm = p.fontMetrics()
        tbr = fm.tightBoundingRect(lab)
        ly = cy - r * ly_k   # 摆针模式用较小系数，避免文字贴刻度过高
        p.setPen(Qt.NoPen)
        p.setBrush(C(th.get("dial_win", (0, 0, 0, 150))))
        p.drawRoundedRect(QRectF(cx - tbr.width() / 2 - 3,
                                  ly - tbr.height() / 2 - 1,
                                  tbr.width() + 6, tbr.height() + 2), 2, 2)
        p.setPen(C(th["text_sub"]))
        p.drawText(QPointF(cx - (tbr.left() + tbr.right()) / 2,
                           ly - (tbr.top() + tbr.bottom()) / 2), lab)

    def _draw_needle_gauge(self, p, key, cx, cy, r, vmin, vmax, ca, cb,
                           label, unit, raw, raw2=None, ca2=None, win_cy=None,
                           is_rate=False):
        """模拟摆动指针表：量程色带 + 刻度 + 指针 + 底部数字窗

        is_rate=True 时读数窗用 rate_parts 格式化（网络速率 MB/s 需小数），
        否则走 .0f 整数格式化（温度/占用率）。"""
        th = self._th
        self._draw_dial_face(p, cx, cy, r)
        ratio = 0.0 if raw is None else max(
            0.0, min(1.0, (raw - vmin) / (vmax - vmin)))
        a0, span = self.NEEDLE_A0, self.NEEDLE_SPAN

        # 量程色带（低位→高位渐变）
        track_r = r * 0.80
        segs = 36
        pen_w = max(3.0, r * 0.075)
        for i in range(segs):
            t0 = i / segs
            col = lerp_color(ca, cb, t0)
            col.setAlpha(95)
            p.setPen(QPen(col, pen_w, Qt.SolidLine, Qt.RoundCap))
            q0 = int((a0 + span * t0) * 16)
            q1 = int((span / segs) * 16) or -1
            p.drawArc(arc_rect(cx, cy, track_r), q0, q1)

        # 刻度线
        tick_r = r - 4
        n = 13
        for i in range(n):
            a_deg = a0 + span * i / (n - 1)
            a = math.radians(a_deg)
            major = (i % 3 == 0)
            r_in = tick_r - (9 if major else 5)
            p.setPen(QPen(C(th["tick_hi"] if major else th["tick_lo"]),
                          1.6 if major else 1))
            p.drawLine(QPointF(cx + r_in * math.cos(a),
                               cy - r_in * math.sin(a)),
                       QPointF(cx + tick_r * math.cos(a),
                               cy - tick_r * math.sin(a)))

        # 指针（主针 + 可选副针）
        self._draw_needle(p, cx, cy, r - 14, a0 + span * ratio,
                          lerp_color(ca, cb, ratio))
        if raw2 is not None:
            ratio2 = max(0.0, min(1.0, (raw2 - vmin) / (vmax - vmin)))
            self._draw_needle(p, cx, cy, r * 0.52, a0 + span * ratio2,
                              ca2 or cb)

        # 轴心
        hub_r = max(2.5, r * 0.075)
        p.setPen(Qt.NoPen)
        p.setBrush(C(th.get("needle_hub", th["stroke"])))
        p.drawEllipse(QPointF(cx, cy), hub_r, hub_r)

        # 表名 + 读数窗
        self._draw_dial_label(p, cx, cy, r, f"{label} {unit}", ly_k=0.38)
        if is_rate:
            vtxt = "--" if raw is None else rate_parts(raw)[0]
            vcol = C(th["text_num"])
        elif unit == "°C":
            vtxt = "--" if raw is None else f"{raw:.0f}"
            vcol = temp_color(raw, th)
        else:
            vtxt = "--" if raw is None else f"{raw:.0f}"
            vcol = C(th["text_num"])
        sub = None
        sub_col = None
        if raw2 is not None:
            if is_rate:
                up_n, up_u = rate_parts(raw2)
                sub = f"↑{up_n}{up_u}"
            else:
                sub = f"↑{raw2:.0f}"
            sub_col = ca2 or C(th["text_sub"])
        self._draw_readout(p, cx, cy, r, vtxt, vcol, sub, sub_col,
                           win_cy=win_cy)

    # --- 网络速度表（第 4 表切换） ------------------------------------------

    def _draw_net_gauge(self, p, cx, cy, r, a0, span, ca, cb):
        """网络速度表：内环=下行速率，外环=上行速率"""
        down = self._net_cur["down"]
        up = self._net_cur["up"]
        peak_d = max(self._net_peak["down"], 0.5)
        peak_u = max(self._net_peak["up"], 0.5)

        # 指针样式：第 4 表复用 "npu_load" key，这里用 _net_mode 确认
        if self._needle.get("npu_load") and self._net_mode:
            # 指针式：长针=下行，短针=上行，读数窗用 rate_parts 格式化
            self._draw_needle_gauge(p, "npu_load", cx, cy, r, 0,
                                    max(peak_d, peak_u), ca, cb,
                                    "网络", "↓↑", down, raw2=up, ca2=cb,
                                    is_rate=True)
            return

        self._draw_dial_face(p, cx, cy, r)
        pen_w = max(4.0, r * 0.085)
        inner_r = r - 20      # 内环：下行
        outer_r = r - 6       # 外环：上行
        for ring_r, val, peak, col_a, col_b in (
                (inner_r, down, peak_d, ca, ca),
                (outer_r, up, peak_u, cb, cb)):
            ratio = 0.0 if val is None else max(
                0.0, min(1.0, val / peak))
            self._draw_arc_value(p, cx, cy, ring_r, a0, span, ratio,
                                 pen_w, col_a, col_b)

        # 中心读数：下行大数字 + 上行小字
        th = self._th
        d_n, d_u = rate_parts(down)
        u_n, u_u = rate_parts(up)
        fs = max(11, int(r * 0.30))
        p.setFont(QFont("Segoe UI", fs, QFont.Weight.Bold))
        fm = p.fontMetrics()
        tbr = fm.tightBoundingRect(d_n)
        ny = cy - r * 0.08
        p.setPen(C(th["text_num"]))
        p.drawText(QPointF(cx - (tbr.left() + tbr.right()) / 2,
                           ny - (tbr.top() + tbr.bottom()) / 2), d_n)
        # 单位紧跟数字
        p.setFont(QFont("Segoe UI", max(7, int(r * 0.13)),
                        QFont.Weight.Bold))
        p.setPen(C(th["text_pct"]))
        p.drawText(QPointF(cx + tbr.width() / 2 + 3, ny), d_u)
        # 上行（居中于下行数字下方）
        up_txt = f"↑{u_n}{u_u}"
        p.setFont(QFont("Segoe UI", max(7, int(r * 0.14)),
                        QFont.Weight.Bold))
        fm_u = p.fontMetrics()
        tbr_u = fm_u.tightBoundingRect(up_txt)
        uy = cy + r * 0.32
        p.setPen(cb)
        p.drawText(QPointF(cx - (tbr_u.left() + tbr_u.right()) / 2,
                           uy - (tbr_u.top() + tbr_u.bottom()) / 2), up_txt)
        # 表名
        self._draw_dial_label(p, cx, cy, r, "网络 ↓↑")

    def _draw_center_digits(self, p, cx, cy, r):
        """中央大表：CPU 占用率小字 + 大数字（右下小 %） + 内存血槽"""
        th = self._th
        needle_mode = bool(self._needle.get("cpu_load"))
        load = self._cur["cpu_load"]
        load_txt = "--" if load is None else f"{load:.0f}"

        if not needle_mode:
            num_rect = QRectF(cx - 80, cy - r * 0.30, 160, 48)

            # "CPU 占用率" 小字（大数字上方，墨迹中心对齐）
            lab_font = QFont("Microsoft YaHei", max(8, int(r * 0.135)),
                             QFont.Weight.Bold)
            p.setFont(lab_font)
            p.setPen(C(th["text_sub"]))
            fm_l = p.fontMetrics()
            tl = fm_l.tightBoundingRect("CPU 占用率")
            p.drawText(QPointF(
                num_rect.center().x() - (tl.left() + tl.right()) / 2,
                num_rect.top() - 7 - (tl.top() + tl.bottom()) / 2),
                "CPU 占用率")

            # 大数字：墨迹包围盒（tightBoundingRect）中心对齐，
            # 排除 bearing 空隙与缩放 hinting 造成的视觉偏移
            num_font = QFont("Segoe UI", 34, QFont.Weight.Bold)
            p.setFont(num_font)
            p.setPen(C(th["text_main"]))
            fm = p.fontMetrics()
            tbr = fm.tightBoundingRect(load_txt)
            base_x = num_rect.center().x() - (tbr.left() + tbr.right()) / 2
            base_y = num_rect.center().y() - (tbr.top() + tbr.bottom()) / 2
            p.drawText(QPointF(base_x, base_y), load_txt)
            # 小 % 与大数字同基线，紧跟墨迹右缘
            pct_font = QFont("Segoe UI", 11, QFont.Weight.Bold)
            p.setFont(pct_font)
            p.setPen(C(th["text_pct"]))
            p.drawText(QPointF(base_x + fm.horizontalAdvance(load_txt) + 3,
                               base_y), "%")

        # 内存血槽（指针模式下移，避开指针表读数窗）
        mem_gb = self.extra["mem_used_gb"]
        mem_pct = self.extra.get("mem_load")
        bar_w, bar_h = r * 0.75, 9
        bx = cx - bar_w / 2
        by = cy + (r * 0.74 if needle_mode else r * 0.66)
        # 数字行：血槽上方
        mem_txt = ("--" if mem_gb is None else f"{mem_gb:.1f}GB") \
            + ("  " if mem_pct is not None and mem_gb is not None else "") \
            + ("" if mem_pct is None else f"{mem_pct:.0f}%")
        p.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        p.setPen(C(th["text_mem"]))
        p.drawText(QRectF(bx - 15, by - 14, bar_w + 30, 12),
                   Qt.AlignCenter, mem_txt)
        # 槽底
        p.setPen(QPen(C(th["track_pen"]), 1))
        p.setBrush(C(th["track_fill"]))
        p.drawRoundedRect(QRectF(bx, by, bar_w, bar_h), bar_h / 2,
                          bar_h / 2)
        # 填充
        if mem_pct is not None:
            ratio = max(0.0, min(1.0, mem_pct / 100.0))
            fw = bar_w * ratio
            if fw > 1:
                fg = QLinearGradient(bx, 0, bx + bar_w, 0)
                for t, c in self._th["disk_grad"]:
                    fg.setColorAt(t, C(c))
                p.setPen(Qt.NoPen)
                p.setBrush(QBrush(fg))
                p.drawRoundedRect(QRectF(bx, by, fw, bar_h), bar_h / 2,
                                  bar_h / 2)


# ---------------------------------------------------------------------------
# 数据工作线程（纯 Python 线程 + 队列，规避 CLR 与 QThread 冲突）
# ---------------------------------------------------------------------------

class SensorWorker:
    def __init__(self):
        import queue
        import threading
        self.queue = queue.Queue(maxsize=2)
        self._running = True
        self._reader = None
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def start(self):
        self._thread.start()

    def _loop(self):
        self._reader = create_reader()
        while self._running:
            try:
                d = self._reader.read()
                if self.queue.full():
                    try:
                        self.queue.get_nowait()
                    except Exception:
                        pass
                self.queue.put(d)
            except Exception as e:
                print(f"[SensorWorker] read error: {e}")
            import time
            t0 = time.time()
            while self._running and time.time() - t0 < 1.0:
                time.sleep(0.1)

    def poll(self):
        try:
            return self.queue.get_nowait()
        except Exception:
            return None

    def stop(self):
        self._running = False
        self._thread.join(timeout=2)
        if self._reader:
            self._reader.close()


# ---------------------------------------------------------------------------
# 设置月薪对话框（自绘无边框置顶）
# 系统 QInputDialog 在本应用（无边框置顶 Tool 主窗）下实测不渲染（用户不可见），
# 故采用与主窗口相同的窗口方案自绘。
# ---------------------------------------------------------------------------

class SalaryDialog(QDialog):
    def __init__(self, parent, salary, th):
        super().__init__(parent,
                         Qt.Dialog | Qt.FramelessWindowHint
                         | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setModal(True)
        self.setFixedSize(280, 138)
        self._th = th

        lab = QLabel("月薪（元/月）：")
        lab.setStyleSheet("color: rgba(255,255,255,205); font-size: 13px;")
        self.edit = QLineEdit(str(int(salary)))
        self.edit.setValidator(QIntValidator(100, 10000000, self))
        self.edit.setStyleSheet(
            "color: #ffca3a; background: rgba(255,255,255,14);"
            " border: 1px solid rgba(255,255,255,60); border-radius: 6px;"
            " padding: 6px 8px; font-size: 15px; font-weight: bold;"
            " selection-background-color: rgba(255,202,58,60);")
        self.edit.selectAll()

        btn_style = (
            "QPushButton { color: rgba(255,255,255,220);"
            " background: rgba(255,255,255,18); border: none;"
            " border-radius: 6px; padding: 7px 0; font-size: 13px; }"
            "QPushButton:hover { background: rgba(255,255,255,32); }"
            "QPushButton:pressed { background: rgba(255,255,255,46); }")
        btn_ok = QPushButton("确定")
        btn_ok.setStyleSheet(btn_style)
        btn_ok.setDefault(True)
        btn_cancel = QPushButton("取消")
        btn_cancel.setStyleSheet(btn_style)
        btn_ok.clicked.connect(self.accept)
        btn_cancel.clicked.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(8)
        lay.addWidget(lab)
        lay.addWidget(self.edit)
        brow = QHBoxLayout()
        brow.setSpacing(8)
        brow.addWidget(btn_ok, 1)
        brow.addWidget(btn_cancel, 1)
        lay.addLayout(brow)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        grad = QLinearGradient(r.topLeft(), r.bottomRight())
        g0, g1 = self._th["win_grad"]
        grad.setColorAt(0, C(g0))
        grad.setColorAt(1, C(g1))
        p.setBrush(QBrush(grad))
        p.setPen(QPen(C(self._th["win_border"]), 1))
        p.drawRoundedRect(r, 12, 12)

    def value(self):
        try:
            return float(self.edit.text())
        except (TypeError, ValueError):
            return None


# 主窗口
# ---------------------------------------------------------------------------

class DashWindow(QWidget):
    def __init__(self, cfg):
        super().__init__()
        self._cfg = cfg
        self._drag_pos = None
        self._press_pos = None
        self._dragging = False
        self._last_temp = None
        self._first_hide = True
        self._menu = None
        # 3D 翻转状态（动画实例在 cluster 创建后初始化，见下）
        self._flip_state = "cluster"
        self._flip_target = None
        self._flip_mid_fired = False
        self._flip_anim = None
        self._scale = float(cfg.get("scale", 1.0))
        self._layout_key = cfg.get("layout", "h")
        self._theme_key = cfg.get("theme", "dark")
        self._th = THEMES[self._theme_key]
        self._needle = dict(cfg.get("needle") or {})
        self._net_mode = bool(cfg.get("net_mode", False))
        self._moyu = bool(cfg.get("moyu", False))
        self._salary = float(cfg.get("salary", 10000.0))
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)

        self.cluster = ClusterWidget(self, self._layout_key,
                                     self._theme_key, self._scale,
                                     self._needle, self._net_mode)
        self.cluster.set_moyu(self._moyu, self._salary)

        # 动画：cluster 已创建，现在绑定
        self._flip_anim = QPropertyAnimation(self.cluster, b"flip_progress", self)
        self._flip_anim.setDuration(450)
        self._flip_anim.setEasingCurve(QEasingCurve.InOutCubic)
        self._flip_anim.setStartValue(0.0)
        self._flip_anim.setEndValue(1.0)
        self._flip_anim.valueChanged.connect(self._on_flip_progress)
        self._flip_anim.finished.connect(self._on_flip_finished)

        from PySide6.QtWidgets import QPushButton
        self.btn_close = QPushButton("×", self)
        self.btn_close.clicked.connect(self.hide_to_tray)

        self._apply_layout()

        self.tray = QSystemTrayIcon(self)
        self.tray.setIcon(make_temp_icon(None, self._th))
        self.tray.setToolTip("Win11 Dash")
        tray_menu = QMenu(self)
        act_show = QAction("显示 / 隐藏", self)
        act_show.triggered.connect(self._toggle_visible)
        tray_menu.addAction(act_show)
        act_auto = QAction("开机自启", self)
        act_auto.setCheckable(True)
        act_auto.setChecked(is_autostart())
        act_auto.triggered.connect(
            lambda checked: set_autostart(checked))
        tray_menu.addAction(act_auto)
        tray_menu.addSeparator()
        act_quit = QAction("退出", self)
        act_quit.triggered.connect(self._quit)
        tray_menu.addAction(act_quit)
        self.tray.setContextMenu(tray_menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

        if not cfg.get("topmost", True):
            self._set_topmost(False)
        op = float(cfg.get("opacity", 1.0))
        if op < 1.0:
            self.setWindowOpacity(op)

        self.worker = SensorWorker()
        self.worker.start()
        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self._poll_data)
        self._poll_timer.start(300)

        # Ctrl+滚轮连续缩放时延迟保存，避免高频写盘
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self._save_cfg)

    # --- 布局 / 主题 / 缩放 -------------------------------------------------

    def _apply_layout(self, keep_center=False):
        L = LAYOUTS[self._layout_key]
        bw, bh = L["w"], L["h"]
        s = self._scale
        old_center = self.frameGeometry().center() if keep_center else None
        self.setFixedSize(round(bw * s), round(bh * s))
        self.cluster.setGeometry(0, 0, self.width(), self.height())
        self.cluster.set_appearance(self._layout_key, self._theme_key, s)
        # 关闭按钮随缩放
        bs = max(16, round(24 * s))
        self.btn_close.setFixedSize(bs, bs)
        self.btn_close.move(self.width() - bs - 6, round(6 * s))
        self.btn_close.setStyleSheet(
            f"QPushButton {{ color: rgba(255,255,255,120); background: transparent;"
            f" border: none; font-size: {round(18 * s)}px; font-weight: bold; }}"
            f"QPushButton:hover {{ color: #ff2d55; }}")
        self.update()
        if old_center is not None:
            self.move(old_center.x() - self.width() // 2,
                      old_center.y() - self.height() // 2)

    def set_scale(self, s, from_menu=False):
        s = max(SCALE_MIN, min(SCALE_MAX, s))
        if abs(s - self._scale) < 0.001:
            return
        self._scale = s
        self._apply_layout(keep_center=not from_menu)
        self._save_timer.start(600)

    def set_theme(self, key):
        if key == self._theme_key:
            return
        self._theme_key = key
        self._th = THEMES[key]
        self.cluster.set_appearance(self._layout_key, key, self._scale)
        self.tray.setIcon(make_temp_icon(self._last_temp, self._th))
        self.update()
        self._save_cfg()

    def set_layout(self, key):
        if key == self._layout_key:
            return
        self._store_pos(self._layout_key)      # 记住旧布局的位置
        self._layout_key = key
        self._apply_layout()
        pos = self._cfg.get("pos_h" if key == "h" else "pos_v")
        if pos:
            self.move(*self._clamp_pos(pos[0], pos[1]))
        else:
            geo = QApplication.instance().primaryScreen().availableGeometry()
            self.move(geo.right() - self.width() - 20, geo.top() + 40)
        self._save_cfg()

    def _set_topmost(self, on):
        flags = self.windowFlags()
        flags = (flags | Qt.WindowStaysOnTopHint) if on \
            else (flags & ~Qt.WindowStaysOnTopHint)
        self.setWindowFlags(flags)
        self.show()

    def _store_pos(self, layout_key):
        g = self.frameGeometry().topLeft()
        self._cfg["pos_h" if layout_key == "h" else "pos_v"] = [g.x(), g.y()]

    def _clamp_pos(self, x, y):
        geo = QApplication.instance().primaryScreen().availableGeometry()
        x = max(geo.left(), min(int(x), geo.right() - self.width()))
        y = max(geo.top(), min(int(y), geo.bottom() - self.height()))
        return x, y

    def _save_cfg(self):
        self._store_pos(self._layout_key)
        self._cfg["scale"] = round(self._scale, 3)
        self._cfg["layout"] = self._layout_key
        self._cfg["theme"] = self._theme_key
        self._cfg["opacity"] = round(self.windowOpacity(), 2)
        self._cfg["topmost"] = bool(
            self.windowFlags() & Qt.WindowStaysOnTopHint)
        self._cfg["needle"] = dict(self._needle)
        self._cfg["net_mode"] = bool(self._net_mode)
        self._cfg["moyu"] = bool(self._moyu)
        self._cfg["salary"] = float(self._salary)
        save_config(self._cfg)

    # --- 数据更新 ----------------------------------------------------------

    def _poll_data(self):
        d = self.worker.poll()
        if d is not None:
            self._on_data(d)

    def _on_data(self, d: dict):
        self.cluster.set_value("cpu_load", d.get("cpu_load"))
        self.cluster.set_value("gpu_load", d.get("gpu_load"))
        self.cluster.set_value("npu_load", d.get("npu_load"))
        self.cluster.set_value("cpu_temp", d.get("cpu_temp"))
        self.cluster.set_value("npu_gpu_temp", d.get("gpu_temp"))
        self.cluster.set_net(d.get("net_down"), d.get("net_up"))
        self.cluster.set_extra(d.get("mem_used_gb"), d.get("mem_load"),
                               d.get("disk_c_rate"), d.get("disk_d_rate"),
                               d.get("wifi_pct"), d.get("battery_pct"),
                               d.get("battery_state"),
                               d.get("has_wifi_device", False),
                               d.get("has_battery_device", False))
        t = d.get("cpu_temp")
        if t is not None and (self._last_temp is None
                              or abs(t - self._last_temp) >= 0.5):
            self._last_temp = t
            self.tray.setIcon(make_temp_icon(t, self._th))
            tip = (f"CPU {d.get('cpu_load') or 0:.0f}% {t:.0f}°C | "
                   f"GPU {d.get('gpu_load') or 0:.0f}% | "
                   f"内存 {d.get('mem_load') or 0:.0f}%")
            if self._net_mode:
                tip += (f" | ↓{fmt_rate(d.get('net_down'))} "
                        f"↑{fmt_rate(d.get('net_up'))}")
            else:
                tip += f" | NPU {d.get('npu_load') or 0:.0f}%"
            self.tray.setToolTip(tip)

    # --- 交互 --------------------------------------------------------------

    # 点击 vs 拖拽阈值（物理像素）
    _DRAG_THRESHOLD = 5

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self._drag_pos = (ev.globalPosition().toPoint()
                              - self.frameGeometry().topLeft())
            self._press_pos = ev.position().toPoint()   # 窗口内物理坐标
            self._dragging = False

    def mouseMoveEvent(self, ev):
        if self._drag_pos is not None and ev.buttons() == Qt.LeftButton:
            if not self._dragging:
                # 尚未进入拖拽，判定是否越过阈值
                delta = ev.position().toPoint() - self._press_pos
                if delta.manhattanLength() < self._DRAG_THRESHOLD:
                    return   # 还在阈值内，视为点击候选，不移动
                self._dragging = True
            self.move(ev.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.RightButton:
            # 在「右键松开」时弹菜单，而不是按下时或等系统的 WM_CONTEXTMENU：
            #  - 松开时弹，松开事件已被本窗口消费，不会落到菜单上误触发菜单项
            #  - 不依赖 WM_CONTEXTMENU 的派发时机（本机会延迟近 2 秒才派发）
            #  - 配合 popup() 使用，避免 exec() 的嵌套事件循环把菜单当场关闭
            self._drag_pos = None
            self._dragging = False
            self._show_context_menu(ev.globalPosition().toPoint())
            return
        if ev.button() == Qt.LeftButton:
            was_click = (self._drag_pos is not None) and not self._dragging
            self._drag_pos = None
            self._dragging = False
            if was_click:
                self._handle_click(ev.position().toPoint())
            else:
                self._save_cfg()   # 拖拽结束记住位置

    def wheelEvent(self, ev):
        # 悬停时 Ctrl+滚轮 无级缩放
        if ev.modifiers() & Qt.ControlModifier:
            step = SCALE_STEP if ev.angleDelta().y() > 0 else -SCALE_STEP
            self.set_scale(self._scale + step)
            ev.accept()
        else:
            ev.ignore()

    # --- 3D 翻转切换 -------------------------------------------------------

    def _handle_click(self, pos):
        """左键原地松开（非拖拽）→ 触发翻转"""
        if self._flip_anim.state() == QAbstractAnimation.Running:
            return   # 动画播放中，忽略
        self.flip()

    def flip(self):
        """开始 3D 翻转：cluster ↔ moyu"""
        if self._flip_anim.state() == QAbstractAnimation.Running:
            return
        target = "moyu" if self._flip_state == "cluster" else "cluster"
        self._flip_target = target
        self._flip_mid_fired = False
        # 动画从 0 到 1（不管方向）
        self._flip_anim.setStartValue(0.0)
        self._flip_anim.setEndValue(1.0)
        self._flip_anim.start()

    def _on_flip_progress(self, v):
        """动画每一帧回调：中间点切换绘制内容"""
        if v >= 0.5 and not self._flip_mid_fired and self._flip_target is not None:
            self._flip_mid_fired = True
            self.cluster.set_flip_content(self._flip_target)

    def _on_flip_finished(self):
        """动画结束：稳定到新状态，progress 归零"""
        if self._flip_target is not None:
            self._flip_state = self._flip_target
            self._flip_target = None
        self._flip_mid_fired = False
        self.cluster.flip_progress = 0.0

    def _show_context_menu(self, pos):
        # 复用的旧菜单先回收（父对象为 self，否则子对象会一直堆积）
        if self._menu is not None:
            self._menu.deleteLater()
            self._menu = None
        menu = QMenu(self)
        self._menu = menu
        a_hide = menu.addAction("最小化到托盘")
        a_top = menu.addAction("置顶")
        a_top.setCheckable(True)
        a_top.setChecked(bool(self.windowFlags() & Qt.WindowStaysOnTopHint))

        m_layout = menu.addMenu("布局")
        for key in ("h", "v"):
            act = m_layout.addAction(LAYOUTS[key]["label"])
            act.setCheckable(True)
            act.setChecked(key == self._layout_key)
            act.triggered.connect(lambda chk, k=key: self.set_layout(k))

        m_theme = menu.addMenu("主题")
        for key, th in THEMES.items():
            act = m_theme.addAction(th["label"])
            act.setCheckable(True)
            act.setChecked(key == self._theme_key)
            act.triggered.connect(lambda chk, k=key: self.set_theme(k))

        m_scale = menu.addMenu("缩放")
        for pct in (75, 100, 125, 150, 200):
            act = m_scale.addAction(f"{pct}%")
            act.setCheckable(True)
            act.setChecked(abs(self._scale * 100 - pct) < 1)
            act.triggered.connect(lambda chk, s=pct / 100: self.set_scale(s, True))
        hint = m_scale.addAction("悬停时 Ctrl+滚轮 微调")
        hint.setEnabled(False)

        # 第 4 表：NPU 占用 / 网络速度
        m_g4 = menu.addMenu("第 4 表显示")
        for key, lab in (("npu", "NPU 占用"), ("net", "网络速度")):
            act = m_g4.addAction(lab)
            act.setCheckable(True)
            act.setChecked(self._net_mode == (key == "net"))
            act.triggered.connect(
                lambda chk, k=key: self._set_net_mode(k == "net"))

        # 表盘样式一键切换：弧形 / 模拟摆针
        a_needle = menu.addAction("模拟摆针样式")
        a_needle.setCheckable(True)
        a_needle.setChecked(bool(self._needle))
        a_needle.triggered.connect(lambda chk: self._set_needle_all(chk))

        # 摸鱼金额
        m_moyu = menu.addMenu("摸鱼金额")
        a_moyu = m_moyu.addAction("开启显示")
        a_moyu.setCheckable(True)
        a_moyu.setChecked(self._moyu)
        a_moyu.triggered.connect(lambda chk: self._set_moyu(chk))
        a_sal = m_moyu.addAction("设置月薪…")
        a_sal.triggered.connect(self._set_salary)

        menu.addSeparator()
        a_op50 = menu.addAction("透明度 50%")
        a_op80 = menu.addAction("透明度 80%")
        a_op100 = menu.addAction("透明度 100%")
        menu.addSeparator()
        a_auto = menu.addAction("开机自启")
        a_auto.setCheckable(True)
        a_auto.setChecked(is_autostart())
        menu.addSeparator()
        a_quit = menu.addAction("退出")

        a_hide.triggered.connect(self.hide_to_tray)
        a_top.triggered.connect(lambda checked: self._set_topmost(checked))
        a_op50.triggered.connect(lambda: self._set_opacity(0.5))
        a_op80.triggered.connect(lambda: self._set_opacity(0.8))
        a_op100.triggered.connect(lambda: self._set_opacity(1.0))
        a_auto.triggered.connect(lambda checked: set_autostart(checked))
        a_quit.triggered.connect(self._quit)

        # 必须用 popup() 而非 exec()：exec() 的嵌套事件循环会把随后到达的
        # WM_CONTEXTMENU 事件转交给菜单，菜单当场自关（打包后必现，菜单一闪就没）
        menu.popup(pos)

    def _set_opacity(self, v):
        self.setWindowOpacity(v)
        self._save_cfg()

    def _set_net_mode(self, on):
        """第 4 表切换为网络速度"""
        self._net_mode = bool(on)
        self.cluster.set_modes(self._needle, self._net_mode)
        self._save_cfg()

    def _set_needle_all(self, on):
        """一键切换全部仪表的弧形/摆针样式"""
        self._needle = {k: True for k in GAUGE_LABELS} if on else {}
        self.cluster.set_modes(self._needle, self._net_mode)
        self._save_cfg()

    def _set_moyu(self, on):
        """摸鱼金额显示开关（窗口高度随之增减）"""
        self._moyu = bool(on)
        self.cluster.set_moyu(self._moyu, self._salary)
        self._apply_layout(keep_center=True)
        self._save_cfg()

    def _set_salary(self):
        """设置月薪（元）。自绘置顶对话框，居中于主窗口。"""
        dlg = SalaryDialog(self, self._salary, self._th)
        c = self.frameGeometry().center()
        dlg.move(c.x() - dlg.width() // 2, c.y() - dlg.height() // 2)
        if dlg.exec():
            v = dlg.value()
            if v is not None:
                self._salary = max(100.0, min(10000000.0, v))
                self.cluster.set_moyu(self._moyu, self._salary)
                self._save_cfg()

    def _toggle_visible(self):
        self.setVisible(not self.isVisible())

    def _tray_activated(self, reason):
        if reason == QSystemTrayIcon.DoubleClick:
            self.setVisible(True)
            self.raise_()

    def hide_to_tray(self):
        self.hide()
        self._save_cfg()
        if self._first_hide:
            self._first_hide = False
            self.tray.showMessage(
                "Win11 Dash", "已最小化到系统托盘，双击托盘图标重新显示",
                QSystemTrayIcon.Information, 2500)

    def _quit(self):
        self._save_cfg()
        self.worker.stop()
        self.tray.hide()
        QApplication.instance().quit()

    # --- 背景 --------------------------------------------------------------

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(self._scale, self._scale)   # 与表盘同一逻辑坐标系
        th = self._th
        rect = QRectF(2, 2, LAYOUTS[self._layout_key]["w"] - 4,
                      LAYOUTS[self._layout_key]["h"] - 4)
        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        g0, g1 = th["win_grad"]
        grad.setColorAt(0, C(g0))
        grad.setColorAt(1, C(g1))
        p.setBrush(QBrush(grad))
        p.setPen(QPen(C(th["win_border"]), 1))
        p.drawRoundedRect(rect, 24, 24)
        p.end()

    def closeEvent(self, ev):
        ev.ignore()
        self.hide_to_tray()


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    cfg = load_config()
    w = DashWindow(cfg)
    geo = app.primaryScreen().availableGeometry()
    pos = cfg.get("pos_h" if w._layout_key == "h" else "pos_v")
    if pos:
        x, y = w._clamp_pos(pos[0], pos[1])
    else:
        x, y = geo.right() - w.width() - 20, geo.top() + 40
    w.move(x, y)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
