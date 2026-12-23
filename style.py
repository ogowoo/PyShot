# -*- coding: utf-8 -*-
"""现代化深色主题：全局 QSS + 自绘矢量工具图标。"""
from PySide6.QtCore import QPointF, Qt
from PySide6.QtCore import QRectF
from PySide6.QtGui import (QColor, QFont, QIcon, QPainter, QPainterPath,
                           QPalette, QPen, QPixmap)
from i18n import get_setting, set_setting

THEME_SETTING = "theme"
DEFAULT_THEME = "slate_dark"

THEMES = {
    "slate_dark": {
        "name": "极夜深灰",
        "dark": True,
        "accent": "#4c9aff",
        "accent_hover": "#66adff",
        "accent_active": "#2f7fe0",
        "accent_soft": "rgba(76, 154, 255, 0.18)",
        "danger": "#ff5c5c",
        "danger_soft": "rgba(255, 92, 92, 0.18)",
        "bg": "#13151a",
        "surface": "#1b1e25",
        "surface_2": "#242832",
        "border": "#2b303c",
        "border_strong": "#3b4252",
        "text": "#e8ebf0",
        "text_dim": "#9aa3b2",
        "icon_off": "#9aa3af",
        "menu_icon": "#cbd5e1",
        "disabled": "#5a606c",
    },
    "cloud_light": {
        "name": "晴空浅白",
        "dark": False,
        "accent": "#2563eb",
        "accent_hover": "#3b82f6",
        "accent_active": "#1d4ed8",
        "accent_soft": "rgba(37, 99, 235, 0.12)",
        "danger": "#dc2626",
        "danger_soft": "rgba(220, 38, 38, 0.12)",
        "bg": "#f1f4f8",
        "surface": "#ffffff",
        "surface_2": "#e9edf3",
        "border": "#dce1ea",
        "border_strong": "#c3cbd8",
        "text": "#181b20",
        "text_dim": "#5f6878",
        "icon_off": "#5b6474",
        "menu_icon": "#374151",
        "disabled": "#9ca3af",
    },
    "nord_frost": {
        "name": "北欧冷调",
        "dark": True,
        "accent": "#88c0d0",
        "accent_hover": "#9fd0de",
        "accent_active": "#68a8bc",
        "accent_soft": "rgba(136, 192, 208, 0.18)",
        "danger": "#bf616a",
        "danger_soft": "rgba(191, 97, 106, 0.20)",
        "bg": "#242933",
        "surface": "#2e3440",
        "surface_2": "#3b4252",
        "border": "#3f4758",
        "border_strong": "#4c566a",
        "text": "#eceff4",
        "text_dim": "#aab3c4",
        "icon_off": "#aeb7c8",
        "menu_icon": "#d8dee9",
        "disabled": "#667085",
    },
    "warm_paper": {
        "name": "暖纸米白",
        "dark": False,
        "accent": "#d97706",
        "accent_hover": "#f59e0b",
        "accent_active": "#b45309",
        "accent_soft": "rgba(217, 119, 6, 0.13)",
        "danger": "#dc2626",
        "danger_soft": "rgba(220, 38, 38, 0.12)",
        "bg": "#f3efe6",
        "surface": "#fbf9f4",
        "surface_2": "#ebe5d8",
        "border": "#dfd8c8",
        "border_strong": "#c7bea9",
        "text": "#292524",
        "text_dim": "#6b6257",
        "icon_off": "#6b6257",
        "menu_icon": "#44403c",
        "disabled": "#a8a29e",
    },
    "emerald_night": {
        "name": "翡冷翠夜",
        "dark": True,
        "accent": "#10b981",
        "accent_hover": "#34d399",
        "accent_active": "#059669",
        "accent_soft": "rgba(16, 185, 129, 0.18)",
        "danger": "#f87171",
        "danger_soft": "rgba(248, 113, 113, 0.18)",
        "bg": "#0f1614",
        "surface": "#16201d",
        "surface_2": "#202e2a",
        "border": "#263832",
        "border_strong": "#344c44",
        "text": "#e6f0ec",
        "text_dim": "#92aba2",
        "icon_off": "#8fa99f",
        "menu_icon": "#c4dbd2",
        "disabled": "#566b64",
    },
}

_active_theme_id = None


def current_theme_id() -> str:
    global _active_theme_id
    if _active_theme_id and _active_theme_id in THEMES:
        return _active_theme_id
    try:
        tid = str(get_setting(THEME_SETTING, DEFAULT_THEME) or DEFAULT_THEME)
        if tid in THEMES:
            _active_theme_id = tid
            return tid
    except Exception:                              # noqa: BLE001
        pass
    _active_theme_id = DEFAULT_THEME
    return DEFAULT_THEME


def current_theme() -> dict:
    return THEMES[current_theme_id()]


def set_theme_id(theme_id: str, persist: bool = True) -> str:
    global _active_theme_id
    tid = theme_id if theme_id in THEMES else DEFAULT_THEME
    _active_theme_id = tid
    if persist:
        try:
            set_setting(THEME_SETTING, tid)
        except Exception:                          # noqa: BLE001
            pass
    return tid


# 兼容旧引用
_d = THEMES[DEFAULT_THEME]
ACCENT = _d["accent"]
ACCENT_HOVER = _d["accent_hover"]
ACCENT_ACTIVE = _d["accent_active"]
ACCENT_SOFT = _d["accent_soft"]
DANGER = _d["danger"]
BG = _d["bg"]
SURFACE = _d["surface"]
SURFACE_2 = _d["surface_2"]
BORDER = _d["border"]
BORDER_STRONG = _d["border_strong"]
TEXT = _d["text"]
TEXT_DIM = _d["text_dim"]

RADIUS = 8
RADIUS_LG = 10

import os as _os
from pathlib import Path as _Path

from PySide6.QtWidgets import (QSpinBox as _QSpinBox, QStyle,
                               QStyleOptionSpinBox)

# 注意：**必须在模块顶层导入**。函数内写 `from i18n import current_language`
# 在单文件合并版里会被丢掉（合并只保留顶层导入），而 apply_font 里的
# try/except 会把这个 NameError 吞掉 → 中文界面悄悄退回 Segoe UI（踩过）。
from i18n import current_language


class SpinBox(_QSpinBox):
    """深色主题的 SpinBox：自己画上/下箭头。

    Qt 的 QSS 在自定义 ::up-button 后就不再画箭头（实测无论调色板还是
    image: 都不可靠），所以这里在 paintEvent 里直接画两个小三角，
    任何主题下都保证可见。
    """

    def paintEvent(self, e):
        super().paintEvent(e)
        opt = QStyleOptionSpinBox()
        self.initStyleOption(opt)
        style = self.style()
        color = self.palette().color(QPalette.ButtonText)
        if not self.isEnabled():
            color = self.palette().color(QPalette.Disabled, QPalette.ButtonText)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        for sc, up in ((QStyle.SC_SpinBoxUp, True), (QStyle.SC_SpinBoxDown, False)):
            rect = style.subControlRect(QStyle.CC_SpinBox, opt, sc, self)
            if rect.isNull():
                continue
            cx, cy = rect.center().x(), rect.center().y()
            s = max(2.5, min(rect.width(), rect.height()) * 0.30)
            pts = [(cx, cy - s), (cx + s, cy + s), (cx - s, cy + s)] if up else \
                  [(cx, cy + s), (cx + s, cy - s), (cx - s, cy - s)]
            path = QPainterPath(QPointF(*pts[0]))
            for x, y in pts[1:]:
                path.lineTo(x, y)
            path.closeSubpath()
            p.drawPath(path)
        p.end()


def apply_theme(app, theme_id: str | None = None):
    """先铺一套与当前主题一致的 QPalette，再叠加现代化的 QSS 样式表。"""
    if theme_id is not None:
        set_theme_id(theme_id, persist=True)
    t = current_theme()
    global ACCENT, ACCENT_HOVER, ACCENT_ACTIVE, ACCENT_SOFT, DANGER
    global BG, SURFACE, SURFACE_2, BORDER, BORDER_STRONG, TEXT, TEXT_DIM
    ACCENT = t["accent"]
    ACCENT_HOVER = t["accent_hover"]
    ACCENT_ACTIVE = t["accent_active"]
    ACCENT_SOFT = t["accent_soft"]
    DANGER = t["danger"]
    BG = t["bg"]
    SURFACE = t["surface"]
    SURFACE_2 = t["surface_2"]
    BORDER = t["border"]
    BORDER_STRONG = t["border_strong"]
    TEXT = t["text"]
    TEXT_DIM = t["text_dim"]

    app.setStyle("Fusion")
    pal = QPalette()
    base = QColor(t["bg"])
    panel = QColor(t["surface"])
    txt = QColor(t["text"])
    accent = QColor(t["accent"])
    disabled = QColor(t["disabled"])
    pal.setColor(QPalette.Window, panel)
    pal.setColor(QPalette.WindowText, txt)
    pal.setColor(QPalette.Base, base)
    pal.setColor(QPalette.AlternateBase, panel)
    pal.setColor(QPalette.ToolTipBase, QColor(t["surface_2"]))
    pal.setColor(QPalette.ToolTipText, txt)
    pal.setColor(QPalette.Text, txt)
    pal.setColor(QPalette.Button, panel)
    pal.setColor(QPalette.ButtonText, txt)
    pal.setColor(QPalette.BrightText, QColor(t["danger"]))
    pal.setColor(QPalette.Highlight, accent)
    pal.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    pal.setColor(QPalette.Link, accent)
    pal.setColor(QPalette.LinkVisited, QColor("#8e24aa"))
    pal.setColor(QPalette.PlaceholderText, QColor(t["text_dim"]))
    pal.setColor(QPalette.Disabled, QPalette.Text, disabled)
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, disabled)
    pal.setColor(QPalette.Disabled, QPalette.WindowText, disabled)
    pal.setColor(QPalette.Disabled, QPalette.Highlight, QColor(t["surface_2"]))
    pal.setColor(QPalette.Disabled, QPalette.HighlightedText, disabled)
    app.setPalette(pal)
    apply_font(app)
    app.setStyleSheet(build_qss(t))


def apply_font(app):
    """设置全局字体（**不要**用 QSS 的 `* { font-family: ... }`，见下）。

    原来字体是靠 QSS 的 `* { font-family: "Segoe UI", "Microsoft YaHei UI" }`
    设的。实测这个写法代价极大：本机进程内**第一次中文排版**要 7~8 秒
    （`*` 把首选族钉在 Segoe UI 上，中文只能走回退扫描；而每次扫描都要
    枚举 800+ 字体族）。改成一次性 app.setFont(中文字体) 之后，
    第一次排版降到 1.3~2.6 秒 —— 这正是"启动后二十多秒按热键没反应"的主因。

    中文界面用「微软雅黑」（Windows 自带、含完整 CJK），其它语言用 Segoe UI。
    语言切换后要再调一次（字体不会自己换）。
    """
    fam = "Segoe UI"
    try:
        if str(current_language()).startswith("zh"):
            fam = "Microsoft YaHei UI"
    except Exception:                              # noqa: BLE001
        pass
    f = QFont(fam)
    f.setPixelSize(13)                             # 与原来 QSS 里的字号一致
    app.setFont(f)


def build_qss(t: dict) -> str:
    """根据当前主题配色生成现代化 QSS。"""
    bg = t["bg"]
    surface = t["surface"]
    surface_2 = t["surface_2"]
    border = t["border"]
    border_strong = t["border_strong"]
    text = t["text"]
    text_dim = t["text_dim"]
    accent = t["accent"]
    accent_hover = t["accent_hover"]
    accent_active = t["accent_active"]
    accent_soft = t["accent_soft"]
    danger = t["danger"]
    danger_soft = t["danger_soft"]
    disabled = t["disabled"]
    scroll_hover = "#5a6372" if t["dark"] else "#9aa4b4"
    swatch_hover = text_dim
    swatch_sel = text

    return f"""
/* ============ PyShot 现代设计系统 ============ */
QMainWindow, QDialog {{ background: {bg}; color: {text}; }}

/* ---------- 菜单栏 ---------- */
QMenuBar {{
    background: {surface};
    color: {text};
    border-bottom: 1px solid {border};
    padding: 3px 8px;
    spacing: 4px;
}}
QMenuBar::item {{
    background: transparent;
    padding: 5px 10px;
    border-radius: 6px;
}}
QMenuBar::item:selected {{
    background: {surface_2};
}}
QMenuBar::item:pressed {{
    background: {accent_soft};
    color: {accent};
}}

/* ---------- 顶栏（流式布局，窗口变窄自动换行） ---------- */
QWidget#topbar {{
    background: {surface};
    border: none;
    border-bottom: 1px solid {border};
}}
QWidget#topbar QLabel {{ color: {text_dim}; padding: 0 2px; font-weight: 500; }}
QWidget#topbar QToolButton#topbtn {{
    background: transparent; border: 1px solid transparent; border-radius: {RADIUS}px;
    padding: 5px 12px; color: {text}; font-weight: 500;
}}
QWidget#topbar QToolButton#topbtn:hover {{
    background: {surface_2}; border-color: {border};
}}
QWidget#topbar QToolButton#topbtn:pressed {{ background: {border_strong}; }}
QWidget#topbar QToolButton#topbtn:disabled {{ color: {disabled}; }}
QPushButton#primarybtn {{
    background: {accent}; color: #ffffff; font-weight: 600;
    border: none; border-radius: {RADIUS}px; padding: 6px 15px;
}}
QPushButton#primarybtn:hover {{ background: {accent_hover}; }}
QPushButton#primarybtn:pressed {{ background: {accent_active}; }}

/* ---------- 左侧工具轨道（现代圆角悬浮胶囊感） ---------- */
QFrame#sidebar {{
    background: {surface};
    border: none;
    border-right: 1px solid {border};
}}
QToolButton#toolbtn {{
    background: transparent; border: 1px solid transparent; border-radius: 9px;
    padding: 6px;
}}
QToolButton#toolbtn:hover {{ background: {surface_2}; border-color: {border}; }}
QToolButton#toolbtn:checked {{
    background: {accent_soft};
    border: 1px solid {accent};
    border-radius: 9px;
}}
QFrame#railsep {{ background: {border}; max-height: 1px; margin: 5px 10px; border: none; }}
QFrame#topsep {{ background: {border_strong}; max-width: 1px; margin: 4px 4px; border: none; }}

/* ---------- 圆形色板 ---------- */
QPushButton#swatch {{ border-radius: 9px; border: 2px solid transparent; }}
QPushButton#swatch:hover {{ border: 2px solid {swatch_hover}; }}
QPushButton#swatch[selected="true"] {{ border: 2px solid {swatch_sel}; }}
QPushButton#swatchMore {{
    background: {surface_2}; color: {text}; border-radius: 9px;
    border: 1px solid {border}; font-weight: 600;
}}
QPushButton#swatchMore:hover {{ background: {border_strong}; }}

/* ---------- 数字输入框 & 文本输入 ---------- */
QSpinBox {{
    background: {surface_2}; color: {text};
    border: 1px solid {border}; border-radius: {RADIUS - 1}px;
    padding: 4px 6px;
}}
QSpinBox:hover {{ border-color: {border_strong}; }}
QSpinBox:focus {{ border: 1px solid {accent}; }}
QSpinBox::up-button, QSpinBox::down-button {{
    width: 16px; background: transparent; border: none;
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {{ background: {border_strong}; }}

/* ---------- 顶栏双层结构（操作栏 + 上下文属性栏） ---------- */
QWidget#actionbar {{
    background: {surface};
    border-bottom: 1px solid {border};
}}
QWidget#propbar {{
    background: {bg};
    border-bottom: 1px solid {border};
}}
QPushButton#savebtn {{
    background: {surface_2}; color: {text}; font-weight: 600;
    border: 1px solid {border_strong}; border-radius: {RADIUS}px; padding: 5px 14px;
}}
QPushButton#savebtn:hover {{
    background: {accent_soft}; color: {accent}; border-color: {accent};
}}
QPushButton#ctxok {{
    background: {accent_soft}; color: {accent}; font-weight: 600;
    border: 1px solid {accent}; border-radius: {RADIUS}px; padding: 4px 12px;
}}
QPushButton#ctxok:hover {{ background: {accent}; color: #ffffff; }}
QPushButton#ctxcancel {{
    background: transparent; color: {text_dim};
    border: 1px solid {border}; border-radius: {RADIUS}px; padding: 4px 10px;
}}
QPushButton#ctxcancel:hover {{ background: {danger_soft}; color: {danger}; border-color: {danger}; }}

/* ---------- 空状态卡片 ---------- */
QFrame#emptycard {{
    background: {surface};
    border: 1px solid {border};
    border-radius: 14px;
}}
QLabel#emptytitle {{
    color: {text}; font-size: 18px; font-weight: 600; padding-bottom: 2px;
}}
QLabel#emptyhint {{
    color: {text_dim}; font-size: 13px;
}}

/* ---------- 画布滚动区 ---------- */
QScrollArea {{ background: {bg}; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{
    background: {border_strong}; border-radius: 5px; min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{ background: {scroll_hover}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{
    background: {border_strong}; border-radius: 5px; min-width: 30px;
}}
QScrollBar::handle:horizontal:hover {{ background: {scroll_hover}; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}

QScrollArea#railscroll QScrollBar:vertical {{ width: 5px; margin: 0; background: transparent; }}
QScrollArea#railscroll QScrollBar::handle:vertical {{
    background: {border_strong}; border-radius: 2px; min-height: 24px;
}}
QScrollArea#railscroll QScrollBar::handle:vertical:hover {{ background: {scroll_hover}; }}
QScrollArea#railscroll {{ background: {surface}; }}

/* ---------- 画布标签页 ---------- */
QTabWidget#canvasTabs::pane {{ border: none; background: {bg}; }}
QTabBar {{ qproperty-drawBase: 0; }}
QTabWidget#canvasTabs > QTabBar {{ background: {surface}; border-bottom: 1px solid {border}; }}
QTabBar::tear {{ width: 0px; border: none; image: none; }}
QTabBar::scroller {{ width: 42px; }}
QTabBar QToolButton {{
    background: transparent; color: {text_dim};
    border: none; border-radius: 4px; margin: 2px 1px;
}}
QTabBar QToolButton:hover {{ background: {surface_2}; color: {text}; }}
QTabBar::tab {{
    background: transparent; color: {text_dim};
    min-width: 72px; max-width: 225px;
    padding: 4px 6px 5px 10px; margin: 2px 2px 0 2px;
    border: none; border-bottom: 2px solid transparent;
    border-top-left-radius: 6px; border-top-right-radius: 6px;
}}
QToolButton#tablistbtn {{
    background: transparent; border: none; border-radius: 5px;
    color: {text_dim}; padding: 2px 7px; margin: 2px 4px; font-weight: 600;
}}
QToolButton#tablistbtn:hover {{ background: {surface_2}; color: {text}; }}
QToolButton#filltoggle {{
    background: {surface_2}; color: {text_dim};
    border: 1px solid {border}; border-radius: 6px; padding: 3px 10px; font-weight: 500;
}}
QToolButton#filltoggle:hover {{ border-color: {border_strong}; color: {text}; }}
QToolButton#filltoggle:checked {{
    background: {accent_soft}; color: {accent}; border-color: {accent}; font-weight: 600;
}}
QTabBar::tab:hover {{ color: {text}; background: {surface_2}; }}
QTabBar::tab:selected {{
    color: {text}; background: {bg};
    border-bottom: 2px solid {accent}; font-weight: 600;
}}
QToolButton#tabclose {{
    background: transparent; border: none; border-radius: 4px;
    color: {text_dim}; font-size: 10px; padding: 0px;
}}
QToolButton#tabclose:hover {{ background: {danger_soft}; color: {danger}; }}
QLabel#sizelabel {{ color: {text_dim}; padding-right: 8px; }}

/* ---------- 状态栏 ---------- */
QStatusBar {{
    background: {surface}; color: {text_dim};
    border-top: 1px solid {border}; min-height: 32px;
    padding: 0 6px;
}}
QStatusBar::item {{ border: none; }}
QLabel#toolname {{ color: {text_dim}; padding-left: 6px; font-weight: 500; }}
QToolButton#currentTabButton {{
    color: {text}; background: {surface_2};
    border: 1px solid {border}; border-radius: 6px; padding: 2px 8px;
}}
QToolButton#currentTabButton:hover {{ border-color: {accent}; }}

/* ---------- 状态栏右侧缩放胶囊 ---------- */
QWidget#zoomgroup {{
    background: {surface_2}; border: 1px solid {border}; border-radius: {RADIUS}px;
}}
QPushButton#zoombtn {{
    background: transparent; border: none; border-radius: 5px;
    color: {text}; font-size: 13px; font-weight: 600; padding: 0;
}}
QPushButton#zoombtn:hover {{ background: {border_strong}; }}
QPushButton#zoombtn:pressed {{ background: {accent_soft}; }}
QLabel#zoomlabel {{ color: {text}; font-weight: 700; font-size: 12px; padding: 0 4px; }}
QFrame#zoomsep {{ color: {border_strong}; background: {border_strong};
    max-width: 1px; margin: 5px 4px; border: none; }}

/* ---------- 菜单 / 对话框 / 卡片 / 通用控件 ---------- */
QMenu {{
    background: {surface}; color: {text};
    border: 1px solid {border_strong}; border-radius: {RADIUS_LG}px; padding: 6px;
}}
QMenu::item {{ padding: 7px 28px 7px 14px; border-radius: 6px; }}
QMenu::item:selected {{ background: {accent_soft}; color: {text}; }}
QMenu::item:disabled {{ color: {disabled}; }}
QMenu::separator {{ height: 1px; background: {border}; margin: 5px 10px; }}
QToolTip {{
    background: {surface_2}; color: {text};
    border: 1px solid {border_strong}; border-radius: 6px; padding: 6px 9px;
}}
QGroupBox {{
    background: {surface};
    border: 1px solid {border};
    border-radius: {RADIUS_LG}px;
    margin-top: 12px;
    padding: 12px 10px 10px 10px;
    font-weight: 600;
    color: {text};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 0 6px;
    color: {text};
}}
QLineEdit, QPlainTextEdit, QComboBox {{
    background: {surface_2}; color: {text};
    border: 1px solid {border}; border-radius: {RADIUS - 1}px;
    padding: 5px 8px;
}}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{ border: 1px solid {accent}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QListWidget, QTextBrowser {{
    background: {surface}; color: {text};
    border: 1px solid {border}; border-radius: {RADIUS}px;
    padding: 4px;
}}
QListWidget::item {{ padding: 6px 10px; border-radius: 6px; }}
QListWidget::item:selected {{ background: {accent_soft}; color: {text}; font-weight: 600; }}
QFileDialog QListView, QFileDialog QTreeView {{
    background: {bg}; color: {text}; border: 1px solid {border};
}}
QPushButton {{
    background: {surface_2}; color: {text};
    border: 1px solid {border}; border-radius: {RADIUS}px; padding: 6px 16px;
    font-weight: 500;
}}
QPushButton:hover {{ background: {border_strong}; }}
QPushButton:default {{ background: {accent}; color: #ffffff; border-color: {accent}; }}
QPushButton:default:hover {{ background: {accent_hover}; }}
QColorDialog {{ background: {bg}; }}
QSlider::groove:horizontal {{ height: 4px; background: {border_strong}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {accent}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    background: {accent}; width: 14px; height: 14px; margin: -5px 0;
    border-radius: 7px; border: 2px solid {surface};
}}
QSlider::handle:horizontal:hover {{ background: {accent_hover}; }}
QFrame#tablistpopup, QFrame#tabpreview {{
    background: {surface};
    border: 1px solid {border_strong};
    border-radius: 10px;
}}
QFrame#tablistpopup QListWidget {{
    background: transparent;
    border: none;
    padding: 4px;
}}
QLabel#tabpreviewcap {{
    color: {text_dim};
    font-size: 11px;
    padding-top: 4px;
}}

/* ---------- 全部截图：瀑布流预览 ---------- */
QWidget#galleryView {{ background: {bg}; }}
QLabel#galleryHeading {{
    color: {text}; font-size: 16px; font-weight: 700;
}}
QLabel#galleryMeta {{ color: {text_dim}; font-size: 12px; }}
QLabel#galleryEmpty {{
    color: {text_dim}; font-size: 14px; padding: 40px;
}}
QScrollArea#galleryScroll {{ background: transparent; border: none; }}
QWidget#galleryInner {{ background: transparent; }}
QScrollArea#galleryPinnedScroll {{ background: transparent; border: none; }}
QWidget#galleryPinnedInner {{ background: transparent; }}
QFrame#galleryCard {{
    background: {surface};
    border: 1px solid {border};
    border-radius: 10px;
}}
QFrame#galleryCard:hover {{
    background: {surface_2};
    border: 1px solid {accent};
}}
QFrame#galleryCard[current="true"] {{
    background: {accent_soft};
    border: 1px solid {accent};
}}
QFrame#galleryCard QLabel#galleryImg {{ background: transparent; border: none; }}
QFrame#galleryCard QLabel#galleryTitle {{
    color: {text}; font-size: 12px; font-weight: 600;
}}
QFrame#galleryCard QLabel#galleryMeta {{ color: {text_dim}; font-size: 11px; }}
QToolButton#galleryPin, QToolButton#galleryDesktopPin {{
    background: transparent; border: none; border-radius: 4px;
}}
QToolButton#galleryPin:hover, QToolButton#galleryDesktopPin:hover {{
    background: {accent_soft};
}}
QToolButton#galleryPin:checked {{ background: {accent_soft}; }}
QToolButton#galleryDelete {{ background: transparent; border: none; border-radius: 4px; }}
QToolButton#galleryDelete:hover {{ background: {danger_soft}; }}
QPushButton#galleryBack {{
    color: {text}; background: {surface_2};
    border: 1px solid {border}; border-radius: 8px;
    padding: 5px 12px;
}}
QPushButton#galleryBack:hover {{
    background: {surface}; border-color: {accent};
}}

/* 照片墙浮动大图：只突出图片，悬浮层不另开窗口、不打乱墙的位置。 */
QFrame#galleryPreview {{
    background: rgba(11, 15, 22, 238);
}}
QLabel#galleryPreviewTitle {{
    color: #f5f7fa; font-size: 15px; font-weight: 600;
}}
QLabel#galleryPreviewMeta {{
    color: #aab4c2; font-size: 12px;
}}
QLabel#galleryPreviewImage {{
    background: transparent; border: none; padding: 4px;
}}
QPushButton#galleryPreviewEdit {{
    color: #ffffff; background: {accent};
    border: 1px solid {accent}; border-radius: 8px;
    padding: 6px 12px;
}}
QPushButton#galleryPreviewEdit:hover {{ background: {accent_hover}; }}
QPushButton#galleryPreviewBack {{
    color: #f5f7fa; background: rgba(255, 255, 255, 14);
    border: 1px solid rgba(255, 255, 255, 42); border-radius: 8px;
    padding: 6px 12px;
}}
QPushButton#galleryPreviewBack:hover {{
    background: {accent}; border-color: {accent};
}}
"""


APP_QSS = build_qss(THEMES[DEFAULT_THEME])


# ---------------------------------------------------------------- 工具图标

def _icon_pixmap(draw_fn, color: QColor, size=24, dpr=2) -> QPixmap:
    pix = QPixmap(size * dpr, size * dpr)
    pix.setDevicePixelRatio(dpr)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(color, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    draw_fn(p, color)
    p.end()
    return pix


def _draw_select(p, c):
    path = QPainterPath(QPointF(7, 3.5))
    for pt in [(7, 18.5), (10.8, 15), (13, 20.5), (15.6, 19.2), (13.4, 13.8), (18.5, 13.8)]:
        path.lineTo(*pt)
    path.closeSubpath()
    p.setBrush(c)
    p.drawPath(path)


def _draw_rect(p, c):
    p.drawRoundedRect(4.5, 6.5, 15, 11, 1.5, 1.5)


def _draw_ellipse(p, c):
    p.drawEllipse(4.5, 6.5, 15, 11)


def _draw_line(p, c):
    p.drawLine(QPointF(5, 19), QPointF(19, 5))


def _draw_arrow(p, c):
    p.drawLine(QPointF(4.5, 19.5), QPointF(17, 7))
    p.drawLine(QPointF(17, 7), QPointF(10.5, 7.8))
    p.drawLine(QPointF(17, 7), QPointF(16.2, 13.5))


def _draw_pen(p, c):
    path = QPainterPath(QPointF(4, 19))
    path.cubicTo(QPointF(8, 10), QPointF(10, 15), QPointF(13, 11))
    path.cubicTo(QPointF(15, 8.5), QPointF(17, 8), QPointF(20, 5))
    p.drawPath(path)


def _draw_step(p, c):
    p.drawEllipse(4, 4, 16, 16)
    f = QFont("Segoe UI")
    f.setPixelSize(12)
    f.setBold(True)
    p.setFont(f)
    p.drawText(4, 4, 16, 16, Qt.AlignCenter, "1")


def _draw_text(p, c):
    f = QFont("Segoe UI")
    f.setPixelSize(17)
    f.setBold(True)
    p.setFont(f)
    p.drawText(4, 3, 16, 19, Qt.AlignCenter, "T")


def _draw_highlight(p, c):
    fill = QColor(c)
    fill.setAlpha(90)
    p.setPen(Qt.NoPen)
    p.setBrush(fill)
    p.drawRoundedRect(4, 9, 16, 7, 2, 2)
    p.setPen(QPen(c, 2.0, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(4, 16.5), QPointF(20, 16.5))


def _draw_mosaic(p, c):
    s = 4.6
    for i in range(3):
        for j in range(3):
            if (i + j) % 2 == 0:
                p.fillRect(4.2 + j * (s + 0.8), 4.2 + i * (s + 0.8), s, s, c)


def _draw_pick(p, c):
    # 滴管：斜杆 + 顶部菱形
    p.drawLine(QPointF(5.5, 18.5), QPointF(13.5, 10.5))
    path = QPainterPath(QPointF(15.5, 4))
    for pt in [(20, 8.5), (15.5, 13), (11, 8.5)]:
        path.lineTo(*pt)
    path.closeSubpath()
    p.drawPath(path)
    p.setBrush(c)
    p.drawEllipse(QPointF(5, 20), 1.8, 1.8)


def _draw_crop(p, c):
    for x1, y1, x2, y2, x3, y3 in [
            (5, 10, 5, 5, 10, 5), (14, 5, 19, 5, 19, 10),
            (19, 14, 19, 19, 14, 19), (10, 19, 5, 19, 5, 14)]:
        path = QPainterPath(QPointF(x1, y1))
        path.lineTo(x2, y2)
        path.lineTo(x3, y3)
        p.drawPath(path)


def _draw_camera(p, c):
    """相机图标（顶栏"截图"按钮用）。"""
    p.drawRoundedRect(3.5, 7.5, 17, 12, 2, 2)
    p.drawLine(QPointF(9, 7.5), QPointF(10.5, 5))
    p.drawLine(QPointF(10.5, 5), QPointF(13.5, 5))
    p.drawLine(QPointF(13.5, 5), QPointF(15, 7.5))
    p.drawEllipse(QPointF(12, 13.5), 3.4, 3.4)


# ---- 托盘菜单图标 ----

def _draw_monitor(p, c):
    """显示器：屏幕 + 底座。"""
    p.drawRoundedRect(3, 5, 18, 12, 2, 2)
    p.drawLine(QPointF(12, 17), QPointF(12, 20))
    p.drawLine(QPointF(8, 20), QPointF(16, 20))


def _draw_scroll(p, c):
    """滚动长截图：向下的箭头 + 两横线。"""
    p.drawLine(QPointF(12, 3.5), QPointF(12, 14))
    p.drawLine(QPointF(12, 14), QPointF(8, 10))
    p.drawLine(QPointF(12, 14), QPointF(16, 10))
    p.drawLine(QPointF(5, 18), QPointF(19, 18))
    p.drawLine(QPointF(5, 21), QPointF(19, 21))


def _draw_image(p, c):
    """图片：相框 + 山形。"""
    p.drawRoundedRect(3.5, 5, 17, 14, 2, 2)
    p.drawEllipse(QPointF(8, 9.5), 1.6, 1.6)
    p.drawLine(QPointF(5, 17), QPointF(10.5, 11.5))
    p.drawLine(QPointF(10.5, 11.5), QPointF(14, 15))
    p.drawLine(QPointF(14, 15), QPointF(16.5, 12.5))
    p.drawLine(QPointF(16.5, 12.5), QPointF(20, 17))


def _draw_window(p, c):
    """窗口/编辑器：标题栏 + 内容。"""
    p.drawRoundedRect(3.5, 4.5, 17, 15, 2, 2)
    p.drawLine(QPointF(3.5, 9), QPointF(20.5, 9))
    p.drawLine(QPointF(6, 6.8), QPointF(6.2, 6.8))
    p.drawLine(QPointF(9, 6.8), QPointF(9.2, 6.8))


def _draw_pin(p, c):
    """图钉：贴图用。"""
    p.drawLine(QPointF(12, 12), QPointF(12, 20))
    path = QPainterPath(QPointF(7, 11))
    path.lineTo(17, 11)
    path.lineTo(14.5, 5)
    path.lineTo(9.5, 5)
    path.closeSubpath()
    p.drawPath(path)


def _draw_exit(p, c):
    """退出：电源符号。"""
    path = QPainterPath(QPointF(7, 5.5))
    path.cubicTo(QPointF(2.5, 9), QPointF(4, 19), QPointF(12, 19))
    path.cubicTo(QPointF(20, 19), QPointF(21.5, 9), QPointF(17, 5.5))
    p.drawPath(path)
    p.drawLine(QPointF(12, 3), QPointF(12, 10))


def _draw_undo(p, c):
    """撤销：左向弧线箭头。"""
    path = QPainterPath(QPointF(5, 9))
    path.cubicTo(QPointF(11, 4), QPointF(19, 6), QPointF(19, 13))
    path.cubicTo(QPointF(19, 18), QPointF(14, 20), QPointF(9, 19))
    p.drawPath(path)
    p.drawLine(QPointF(5, 9), QPointF(5, 4))
    p.drawLine(QPointF(5, 9), QPointF(10, 9))


def _draw_redo(p, c):
    """重做：右向弧线箭头（撤销的镜像）。"""
    path = QPainterPath(QPointF(19, 9))
    path.cubicTo(QPointF(13, 4), QPointF(5, 6), QPointF(5, 13))
    path.cubicTo(QPointF(5, 18), QPointF(10, 20), QPointF(15, 19))
    p.drawPath(path)
    p.drawLine(QPointF(19, 9), QPointF(19, 4))
    p.drawLine(QPointF(19, 9), QPointF(14, 9))


def _draw_globe(p, c):
    """地球（语言切换菜单用）。"""
    p.drawEllipse(QPointF(12, 12), 8.5, 8.5)
    p.drawEllipse(QPointF(12, 12), 3.8, 8.5)          # 经线
    p.drawLine(QPointF(3.5, 12), QPointF(20.5, 12))   # 赤道
    p.drawArc(QRectF(3.5, 6.5, 17, 11), 0, 180 * 16)


def _draw_hand(p, c):
    """抓手（拖动查看）：简化手掌 + 三根手指。"""
    p.drawRoundedRect(QRectF(7, 11, 10, 9), 3, 3)          # 掌
    for x in (8.6, 11.4, 14.2):                            # 手指
        p.drawLine(QPointF(x, 11), QPointF(x, 5.5))
    p.drawLine(QPointF(7, 13), QPointF(4.6, 9.5))          # 拇指
    p.drawLine(QPointF(17, 13.5), QPointF(19, 11))


def _draw_cancel(p, c):
    """取消（圆圈加斜杠）。"""
    p.drawEllipse(QPointF(12, 12), 8.0, 8.0)
    p.drawLine(QPointF(6.4, 6.4), QPointF(17.6, 17.6))


def _draw_help(p, c):
    """帮助：圆圈 + 问号（菜单/托盘「使用帮助」用）。"""
    p.drawEllipse(QPointF(12, 12), 8.5, 8.5)
    path = QPainterPath(QPointF(9, 9.5))
    path.cubicTo(QPointF(9, 5.5), QPointF(15, 5.5), QPointF(15, 9.5))
    path.cubicTo(QPointF(15, 12), QPointF(12, 12), QPointF(12, 14.5))
    p.drawPath(path)
    p.setBrush(c)
    p.drawEllipse(QPointF(12, 17.6), 1.3, 1.3)


def _draw_clock(p, c):
    """延迟截图：表盘 + 指针（托盘「延迟截图」菜单用）。"""
    p.drawEllipse(QPointF(12, 12), 8.5, 8.5)
    p.drawLine(QPointF(12, 12), QPointF(12, 6.8))       # 时针
    p.drawLine(QPointF(12, 12), QPointF(16.2, 14.2))    # 分针


def _draw_trash(p, c):
    """删除：垃圾桶。"""
    p.drawLine(QPointF(4, 6), QPointF(20, 6))
    p.drawLine(QPointF(9, 6), QPointF(9, 4))
    p.drawLine(QPointF(9, 4), QPointF(15, 4))
    p.drawLine(QPointF(15, 4), QPointF(15, 6))
    p.drawPolyline([QPointF(6, 6), QPointF(7, 20), QPointF(17, 20),
                    QPointF(18, 6)])
    p.drawLine(QPointF(10, 9), QPointF(10.5, 17))
    p.drawLine(QPointF(14, 9), QPointF(13.5, 17))


def _draw_refresh(p, c):
    """更新：环形箭头（托盘「检查更新」菜单用）。"""
    pen = p.pen()
    pen.setWidthF(2.2)
    p.setPen(pen)
    p.drawArc(QRectF(5, 5, 14, 14), 60 * 16, 300 * 16)   # 缺口留在右上
    p.setBrush(c)
    p.setPen(Qt.NoPen)
    # 箭头三角：贴在弧的终点（约 60° 处），朝切线方向（左上）
    p.drawPolygon([QPointF(14.8, 4.2), QPointF(17.9, 6.3),
                   QPointF(15.3, 8.5)])


_ICON_DRAWERS = {
    "select": _draw_select, "rect": _draw_rect, "ellipse": _draw_ellipse,
    "line": _draw_line, "arrow": _draw_arrow, "pen": _draw_pen,
    "step": _draw_step, "text": _draw_text, "highlight": _draw_highlight,
    "mosaic": _draw_mosaic, "pick": _draw_pick, "crop": _draw_crop,
    "camera": _draw_camera, "undo": _draw_undo, "redo": _draw_redo,
    "monitor": _draw_monitor, "scroll": _draw_scroll, "image": _draw_image,
    "window": _draw_window, "pin": _draw_pin, "exit": _draw_exit,
    "globe": _draw_globe, "hand": _draw_hand, "pan": _draw_hand, "cancel": _draw_cancel,
    "help": _draw_help, "clock": _draw_clock, "refresh": _draw_refresh,
    "trash": _draw_trash,
}


def make_menu_icon(name: str) -> QIcon:
    """托盘/菜单项图标：随当前主题明暗自动适配。"""
    t = current_theme()
    return make_icon(name, off_color=t["menu_icon"], on_color=t["text"])


def make_icon(name: str, off_color: str | None = None,
              on_color: str | None = None) -> QIcon:
    """生成双色态图标：未指定颜色时自动读取当前主题配色。"""
    t = current_theme()
    off = off_color or t["icon_off"]
    on = on_color or t["text"]
    icon = QIcon()
    fn = _ICON_DRAWERS[name]
    icon.addPixmap(_icon_pixmap(fn, QColor(off)), QIcon.Normal, QIcon.Off)
    icon.addPixmap(_icon_pixmap(fn, QColor(on)), QIcon.Normal, QIcon.On)
    icon.addPixmap(_icon_pixmap(fn, QColor(on)), QIcon.Active, QIcon.Off)
    return icon


def make_tool_icon(tool_id: str) -> QIcon:
    """工具图标：未选中跟随主题，选中/悬停=强调色。"""
    t = current_theme()
    return make_icon(tool_id, off_color=t["icon_off"], on_color=t["accent"])
