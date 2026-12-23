# -*- coding: utf-8 -*-
"""编辑器窗口：左侧工具栏 + 顶部属性栏 + 可缩放画布。"""
import math
import time
import uuid
from pathlib import Path

from PySide6.QtCore import (QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt,
                            QTimer, Signal)
from PySide6.QtGui import (QAction, QColor, QCursor, QFont, QGuiApplication, QIcon, QImage,
                           QImageReader, QKeySequence,
                           QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
                           QTransform)
from PySide6.QtWidgets import (QDialogButtonBox, QFontComboBox, QFontDialog, QGridLayout, QMenu, QStackedWidget, QApplication, QColorDialog, QDialog, QFileDialog,
                               QCheckBox, QComboBox, QFrame, QHBoxLayout, QInputDialog, QLabel, QLayout, QLineEdit, QPlainTextEdit,
                               QMainWindow, QMessageBox, QPushButton,
                               QScrollArea, QSizePolicy, QSpinBox, QTabBar,
                               QTabWidget, QToolButton, QVBoxLayout, QWidget,
                               QButtonGroup)

from shapes import (ArrowShape, EllipseShape, HighlightShape, LineShape,
                    MosaicShape, PenShape, RectShape, Shape, StepShape,
                    TextShape, WatermarkShape, clone_shapes)
from style import (ACCENT, THEMES, SpinBox, apply_theme, current_theme,
                   current_theme_id, make_icon, make_tool_icon)
from session import _session_lock, session_enabled, shape_to_dict
from diag import enabled, log
from i18n import (AUTO, LANGUAGES, get_setting, language_name, saved_language,
                  set_setting, system_language, tr)
from watermark import WatermarkDialog, load_default, save_default
from gallery import GalleryView


class _MultilineTextEdit(QPlainTextEdit):
    commit_requested = Signal()
    cancel_requested = Signal()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if event.modifiers() & Qt.ShiftModifier:
                super().keyPressEvent(event)
                return
            self.commit_requested.emit()
            return
        if event.key() == Qt.Key_Escape:
            self.cancel_requested.emit()
            return
        super().keyPressEvent(event)


# 「截图时不最小化编辑器」的设置键（主程序截图时读同一个键）
KEEP_EDITOR_SETTING = "capture_keep_editor"
# 「截图后自动复制到剪贴板」的设置键（主程序与编辑器菜单共用）
AUTO_COPY_SETTING = "capture_auto_copy"
# 「延迟截图」设置键：秒数，0 = 不延迟（主程序与编辑器菜单共用）
CAPTURE_DELAY_SETTING = "capture_delay_seconds"
DEFAULT_CAPTURE_DELAY = 3
# 托盘/选项里提供的延迟档位
CAPTURE_DELAY_CHOICES = (0, 2, 3, 5, 10)

# 标签悬停预览：鼠标在同一个标签上停够这么久才弹缩略图（秒）。
# 太短会"点一下标签就弹窗"（点击时鼠标本来就在标签上）。
TAB_PREVIEW_DELAY_SEC = 0.6
# 切换标签后的静默期：这段时间内不弹预览，避免"一切换就弹窗"
TAB_PREVIEW_SUPPRESS_SEC = 0.4


def capture_delay_seconds() -> int:
    """截图前等几秒（0 = 立即截）。

    用途：截**右键菜单/下拉框**。弹出菜单在所属窗口失去激活时会立刻关闭，
    所以"按热键 → 才去收窗口 → 抓屏"这套顺序一定截不到菜单；延迟截图把顺序
    换成"先收好窗口 → 等 N 秒（用户重新打开菜单）→ 到点只抓屏"。
    """
    try:
        from i18n import get_setting
        return max(0, int(get_setting(CAPTURE_DELAY_SETTING, 0) or 0))
    except Exception:                              # noqa: BLE001
        return 0


def auto_copy_on_capture() -> bool:
    """截图后是否自动把图放进剪贴板（默认开：截完就能直接粘到别处）。"""
    try:
        from i18n import get_setting
        return bool(get_setting(AUTO_COPY_SETTING, True))
    except Exception:                              # noqa: BLE001
        return True


def keep_editor_on_capture() -> bool:
    """当前是否要求"截图时不要最小化编辑器"（默认 False = 自动让位）。"""
    try:
        from i18n import get_setting
        return bool(get_setting(KEEP_EDITOR_SETTING, False))
    except Exception:                              # noqa: BLE001
        return False


def _rail_visible_setting() -> bool:
    """左侧工具条是否显示（默认显示）。"""
    try:
        from i18n import get_setting
        return bool(get_setting(RAIL_VISIBLE_SETTING, True))
    except Exception:                              # noqa: BLE001
        return True


def _tab_bar_visible_setting() -> bool:
    """编辑时是否显示传统横向标签栏（默认收起，照片墙负责多图导航）。"""
    try:
        from i18n import get_setting
        return bool(get_setting(TAB_BAR_VISIBLE_SETTING, False))
    except Exception:                              # noqa: BLE001
        return False


TOOLS = [
    ("select",    "选择",   "选择并移动已有标注（Delete 删除）"),
    ("rect",      "矩形",   "拖拽画矩形，Shift 画正方形"),
    ("ellipse",   "椭圆",   "拖拽画椭圆，Shift 画正圆"),
    ("line",      "直线",   "拖拽画直线，Shift 锁定水平/垂直/45°"),
    ("arrow",     "箭头",   "拖拽画箭头，指引方向"),
    ("pen",       "画笔",   "自由手绘"),
    ("step",      "序号",   "单击放置递增序号，做步骤指引"),
    ("text",      "文字",   "单击后输入文字，Enter 确认"),
    ("highlight", "高亮",   "拖拽涂抹半透明高亮"),
    ("mosaic",    "马赛克", "拖拽对区域打码"),
    ("pick",      "取色",   "单击吸取图上颜色作为当前标注颜色"),
    ("crop",      "裁剪",   "拖拽选择保留区域，Enter 应用"),
    ("pan",       "抓手",   "拖拽移动画面（图放大后看不同位置）；任何工具下按住中键或空格也能拖"),
]

def basic_colors() -> list:
    """Windows 拾色器风格的「基本颜色」48 色（8 列 × 6 行）。

    前两行是经典 16 色，后面四行是它们的浅色/深色变体 —— 和系统对话框观感一致。
    """
    classic = ["#000000", "#800000", "#008000", "#808000",
               "#000080", "#800080", "#008080", "#c0c0c0",
               "#808080", "#ff0000", "#00ff00", "#ffff00",
               "#0000ff", "#ff00ff", "#00ffff", "#ffffff"]
    out = list(classic)
    for factor, lighter in ((160, True), (130, True), (180, False), (140, False)):
        for c in classic:
            col = QColor(c)
            out.append(col.lighter(factor).name() if lighter
                       else col.darker(factor).name())
    return out[:48]


CUSTOM_SLOTS = 16


def _custom_colors() -> list:
    """读「自定义颜色」格子（最多 16 个，空的用 None 占位）。"""
    try:
        from i18n import get_setting
        saved = get_setting("custom_colors", []) or []
    except Exception:                              # noqa: BLE001
        saved = []
    out = [c for c in saved if isinstance(c, str) and QColor(c).isValid()]
    return (out + [None] * CUSTOM_SLOTS)[:CUSTOM_SLOTS]


def _remember_custom(color: QColor):
    """把颜色记进「自定义颜色」格子（去重、最新的排前面）并持久化。"""
    name = QColor(color).name()
    items = [c for c in _custom_colors() if c]
    if name in items:
        items.remove(name)
    items.insert(0, name)
    try:
        from i18n import set_setting
        set_setting("custom_colors", items[:CUSTOM_SLOTS])
    except Exception:                              # noqa: BLE001
        pass


class ColorPaletteDialog(QDialog):
    """颜色（仿 Windows 拾色器）：基本颜色 + 自定义颜色，两段式。

    - 基本颜色：48 色 8×6 网格，点一下即选中
    - 自定义颜色：16 个格子，记住用过的颜色（存 settings.json，重启还在）；
      点空白格会打开系统拾色器来定义
    """

    def __init__(self, parent=None, current=None):
        super().__init__(parent)
        self.setWindowTitle(tr("颜色"))
        self._color = QColor(current) if current is not None else QColor("#e53935")
        root = QVBoxLayout(self)
        root.setSpacing(6)

        # ---- 基本颜色 ----
        root.addWidget(QLabel(tr("基本颜色")))
        basic = QGridLayout()
        basic.setSpacing(2)
        self.buttons = []
        for i, hexs in enumerate(basic_colors()):
            b = QPushButton()
            b.setObjectName("swatch")
            b.setFixedSize(24, 24)
            b.setStyleSheet(f"background:{hexs};")
            b.setToolTip(hexs)
            b.clicked.connect(lambda checked, c=hexs: self._choose(QColor(c)))
            basic.addWidget(b, i // 8, i % 8)
            self.buttons.append(b)
        root.addLayout(basic)

        # ---- 自定义颜色 ----
        root.addWidget(QLabel(tr("自定义颜色")))
        custom = QGridLayout()
        custom.setSpacing(2)
        self.custom_buttons = []
        for i, hexs in enumerate(_custom_colors()):
            b = QPushButton()
            b.setObjectName("swatch" if hexs else "swatchEmpty")
            b.setFixedSize(24, 24)
            if hexs:
                b.setStyleSheet(f"background:{hexs};")
                b.setToolTip(hexs)
                b.clicked.connect(lambda checked, c=hexs: self._choose(QColor(c)))
            else:
                # 空白格：虚线框，点了去系统拾色器定义
                b.setStyleSheet("background:transparent;"
                                "border:1px dashed #5a6070;")
                b.setToolTip(tr("点这里定义一个自定义颜色…"))
                b.clicked.connect(self._define_custom)
            custom.addWidget(b, i // 8, i % 8)
            self.custom_buttons.append(b)
        root.addLayout(custom)

        box = QHBoxLayout()
        box.addStretch(1)
        self.btn_custom = QPushButton(tr("自定义…"))
        self.btn_custom.setToolTip(tr("打开系统拾色器"))
        self.btn_custom.clicked.connect(self._custom)
        box.addWidget(self.btn_custom)
        btns = QDialogButtonBox(self)
        btns.addButton(tr("取消"), QDialogButtonBox.RejectRole).clicked.connect(
            self.reject)
        box.addWidget(btns)
        root.addLayout(box)

    # ---------- 交互 ----------
    def _choose(self, color: QColor):
        self._color = QColor(color)
        _remember_custom(self._color)              # 选过的颜色进自定义格
        self.accept()

    def _define_custom(self, *args):
        self._custom()

    def _custom(self):
        c = QColorDialog.getColor(self._color, self, tr("自定义颜色"))
        if c.isValid():
            self._choose(c)

    def selected(self) -> QColor:
        return QColor(self._color)


from version import APP_VERSION, AUTHOR, AUTHOR_EMAIL, VERSION_TITLE

# 色板：两行 20 色（红橙黄绿青蓝紫 + 灰阶），常用色一眼可选
PALETTE = ["#e53935", "#fb8c00", "#fdd835", "#43a047", "#00acc1",
           "#1e88e5", "#5e35b1", "#8e24aa", "#d81b60", "#6d4c41",
           "#ffffff", "#f5f5f5", "#bdbdbd", "#757575", "#424242",
           "#212121", "#000000", "#00e676", "#ff1744", "#ffea00"]

HANDLE_SIZE = 8      # 选中图形四角/四边句柄的显示大小（屏幕像素）
HANDLE_HIT = 11      # 句柄的点击容差

RAIL_WIDTH = 50      # 左侧工具条总宽（36 按钮 + 4+4 边距 + 6 滚动条）
RAIL_MIN_H = 64      # 工具条滚动区最小高度（约一个半按钮，窗口才能压得很矮）
RAIL_VISIBLE_SETTING = "editor_tool_rail"   # 「显示左侧工具条」开关
TAB_BAR_VISIBLE_SETTING = "editor_tab_bar_visible"  # 传统标签栏默认收起


class FlowLayout(QLayout):
    """可换行的水平布局：空间不够时自动把控件换到下一行。

    用来替代 QToolBar 做顶栏 —— QToolBar 在窗口变窄时会把放不下的控件
    吞进溢出"»"菜单，用户就找不到了；流式布局会直接换行，始终可见。
    """

    def __init__(self, parent=None, margin=0, spacing=6):
        super().__init__(parent)
        if parent is not None:
            self.setContentsMargins(margin, margin, margin, margin)
        self._spacing = spacing
        self._items = []

    def __del__(self):
        while self.count():
            self.takeAt(0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientations(Qt.Orientation(0))

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do_layout(self, rect, test_only):
        """逐行排布：同一行内**垂直居中**（不同高度的控件才能对齐），
        放不下就换行。"""
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        right = eff.right() + 1
        x, y = eff.x(), eff.y()
        line_height = 0
        line = []                      # [(item, sizeHint, x)]

        def place_line():
            nonlocal y, line_height
            for it, hint, ix in line:
                if not test_only:
                    iy = y + (line_height - hint.height()) // 2   # 垂直居中
                    it.setGeometry(QRect(QPoint(ix, iy), hint))
            y += line_height + self._spacing
            line.clear()
            line_height = 0

        for item in self._items:
            hint = item.sizeHint()
            if line and x + hint.width() > right:
                place_line()
                x = eff.x()
            line.append((item, hint, x))
            line_height = max(line_height, hint.height())
            x += hint.width() + self._spacing
        if line:
            for it, hint, ix in line:
                if not test_only:
                    iy = y + (line_height - hint.height()) // 2
                    it.setGeometry(QRect(QPoint(ix, iy), hint))
            y += line_height
        return max(self._spacing, y - rect.y() + m.bottom())


class _EditorTabBar(QTabBar):
    """支持悬停缩略图预览、中键关闭与右键菜单的现代化标签栏。"""

    middle_clicked = Signal(int)
    context_menu_requested = Signal(int, QPoint)
    tab_hovered = Signal(int, QPoint)
    tab_hover_left = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self._hover_idx = -1

    def _update_hover(self, local_pos: QPoint):
        idx = self.tabAt(local_pos)
        if idx >= 0:
            if idx != self._hover_idx:
                self._hover_idx = idx
                r = self.tabRect(idx)
                anchor = self.mapToGlobal(QPoint(r.left(), r.bottom() + 4))
                self.tab_hovered.emit(idx, anchor)
        elif self._hover_idx >= 0:
            self._hover_idx = -1
            self.tab_hover_left.emit()

    def event(self, e):
        et = e.type()
        if et == QEvent.ToolTip:
            idx = self.tabAt(e.pos())
            if idx >= 0:
                self._hover_idx = idx
                r = self.tabRect(idx)
                self.tab_hovered.emit(idx, self.mapToGlobal(QPoint(r.left(), r.bottom() + 4)))
                e.accept()
                return True
        elif et in (QEvent.HoverEnter, QEvent.HoverMove):
            self._update_hover(e.position().toPoint())
        elif et == QEvent.HoverLeave:
            self._hover_idx = -1
            self.tab_hover_left.emit()
        return super().event(e)

    def mouseMoveEvent(self, e):
        self._update_hover(e.position().toPoint())
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        self._hover_idx = -1
        self.tab_hover_left.emit()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        self._hover_idx = -1
        self.tab_hover_left.emit()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MiddleButton:
            idx = self.tabAt(e.position().toPoint())
            if idx >= 0:
                self.tab_hover_left.emit()
                self.middle_clicked.emit(idx)
                e.accept()
                return
        super().mouseReleaseEvent(e)

    def contextMenuEvent(self, e):
        idx = self.tabAt(e.pos())
        if idx >= 0:
            self.context_menu_requested.emit(idx, e.globalPos())
            e.accept()
            return
        super().contextMenuEvent(e)


class Canvas(QWidget):
    """底图 + 标注列表的绘制与交互。坐标均为图像像素坐标。"""

    shapes_changed = Signal()
    color_picked = Signal(QColor)
    zoom_changed = Signal(float)
    escape_idle = Signal()   # Esc 按下且画布无任何待取消状态
    selection_changed = Signal(object)   # 当前选中的图形（或 None）
    float_changed = Signal()   # 浮动粘贴的开始/固定/取消（宿主据此刷新菜单）
    context_action = Signal(str)   # 右键菜单请求：front/up/down/back/dup/rot15/rot0

    def __init__(self, pixmap: QPixmap | None = None, parent=None, *,
                 lazy_path: str | None = None, lazy_size=None,
                 lazy_dpr: float = 1.0, session_uid: str = "",
                 session_rev: int = 0):
        super().__init__(parent)
        self._session_uid = session_uid or uuid.uuid4().hex[:12]
        self._pixmap_rev = int(session_rev or 0)
        import time as _time
        self._created_at = _time.strftime("%Y-%m-%d %H:%M:%S")
        self._pinned = False             # 照片墙置顶（随会话缓存保存）
        self._thumb_cache = None
        self._thumb_rev = -1
        self._lazy_path = Path(lazy_path) if lazy_path else None
        self._session_file = Path(lazy_path) if lazy_path else None
        self._saved_rev = int(session_rev or 0) if lazy_path else -1
        if pixmap is not None:
            self._base_pixmap: QPixmap | None = QPixmap(pixmap)
            self._lazy_size = self._base_pixmap.size()
            # 保留截图自带的 devicePixelRatio：图形坐标统一用"图像物理像素"，
            # 画布控件尺寸用"逻辑像素"（物理 / dpr），这样 100% 缩放时
            # 1 个图像像素恰好落在 1 个屏幕物理像素上，不会被系统放大而发虚。
            self.dpr = float(self._base_pixmap.devicePixelRatio() or 1.0)
        else:
            self._base_pixmap = None
            w = int(lazy_size[0]) if lazy_size else 1
            h = int(lazy_size[1]) if lazy_size else 1
            self._lazy_size = QSize(max(1, w), max(1, h))
            self.dpr = float(lazy_dpr or 1.0)
        self.shapes: list = []
        # 拖动查看（平移画面）的状态
        self._panning = False
        self._space_pan = False          # 按住空格临时抓手
        self._pan_from = QPointF()
        self._pan_scroll = (0, 0)
        self._scroll_area = None
        self.setFocusPolicy(Qt.StrongFocus)     # 为了接空格键
        self.tool = "select"
        # 适应模式：窗口大小变化时自动重算缩放。
        # 用户一旦手动缩放（滚轮/按钮）就退出，免得打断他看细节。
        self.fit_mode = True
        self.color = QColor(PALETTE[0])
        self.pen_width = 3
        self.fill = False
        self.mosaic_blur = False
        self.highlight_rect = False
        self.font_size = 20
        self.step_diameter = 36        # 序号圆直径，独立于字号
        self.step_counter = 1

        self.zoom = 1.0
        self._current: Shape | None = None   # 正在拖拽中的图形
        self._drag_start = QPointF()
        self._dragging = False
        self._moving: Shape | None = None    # 选择模式下拖动的图形
        self._move_last = QPointF()
        self._move_snapshot = False
        self._selected: Shape | None = None
        self._resizing: tuple | None = None   # (shape, handle_index)
        self._crop_rect: QRectF | None = None
        self._hover_pos = None   # 取色放大镜用的光标位置（窗口坐标）

        self._undo_stack: list = []
        self._redo_stack: list = []

        # 浮动粘贴：把新截图贴到当前图上，先摆位置再固定（Enter 固定 / Esc 取消）
        self._float_pix: QPixmap | None = None
        self._float_rect_obj = QRectF()       # 权威尺寸：图像物理像素下的矩形
        self._float_aspect = 1.0              # 原始宽高比（Shift 等比时用）
        self._float_angle = 0.0               # 浮层旋转角（度，顺时针）
        self._float_from: QPointF | None = None    # 拖动时的抓取偏移
        self._float_handle: int | None = None      # 正在拖的句柄索引（8 = 旋转）
        # 粘贴图的外观（阴影/描边/圆角）——做指引时让贴上去的图"浮起来"
        self.float_style = {"shadow": False, "stroke": False, "radius": 0,
                            "stroke_color": "#ffffff", "stroke_width": 3}

        self._text_edit: QPlainTextEdit | None = None
        self._text_pos = QPointF()
        self._text_target = None      # 正在改的已有文字（None = 新建）
        self.font_family = ""         # 文字字体（空 = 默认微软雅黑）
        self.hotkey_hint = ""         # 当前生效的全局截图热键（帮助/提示里用）
        self.full_hotkey_hint = ""

        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self._apply_size()
        self.shapes_changed.connect(self._invalidate_thumbnail)
        self.float_changed.connect(self._invalidate_thumbnail)

    # ---------- 基础 ----------
    @property
    def base_pixmap(self) -> QPixmap:
        if self._base_pixmap is None:
            self.ensure_loaded()
        return self._base_pixmap

    @base_pixmap.setter
    def base_pixmap(self, value: QPixmap):
        self._base_pixmap = value
        self._pixmap_rev += 1
        self._invalidate_thumbnail()
        self._lazy_path = None
        if value is not None and not value.isNull():
            self._lazy_size = value.size()

    def _invalidate_thumbnail(self):
        """底图或标注变化后，照片墙和标签预览都要重新生成。"""
        self._thumb_cache = None
        self._thumb_rev = -1

    def is_loaded(self) -> bool:
        return self._base_pixmap is not None

    def image_size(self) -> QSize:
        if self._base_pixmap is not None:
            return self._base_pixmap.size()
        return QSize(self._lazy_size)

    def thumbnail_pixmap(self, max_w: int = 280, max_h: int = 190) -> QPixmap:
        """生成/复用含标注的缩略图；未编辑懒加载图仍按目标尺寸快速解码。"""
        if self._thumb_cache is not None and self._thumb_rev == self._pixmap_rev:
            return self._thumb_cache
        pix = QPixmap()
        if self.shapes or self._float_pix is not None:
            # 直接在小图上绘制标注；懒加载历史图只按缩略图尺寸解码，
            # 不再“完整渲染几千像素原图 → 再缩小”。
            pix = self._render_thumbnail(max_w, max_h)
        elif self._base_pixmap is not None and not self._base_pixmap.isNull():
            pix = self._base_pixmap.scaled(
                max_w, max_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        else:
            path = self._lazy_path or self._session_file
            if path is not None:
                with _session_lock:
                    if path.exists():
                        reader = QImageReader(str(path))
                        sz = reader.size()
                        if sz.isValid() and sz.width() > 0 and sz.height() > 0:
                            scaled = sz.scaled(max_w, max_h, Qt.KeepAspectRatio)
                            reader.setScaledSize(scaled)
                        img = reader.read()
                        if img.isNull():
                            img = QImage(str(path))
                        if not img.isNull():
                            pix = QPixmap.fromImage(img).scaled(
                                max_w, max_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        if not pix.isNull():
            pix.setDevicePixelRatio(1.0)
            self._thumb_cache = pix
            self._thumb_rev = self._pixmap_rev
        return pix

    def _render_thumbnail(self, max_w: int, max_h: int) -> QPixmap:
        """在缩略图尺寸上重建底图+标注；懒加载时避免解码完整原图。"""
        original = self.image_size()
        img = QImage()
        path = self._lazy_path or self._session_file
        if self._base_pixmap is None and path is not None:
            with _session_lock:
                if path.exists():
                    reader = QImageReader(str(path))
                    sz = reader.size()
                    if sz.isValid() and sz.width() > 0 and sz.height() > 0:
                        original = sz
                        reader.setScaledSize(sz.scaled(
                            max_w, max_h, Qt.KeepAspectRatio))
                    img = reader.read()
        else:
            source = self.base_pixmap.toImage()
            if not source.isNull():
                original = source.size()
                img = source.scaled(max_w, max_h, Qt.KeepAspectRatio,
                                    Qt.SmoothTransformation)
        if img.isNull():
            # 读文件失败才走兼容兜底；正常路径不会先创建全尺寸渲染图。
            return self.render_result().scaled(
                max_w, max_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        img = img.convertToFormat(QImage.Format_ARGB32_Premultiplied)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        if original.width() > 0 and original.height() > 0:
            sx = img.width() / original.width()
            sy = img.height() / original.height()
            p.scale(sx, sy)
        else:
            sx = sy = 1.0
        self._thumbnail_direct = (img, sx, sy)
        try:
            for shape in self.shapes:
                self._draw_shape(p, shape)
            if self._float_pix is not None:
                self._draw_float(p)
        finally:
            self._thumbnail_direct = None
            p.end()
        return QPixmap.fromImage(img)

    def ensure_loaded(self):
        if self._base_pixmap is not None:
            return
        pix = QPixmap()
        path = self._lazy_path or self._session_file
        if path is not None:
            with _session_lock:
                if path.exists():
                    img = QImage(str(path))
                    if not img.isNull():
                        pix = QPixmap.fromImage(img)
                        pix.setDevicePixelRatio(self.dpr)
        if pix.isNull():
            pix = QPixmap(self._lazy_size)
            pix.fill(QColor(24, 26, 32))
            pix.setDevicePixelRatio(self.dpr)
        self._base_pixmap = pix
        self._lazy_size = pix.size()

    def _apply_size(self):
        """画布逻辑尺寸 = 图像物理像素 / dpr × 缩放。"""
        sz = self.image_size()
        self.setFixedSize(max(1, round(sz.width() / self.dpr * self.zoom)),
                          max(1, round(sz.height() / self.dpr * self.zoom)))

    def to_image(self, widget_pos) -> QPointF:
        """控件坐标 → 图像物理像素坐标。"""
        return QPointF(widget_pos.x() * self.dpr / self.zoom,
                       widget_pos.y() * self.dpr / self.zoom)

    def to_widget(self, image_pos) -> QPointF:
        """图像物理像素坐标 → 控件坐标（paintEvent 里变换的逆）。

        这两个函数必须严格互逆 —— 否则鼠标位置和图形落点会错开，
        系统缩放不是 100% 时表现为"画图不跟手"。
        """
        return QPointF(image_pos.x() * self.zoom / self.dpr,
                       image_pos.y() * self.zoom / self.dpr)

    def clamp(self, p: QPointF) -> QPointF:
        r = QRectF(self.base_pixmap.rect())
        return QPointF(min(max(p.x(), r.left()), r.right()),
                       min(max(p.y(), r.top()), r.bottom()))

    # ---------- 撤销 / 重做 ----------
    def _snapshot(self):
        return (QPixmap(self.base_pixmap), clone_shapes(self.shapes),
                self.step_counter)

    def push_undo(self):
        self._undo_stack.append(self._snapshot())
        if len(self._undo_stack) > 60:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def undo(self):
        if not self._undo_stack:
            return
        self._redo_stack.append(self._snapshot())
        self._restore(self._undo_stack.pop())

    def redo(self):
        if not self._redo_stack:
            return
        self._undo_stack.append(self._snapshot())
        self._restore(self._redo_stack.pop())

    def _restore(self, snap):
        self.base_pixmap, self.shapes, self.step_counter = snap
        self.base_pixmap = QPixmap(self.base_pixmap)
        self.shapes = clone_shapes(self.shapes)
        self._selected = None
        self._crop_rect = None
        self._apply_size()
        self.update()
        self.shapes_changed.emit()

    # ---------- 鼠标交互 ----------
    # ---------- 拖动查看（放大后平移画面）----------
    def scroll_area(self):
        """找到承载自己的 QScrollArea（add_canvas 里会存一份引用）。"""
        area = getattr(self, "_scroll_area", None)
        if area is not None:
            return area
        w = self.parent()
        while w is not None:
            if isinstance(w, QScrollArea):
                return w
            w = w.parent()
        return None

    def _pan_begin(self, e):
        """开始拖动：记下按下位置与当时的滚动量。"""
        area = self.scroll_area()
        if area is None:
            return False
        self._panning = True
        self._pan_from = e.position()
        self._pan_scroll = (area.horizontalScrollBar().value(),
                            area.verticalScrollBar().value())
        self._pan_moved = False
        self.setCursor(Qt.ClosedHandCursor)
        return True

    def _pan_update(self, e) -> bool:
        """拖动中：把鼠标位移反向加到滚动条上。"""
        if not self._panning:
            return False
        area = self.scroll_area()
        if area is None:
            return False
        d = e.position() - self._pan_from
        if abs(d.x()) > 1 or abs(d.y()) > 1:
            self._pan_moved = True
        area.horizontalScrollBar().setValue(int(self._pan_scroll[0] - d.x()))
        area.verticalScrollBar().setValue(int(self._pan_scroll[1] - d.y()))
        return True

    def _pan_end(self):
        was = self._panning
        self._panning = False
        self.set_tool_cursor()
        return was

    def can_pan(self) -> bool:
        """当前是否处于"拖动能平移"的状态（抓手工具 / 按住空格）。"""
        return self.tool == "pan" or self._space_pan

    def set_tool_cursor(self):
        """按当前工具设置鼠标形状。"""
        if self.tool == "pan" or self._space_pan:
            self.setCursor(Qt.ClosedHandCursor if self._panning
                           else Qt.OpenHandCursor)
        elif self.tool == "select":
            self.setCursor(Qt.ArrowCursor)
        else:
            self.setCursor(Qt.CrossCursor)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self._space_pan = False
            if not self._panning:
                self.set_tool_cursor()
            e.accept()
            return
        super().keyReleaseEvent(e)

    def mousePressEvent(self, e):
        self._commit_text()
        # 中键：任何工具下都能拖动画面（以前这里直接 return，中键其实没用）
        if e.button() == Qt.MiddleButton:
            self._pan_begin(e)
            e.accept()
            return
        if e.button() != Qt.LeftButton:
            return
        # 抓手工具 / 按住空格：左键拖动 = 平移画面
        if self.can_pan():
            self._pan_begin(e)
            e.accept()
            return
        pos = self.clamp(self.to_image(e.position()))
        self._drag_start = pos
        self._dragging = True

        # 浮动粘贴：任何工具下都能拖/缩/转它（临时摆放状态，优先于画笔工具）
        if self._float_pix is not None:
            hit = max(8.0, (HANDLE_HIT + 2) / max(0.2, self.zoom))
            for i, hp in enumerate(self.float_handles()):
                if (abs(hp.x() - pos.x()) <= hit and abs(hp.y() - pos.y()) <= hit):
                    self._float_handle = i        # 0~7 缩放，8 = 旋转
                    self._float_from = None
                    self._dragging = False
                    e.accept()
                    return
            if self.float_rect().contains(self.float_local(pos)):
                self._float_from = self.float_local(pos) - self._float_rect_obj.topLeft()
                self._dragging = False
                e.accept()
                return

        if self.tool == "select":
            self._resizing = None
            # 先看是否点在缩放/旋转句柄上（优先于选中/移动）
            if self._selected is not None:
                hit = HANDLE_HIT * self.dpr / self.zoom + 2
                for i, hp in enumerate(self._selected.rotated_handles()):
                    if (abs(hp.x() - pos.x()) <= hit and abs(hp.y() - pos.y()) <= hit):
                        self.push_undo()
                        self._resizing = (self._selected, i)
                        self._dragging = False
                        self.update()
                        return
            self._moving = None
            self._selected = None
            self._move_snapshot = False
            tol = 6.0 * self.dpr / self.zoom
            for shape in reversed(self.shapes):  # 最上层优先
                # 命中判定要在图形**自身坐标**里做（旋转过的图形点不准会很难选）
                if shape.contains(shape.world_to_local(pos), tol):
                    self._selected = shape
                    self._moving = shape
                    self._move_last = pos
                    break
            self.selection_changed.emit(self._selected)
            self.update()
            return

        if self.tool == "crop":
            self._crop_rect = QRectF(pos, pos)
            self.update()
            return

        if self.tool == "pick":
            img = self.base_pixmap.toImage()
            c = img.pixelColor(int(pos.x()), int(pos.y()))
            self.color = c
            self.color_picked.emit(c)
            self._dragging = False
            return

        if self.tool == "text":
            self._open_text_editor(pos)
            self._dragging = False
            return

        if self.tool == "step":
            self.push_undo()
            n = self.next_step_number()
            self.shapes.append(StepShape(self.color, self.pen_width, pos,
                                         n, self.font_size,
                                         self.step_diameter))
            self.step_counter = n + 1
            self._dragging = False
            self.update()
            self.shapes_changed.emit()
            return

        if self.tool == "pen":
            self._current = PenShape(self.color, self.pen_width, [pos])
        elif self.tool == "rect":
            self._current = RectShape(self.color, self.pen_width, QRectF(pos, pos), fill=self.fill)
        elif self.tool == "ellipse":
            self._current = EllipseShape(self.color, self.pen_width, QRectF(pos, pos), fill=self.fill)
        elif self.tool == "line":
            self._current = LineShape(self.color, self.pen_width, pos, pos)
        elif self.tool == "arrow":
            self._current = ArrowShape(self.color, self.pen_width, pos, pos)
        elif self.tool == "highlight":
            if self.highlight_rect:
                self._current = HighlightShape(self.color, self.pen_width, rect=QRectF(pos, pos))
            else:
                self._current = HighlightShape(self.color, self.pen_width, points=[pos])
        elif self.tool == "mosaic":
            self._current = MosaicShape(self.color, self.pen_width, QRectF(pos, pos), blur=self.mosaic_blur)
        self.update()

    def mouseMoveEvent(self, e):
        if self._pan_update(e):                 # 拖动查看优先
            return
        self._hover_pos = e.position()
        if self.tool == "pick":
            self.update()  # 刷新取色放大镜
        pos = self.clamp(self.to_image(e.position()))
        # 拖动/缩放/旋转中的浮动粘贴
        if self._float_pix is not None and self._float_handle is not None:
            if self._float_handle == 8:
                self.rotate_float_to(pos)
            elif self._float_angle:
                # 转过之后：角手柄绕中心等比缩放，边的靠自身坐标处理
                c = self._float_rect_obj.center()
                if self._float_handle in (0, 2, 4, 6):
                    d0 = math.hypot(self._float_rect_obj.width(),
                                    self._float_rect_obj.height()) / 2.0
                    d1 = math.hypot(pos.x() - c.x(), pos.y() - c.y())
                    if d0 > 0.5 and d1 > 0.5:
                        self.scale_float(d1 / d0)
                else:
                    self.resize_float_by_handle(self._float_handle,
                                                self.float_local(pos),
                                                bool(e.modifiers() & Qt.ShiftModifier))
            else:
                self.resize_float_by_handle(self._float_handle, pos,
                                            bool(e.modifiers() & Qt.ShiftModifier))
            self.update()
            return
        if self._float_pix is not None and self._float_from is not None:
            top_left = self.float_local(pos) - self._float_from
            self._float_rect_obj = QRectF(top_left, self._float_rect_obj.size())
            self.update()
            return
        # 悬停在浮动图上时给"可拖动"的光标
        if self._float_pix is not None:
            over = self.float_rect().contains(self.float_local(pos))
            self.setCursor(Qt.SizeAllCursor if over else Qt.ArrowCursor)
            if over:
                return
        if self.tool == "select" and self._resizing is not None:
            shape, index = self._resizing
            shape.apply_rotation_and_resize(
                index, pos, bool(e.modifiers() & Qt.ShiftModifier))
            self.update()
            return
        if self.tool == "select" and self._moving is not None:
            if not self._move_snapshot:
                self.push_undo()  # 移动开始前记录一次快照
                self._move_snapshot = True
            d = pos - self._move_last
            self._moving.move_by(d.x(), d.y())
            self._move_last = pos
            self.update()
            return
        if self.tool == "crop" and self._dragging and self._crop_rect is not None:
            self._crop_rect = QRectF(self._drag_start, pos)
            self.update()
            return
        if not self._dragging or self._current is None:
            return
        cur = self._current
        if isinstance(cur, PenShape) or (isinstance(cur, HighlightShape) and cur.points is not None):
            p_next = pos
            if isinstance(cur, HighlightShape) and (e.modifiers() & Qt.ShiftModifier) and cur.points:
                # 自由笔触按住 Shift：锁定水平/垂直直线，划单行文本也笔直
                p0 = cur.points[0]
                if abs(pos.x() - p0.x()) >= abs(pos.y() - p0.y()):
                    p_next = QPointF(pos.x(), p0.y())
                else:
                    p_next = QPointF(p0.x(), pos.y())
            cur.add_point(p_next)
        elif isinstance(cur, LineShape):
            p2 = pos
            if e.modifiers() & Qt.ShiftModifier:  # 锁定 45° 方向
                d = p2 - self._drag_start
                ang = round(math.atan2(d.y(), d.x()) / (math.pi / 4))
                length = math.hypot(d.x(), d.y())
                p2 = self._drag_start + QPointF(
                    length * math.cos(ang * math.pi / 4),
                    length * math.sin(ang * math.pi / 4))
            cur.p2 = p2
        else:  # 矩形类
            rect = QRectF(self._drag_start, pos)
            if e.modifiers() & Qt.ShiftModifier:  # 正方形
                side = max(abs(rect.width()), abs(rect.height()))
                sx = side if pos.x() >= self._drag_start.x() else -side
                sy = side if pos.y() >= self._drag_start.y() else -side
                rect = QRectF(self._drag_start,
                              self._drag_start + QPointF(sx, sy))
            cur.rect = rect.normalized()
        self.update()

    def leaveEvent(self, e):
        if self._hover_pos is not None:
            self._hover_pos = None
            if self.tool == "pick":
                self.update()
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._float_from is not None or self._float_handle is not None:
            self._float_from = None            # 松开：浮动图就停在当前位置/大小
            self._float_handle = None
            e.accept()
            return
        if self._panning and (e.button() in (Qt.MiddleButton, Qt.LeftButton)):
            self._pan_end()
            e.accept()
            return
        if e.button() != Qt.LeftButton:
            return
        if self.tool == "select":
            self._moving = None
            self._move_snapshot = False
            self._resizing = None
            self.shapes_changed.emit()
            return
        if self.tool == "crop":
            self._dragging = False
            return
        if self._current is not None:
            # 过滤掉过小的误触
            br = self._current.bounding_rect()
            is_freehand = isinstance(self._current, PenShape) or (
                isinstance(self._current, HighlightShape) and self._current.points is not None
            )
            too_small = (not is_freehand and br.width() < 3 and br.height() < 3)
            if is_freehand and len(self._current.points) < 2:
                too_small = True
            if not too_small:
                self.push_undo()
                self.shapes.append(self._current)
                self.shapes_changed.emit()
            self._current = None
        self._dragging = False
        self.update()

    def mouseDoubleClickEvent(self, e):
        if self._float_pix is not None:        # 双击 = 固定（和 Enter 等价）
            self.commit_float()
            return
        if self.tool == "crop":
            self.apply_crop()
            return
        # 双击已有文字 = 改文字（以前只能删掉重写）
        pos = self.to_image(e.position())
        for shape in reversed(self.shapes):
            if isinstance(shape, TextShape) and shape.contains(
                    shape.world_to_local(pos), 6 / self.zoom):
                self._selected = shape
                self.selection_changed.emit(shape)
                self._open_text_editor(shape.pos, target=shape)
                self.update()
                return

    def contextMenuEvent(self, e):
        """右键菜单：若右击落在某个图形上则自动先选中它。"""
        pos = self.clamp(self.to_image(e.pos()))
        tol = 6.0 * self.dpr / self.zoom
        if self._selected is None or not self._selected.contains(self._selected.world_to_local(pos), tol):
            for shape in reversed(self.shapes):
                if shape.contains(shape.world_to_local(pos), tol):
                    self._selected = shape
                    self.selection_changed.emit(shape)
                    self.update()
                    break
        menu = QMenu(self)
        has_sel = self._selected is not None and self._selected in self.shapes
        if self._float_pix is not None:
            menu.addAction(tr("固定粘贴的图"), self.commit_float)
            menu.addAction(tr("取消粘贴"), self.cancel_float)
            menu.addSeparator()
        if has_sel:
            menu.addAction(tr("置于顶层"),
                           lambda: self._emit_ctx("front"))
            menu.addAction(tr("上移一层"), lambda: self._emit_ctx("up"))
            menu.addAction(tr("下移一层"), lambda: self._emit_ctx("down"))
            menu.addAction(tr("置于底层"), lambda: self._emit_ctx("back"))
            menu.addSeparator()
            menu.addAction(tr("再制一个"), lambda: self._emit_ctx("dup"))
            if isinstance(self._selected, TextShape):
                menu.addAction(tr("修改文字…"),
                               lambda: self._emit_ctx("edit_text"))
            menu.addAction(tr("旋转 15°"), lambda: self._emit_ctx("rot15"))
            menu.addAction(tr("摆正（0°）"), lambda: self._emit_ctx("rot0"))
            menu.addSeparator()
            menu.addAction(tr("删除"), lambda: self._emit_ctx("del"))
        if menu.isEmpty():
            menu.addAction(tr("撤销"), self.undo)
            menu.addAction(tr("重做"), self.redo)
        menu.exec(e.globalPos())

    # ---------- 序号（步骤） ----------
    def step_shapes(self) -> list:
        """当前画布上的序号，按现有编号排序。"""
        return sorted((s for s in self.shapes if isinstance(s, StepShape)),
                      key=lambda s: s.number)

    def next_step_number(self) -> int:
        """下一个序号 = 现有最大 + 1（删掉尾部自然"续上"，删掉中间先重排）。"""
        steps = self.step_shapes()
        return steps[-1].number + 1 if steps else 1

    def renumber_steps(self):
        """序号重排：按现有编号顺序压成 1..n，并同步计数器。

        用户要的是"删掉 4 之后 5,6 自动变 4,5；删掉 6 之后再标还是 6"。
        删除动作已经 push_undo() 过，所以重排与删除同属一步撤销。
        """
        steps = self.step_shapes()
        for i, s in enumerate(steps, 1):
            s.number = i
        self.step_counter = len(steps) + 1

    def _emit_ctx(self, what: str):
        """画布右键菜单 → 交给宿主执行（宿主管撤销栈与状态栏提示）。"""
        if what == "del" and self._selected is not None:
            self.push_undo()
            removed = self._selected
            self.shapes.remove(removed)
            self._selected = None
            if isinstance(removed, StepShape):
                self.renumber_steps()      # 删掉序号 → 后面的自动补上
            self.selection_changed.emit(None)
            self.update()
            self.shapes_changed.emit()
            return
        self.context_action.emit(what)

    def keyPressEvent(self, e):
        # 方向键微调：选中的图形 1px，按 Shift 10px（画指引时对齐很有用）
        step = 10.0 if (e.modifiers() & Qt.ShiftModifier) else 1.0
        deltas = {Qt.Key_Left: (-step, 0.0), Qt.Key_Right: (step, 0.0),
                  Qt.Key_Up: (0.0, -step), Qt.Key_Down: (0.0, step)}
        if e.key() in deltas:
            if self._float_pix is not None:
                dx, dy = deltas[e.key()]
                self._float_rect_obj.translate(dx, dy)
                self.update()
                e.accept()
                return
            if self._selected is not None and self._selected in self.shapes:
                dx, dy = deltas[e.key()]
                self.push_undo()               # 每次微调都能撤销
                self._selected.move_by(dx, dy)
                self.update()
                self.shapes_changed.emit()
                e.accept()
                return
        # 浮动粘贴：Enter 固定 / Esc 取消（要排在其它 Esc 处理之前，
        # 否则会直接把编辑器关掉）
        if self._float_pix is not None:
            if e.key() in (Qt.Key_Return, Qt.Key_Enter):
                self.commit_float()
                e.accept()
                return
            if e.key() == Qt.Key_Escape:
                self.cancel_float()
                e.accept()
                return
        # 按住空格 = 临时抓手（和 Photoshop 一致，松开恢复原工具）
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self._space_pan = True
            self.set_tool_cursor()
            e.accept()
            return
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            if self._selected is not None and self._selected in self.shapes:
                self.push_undo()
                removed = self._selected
                self.shapes.remove(removed)
                self._selected = None
                if isinstance(removed, StepShape):
                    self.renumber_steps()  # 删掉序号 → 后面的自动补上
                self.selection_changed.emit(None)
                self.update()
                self.shapes_changed.emit()
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            if self.tool == "crop":
                self.apply_crop()
            return
        if e.key() == Qt.Key_Escape:
            # 分层取消：文字输入 → 裁剪框 → 选中图形 → 绘制中 → 都空闲则请求关闭窗口
            if self._text_edit is not None:
                self._cancel_text()
            elif self._crop_rect is not None:
                self._crop_rect = None
                self.update()
            elif self._selected is not None:
                self._selected = None
                self.selection_changed.emit(None)
                self.update()
            elif self._current is not None:
                self._current = None
                self._dragging = False
                self.update()
            else:
                self.escape_idle.emit()
            return
        super().keyPressEvent(e)

    # ---------- 文字输入 ----------
    def _open_text_editor(self, pos: QPointF, target=None):
        """打开行内文字输入（紧凑自适应大小 + 小号提示条）。"""
        self._text_pos = pos
        self._text_target = target
        edit = _MultilineTextEdit(self)
        edit.setPlaceholderText(tr("输入文字…"))
        edit.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        edit.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        font = edit.font()
        size = int(getattr(target, "font_size", self.font_size) or self.font_size)
        scale = self.zoom / max(0.5, self.dpr)
        px_size = max(12, int(size * scale))
        font.setPixelSize(px_size)
        fam = getattr(target, "family", "") or getattr(self, "font_family", "")
        if fam:
            font.setFamily(fam)
        edit.setFont(font)
        txt_col = getattr(target, "color", self.color)
        lum = 0.299 * txt_col.red() + 0.587 * txt_col.green() + 0.114 * txt_col.blue()
        bg_rgba = "rgba(22, 24, 30, 225)" if lum > 170 else "rgba(255, 255, 255, 235)"
        edit.setStyleSheet(
            f"color: {txt_col.name()}; background: {bg_rgba};"
            f"border: 1px dashed {current_theme()['accent']}; border-radius: 5px; padding: 3px 6px;")

        wpos = self.to_widget(pos)
        if target is not None:
            edit.setPlainText(str(target.text))
            edit.selectAll()

        fixed_bw = float(getattr(target, "box_width", 0.0) or 0.0)
        if fixed_bw > 0:
            edit.setLineWrapMode(QPlainTextEdit.WidgetWidth)

        def _fit_box():
            fm = edit.fontMetrics()
            lines = (edit.toPlainText() or tr("输入文字…")).split("\n")
            tw = max((fm.horizontalAdvance(ln) for ln in lines), default=80)
            line_h = fm.lineSpacing()
            if fixed_bw > 0:
                bw = max(60, min(max(180, self.width() - 16), int(round(fixed_bw * scale)) + 18))
                doc_h = int(round(edit.document().size().height() * line_h + 14))
                bh = max(line_h + 12, min(max(120, self.height() - 16), doc_h))
            else:
                bw = max(110, min(max(180, self.width() - 16), tw + 28))
                bh = max(line_h + 12, min(max(120, self.height() - 16), line_h * len(lines) + 14))
            bx = int(min(max(2, wpos.x()), max(2, self.width() - bw - 2)))
            by = int(min(max(2, wpos.y()), max(2, self.height() - bh - 2)))
            edit.setGeometry(bx, by, bw, bh)
            if getattr(self, "_text_hint", None) is not None:
                hw = self._text_hint.width()
                hh = self._text_hint.height()
                hx = int(min(max(2, bx), max(2, self.width() - hw - 2)))
                hy = by + bh + 4 if by + bh + hh + 6 <= self.height() else max(2, by - hh - 4)
                self._text_hint.move(hx, hy)

        # 独立 11px 小号提示条，避免随字号放大挡住画面
        hint = QLabel(tr("Enter 确认 · Shift+Enter 换行 · Esc 取消"), self)
        hint.setStyleSheet(
            f"background: {current_theme()['surface_2']}; color: {current_theme()['text_dim']};"
            f"border: 1px solid {current_theme()['border']}; border-radius: 4px;"
            "font-size: 11px; padding: 2px 6px;")
        hint.adjustSize()
        self._text_hint = hint

        _fit_box()
        edit.textChanged.connect(_fit_box)
        edit.commit_requested.connect(self._commit_text)
        edit.cancel_requested.connect(self._cancel_text)
        edit.show()
        hint.show()
        edit.setFocus()
        self._text_edit = edit

    def _clear_text_hint(self):
        hint = getattr(self, "_text_hint", None)
        if hint is not None:
            self._text_hint = None
            hint.deleteLater()

    def _cancel_text(self):
        """丢弃正在输入的文字。"""
        self._clear_text_hint()
        if self._text_edit is None:
            return
        edit = self._text_edit
        self._text_edit = None
        edit.blockSignals(True)   # 防止 editingFinished 触发提交
        edit.deleteLater()

    def _commit_text(self):
        self._clear_text_hint()
        if self._text_edit is None:
            return
        edit = self._text_edit
        target = getattr(self, "_text_target", None)
        self._text_edit = None
        self._text_target = None
        text = edit.toPlainText().strip()
        edit.deleteLater()
        if target is not None:                 # 改已有文字
            if not text:
                self.push_undo()
                if target in self.shapes:
                    self.shapes.remove(target)
                    if self._selected is target:
                        self._selected = None
                        self.selection_changed.emit(None)
                self.update()
                self.shapes_changed.emit()
                return
            if text != target.text:
                self.push_undo()
                target.text = text
                self.update()
                self.shapes_changed.emit()
            return
        if text:
            self.push_undo()
            self.shapes.append(TextShape(self.color, self.pen_width, self._text_pos,
                                         text, self.font_size,
                                         getattr(self, "font_family", "")))
            self.update()
            self.shapes_changed.emit()

    # ---------- 裁剪 ----------
    def apply_crop(self):
        if self._crop_rect is None:
            return
        r = self._crop_rect.normalized().toAlignedRect().intersected(
            self.base_pixmap.rect())
        if r.width() < 10 or r.height() < 10:
            self._crop_rect = None
            self.update()
            return
        self.push_undo()
        cropped = self.base_pixmap.copy(r)
        cropped.setDevicePixelRatio(self.dpr)
        self.base_pixmap = cropped
        kept = []
        for shape in self.shapes:
            shape.translate(-r.x(), -r.y())
            if shape.bounding_rect().intersects(QRectF(self.base_pixmap.rect())):
                kept.append(shape)
        self.shapes = kept
        self._crop_rect = None
        self._selected = None
        self._apply_size()
        self.update()
        self.shapes_changed.emit()

    def cancel_crop(self):
        self._crop_rect = None
        self.update()

    # ---------- 加边框（FSCapture 的「特效 → 边缘」）----------
    def apply_border(self, settings: dict, push_undo: bool = True) -> bool:
        """在图片四周加边框：底图变大，已有标注整体平移。

        和水印不同，边框是在**图片外面**加一圈（输出图更大），所以改的是
        base_pixmap；走撤销栈，加错了 Ctrl+Z 就能回去。
        """
        from border import border_padding, render_border
        left, top, _right, _bottom = border_padding(settings)
        if left + top == 0:
            return False
        if push_undo:
            self.push_undo()
        self.base_pixmap = render_border(self.base_pixmap, settings)
        self.base_pixmap.setDevicePixelRatio(self.dpr)
        for shape in self.shapes:
            shape.translate(left, top)
        self._crop_rect = None
        self._selected = None
        self._apply_size()
        self.update()
        self.shapes_changed.emit()
        return True

    # ---------- 序号大小 ----------
    def selected_step(self):
        """当前选中的序号图形（没有则返回 None）。"""
        return self._selected if isinstance(self._selected, StepShape) else None

    def resize_selected_step(self, diameter: float, push_undo: bool = True):
        step = self.selected_step()
        if step is None:
            return False
        if abs(step.diameter - diameter) < 0.5:
            return False
        if push_undo:
            self.push_undo()
        step.set_diameter(diameter)
        self.update()
        self.shapes_changed.emit()
        return True

    # ---------- 缩放 ----------
    def set_zoom(self, zoom: float):
        # 任何"显式指定缩放"都算脱离适应模式（适应操作自己会再置回 True）
        self.fit_mode = False
        self.zoom = min(4.0, max(0.1, zoom))
        self._apply_size()
        self.update()
        self.zoom_changed.emit(self.zoom)

    # ---------- 浮动粘贴（把新截图贴到当前图上编辑） ----------
    def has_float(self) -> bool:
        return self._float_pix is not None

    def float_rect(self) -> QRectF:
        """浮动图在"图像物理像素"坐标下的矩形。"""
        return QRectF(self._float_rect_obj)

    def float_scale(self) -> float:
        """当前缩放倍数（1.0 = 原始像素大小），按宽度算。"""
        if self._float_pix is None or self._float_pix.width() <= 0:
            return 1.0
        return self._float_rect_obj.width() / self._float_pix.width()

    def float_handles(self) -> list:
        """浮动图的 8 个缩放手柄 + 1 个旋转手柄（最后一个是旋转）。

        顺序与 Shape.handles() 一致：0左上 1上中 2右上 3右中 4右下 5下中
        6左下 7左中；第 8 个是顶边外侧的旋转手柄。**都跟着旋转角走**。
        """
        if self._float_pix is None:
            return []
        r = self._float_rect_obj
        x0, y0, x1, y1 = r.left(), r.top(), r.right(), r.bottom()
        cx = (x0 + x1) / 2.0
        local = [QPointF(x0, y0), QPointF(cx, y0), QPointF(x1, y0),
                 QPointF(x1, (y0 + y1) / 2.0), QPointF(x1, y1),
                 QPointF(cx, y1), QPointF(x0, y1), QPointF(x0, (y0 + y1) / 2.0)]
        c = r.center()
        rad = math.radians(self._float_angle)
        pts = []
        for p in local:
            if not self._float_angle:
                pts.append(QPointF(p))
                continue
            dx, dy = p.x() - c.x(), p.y() - c.y()
            pts.append(QPointF(c.x() + dx * math.cos(rad) - dy * math.sin(rad),
                               c.y() + dx * math.sin(rad) + dy * math.cos(rad)))
        # 旋转手柄：从"旋转后的上边中点"再往外一点
        top_mid = QPointF((pts[0].x() + pts[2].x()) / 2.0,
                          (pts[0].y() + pts[2].y()) / 2.0)
        dist = max(18.0, r.height() * 0.12)
        pts.append(QPointF(top_mid.x() + math.sin(rad) * dist,
                           top_mid.y() - math.cos(rad) * dist))
        return pts

    def float_corners(self) -> list:
        """浮层旋转后的四角（左上、右上、右下、左下）——虚线框按它画。"""
        r = self._float_rect_obj
        pts = [r.topLeft(), r.topRight(), r.bottomRight(), r.bottomLeft()]
        if not self._float_angle:
            return [QPointF(p) for p in pts]
        c = r.center()
        rad = math.radians(self._float_angle)
        out = []
        for p in pts:
            dx, dy = p.x() - c.x(), p.y() - c.y()
            out.append(QPointF(c.x() + dx * math.cos(rad) - dy * math.sin(rad),
                               c.y() + dx * math.sin(rad) + dy * math.cos(rad)))
        return out

    def float_local(self, pos: QPointF) -> QPointF:
        """世界坐标 → 浮层自身坐标（把点按旋转角反向转回来）。"""
        if not self._float_angle:
            return QPointF(pos)
        c = self._float_rect_obj.center()
        rad = math.radians(-self._float_angle)
        dx, dy = pos.x() - c.x(), pos.y() - c.y()
        return QPointF(c.x() + dx * math.cos(rad) - dy * math.sin(rad),
                       c.y() + dx * math.sin(rad) + dy * math.cos(rad))

    def rotate_float_to(self, pos: QPointF) -> bool:
        """把旋转手柄拖到 pos：让浮层的"上边"朝向这个方向。"""
        if self._float_pix is None:
            return False
        c = self._float_rect_obj.center()
        dx, dy = pos.x() - c.x(), pos.y() - c.y()
        if abs(dx) < 0.5 and abs(dy) < 0.5:
            return False
        self._float_angle = math.degrees(math.atan2(dx, -dy)) % 360.0
        self.update()
        return True

    def _float_anchor(self) -> QRectF:
        """浮动图的默认落点：**当前看得见**的那块区域的中心。

        不能直接用整图中心：滚动长截图动辄几千像素高，图心多半在屏幕外，
        贴上去等于看不见。滚动区拿不到（未嵌入时）就退回图心。
        """
        pix = self._float_pix
        w = float(pix.width())
        h = float(pix.height())
        # 比底图还大就先缩到能看全（否则一贴上去半个图在画布外，很难摆）
        bw, bh = self.base_pixmap.width(), self.base_pixmap.height()
        if w > bw * 0.9 or h > bh * 0.9:
            k = min(bw * 0.6 / max(1.0, w), bh * 0.6 / max(1.0, h))
            w, h = w * k, h * k
        cx = bw / 2.0
        cy = bh / 2.0
        area = self._scroll_area
        try:
            if area is not None:
                vp = area.viewport()
                center_in_canvas = self.mapFrom(vp, vp.rect().center())
                center_img = self.to_image(QPointF(center_in_canvas))
                cx, cy = center_img.x(), center_img.y()
        except Exception:                          # noqa: BLE001
            pass
        x = min(max(cx - w / 2.0, 0.0), max(0.0, bw - w))
        y = min(max(cy - h / 2.0, 0.0), max(0.0, bh - h))
        return QRectF(x, y, w, h)

    def start_float(self, pixmap: QPixmap) -> bool:
        """把一张图变成"可拖动的浮动层"，等用户摆好位置再固定。

        贴上去先不动底图（所以不占撤销栈），Enter/双击才合成进底图。
        """
        if pixmap is None or pixmap.isNull() or self.base_pixmap is None:
            return False
        pix = QPixmap(pixmap)
        pix.setDevicePixelRatio(1.0)      # 统一按图像物理像素处理
        self._float_pix = pix
        self._float_aspect = (pix.width() / pix.height()) if pix.height() else 1.0
        self._float_rect_obj = self._float_anchor()
        self._float_angle = 0.0
        self._float_from = None
        self._float_handle = None
        self.setFocus(Qt.OtherFocusReason)   # 让 Enter/Esc 能直接生效
        self.float_changed.emit()
        self.update()
        return True

    def commit_float(self) -> bool:
        """把浮动图合成到底图上（可撤销）。"""
        if self._float_pix is None:
            return False
        self.push_undo()                     # 底图要变了，先记一次
        p = QPainter(self.base_pixmap)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        self._draw_float(p)                  # 和预览用同一套画法，保证一致
        p.end()
        self._pixmap_rev += 1
        self._float_pix = None
        self._float_from = None
        self._float_handle = None
        self._apply_size()
        self.shapes_changed.emit()           # 宿主据此刷新按钮/会话缓存
        self.float_changed.emit()
        self.set_tool_cursor()
        self.update()
        return True

    # ---------- 画布变换：翻转 / 旋转 90° / 改尺寸 ----------
    # 标注图形跟着一起变换（不是"烧进图里"），所以变换完还能继续编辑。
    def _apply_canvas_transform(self, t: QTransform, new_size=None):
        """把仿射变换同时作用到底图和所有标注上。"""
        self.push_undo()
        old = self.base_pixmap
        if new_size is None:
            new_size = old.size()
        out = old.transformed(t, Qt.SmoothTransformation)
        if out.size() != new_size:                 # 兜底：尺寸必须和目标一致
            out = out.scaled(new_size, Qt.IgnoreAspectRatio,
                             Qt.SmoothTransformation)
        out.setDevicePixelRatio(self.dpr)
        self.base_pixmap = out
        for shape in self.shapes:
            try:
                shape.transform(t)
            except Exception:                      # noqa: BLE001
                pass
        self._apply_size()
        self._selected = None
        self._crop_rect = None
        self.shapes_changed.emit()
        self.update()

    def flip_horizontal(self):
        """水平翻转（左右镜像），标注跟着翻。"""
        t = QTransform().translate(self.base_pixmap.width(), 0).scale(-1, 1)
        self._apply_canvas_transform(t)

    def flip_vertical(self):
        """垂直翻转（上下镜像），标注跟着翻。"""
        t = QTransform().translate(0, self.base_pixmap.height()).scale(1, -1)
        self._apply_canvas_transform(t)

    def rotate90(self, clockwise: bool = True):
        """顺时针/逆时针转 90°（宽高对调），标注跟着转。"""
        w, h = self.base_pixmap.width(), self.base_pixmap.height()
        if clockwise:
            t = QTransform().translate(h, 0).rotate(90)
            size = QSize(h, w)
        else:
            t = QTransform().translate(0, w).rotate(-90)
            size = QSize(h, w)
        self._apply_canvas_transform(t, new_size=size)

    def scale_canvas(self, width: int, height: int):
        """把整张图（含标注）缩放到指定像素尺寸。"""
        w, h = self.base_pixmap.width(), self.base_pixmap.height()
        if width < 8 or height < 8 or w < 1 or h < 1:
            return
        t = QTransform().scale(width / float(w), height / float(h))
        self._apply_canvas_transform(t, new_size=QSize(int(width), int(height)))

    def expand_edges(self, left=0, top=0, right=0, bottom=0,
                     color="#ffffff") -> bool:
        """把画布四边加大：图像内容位置不变，标注跟着偏移（左/上扩时）。

        用途（用户原话）："把截到的图片的边缘加大，方便把另一个图放一起编辑" ——
        先扩出一块空白，再 Ctrl+V 把另一张截图贴到空白处。
        """
        left, top, right, bottom = (max(0, int(v))
                                    for v in (left, top, right, bottom))
        if not any((left, top, right, bottom)):
            return False
        if self.has_float():
            self.commit_float()          # 有浮动层先固定，免得坐标系变了它对不上
        self.push_undo()
        old = self.base_pixmap
        w, h = old.width(), old.height()
        new = QPixmap(w + left + right, h + top + bottom)
        new.fill(QColor(color))
        p = QPainter(new)
        p.drawPixmap(left, top, old)
        p.end()
        new.setDevicePixelRatio(self.dpr)
        self.base_pixmap = new
        if left or top:
            for shape in self.shapes:
                try:
                    shape.move_by(left, top)
                except Exception:                  # noqa: BLE001
                    pass
        self._apply_size()
        self._selected = None
        self.shapes_changed.emit()
        self.update()
        return True

    def set_float_style(self, **kw) -> None:
        """调粘贴图外观（shadow / stroke / radius / stroke_color）。"""
        self.float_style.update({k: v for k, v in kw.items()
                                 if k in self.float_style})
        self.update()

    def _float_path(self) -> QPainterPath:
        """粘贴图的轮廓（圆角矩形或直角矩形）：阴影/裁剪/描边都用它。"""
        path = QPainterPath()
        r = float(self.float_style.get("radius") or 0)
        rect = self.float_rect()
        if r > 0:
            r = min(r, rect.width() / 2.0, rect.height() / 2.0)
            path.addRoundedRect(rect, r, r)
        else:
            path.addRect(rect)
        return path

    def _draw_float(self, painter: QPainter) -> None:
        """把浮动图画到给定 painter（预览与合成共用，避免两处画法不一致）。"""
        if self._float_pix is None:
            return
        rect = self.float_rect()
        style = self.float_style
        painter.save()
        if self._float_angle:                  # 绕中心旋转后再画
            c = rect.center()
            painter.translate(c)
            painter.rotate(self._float_angle)
            painter.translate(-c)
        path = self._float_path()
        if style.get("shadow"):
            # 便宜的"软阴影"：几层逐渐变淡的偏移轮廓（做指引够用，不引入模糊库）
            for off, alpha in ((7, 46), (5, 62), (3, 86)):
                painter.save()
                painter.translate(off, off)
                painter.fillPath(path, QColor(0, 0, 0, alpha))
                painter.restore()
        painter.save()
        painter.setClipPath(path)
        painter.drawPixmap(rect, self._float_pix, QRectF(self._float_pix.rect()))
        painter.restore()
        if style.get("stroke"):
            painter.setPen(QPen(QColor(style.get("stroke_color", "#ffffff")),
                                max(1, int(style.get("stroke_width", 3)))))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(path)
        painter.restore()

    def cancel_float(self) -> bool:
        """丢掉浮动图，底图不动。"""
        if self._float_pix is None:
            return False
        self._float_pix = None
        self._float_from = None
        self._float_handle = None
        self.float_changed.emit()
        self.set_tool_cursor()
        self.update()
        return True

    def scale_float(self, factor: float) -> bool:
        """以中心为锚点等比缩放浮动图（0.05×~12×）。"""
        if self._float_pix is None:
            return False
        r = self._float_rect_obj
        new_w = r.width() * factor
        max_w = self._float_pix.width() * 12.0
        min_w = max(8.0, self._float_pix.width() * 0.05)
        new_w = min(max_w, max(min_w, new_w))
        k = new_w / max(1.0, r.width())
        if abs(k - 1.0) < 1e-6:
            return False
        c = r.center()
        self._float_rect_obj = QRectF(c.x() - r.width() * k / 2.0,
                                      c.y() - r.height() * k / 2.0,
                                      r.width() * k, r.height() * k)
        self.update()
        return True

    def resize_float_by_handle(self, index: int, pos: QPointF,
                               keep_aspect: bool = False) -> bool:
        """拖动某个手柄改浮动图大小（0~7 为边角，Shift 保持宽高比）。"""
        if self._float_pix is None or not 0 <= index <= 7:
            return False
        r = QRectF(self._float_rect_obj)
        x0, y0, x1, y1 = r.left(), r.top(), r.right(), r.bottom()
        if index in (0, 1, 2):
            y0 = pos.y()
        elif index in (4, 5, 6):
            y1 = pos.y()
        if index in (0, 6, 7):
            x0 = pos.x()
        elif index in (2, 3, 4):
            x1 = pos.x()
        # 角上的手柄按 Shift 保持原比例：以"被拖的角"为基准反推另一边
        if keep_aspect and index in (0, 2, 4, 6):
            w = abs(x1 - x0)
            h = abs(y1 - y0)
            if self._float_aspect > 0:
                if w / max(1e-6, h) > self._float_aspect:
                    h = w / self._float_aspect
                else:
                    w = h * self._float_aspect
            if index in (0, 6):
                x0 = x1 - w if index == 0 else x0
            if index in (0, 2):
                y0 = y1 - h if index == 0 else y0
            if index == 0:
                x0, y0 = x1 - w, y1 - h
            elif index == 2:
                x1, y0 = x0 + w, y1 - h
            elif index == 4:
                x1, y1 = x0 + w, y0 + h
            elif index == 6:
                x0, y1 = x1 - w, y0 + h
        new = QRectF(QPointF(min(x0, x1), min(y0, y1)),
                     QPointF(max(x0, x1), max(y0, y1))).normalized()
        # 太小就贴个下限，免得被拖成一条线再也抓不住
        if new.width() < 8 or new.height() < 8:
            return False
        self._float_rect_obj = new
        self.update()
        return True

    # ---------- 导出 ----------
    def render_result(self) -> QPixmap:
        """导出为图像物理像素的完整结果（无损，不做任何缩放）。"""
        w, h = self.base_pixmap.width(), self.base_pixmap.height()
        out = QPixmap(w, h)          # 先在 dpr=1 的工作画布上按物理像素绘制
        out.fill(Qt.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        # 用显式源/目标矩形绘制，避免源 pixmap 的 dpr 影响落点尺寸
        p.drawPixmap(QRect(0, 0, w, h), self.base_pixmap,
                     QRect(0, 0, w, h))
        for shape in self.shapes:
            self._draw_shape(p, shape)
        # 还没固定的浮动粘贴也算进导出结果（"看到什么就存什么"）
        if self._float_pix is not None:
            p.setRenderHint(QPainter.SmoothPixmapTransform,
                            self.float_scale() < 1.0)
            self._draw_float(p)
            p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        p.end()
        out.setDevicePixelRatio(self.dpr)   # 带上 dpr，显示按逻辑尺寸、像素不丢
        return out

    # ---------- 绘制 ----------
    def _draw_shape(self, painter: QPainter, shape):
        """按图形自身的旋转角绘制（绕外接矩形中心转）。

        旋转放在这里统一处理，各个 Shape.draw() 就不用管旋转了 ——
        否则矩形/椭圆/箭头/画笔/文字每一种都要自己算一遍。
        """
        rot = float(getattr(shape, "rotation", 0.0) or 0.0)
        if not rot:
            shape.draw(painter, self)
            return
        c = shape.bounding_rect().center()
        painter.save()
        painter.translate(c)
        painter.rotate(rot)
        painter.translate(-c)
        shape.draw(painter, self)
        painter.restore()

    def paintEvent(self, e):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.TextAntialiasing)
        painter.save()
        painter.scale(self.zoom, self.zoom)
        # 缩小时用平滑滤波（不然文字发虚/锯齿）；放大时保持像素锐利；
        # 只对底图启用，马赛克等图形的像素化效果不受影响。
        if self.base_pixmap.hasAlphaChannel():
            # 透明底图（如投影/手撕纸边框）铺棋盘格，便于看清透明边界
            cell = max(8.0, 10.0 / max(0.25, self.zoom))
            lw = self.base_pixmap.width() / self.dpr
            lh = self.base_pixmap.height() / self.dpr
            c1 = QColor("#2a2d35") if current_theme()["dark"] else QColor("#e6e9ef")
            c2 = QColor("#22252c") if current_theme()["dark"] else QColor("#f7f9fc")
            painter.fillRect(QRectF(0, 0, lw, lh), c2)
            y = 0.0
            row_i = 0
            while y < lh:
                x = (cell if row_i % 2 else 0.0)
                ch = min(cell, lh - y)
                while x < lw:
                    cw = min(cell, lw - x)
                    painter.fillRect(QRectF(x, y, cw, ch), c1)
                    x += cell * 2
                y += cell
                row_i += 1
        painter.setRenderHint(QPainter.SmoothPixmapTransform, self.zoom < 1.0)
        painter.drawPixmap(0, 0, self.base_pixmap)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, False)
        # ---- 图形用图像物理像素坐标，而底图是 dpr 感知绘制的
        #      （QPixmap 带 devicePixelRatio 时 Qt 按逻辑尺寸画，即 P/dpr）。
        #      所以图形这里要再缩 1/dpr 才能与底图对齐；否则 dpr≠1（系统缩放
        #      非 100%）时图形会偏 dpr 倍，表现为画图不跟手。
        #      画笔宽度写成 /zoom 表示屏幕像素，在这个坐标系里恰好等于
        #      设备像素，所以无需改动。
        painter.save()
        painter.scale(1.0 / self.dpr, 1.0 / self.dpr)
        for shape in self.shapes:
            self._draw_shape(painter, shape)
        if self._current is not None:
            self._draw_shape(painter, self._current)
        # 浮动粘贴：虚线框 + 8 个缩放手柄 + 1 个旋转手柄（表示"还能拖/缩/转"）
        if self._float_pix is not None:
            self._draw_float(painter)
            # 虚线框必须用**旋转后的四角**画，否则转过之后框还是正的（用户报过）
            pen = QPen(QColor(ACCENT), 1.6 / self.zoom)
            pen.setStyle(Qt.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawPolygon(QPolygonF(self.float_corners()))
            hs = HANDLE_SIZE / self.zoom
            handles = self.float_handles()
            painter.setPen(QPen(QColor(ACCENT), 1.2 / self.zoom))
            painter.setBrush(QColor("#ffffff"))
            for hp in handles[:8]:
                painter.drawRect(QRectF(hp.x() - hs / 2, hp.y() - hs / 2, hs, hs))
            if len(handles) > 8:               # 旋转手柄：画个圆点 + 连接线
                rp = handles[8]
                corners = self.float_corners()
                top_mid = QPointF((corners[0].x() + corners[1].x()) / 2.0,
                                  (corners[0].y() + corners[1].y()) / 2.0)
                painter.setPen(QPen(QColor(ACCENT), 1.2 / self.zoom))
                painter.drawLine(top_mid, rp)
                painter.setBrush(QColor(ACCENT))
                painter.drawEllipse(rp, hs * 0.6, hs * 0.6)
        # 选中框 + 缩放句柄（细实线 + 白色句柄，现代编辑器风格）
        if self._selected is not None and self.tool == "select":
            hs = HANDLE_SIZE * self.dpr / self.zoom
            handles = self._selected.rotated_handles()
            if len(handles) >= 8:
                corners = self._selected.rotated_corners()
                painter.setPen(QPen(QColor(ACCENT), 1.4 * self.dpr / self.zoom))
                painter.setBrush(Qt.NoBrush)
                painter.drawPolygon(QPolygonF(corners))  # 跟着旋转的选中框
            painter.setPen(QPen(QColor(ACCENT), 1.2 * self.dpr / self.zoom))
            painter.setBrush(QColor("#ffffff"))
            for hp in handles[:8]:
                painter.drawRect(QRectF(hp.x() - hs / 2, hp.y() - hs / 2, hs, hs))
            if len(handles) > 8:                         # 旋转手柄
                top_mid = QPointF((corners[0].x() + corners[1].x()) / 2.0,
                                  (corners[0].y() + corners[1].y()) / 2.0)
                painter.setPen(QPen(QColor(ACCENT), 1.2 / self.zoom))
                painter.drawLine(top_mid, handles[8])
                painter.setBrush(QColor(ACCENT))
                painter.drawEllipse(handles[8], hs * 0.6, hs * 0.6)
        painter.restore()
        # 裁剪遮罩
        if self.tool == "crop" and self._crop_rect is not None:
            painter.save()
            painter.scale(1.0 / self.dpr, 1.0 / self.dpr)
            rect = self._crop_rect.normalized()
            full = QRectF(self.base_pixmap.rect())
            path = QPainterPath()
            path.addRect(full)
            path.addRect(rect)
            painter.fillPath(path, QColor(0, 0, 0, 130))
            painter.setPen(QPen(QColor(255, 255, 255), 1.5 / self.zoom, Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(rect)
            painter.restore()
            # 尺寸提示：画在屏幕坐标里，字号不随缩放变形
            painter.setPen(QPen(QColor(255, 255, 255)))
            painter.drawText(
                self.to_widget(rect.bottomRight()) + QPointF(-70, -6),
                f"{int(rect.width())} × {int(rect.height())}")
        painter.restore()
        # 画布外框：浅色主题下截取白底网页也能一眼看清截图边缘
        painter.setPen(QPen(QColor(current_theme()["border_strong"]), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(0, 0, self.width() - 1, self.height() - 1)
        # 取色工具的像素放大镜（窗口坐标，不随画布缩放）
        if self.tool == "pick" and self._hover_pos is not None:
            self._draw_pick_magnifier(painter)
        painter.end()

    # ---------- 取色放大镜 ----------
    PICK_CELL_N = 9     # 奇数格，正中心即取样像素
    PICK_CELL_PX = 22   # 每格屏幕像素

    def _draw_pick_magnifier(self, p: QPainter):
        n, cpx = self.PICK_CELL_N, self.PICK_CELL_PX
        size = n * cpx
        half = n // 2
        img = self.base_pixmap.toImage()
        src = self.to_image(self._hover_pos)
        cx, cy = int(src.x()), int(src.y())

        # 位置：光标右下，越界翻转，最后整体夹回画布内
        wx, wy = self._hover_pos.x() + 20, self._hover_pos.y() + 20
        if wx + size > self.width() - 4:
            wx = self._hover_pos.x() - size - 20
        if wy + size + 34 > self.height() - 4:
            wy = self._hover_pos.y() - size - 54
        wx = min(max(4.0, wx), max(4.0, self.width() - size - 4))
        wy = min(max(4.0, wy), max(4.0, self.height() - size - 34 - 4))
        wx, wy = int(wx), int(wy)

        # 逐像素填格（真实源像素，未经缩放混合）
        for j in range(n):
            for i in range(n):
                px, py = cx + i - half, cy + j - half
                if 0 <= px < img.width() and 0 <= py < img.height():
                    p.fillRect(wx + i * cpx, wy + j * cpx, cpx, cpx,
                               img.pixelColor(px, py))
                else:
                    p.fillRect(wx + i * cpx, wy + j * cpx, cpx, cpx,
                               QColor(40, 40, 40))
        # 网格 + 外框
        p.setPen(QPen(QColor(255, 255, 255, 36), 1))
        p.setBrush(Qt.NoBrush)
        for i in range(1, n):
            p.drawLine(wx + i * cpx, wy, wx + i * cpx, wy + size)
            p.drawLine(wx, wy + i * cpx, wx + size, wy + i * cpx)
        p.setPen(QPen(QColor(255, 255, 255), 2))
        p.drawRect(wx, wy, size, size)
        # 红框标出实际取样的像素
        if 0 <= cx < img.width() and 0 <= cy < img.height():
            p.setPen(QPen(QColor(229, 57, 53), 2))
            p.drawRect(wx + half * cpx, wy + half * cpx, cpx, cpx)
            # 色值标签
            color = img.pixelColor(cx, cy)
            text = color.name().upper()
            metrics = p.fontMetrics()
            lw = metrics.horizontalAdvance(text) + 30
            lh = metrics.height() + 10
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 200))
            p.drawRoundedRect(wx, wy + size + 6, lw, lh, 4, 4)
            p.setBrush(color)
            p.drawRect(wx + 6, wy + size + 11, lh - 12, lh - 12)
            p.setPen(QColor(255, 255, 255))
            p.drawText(wx + lh, wy + size + 6 + metrics.ascent() + 5, text)


class ExpandEdgesDialog(QDialog):
    """「扩展画布边缘」对话框：四边各加多少像素 + 填充色 + 预设。

    用途（用户原话）："把截到的图片的边缘加大，方便把另一个图放一起编辑"。
    """

    def __init__(self, parent, width: int, height: int):
        super().__init__(parent)
        self.setWindowTitle(tr("扩展画布边缘"))
        self._color = QColor("#ffffff")
        self._base_w, self._base_h = width, height
        lay = QVBoxLayout(self)

        grid = QGridLayout()
        self.spin = {}
        for i, (key, label) in enumerate((("left", tr("左 (px)")), ("top", tr("上 (px)")),
                                          ("right", tr("右 (px)")), ("bottom", tr("下 (px)")))):
            sp = QSpinBox()
            sp.setRange(0, 20000)
            sp.setSingleStep(10)
            sp.valueChanged.connect(self._update_result)
            self.spin[key] = sp
            grid.addWidget(QLabel(label), i // 2, (i % 2) * 2)
            grid.addWidget(sp, i // 2, (i % 2) * 2 + 1)
        lay.addLayout(grid)

        # 预设：最常用的是"旁边再拼一张同样大小的图"
        presets = QHBoxLayout()
        for text, fn in (
                (tr("右侧留一张图宽"), lambda: self.spin["right"].setValue(width)),
                (tr("下方留一张图高"), lambda: self.spin["bottom"].setValue(height)),
                (tr("四边各加 40"), lambda: [s.setValue(40) for s in self.spin.values()]),
                (tr("清空"), lambda: [s.setValue(0) for s in self.spin.values()])):
            b = QPushButton(text)
            b.clicked.connect(fn)
            presets.addWidget(b)
        lay.addLayout(presets)

        row = QHBoxLayout()
        row.addWidget(QLabel(tr("填充色")))
        self.btn_color = QPushButton(self._color.name())
        self.btn_color.clicked.connect(self._pick_color)
        row.addWidget(self.btn_color)
        row.addStretch(1)
        self.result = QLabel()
        row.addWidget(self.result)
        lay.addLayout(row)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._update_result()

    def _pick_color(self):
        c = QColorDialog.getColor(self._color, self, tr("填充色"))
        if c.isValid():
            self._color = c
            self.btn_color.setText(c.name())

    def _update_result(self):
        """实时显示扩展后的尺寸。"""
        v = self.values()
        # values() 需要原尺寸；存在 self 上，构造时写入
        w = self._base_w + v["left"] + v["right"]
        h = self._base_h + v["top"] + v["bottom"]
        self.result.setText(tr("→ {} × {} px", w, h))

    def values(self) -> dict:
        return {"left": self.spin["left"].value(), "top": self.spin["top"].value(),
                "right": self.spin["right"].value(), "bottom": self.spin["bottom"].value(),
                "color": self._color.name()}


class SettingsDialog(QDialog):
    """编辑器内统一偏好设置对话框（常规 / 截图 / 全局热键 / 保存与特效）。"""

    def __init__(self, editor: "EditorWindow", app_bridge=None):
        super().__init__(editor)
        self._editor = editor
        self._bridge = app_bridge
        self.setWindowTitle(tr("偏好设置"))
        self.setMinimumWidth(520)

        root = QVBoxLayout(self)
        tabs = QTabWidget()
        tabs.setDocumentMode(True)
        root.addWidget(tabs)

        # ---- 1. 常规与外观 ----
        tab_gen = QWidget()
        g_lay = QVBoxLayout(tab_gen)
        g_lay.setSpacing(10)
        from PySide6.QtWidgets import QFormLayout
        form_g = QFormLayout()
        form_g.setSpacing(10)

        self.cmb_theme = QComboBox()
        for tid, info in THEMES.items():
            self.cmb_theme.addItem(tr(info["name"]), tid)
        idx_t = self.cmb_theme.findData(current_theme_id())
        if idx_t >= 0:
            self.cmb_theme.setCurrentIndex(idx_t)
        self.cmb_theme.currentIndexChanged.connect(self._on_theme_changed)
        form_g.addRow(tr("界面主题"), self.cmb_theme)

        self.cmb_lang = QComboBox()
        for code, name in LANGUAGES:
            self.cmb_lang.addItem(name, code)
        self.cmb_lang.addItem(
            tr("跟随系统") + f"（{language_name(system_language())}）", AUTO)
        idx_l = self.cmb_lang.findData(saved_language())
        if idx_l >= 0:
            self.cmb_lang.setCurrentIndex(idx_l)
        self.cmb_lang.currentIndexChanged.connect(self._on_lang_changed)
        form_g.addRow(tr("语言"), self.cmb_lang)
        g_lay.addLayout(form_g)

        self.chk_restore = QCheckBox(tr("启动时恢复上次的截图"))
        self.chk_restore.setChecked(session_enabled())
        self.chk_restore.toggled.connect(editor._toggle_restore_session)
        g_lay.addWidget(self.chk_restore)

        self.chk_update = QCheckBox(tr("启动时自动检查更新"))
        self.chk_update.setChecked(bool(get_setting("update_auto_check", True)))
        self.chk_update.toggled.connect(
            lambda on: set_setting("update_auto_check", bool(on)))
        g_lay.addWidget(self.chk_update)

        self.chk_notify_ready = QCheckBox(tr("启动时显示托盘提示气泡"))
        self.chk_notify_ready.setChecked(bool(get_setting("notify_on_ready", False)))
        self.chk_notify_ready.toggled.connect(
            lambda on: set_setting("notify_on_ready", bool(on)))
        g_lay.addWidget(self.chk_notify_ready)
        g_lay.addStretch(1)
        tabs.addTab(tab_gen, tr("常规"))

        # ---- 2. 截图行为 ----
        tab_cap = QWidget()
        c_lay = QVBoxLayout(tab_cap)
        c_lay.setSpacing(10)

        self.chk_keep = QCheckBox(tr("截图时不最小化编辑器"))
        self.chk_keep.setChecked(keep_editor_on_capture())
        self.chk_keep.toggled.connect(self._on_keep_toggled)
        c_lay.addWidget(self.chk_keep)

        self.chk_autocopy = QCheckBox(tr("截图后自动复制到剪贴板"))
        self.chk_autocopy.setChecked(auto_copy_on_capture())
        self.chk_autocopy.toggled.connect(self._on_autocopy_toggled)
        c_lay.addWidget(self.chk_autocopy)

        form_c = QFormLayout()
        self.cmb_delay = QComboBox()
        for sec in CAPTURE_DELAY_CHOICES:
            lbl = tr("不延迟（立即截图）") if sec == 0 else tr("{} 秒后抓屏", sec)
            self.cmb_delay.addItem(lbl, sec)
        idx_d = self.cmb_delay.findData(capture_delay_seconds())
        if idx_d >= 0:
            self.cmb_delay.setCurrentIndex(idx_d)
        self.cmb_delay.currentIndexChanged.connect(self._on_delay_changed)
        form_c.addRow(tr("延迟截图"), self.cmb_delay)
        c_lay.addLayout(form_c)

        self.chk_scroll = QCheckBox(tr("启用滚动长截图（不稳定）"))
        self.chk_scroll.setChecked(bool(get_setting("scroll_capture_enabled", False)))
        self.chk_scroll.toggled.connect(self._on_scroll_toggled)
        c_lay.addWidget(self.chk_scroll)
        c_lay.addStretch(1)
        tabs.addTab(tab_cap, tr("截图"))

        # ---- 3. 全局热键 ----
        tab_hk = QWidget()
        h_lay = QFormLayout(tab_hk)
        h_lay.setSpacing(10)
        self._hk_labels = {}
        for which, label in (
                ("region", tr("区域截图")),
                ("full", tr("全屏截图")),
                ("win", tr("活动窗口截图"))):
            row = QHBoxLayout()
            lab = QLabel()
            lab.setMinimumWidth(160)
            self._hk_labels[which] = lab
            row.addWidget(lab, 1)
            b_edit = QPushButton(tr("修改…"))
            b_edit.clicked.connect(lambda _=False, w=which: self._edit_hk(w))
            b_auto = QPushButton(tr("自动"))
            b_auto.clicked.connect(lambda _=False, w=which: self._set_hk("", w))
            b_off = QPushButton(tr("禁用"))
            b_off.clicked.connect(lambda _=False, w=which: self._set_hk("none", w))
            for b in (b_edit, b_auto, b_off):
                row.addWidget(b)
            h_lay.addRow(label, row)
        self._refresh_hk_labels()
        tabs.addTab(tab_hk, tr("全局热键"))

        # ---- 4. 保存与特效 ----
        tab_sv = QWidget()
        s_lay = QVBoxLayout(tab_sv)
        s_lay.setSpacing(10)
        row_dir = QHBoxLayout()
        row_dir.addWidget(QLabel(tr("快速保存目录")))
        self.dir_edit = QLineEdit(str(editor.quick_save_dir()))
        self.dir_edit.setReadOnly(True)
        row_dir.addWidget(self.dir_edit, 1)
        b_dir = QPushButton(tr("浏览…"))
        b_dir.clicked.connect(self._pick_dir)
        row_dir.addWidget(b_dir)
        s_lay.addLayout(row_dir)

        row_fx = QHBoxLayout()
        b_wm = QPushButton(tr("编辑默认水印…"))
        b_wm.clicked.connect(editor.edit_default_watermark)
        b_bd = QPushButton(tr("编辑默认边框…"))
        b_bd.clicked.connect(editor.edit_default_border)
        b_clr = QPushButton(tr("清除上次的截图缓存"))
        b_clr.clicked.connect(editor._clear_session_cache)
        row_fx.addWidget(b_wm)
        row_fx.addWidget(b_bd)
        row_fx.addWidget(b_clr)
        s_lay.addLayout(row_fx)
        s_lay.addStretch(1)
        tabs.addTab(tab_sv, tr("保存与特效"))

        buttons = QDialogButtonBox(QDialogButtonBox.Close, self)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.Close).setText(tr("关闭"))
        root.addWidget(buttons)

    def _on_theme_changed(self):
        tid = self.cmb_theme.currentData()
        if self._bridge is not None and hasattr(self._bridge, "_switch_theme"):
            self._bridge._switch_theme(tid)
        else:
            self._editor._switch_theme(tid)

    def _on_lang_changed(self):
        code = self.cmb_lang.currentData()
        if self._bridge is not None and hasattr(self._bridge, "_switch_language"):
            self._bridge._switch_language(code)
        else:
            self._editor._switch_language(code)

    def _on_keep_toggled(self, on: bool):
        self._editor.act_keep_editor.setChecked(bool(on))

    def _on_autocopy_toggled(self, on: bool):
        self._editor.act_auto_copy.setChecked(bool(on))

    def _on_delay_changed(self):
        sec = int(self.cmb_delay.currentData() or 0)
        if self._bridge is not None and hasattr(self._bridge, "_set_capture_delay"):
            self._bridge._set_capture_delay(sec, quiet=True)
        else:
            set_setting(CAPTURE_DELAY_SETTING, sec)
        self._editor.act_delay.blockSignals(True)
        self._editor.act_delay.setChecked(sec > 0)
        self._editor.act_delay.blockSignals(False)

    def _on_scroll_toggled(self, on: bool):
        if self._bridge is not None and hasattr(self._bridge, "_toggle_scroll_enabled"):
            self._bridge._toggle_scroll_enabled(bool(on))
            self.chk_scroll.blockSignals(True)
            self.chk_scroll.setChecked(self._bridge.scroll_enabled())
            self.chk_scroll.blockSignals(False)
        else:
            set_setting("scroll_capture_enabled", bool(on))

    def _edit_hk(self, which: str):
        if self._bridge is not None and hasattr(self._bridge, "custom_hotkey"):
            self._bridge.custom_hotkey(which)
            self._refresh_hk_labels()

    def _set_hk(self, spec: str, which: str):
        if self._bridge is not None and hasattr(self._bridge, "set_hotkey"):
            self._bridge.set_hotkey(spec, which, quiet=True)
            self._refresh_hk_labels()

    def _refresh_hk_labels(self):
        for which, lab in self._hk_labels.items():
            if self._bridge is not None:
                txt = {
                    "region": getattr(self._bridge, "hotkey_text", ""),
                    "full": getattr(self._bridge, "full_hotkey_text", ""),
                    "win": getattr(self._bridge, "win_hotkey_text", ""),
                }.get(which, "")
            else:
                from main import saved_hotkey
                txt = saved_hotkey(which)
            lab.setText(txt if txt else tr("已禁用"))

    def _pick_dir(self):
        self._editor.choose_quick_save_dir()
        self.dir_edit.setText(str(self._editor.quick_save_dir()))


class EditorWindow(QMainWindow):
    """FSCapture 风格编辑器主窗口。"""

    pin_requested = Signal(QPixmap)
    session_dirty = Signal()      # 内容变了，提示主程序缓存会话
    closing = Signal()            # 窗口要关了：趁标签还在赶紧存一次
    tabs_closed = Signal()        # 用户主动关掉了标签（缓存可以相应减少）
    capture_requested = Signal()   # 点顶栏"截图"按钮：去截下一张（会自动最小化编辑器）

    def __init__(self, pixmap: QPixmap | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("PyShot 编辑器"))
        self._prev_tool = "select"
        self._app_bridge = None
        # 跨标签共享的绘制属性（切标签/新截图沿用当前工具与样式）
        self._shared = {"tool": "select", "color": QColor(PALETTE[0]),
                        "pen_width": 3, "fill": False, "mosaic_blur": False, "highlight_rect": False, "font_size": 20, "font_family": "", "step_diameter": 36,
                        "float_style": {"shadow": False, "stroke": False,
                                        "radius": 0, "stroke_color": "#ffffff",
                                        "stroke_width": 3}}

        # 标签页：支持横向滚动、中键关闭、右键菜单与下拉快速跳转
        self.tabs = QTabWidget()
        self.tabs.setObjectName("canvasTabs")
        tbar = _EditorTabBar(self.tabs)
        tbar.middle_clicked.connect(self.close_tab)
        tbar.context_menu_requested.connect(self._show_tab_menu)
        self.tabs.setTabBar(tbar)
        self._hover_tab_idx = -1
        # 悬停预览要"停住"才弹：用户点标签切换时鼠标必然经过标签栏，
        # 以前换到新标签就立刻弹缩略图浮窗（看起来像"一切换就弹窗"）。
        self._hover_since = 0.0          # 当前悬停标签的开始时刻（perf_counter）
        self._tab_preview_suppress = 0.0  # 切标签后的静默截止时刻（防误弹）
        self._tab_watch_timer = QTimer(self)
        self._tab_watch_timer.setInterval(150)
        self._tab_watch_timer.timeout.connect(self._poll_tab_bar_hover)
        self._tab_watch_timer.start()
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setElideMode(Qt.ElideRight)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._on_tab_changed)

        self._tab_list_btn = QToolButton()
        self._tab_list_btn.setObjectName("tablistbtn")
        self._tab_list_btn.setText("▾")
        self._tab_list_btn.setToolTip(tr("标签列表"))
        self._tab_list_btn.setCursor(Qt.PointingHandCursor)
        self._tab_list_btn.clicked.connect(
            lambda: self._show_tab_list_popup(self._tab_list_btn))
        self.tabs.setCornerWidget(self._tab_list_btn, Qt.TopRightCorner)

        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_topbar())       # 可换行的顶栏
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self._build_toolbar())
        # 空状态：没有标签页时显示提示页，而不是一片空白
        self.empty_page = self._build_empty_page()
        self.stack = QStackedWidget()
        self.stack.addWidget(self.empty_page)
        self.stack.addWidget(self.tabs)
        # 全部截图瀑布流预览页（视图 → 预览全部截图 / Ctrl+Shift+G）
        self._gallery_mode = False
        self._default_view_decided = False  # 首次显示：多图默认照片墙，单图直接编辑
        self._return_to_gallery = False     # 从照片墙进编辑后，空闲 Esc 返回照片墙
        self.gallery = GalleryView()
        self.gallery.activated.connect(self._open_gallery_item)
        self.gallery.edit_requested.connect(self._edit_gallery_item)
        self.gallery.pin_toggled.connect(self._toggle_gallery_pin)
        self.gallery.desktop_pin_requested.connect(self._pin_gallery_item_to_desktop)
        self.gallery.delete_requested.connect(self._delete_gallery_item)
        self.gallery.closed.connect(self.close_gallery)
        self.stack.addWidget(self.gallery)
        row.addWidget(self.stack, 1)
        root.addLayout(row, 1)
        self.setCentralWidget(central)

        self._build_menubar()
        self._build_shortcuts()
        self._update_empty_state()
        # 工具条显隐沿用上次的选择（首次默认显示）
        try:
            if not _rail_visible_setting() and getattr(self, "tool_scroll", None):
                self.tool_scroll.setVisible(False)
        except Exception:                          # noqa: BLE001
            pass

        if pixmap is not None:
            self.add_canvas(pixmap)
            w = min(int(pixmap.width() * self.canvas.zoom) + 190,
                    int(QGuiApplication.primaryScreen().availableGeometry().width() * 0.92))
            h = min(int(pixmap.height() * self.canvas.zoom) + 120,
                    int(QGuiApplication.primaryScreen().availableGeometry().height() * 0.92))
            self.resize(max(w, 760), max(h, 500))
        self._refresh_actions()

    # ---------- 标签页 ----------
    @property
    def canvas(self) -> "Canvas | None":
        """当前标签的画布。"""
        page = self.tabs.currentWidget()
        return page.widget() if isinstance(page, QScrollArea) else None

    @property
    def scroll(self) -> "QScrollArea | None":
        page = self.tabs.currentWidget()
        return page if isinstance(page, QScrollArea) else None

    # ---------- 空状态 ----------
    def _build_empty_page(self) -> QWidget:
        """没有图片时的引导卡片：直接提供截图、打开图片、粘贴剪贴板入口。"""
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setAlignment(Qt.AlignCenter)

        card = QFrame()
        card.setObjectName("emptycard")
        card.setMaximumWidth(460)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(32, 28, 32, 28)
        lay.setSpacing(12)
        lay.setAlignment(Qt.AlignCenter)

        icon_lab = QLabel()
        icon_lab.setAlignment(Qt.AlignCenter)
        icon_lab.setPixmap(make_tool_icon("camera").pixmap(QSize(40, 40)))
        self._empty_icon = icon_lab
        lay.addWidget(icon_lab)

        title = QLabel(tr("还没有图片"))
        title.setObjectName("emptytitle")
        title.setAlignment(Qt.AlignCenter)
        lay.addWidget(title)

        hint = QLabel(tr("从「文件」菜单打开图片，或直接截图 / 从剪贴板粘贴"))
        hint.setObjectName("emptyhint")
        hint.setWordWrap(True)
        hint.setAlignment(Qt.AlignCenter)
        self.empty_hint = hint
        lay.addWidget(hint)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        btns.setAlignment(Qt.AlignCenter)
        b_shot = QPushButton(tr("截图"))
        b_shot.setObjectName("primarybtn")
        b_shot.setIcon(make_icon("camera", off_color="#ffffff", on_color="#ffffff"))
        b_shot.setCursor(Qt.PointingHandCursor)
        b_shot.clicked.connect(self.capture_requested)
        self._empty_btn_shot = b_shot

        b_open = QPushButton(tr("打开图片…"))
        b_open.setCursor(Qt.PointingHandCursor)
        b_open.clicked.connect(self.open_image)

        b_clip = QPushButton(tr("打开剪贴板图片"))
        b_clip.setCursor(Qt.PointingHandCursor)
        b_clip.clicked.connect(self.open_from_clipboard)

        btns.addWidget(b_shot)
        btns.addWidget(b_open)
        btns.addWidget(b_clip)
        lay.addSpacing(4)
        lay.addLayout(btns)

        outer.addWidget(card)
        return page

    # ---------- 视图外观：编辑 / 全部截图 ----------
    def _update_current_tab_button(self):
        btn = getattr(self, "current_tab_btn", None)
        if btn is None:
            return
        count = self.tabs.count()
        idx = self.tabs.currentIndex()
        btn.setEnabled(count > 0)
        if count <= 0 or idx < 0:
            btn.setText("0 / 0")
            btn.setToolTip("")
            return
        full_title = self.tabs.tabText(idx)
        title = btn.fontMetrics().elidedText(full_title, Qt.ElideRight, 150)
        btn.setText(f"{idx + 1} / {count} · {title}  ▾")
        btn.setToolTip(full_title + "\n" + tr("标签列表") + " (Ctrl+Tab)")

    def _sync_tab_bar_visibility(self):
        show = bool(getattr(self, "_tab_bar_visible", _tab_bar_visible_setting()))
        gallery = bool(getattr(self, "_gallery_mode", False))
        self.tabs.tabBar().setVisible(show and not gallery)
        self._tab_list_btn.setVisible(show and not gallery)
        if not show:
            self._hide_tab_preview()
        self._update_current_tab_button()
        if getattr(self, "current_tab_btn", None) is not None:
            self.current_tab_btn.setVisible(
                not show and not gallery and self.tabs.count() > 0)

    def _sync_view_chrome(self):
        """照片墙只留浏览界面；编辑时恢复绘图工具与状态栏。"""
        gallery = bool(getattr(self, "_gallery_mode", False))
        if getattr(self, "_topbar", None) is not None:
            self._topbar.setVisible(not gallery)
        self.statusBar().setVisible(not gallery)
        rail_wanted = bool(getattr(self, "act_rail", None)
                           and self.act_rail.isChecked())
        if getattr(self, "tool_scroll", None) is not None:
            self.tool_scroll.setVisible(not gallery and rail_wanted)
        self._sync_tab_bar_visibility()

    def set_tab_bar_visible(self, on: bool, persist: bool = True):
        self._tab_bar_visible = bool(on)
        if persist:
            from i18n import set_setting
            set_setting(TAB_BAR_VISIBLE_SETTING, bool(on))
        act = getattr(self, "act_tab_bar", None)
        if act is not None and act.isChecked() != bool(on):
            act.blockSignals(True)
            act.setChecked(bool(on))
            act.blockSignals(False)
        self._sync_tab_bar_visibility()

    def _update_empty_state(self):
        """按有没有标签页切换空状态；并把依赖图片的菜单项置灰。"""
        has = self.tabs.count() > 0
        gallery_action = getattr(self, "act_gallery", None)
        if gallery_action is not None:
            gallery_action.setChecked(bool(getattr(self, "_gallery_mode", False)))
        self._sync_view_chrome()
        # 瀑布流预览开着时，别被"加标签/关标签"顺手切回画布
        if getattr(self, "_gallery_mode", False):
            try:
                self.stack.setCurrentWidget(self.gallery)
            except Exception:                      # noqa: BLE001
                pass
            self._refresh_gallery()
            for act in getattr(self, "_needs_canvas", []):
                act.setEnabled(has)
            return
        try:
            self.stack.setCurrentWidget(self.tabs if has else self.empty_page)
        except Exception:                          # noqa: BLE001
            pass
        for act in getattr(self, "_needs_canvas", []):
            act.setEnabled(has)

    # ---------- 全部截图预览（瀑布流）----------
    def _refresh_gallery(self):
        """把每个标签页登记给瀑布流视图。

        这里**不解码缩略图**（上百张截图时打开会卡）：只登记一个
        thumb_fn，由画廊分批渲染时按需解码（懒加载图的 QImageReader
        缩放解码也在那一批里做）。
        """
        items = []
        for i in range(self.tabs.count()):
            scroll = self.tabs.widget(i)
            canvas = scroll.widget() if hasattr(scroll, "widget") else None
            if canvas is None or not hasattr(canvas, "thumbnail_pixmap"):
                continue
            size = canvas.image_size()
            items.append({
                "idx": i,
                "title": self.tabs.tabText(i),
                "size": f"{size.width()} × {size.height()}",
                "created": getattr(canvas, "_created_at", ""),
                "pinned": bool(getattr(canvas, "_pinned", False)),
                "seq": i,
                "thumb_fn": (lambda c=canvas: c.thumbnail_pixmap(300, 220)),
            })
        # 置顶截图在前；两组内部都按创建时间最新优先。同一秒新增的截图用
        # 原始序号决胜。idx 仍是真实标签下标，排序不会改变编辑器数据。
        items.sort(key=lambda item: (bool(item.get("pinned")),
                                     str(item.get("created", "")),
                                     int(item.get("seq", 0))), reverse=True)
        self.gallery.set_items(items)

    def preview_all(self, checked=False, preserve: bool = False):
        """视图 → 全部截图：照片墙 → 浮动大图 → 照片墙，Esc 分层返回。"""
        if self.tabs.count() == 0:
            if getattr(self, "act_gallery", None) is not None:
                self.act_gallery.setChecked(False)
            return
        self._gallery_mode = True
        if getattr(self, "act_gallery", None) is not None:
            self.act_gallery.setChecked(True)
        self._sync_view_chrome()
        # 先把预览页切出来（拿到真实宽度），数据在下一帧按真实列数排好
        self.stack.setCurrentWidget(self.gallery)
        self.gallery.show()
        self._refresh_gallery()
        if preserve:
            target = self.tabs.currentIndex()
            QTimer.singleShot(0, lambda: self.gallery.focus_item(target))
        else:
            self.gallery.focus_first()

    def toggle_gallery(self, checked=False):
        """可勾选视图入口：勾选看全部截图，取消勾选回画布。"""
        if checked:
            self.preview_all()
        else:
            self.close_gallery()

    def close_gallery(self):
        """从瀑布流返回画布（Esc / 返回编辑按钮）。"""
        if not getattr(self, "_gallery_mode", False):
            return
        self._gallery_mode = False
        self._return_to_gallery = True
        self._update_empty_state()
        try:
            # 必须等视图与工具栏切换完再停：切换过程中的最后一次 resize
            # 也可能重新排入布局，提前停止会被它重新启动。
            self.gallery.stop_loading()
        except Exception:                    # noqa: BLE001
            pass
        # 视图切换不只是换 visible 控件，还要移交键盘焦点；否则焦点停在
        # 已隐藏的照片墙里，用户必须先鼠标点画布，下一次 Esc 才会生效。
        if self.canvas is not None:
            self.canvas.setFocus(Qt.OtherFocusReason)

    def _open_gallery_item(self, idx: int):
        """点照片墙卡片 → 浮动显示完整截图（含标注），不切换编辑标签。"""
        if not (0 <= idx < self.tabs.count()):
            return
        page = self.tabs.widget(idx)
        canvas = page.widget() if hasattr(page, "widget") else None
        if canvas is None or not hasattr(canvas, "render_result"):
            return
        size = canvas.image_size()
        meta = tr("{} × {} · 第 {} / {} 张").format(
            size.width(), size.height(), idx + 1, self.tabs.count())
        self.gallery.show_preview(
            idx, self.tabs.tabText(idx), meta, canvas.render_result())

    def _edit_gallery_item(self, idx: int):
        """大图中按 Enter / 编辑按钮：进入对应标签，空闲 Esc 再回照片墙。"""
        if not (0 <= idx < self.tabs.count()):
            return
        self.close_gallery()
        self.tabs.setCurrentIndex(idx)
        if self.canvas is not None:
            self.canvas.setFocus(Qt.OtherFocusReason)
        self.statusBar().showMessage(tr("按 Esc 返回全部截图"), 4000)

    def _toggle_gallery_pin(self, idx: int):
        """切换照片墙置顶并立即重排；状态随会话保存。"""
        if not (0 <= idx < self.tabs.count()):
            return
        canvas = self.tabs.widget(idx).widget()
        canvas._pinned = not bool(getattr(canvas, "_pinned", False))
        self.session_dirty.emit()
        self._refresh_gallery()

    def _pin_gallery_item_to_desktop(self, idx: int):
        """不切换编辑标签，直接把照片墙里的结果钉到桌面。"""
        if not (0 <= idx < self.tabs.count()):
            return
        canvas = self.tabs.widget(idx).widget()
        canvas._commit_text()
        self.pin_requested.emit(canvas.render_result())

    def _delete_gallery_item(self, idx: int):
        """确认后删除照片墙项目，走同一会话关闭流程并定位下一张。"""
        if not (0 <= idx < self.tabs.count()):
            return
        title = self.tabs.tabText(idx)
        answer = QMessageBox.question(
            self, tr("删除截图"),
            tr("确定删除「{}」吗？此操作会关闭该截图，无法撤销。", title),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        ordered = [int(item.get("idx", 0)) for item in self.gallery._items]
        pos = ordered.index(idx) if idx in ordered else -1
        next_idx = -1
        if pos >= 0 and len(ordered) > 1:
            next_idx = ordered[min(pos + 1, len(ordered) - 1)]
            if next_idx == idx:
                next_idx = ordered[pos - 1]
        self.close_tab(idx)
        if next_idx >= 0:
            QTimer.singleShot(0, lambda: self.gallery.focus_item(next_idx))

    def _build_menubar(self):
        """菜单栏：文件 / 编辑 / 视图 / 特效 / 选项 / 帮助。"""
        bar = self.menuBar()
        bar.setObjectName("editorMenuBar")

        # ---------- 文件 ----------
        m_file = bar.addMenu(tr("文件"))
        self.menus = {"file": m_file}
        self.act_open_img = QAction(tr("打开图片…"), self)
        self.act_open_img.setShortcut("Ctrl+O")
        self.act_open_img.triggered.connect(self.open_image)
        m_file.addAction(self.act_open_img)
        act_clip = QAction(tr("打开剪贴板图片"), self)
        act_clip.setShortcut("Ctrl+Shift+V")
        act_clip.setToolTip(tr("把剪贴板里的图片作为**新标签**打开"))
        act_clip.triggered.connect(self.open_from_clipboard)
        m_file.addAction(act_clip)
        m_file.addSeparator()
        self.act_save = QAction(tr("保存"), self)
        self.act_save.setShortcut("Ctrl+S")
        self.act_save.triggered.connect(self.save_as)
        m_file.addAction(self.act_save)
        self.act_quick_save = QAction(tr("快速保存"), self)
        self.act_quick_save.setShortcut("Ctrl+Shift+S")
        self.act_quick_save.triggered.connect(self.quick_save)
        m_file.addAction(self.act_quick_save)
        m_file.addSeparator()
        self.act_close_tab = QAction(tr("关闭当前标签"), self)
        self.act_close_tab.setShortcut("Ctrl+W")
        self.act_close_tab.triggered.connect(
            lambda: self.close_tab(self.tabs.currentIndex()))
        m_file.addAction(self.act_close_tab)
        act_quit = QAction(tr("退出"), self)
        act_quit.setShortcut("Ctrl+Q")
        act_quit.triggered.connect(self.close)
        m_file.addAction(act_quit)

        # ---------- 编辑 ----------
        m_edit = bar.addMenu(tr("编辑"))
        self.menus["edit"] = m_edit
        self.act_m_undo = QAction(tr("撤销"), self)
        self.act_m_undo.setShortcut("Ctrl+Z")
        self.act_m_undo.triggered.connect(lambda: self.canvas and self.canvas.undo())
        m_edit.addAction(self.act_m_undo)
        self.act_m_redo = QAction(tr("重做"), self)
        self.act_m_redo.setShortcut("Ctrl+Y")
        self.act_m_redo.triggered.connect(lambda: self.canvas and self.canvas.redo())
        m_edit.addAction(self.act_m_redo)
        m_edit.addSeparator()
        # 粘贴到当前图上（浮层：可拖动/缩放后再固定）——做指引时把两张截图拼一张
        self.act_paste = QAction(tr("粘贴到当前图（浮动）"), self)
        self.act_paste.setShortcut("Ctrl+V")
        self.act_paste.setToolTip(
            tr("把剪贴板里的截图贴到当前图上：拖动摆位置、Ctrl+滚轮缩放，"
               "Enter 固定、Esc 取消"))
        self.act_paste.triggered.connect(self.paste_onto_current)
        m_edit.addAction(self.act_paste)
        self.act_paste_ok = QAction(tr("固定粘贴的图"), self)
        self.act_paste_ok.setToolTip(tr("把正在摆放的粘贴图合成进当前图（Enter）"))
        self.act_paste_ok.triggered.connect(self.commit_pasted)
        m_edit.addAction(self.act_paste_ok)
        self.act_paste_cancel = QAction(tr("取消粘贴"), self)
        self.act_paste_cancel.setToolTip(tr("丢掉正在摆放的粘贴图（Esc）"))
        self.act_paste_cancel.triggered.connect(self.discard_pasted)
        m_edit.addAction(self.act_paste_cancel)
        # 粘贴图外观：阴影/描边/圆角（做指引时让贴上去的图"浮起来"）
        menu_paste_style = QMenu(tr("粘贴图外观"), m_edit)
        self.act_ps_shadow = QAction(tr("加阴影"), self)
        self.act_ps_shadow.setCheckable(True)
        self.act_ps_shadow.toggled.connect(
            lambda on: self._float_style(shadow=on))
        menu_paste_style.addAction(self.act_ps_shadow)
        self.act_ps_stroke = QAction(tr("加白色描边"), self)
        self.act_ps_stroke.setCheckable(True)
        self.act_ps_stroke.toggled.connect(
            lambda on: self._float_style(stroke=on))
        menu_paste_style.addAction(self.act_ps_stroke)
        menu_paste_style.addSeparator()
        for label, radius in ((tr("直角"), 0), (tr("小圆角"), 10),
                              (tr("大圆角"), 24)):
            act = QAction(label, self)
            act.triggered.connect(
                lambda checked=False, r=radius: self._float_style(radius=r))
            menu_paste_style.addAction(act)
        m_edit.addMenu(menu_paste_style)
        m_edit.addSeparator()
        # 选中图形的层级 / 微调 / 再制（做指引时会叠好几层，顺序很要紧）
        self.act_front = QAction(tr("置于顶层"), self)
        self.act_front.triggered.connect(lambda: self._layer("front"))
        m_edit.addAction(self.act_front)
        self.act_back = QAction(tr("置于底层"), self)
        self.act_back.triggered.connect(lambda: self._layer("back"))
        m_edit.addAction(self.act_back)
        self.act_up = QAction(tr("上移一层"), self)
        self.act_up.triggered.connect(lambda: self._layer("up"))
        m_edit.addAction(self.act_up)
        self.act_down = QAction(tr("下移一层"), self)
        self.act_down.triggered.connect(lambda: self._layer("down"))
        m_edit.addAction(self.act_down)
        self.act_dup = QAction(tr("再制一个"), self)
        self.act_dup.setShortcut("Ctrl+D")
        self.act_dup.setToolTip(tr("复制选中的图形/文字，向右下错开一点"))
        self.act_dup.triggered.connect(self.duplicate_selected)
        m_edit.addAction(self.act_dup)
        self.act_rotate = QAction(tr("旋转 15°"), self)
        self.act_rotate.setToolTip(
            tr("把选中图形转 15°（拖它上面的圆形手柄可以任意角度）"))
        self.act_rotate.triggered.connect(lambda: self.rotate_selected(15))
        m_edit.addAction(self.act_rotate)
        self.act_rotate0 = QAction(tr("摆正（0°）"), self)
        self.act_rotate0.triggered.connect(lambda: self.rotate_selected(None))
        m_edit.addAction(self.act_rotate0)
        m_edit.addSeparator()
        self.act_edit_text = QAction(tr("修改文字…"), self)
        self.act_edit_text.setShortcut("F2")
        self.act_edit_text.setToolTip(tr("改选中文字的内容（也可以直接双击文字）"))
        self.act_edit_text.triggered.connect(self.edit_selected_text)
        m_edit.addAction(self.act_edit_text)
        self.act_font = QAction(tr("字体…"), self)
        self.act_font.setToolTip(
            tr("选字体/字号/粗体：选中文字就改它，否则改之后新写的文字"))
        self.act_font.triggered.connect(self.choose_font)
        m_edit.addAction(self.act_font)
        m_edit.addSeparator()
        self.act_m_copy = QAction(tr("复制到剪贴板"), self)
        self.act_m_copy.setShortcut("Ctrl+C")
        self.act_m_copy.triggered.connect(self.copy_to_clipboard)
        m_edit.addAction(self.act_m_copy)
        self.act_m_pin = QAction(tr("贴图到屏幕"), self)
        self.act_m_pin.triggered.connect(self.pin_to_screen)
        m_edit.addAction(self.act_m_pin)

        # ---------- 视图 ----------
        m_view = bar.addMenu(tr("视图"))
        self.menus["view"] = m_view
        self.act_zoom_in = QAction(tr("放大"), self)
        self.act_zoom_in.setShortcut("Ctrl+=")
        self.act_zoom_in.triggered.connect(lambda: self._zoom_step(1.25))
        m_view.addAction(self.act_zoom_in)
        self.act_zoom_out = QAction(tr("缩小"), self)
        self.act_zoom_out.setShortcut("Ctrl+-")
        self.act_zoom_out.triggered.connect(lambda: self._zoom_step(1 / 1.25))
        m_view.addAction(self.act_zoom_out)
        self.act_zoom_100 = QAction(tr("实际像素 (1:1)"), self)
        self.act_zoom_100.setShortcut("Ctrl+0")
        self.act_zoom_100.triggered.connect(lambda: self._set_zoom(1.0))
        m_view.addAction(self.act_zoom_100)
        self.act_zoom_fit = QAction(tr("适应窗口"), self)
        self.act_zoom_fit.triggered.connect(self.fit_to_window)
        m_view.addAction(self.act_zoom_fit)
        m_view.addSeparator()
        # 默认用紧凑选择器 + 全部截图导航；传统标签栏作为可选工作方式。
        self.act_tab_bar = QAction(tr("显示标签栏"), self)
        self.act_tab_bar.setCheckable(True)
        self.act_tab_bar.setChecked(_tab_bar_visible_setting())
        self.act_tab_bar.setToolTip(
            tr("编辑时显示传统横向标签栏；关闭后可用状态栏选择器切换截图"))
        self.act_tab_bar.toggled.connect(self.set_tab_bar_visible)
        m_view.addAction(self.act_tab_bar)
        # 工具条可以整条收起（屏幕小/想要更宽的画布时；工具快捷键仍然可用）
        self.act_rail = QAction(tr("显示左侧工具条"), self)
        self.act_rail.setCheckable(True)
        self.act_rail.setChecked(_rail_visible_setting())
        self.act_rail.setToolTip(
            tr("工具条可以滚动；嫌占地方就整条收起（工具快捷键依然可用）"))
        self.act_rail.toggled.connect(self.set_rail_visible)
        m_view.addAction(self.act_rail)

        m_view.addSeparator()
        # 全部截图与画布是同一编辑器的两种视图；浮动大图只是临时状态。
        self.act_gallery = QAction(tr("全部截图"), self)
        self.act_gallery.setCheckable(True)
        self.act_gallery.setShortcut("Ctrl+Shift+G")
        self.act_gallery.setToolTip(
            tr("在画布和全部截图视图之间切换；点击截图可临时放大"))
        self.act_gallery.triggered.connect(self.toggle_gallery)
        m_view.addAction(self.act_gallery)

        # ---------- 特效 ----------
        # （画布翻转/旋转 90°/改尺寸 放在这里：都属于"整张图的变换"）
        m_fx = bar.addMenu(tr("特效"))
        self.menus["fx"] = m_fx
        self.act_m_wm = QAction(tr("水印…"), self)
        self.act_m_wm.triggered.connect(self.add_watermark)
        m_fx.addAction(self.act_m_wm)
        self.act_m_border = QAction(tr("边框…"), self)
        self.act_m_border.triggered.connect(self.add_border)
        m_fx.addAction(self.act_m_border)
        m_fx.addSeparator()
        self.act_flip_h = QAction(tr("水平翻转"), self)
        self.act_flip_h.setToolTip(tr("左右镜像（标注也跟着翻，可 Ctrl+Z 撤销）"))
        self.act_flip_h.triggered.connect(self.flip_h)
        m_fx.addAction(self.act_flip_h)
        self.act_flip_v = QAction(tr("垂直翻转"), self)
        self.act_flip_v.setToolTip(tr("上下镜像（标注也跟着翻，可 Ctrl+Z 撤销）"))
        self.act_flip_v.triggered.connect(self.flip_v)
        m_fx.addAction(self.act_flip_v)
        self.act_rot90 = QAction(tr("顺时针 90°"), self)
        self.act_rot90.triggered.connect(lambda: self.rot90(True))
        m_fx.addAction(self.act_rot90)
        self.act_rot270 = QAction(tr("逆时针 90°"), self)
        self.act_rot270.triggered.connect(lambda: self.rot90(False))
        m_fx.addAction(self.act_rot270)
        self.act_resize_img = QAction(tr("调整尺寸…"), self)
        self.act_resize_img.setToolTip(tr("按像素重设整张图（含标注），可 Ctrl+Z 撤销"))
        self.act_resize_img.triggered.connect(self.resize_image)
        m_fx.addAction(self.act_resize_img)
        self.act_expand = QAction(tr("扩展画布边缘…"), self)
        self.act_expand.setToolTip(
            tr("四边各加一圈空白，方便把另一张截图拼到旁边（Ctrl+Z 可撤销）"))
        self.act_expand.triggered.connect(self.expand_canvas_dialog)
        m_fx.addAction(self.act_expand)

        # ---------- 选项 ----------
        m_opt = bar.addMenu(tr("选项"))
        self.menus["options"] = m_opt
        self.menu_theme = QMenu(tr("界面主题"), m_opt)
        self.menu_theme.aboutToShow.connect(self._rebuild_theme_menu)
        m_opt.addMenu(self.menu_theme)
        self.menu_lang = QMenu(tr("语言"), m_opt)
        self.menu_lang.aboutToShow.connect(self._rebuild_language_menu)
        m_opt.addMenu(self.menu_lang)
        m_opt.addSeparator()
        self.act_restore = QAction(tr("启动时恢复上次的截图"), self)
        self.act_restore.setCheckable(True)
        try:
            from session import session_enabled
            self.act_restore.setChecked(session_enabled())
        except Exception:                          # noqa: BLE001
            self.act_restore.setChecked(True)
        self.act_restore.setToolTip(
            tr("重启后自动把上次编辑的截图放回来（存在缓存里，不需要你保存）"))
        self.act_restore.toggled.connect(self._toggle_restore_session)
        m_opt.addAction(self.act_restore)
        m_opt.addSeparator()
        # 想截编辑器本身（写文档/做教程）时必须打开这条：否则一按截图，
        # 编辑器自己就最小化让位了，截不到它。
        self.act_keep_editor = QAction(tr("截图时不最小化编辑器"), self)
        self.act_keep_editor.setCheckable(True)
        self.act_keep_editor.setChecked(keep_editor_on_capture())
        self.act_keep_editor.setToolTip(
            tr("打开后截图时编辑器留在原地，方便截编辑器自己；"
               "平时关着（截图时自动让位，免得被拍进图里）"))
        self.act_keep_editor.toggled.connect(self._toggle_keep_editor)
        m_opt.addAction(self.act_keep_editor)
        # 截图后自动复制到剪贴板：截完直接粘到聊天/文档里，不用再按 Ctrl+C
        self.act_auto_copy = QAction(tr("截图后自动复制到剪贴板"), self)
        self.act_auto_copy.setCheckable(True)
        self.act_auto_copy.setChecked(auto_copy_on_capture())
        self.act_auto_copy.setToolTip(
            tr("截图完成后立刻把这张图放进剪贴板（标注后的版本仍可用 Ctrl+C 复制）"))
        self.act_auto_copy.toggled.connect(self._toggle_auto_copy)
        m_opt.addAction(self.act_auto_copy)
        # 延迟截图：截右键菜单/下拉框必须用（弹出菜单一失去激活就关了）
        self.act_delay = QAction(tr("延迟截图（截右键菜单用）"), self)
        self.act_delay.setCheckable(True)
        self.act_delay.setChecked(capture_delay_seconds() > 0)
        self.act_delay.setToolTip(
            tr("按热键后等 {} 秒再抓屏：先打开要截的菜单，到点自动抓（秒数在托盘菜单里改）",
               DEFAULT_CAPTURE_DELAY))
        self.act_delay.toggled.connect(self._toggle_capture_delay)
        m_opt.addAction(self.act_delay)
        m_opt.addSeparator()
        self.act_quick_dir = QAction(tr("设置快速保存目录…"), self)
        self.act_quick_dir.triggered.connect(self.choose_quick_save_dir)
        m_opt.addAction(self.act_quick_dir)
        self.act_clear_session = QAction(tr("清除上次的截图缓存"), self)
        self.act_clear_session.triggered.connect(self._clear_session_cache)
        m_opt.addAction(self.act_clear_session)
        m_opt.addSeparator()
        self.act_default_wm = QAction(tr("编辑默认水印…"), self)
        self.act_default_wm.triggered.connect(self.edit_default_watermark)
        m_opt.addAction(self.act_default_wm)
        self.act_default_border = QAction(tr("编辑默认边框…"), self)
        self.act_default_border.triggered.connect(self.edit_default_border)
        m_opt.addAction(self.act_default_border)
        m_opt.addSeparator()
        self.act_prefs = QAction(tr("偏好设置…"), self)
        self.act_prefs.setShortcut("Ctrl+,")
        self.act_prefs.setToolTip(tr("打开偏好设置 (Ctrl+,)"))
        self.act_prefs.triggered.connect(self.open_preferences)
        m_opt.addAction(self.act_prefs)

        # ---------- 帮助 ----------
        m_help = bar.addMenu(tr("帮助"))
        self.menus["help"] = m_help
        self.act_help = QAction(tr("使用帮助"), self)
        self.act_help.setShortcut("F1")
        self.act_help.setToolTip(tr("打开帮助窗口（三语，可按关键字搜索）"))
        self.act_help.triggered.connect(self.show_help)
        m_help.addAction(self.act_help)
        m_help.addSeparator()
        act_about = QAction(tr("关于 PyShot"), self)
        act_about.triggered.connect(self.show_about)
        m_help.addAction(act_about)

        # 依赖图片的菜单项：空状态时置灰
        self._needs_canvas = [self.act_save, self.act_quick_save, self.act_close_tab, self.act_m_undo,
                              self.act_m_redo, self.act_m_copy, self.act_m_pin,
                              self.act_zoom_in, self.act_zoom_out,
                              self.act_zoom_100, self.act_zoom_fit,
                              self.act_m_wm, self.act_m_border,
                              self.act_resize_img, self.act_expand]
        return bar

    def _rebuild_theme_menu(self):
        """选项 → 界面主题（多套深浅现代样式实时切换）。"""
        self.menu_theme.clear()
        cur = current_theme_id()
        for tid, info in THEMES.items():
            act = QAction(tr(info["name"]), self.menu_theme)
            act.setCheckable(True)
            act.setChecked(cur == tid)
            act.triggered.connect(
                lambda checked=False, k=tid: self._switch_theme(k))
            self.menu_theme.addAction(act)

    def _switch_theme(self, theme_id: str):
        app = QApplication.instance()
        if app is not None:
            apply_theme(app, theme_id)
        for w in QApplication.topLevelWidgets():
            if isinstance(w, EditorWindow):
                w.refresh_theme()
        self.statusBar().showMessage(
            tr("界面主题已切换") + f"：{tr(THEMES[current_theme_id()]['name'])}", 3000)

    def refresh_theme(self):
        """主题切换后刷新按钮图标与动态样式。"""
        for tid, btn in getattr(self, "tool_buttons", {}).items():
            btn.setIcon(make_tool_icon(tid))
        if hasattr(self, "btn_shot"):
            self.btn_shot.setIcon(make_icon("camera", off_color="#ffffff", on_color="#ffffff"))
        if hasattr(self, "btn_undo"):
            self.btn_undo.setIcon(make_icon("undo"))
        if hasattr(self, "btn_redo"):
            self.btn_redo.setIcon(make_icon("redo"))
        if hasattr(self, "_empty_icon"):
            self._empty_icon.setPixmap(make_tool_icon("camera").pixmap(QSize(40, 40)))
        if hasattr(self, "_empty_btn_shot"):
            self._empty_btn_shot.setIcon(make_icon("camera", off_color="#ffffff", on_color="#ffffff"))
        self._refresh_swatch_state()

    def _rebuild_language_menu(self):
        """选项 → 语言（三种语言 + 跟随系统）。"""
        from i18n import (AUTO, LANGUAGES, language_name, saved_language,
                          set_language, system_language)
        self.menu_lang.clear()
        cur = saved_language()
        for code, name in LANGUAGES:
            act = QAction(name, self.menu_lang)
            act.setCheckable(True)
            act.setChecked(cur == code)
            act.triggered.connect(
                lambda checked=False, c=code: self._switch_language(c))
            self.menu_lang.addAction(act)
        self.menu_lang.addSeparator()
        act_auto = QAction(
            tr("跟随系统") + f"（{language_name(system_language())}）",
            self.menu_lang)
        act_auto.setCheckable(True)
        act_auto.setChecked(cur == AUTO)
        act_auto.triggered.connect(lambda: self._switch_language(AUTO))
        self.menu_lang.addAction(act_auto)

    def _switch_language(self, code: str):
        from i18n import language_name, set_language
        lang = set_language(code)
        self.retranslate()
        self.statusBar().showMessage(
            tr("界面语言已切换") + f"：{language_name(lang)}", 4000)

    # ---------- 文件 ----------
    def open_image(self):
        """从「文件 → 打开图片」载入图片（在编辑器内直接开）。"""
        path, _ = QFileDialog.getOpenFileName(
            self, tr("打开图片"), str(Path.home()),
            tr("图片 (*.png *.jpg *.jpeg *.bmp *.gif *.webp)"))
        if not path:
            return
        pix = QPixmap(path)
        if not pix.isNull():
            self.add_canvas(pix)

    def open_from_clipboard(self):
        """把剪贴板里的图片作为新标签打开。"""
        img = QApplication.clipboard().image()
        if img is None or img.isNull():
            self.statusBar().showMessage(tr("剪贴板里没有图片"), 3000)
            return
        self.add_canvas(QPixmap.fromImage(img))

    def paste_onto_current(self):
        """把剪贴板里的截图**贴到当前这张图上**（浮层，摆好位置再固定）。

        和「打开剪贴板图片」（新标签）的区别：这条是"在现有图上继续拼"——
        贴上去是一个虚线框的浮动层，可以拖着摆位置、Ctrl+滚轮缩放，
        Enter（或双击）固定进图、Esc 丢弃；固定后 Ctrl+Z 可撤销。
        没有打开的图时退回"新标签"，不然用户按 Ctrl+V 会以为没反应。
        """
        canvas = self.canvas
        # 正在画布上输入文字时，Ctrl+V 应该粘贴**文字**，不能贴图
        edit = getattr(canvas, "_text_edit", None) if canvas is not None else None
        if edit is not None:
            edit.paste()
            return
        img = QApplication.clipboard().image()
        if img is None or img.isNull():
            self.statusBar().showMessage(tr("剪贴板里没有图片"), 3000)
            return
        pix = QPixmap.fromImage(img)
        if canvas is None:
            self.add_canvas(pix)
            return
        # 手上还有一个没固定的：先固定它，再贴新的 —— 否则会被直接覆盖丢掉
        if canvas.has_float():
            canvas.commit_float()
        canvas.start_float(pix)
        self.statusBar().showMessage(
            tr("已粘贴到当前图：拖动摆位置 · 拖手柄缩放、拖上方圆点旋转 · "
               "Enter 固定 · Esc 取消"),
            6000)
        self._refresh_actions()

    def commit_pasted(self):
        """把正在摆放的浮动粘贴固定进图（菜单项用）。"""
        canvas = self.canvas
        if canvas is not None and canvas.has_float():
            canvas.commit_float()
            self.statusBar().showMessage(tr("已固定粘贴的图（Ctrl+Z 可撤销）"), 4000)

    # ---------- 选中图形的层级 / 再制 / 旋转 ----------
    def _layer(self, how: str):
        """调整选中图形的叠放顺序：front/back/up/down。"""
        canvas = self.canvas
        shape = canvas._selected if canvas is not None else None
        if shape is None or shape not in canvas.shapes:
            self.statusBar().showMessage(tr("先选一个图形（用「选择」工具点一下）"), 3000)
            return
        canvas.push_undo()
        i = canvas.shapes.index(shape)
        canvas.shapes.pop(i)
        if how == "front":
            canvas.shapes.append(shape)
        elif how == "back":
            canvas.shapes.insert(0, shape)
        elif how == "up":
            canvas.shapes.insert(min(len(canvas.shapes), i + 1), shape)
        else:
            canvas.shapes.insert(max(0, i - 1), shape)
        canvas.update()
        canvas.shapes_changed.emit()

    def duplicate_selected(self):
        """再制选中图形（错开 12px），新图形成为当前选中。"""
        canvas = self.canvas
        shape = canvas._selected if canvas is not None else None
        if shape is None or shape not in canvas.shapes:
            self.statusBar().showMessage(tr("先选一个图形（用「选择」工具点一下）"), 3000)
            return
        canvas.push_undo()
        dup = shape.clone()
        dup.move_by(12, 12)
        if isinstance(dup, StepShape):
            # 再制序号不能克隆原编号（否则出现两个"3"）：发一个新号
            dup.number = canvas.next_step_number()
            canvas.step_counter = dup.number + 1
        canvas.shapes.append(dup)
        canvas._selected = dup
        canvas.selection_changed.emit(dup)
        canvas.update()
        canvas.shapes_changed.emit()
        self.statusBar().showMessage(tr("已再制一个（Ctrl+Z 可撤销）"), 3000)

    def _on_canvas_context(self, what: str):
        """画布右键菜单的动作分发。"""
        if what in ("front", "up", "down", "back"):
            self._layer(what)
        elif what == "dup":
            self.duplicate_selected()
        elif what == "rot15":
            self.rotate_selected(15)
        elif what == "rot0":
            self.rotate_selected(None)
        elif what == "edit_text":
            self.edit_selected_text()

    def _selected_text(self):
        """当前选中的文字图形（没选中文字就返回 None）。"""
        canvas = self.canvas
        shape = canvas._selected if canvas is not None else None
        if isinstance(shape, TextShape) and shape in canvas.shapes:
            return shape, canvas
        return None, canvas

    def edit_selected_text(self):
        """改选中文字的内容（等效于双击它）。"""
        shape, canvas = self._selected_text()
        if shape is None:
            self.statusBar().showMessage(
                tr("先选一段文字（用「选择」工具点一下，或直接双击文字）"), 3000)
            return
        canvas._open_text_editor(shape.pos, target=shape)

    def choose_font(self):
        """选字体/字号/粗体：选中文字就改它，否则作为新文字的默认。"""
        shape, canvas = self._selected_text()
        cur = QFont(shape.font()) if shape is not None else QFont(
            getattr(canvas, "font_family", "") or "Microsoft YaHei")
        if shape is None and canvas is not None:
            cur.setPixelSize(int(canvas.font_size))
        ok, font = QFontDialog.getFont(cur, self, tr("选择字体"))
        if not ok:
            return
        family = font.family()
        size = int(font.pixelSize()) if font.pixelSize() > 0 else int(
            font.pointSizeF() * 1.33) or 20
        bold = font.bold()
        if shape is not None:
            canvas.push_undo()
            shape.family = family
            shape.font_size = max(8, size)
            shape.bold = bold
            self.font_spin.setValue(shape.font_size)   # 让工具栏跟着变
            canvas.update()
            canvas.shapes_changed.emit()
            self.statusBar().showMessage(tr("已改字体（Ctrl+Z 可撤销）"), 3000)
            return
        if canvas is not None:
            canvas.font_family = family
            canvas.font_size = max(8, size)
        self.font_spin.setValue(max(10, min(96, size)))
        self.statusBar().showMessage(tr("之后的文字用这个字体"), 3000)

    def rotate_selected(self, degrees: float | None):
        """旋转选中图形；degrees=None 表示摆正（回到 0°）。"""
        canvas = self.canvas
        shape = canvas._selected if canvas is not None else None
        if shape is None or shape not in canvas.shapes:
            self.statusBar().showMessage(tr("先选一个图形（用「选择」工具点一下）"), 3000)
            return
        canvas.push_undo()
        if degrees is None:
            shape.rotation = 0.0
        else:
            shape.rotate_by(degrees)
        canvas.update()
        canvas.shapes_changed.emit()
        self.statusBar().showMessage(
            tr("旋转 {:.0f}°（Ctrl+Z 可撤销）", float(getattr(shape, "rotation", 0))),
            3000)

    def discard_pasted(self):
        """丢弃正在摆放的浮动粘贴。"""
        canvas = self.canvas
        if canvas is not None and canvas.has_float():
            canvas.cancel_float()
            self.statusBar().showMessage(tr("已取消粘贴"), 3000)

    def _float_style(self, **kw):
        """改粘贴图外观；这次没有浮层时也记住，下次粘贴就带上。"""
        for i in range(self.tabs.count()):
            c = self.tabs.widget(i).widget()
            if isinstance(c, Canvas):
                c.set_float_style(**kw)
        if self._shared is not None:
            self._shared.setdefault("float_style", {}).update(kw)

    # ---------- 画布变换（菜单入口）----------
    def flip_h(self):
        if self.canvas is not None:
            self.canvas.flip_horizontal()
            self.statusBar().showMessage(tr("已水平翻转（Ctrl+Z 可撤销）"), 3000)

    def flip_v(self):
        if self.canvas is not None:
            self.canvas.flip_vertical()
            self.statusBar().showMessage(tr("已垂直翻转（Ctrl+Z 可撤销）"), 3000)

    def rot90(self, clockwise: bool = True):
        if self.canvas is not None:
            self.canvas.rotate90(clockwise)
            self.statusBar().showMessage(
                tr("已旋转 90°（Ctrl+Z 可撤销）") if clockwise
                else tr("已逆时针旋转 90°（Ctrl+Z 可撤销）"), 3000)

    def resize_image(self):
        """调整尺寸对话框：按像素重设整张图（含标注）。"""
        canvas = self.canvas
        if canvas is None:
            return
        w, h = canvas.base_pixmap.width(), canvas.base_pixmap.height()
        new_w, ok = QInputDialog.getInt(
            self, tr("调整尺寸"), tr("宽度（像素，当前 {}）", w), w, 8, 20000, 1)
        if not ok:
            return
        new_h, ok = QInputDialog.getInt(
            self, tr("调整尺寸"), tr("高度（像素，当前 {}）", h), h, 8, 20000, 1)
        if not ok:
            return
        canvas.scale_canvas(new_w, new_h)
        self.statusBar().showMessage(
            tr("已调整为 {} × {}（Ctrl+Z 可撤销）", new_w, new_h), 4000)

    def expand_canvas_dialog(self):
        """「扩展画布边缘」：四边加空白，方便把另一张截图拼到旁边。"""
        canvas = self.canvas
        if canvas is None:
            return
        w, h = canvas.base_pixmap.width(), canvas.base_pixmap.height()
        dlg = ExpandEdgesDialog(self, w, h)
        if dlg.exec() == QDialog.Accepted:
            v = dlg.values()
            if canvas.expand_edges(**v):
                self.statusBar().showMessage(
                    tr("画布已扩展为 {} × {}（Ctrl+Z 可撤销）",
                       canvas.base_pixmap.width(), canvas.base_pixmap.height()),
                    4000)

    def open_preferences(self):
        dlg = SettingsDialog(self, self._app_bridge)
        dlg.exec()

    def show_help(self):
        """打开帮助窗口（三语，内容见 help_text.py，快捷键从菜单实时收集）。"""
        from helpwin import open_help
        open_help(self, self.hotkey_hint or "", self.full_hotkey_hint or "",
                  self.help_shortcuts())

    def help_shortcuts(self) -> list:
        """当前菜单/窗口里实际生效的快捷键 —— 实时收集，帮助不会过期。"""
        out = []
        seen = set()
        if self.hotkey_hint:
            out.append((tr("区域截图（全局热键）"), self.hotkey_hint))
        if self.full_hotkey_hint:
            out.append((tr("全屏截图（全局热键）"), self.full_hotkey_hint))
        seen.update({s for _, s in out})
        for act in self.findChildren(QAction):
            seq = act.shortcut().toString()
            text = act.text().split("\t")[0].strip()
            if not seq or not text or text in ("", "-"):
                continue
            if seq in seen:
                continue
            seen.add(seq)
            out.append((text, seq))
        return out

    def show_about(self):
        """关于：一句话 + 版本号 + 主要能力（三语齐全）。"""
        QMessageBox.about(
            self, tr("关于 PyShot"),
            tr("PyShot {} — {}\n"
               "仿 FastStone Capture 的截图与标注工具\n\n"
               "托盘右键：区域截图 / 全屏截图 / 滚动长截图 / 屏幕取色 / 贴图\n"
               "编辑器：多标签标注 · 粘贴拼图 · 水印 · 加边框（含手撕纸）· 三语界面\n\n"
               "作者：{} <{}>",
               APP_VERSION, tr(VERSION_TITLE), AUTHOR, AUTHOR_EMAIL))

    def _toggle_restore_session(self, on: bool):
        try:
            from session import clear_session, set_session_enabled
            set_session_enabled(bool(on))
            if not on:
                clear_session()
        except Exception:                          # noqa: BLE001
            pass

    def _toggle_keep_editor(self, on: bool):
        """「截图时不最小化编辑器」开关：存进设置，主程序截图时读它。"""
        try:
            from i18n import set_setting
            set_setting(KEEP_EDITOR_SETTING, bool(on))
        except Exception:                          # noqa: BLE001
            pass
        self.statusBar().showMessage(
            tr("已开启：截图时编辑器留在原地（方便截编辑器自己）") if on
            else tr("已关闭：截图时编辑器自动最小化让位"), 4000)

    def _toggle_capture_delay(self, on: bool):
        """「延迟截图」开关：存进设置，主程序抓屏前读它。

        勾上 = 用默认秒数（3 秒）；想改档位到托盘菜单 →「延迟截图」里选。
        """
        seconds = DEFAULT_CAPTURE_DELAY if on else 0
        try:
            from i18n import set_setting
            set_setting(CAPTURE_DELAY_SETTING, int(seconds))
        except Exception:                          # noqa: BLE001
            pass
        self.statusBar().showMessage(
            tr("已开启延迟截图：按热键后 {} 秒自动抓屏（方便截右键菜单）", seconds)
            if on else tr("已关闭延迟截图：按热键立即抓屏"), 5000)

    def _toggle_auto_copy(self, on: bool):
        """「截图后自动复制到剪贴板」开关：存进设置，主程序截图完成时读它。"""
        try:
            from i18n import set_setting
            set_setting(AUTO_COPY_SETTING, bool(on))
        except Exception:                          # noqa: BLE001
            pass
        self.statusBar().showMessage(
            tr("已开启：截图完成后自动复制到剪贴板") if on
            else tr("已关闭：截图后不再自动复制（需要时按 Ctrl+C）"), 4000)

    def set_rail_visible(self, on: bool, persist: bool = True):
        """显示/收起左侧工具条（收起后画布更宽，工具快捷键照旧可用）。"""
        if persist:
            try:
                from i18n import set_setting
                set_setting(RAIL_VISIBLE_SETTING, bool(on))
            except Exception:                      # noqa: BLE001
                pass
        scroll = getattr(self, "tool_scroll", None)
        if scroll is not None:
            scroll.setVisible(bool(on) and not getattr(self, "_gallery_mode", False))
        act = getattr(self, "act_rail", None)
        if act is not None and act.isChecked() != bool(on):
            act.blockSignals(True)
            act.setChecked(bool(on))
            act.blockSignals(False)
        self.statusBar().showMessage(
            tr("已收起左侧工具条（工具快捷键仍可用；想恢复：视图菜单）") if not on
            else tr("已显示左侧工具条"), 4000)

    def _clear_session_cache(self):
        """手动清掉上次的截图缓存（不影响当前打开的标签）。"""
        try:
            from session import clear_session
            clear_session()
            self.statusBar().showMessage(tr("已清除上次的截图缓存"), 3000)
        except Exception:                          # noqa: BLE001
            pass

    def edit_default_watermark(self):
        """编辑"新截图自动加的水印"（不作用于当前标签）。"""
        from watermark import WatermarkDialog, load_default
        from watermark import save_default as wm_save
        canvas = self.canvas
        size = canvas.base_pixmap.size() if canvas else QSize(640, 400)
        dlg = WatermarkDialog(self, load_default(), size)
        if dlg.exec() == QDialog.Accepted:
            settings = dlg.settings()
            settings["auto"] = True
            wm_save(settings)
            self.statusBar().showMessage(
                tr("已设为默认水印，之后每次新截图会自动添加"), 4000)

    def edit_default_border(self):
        """编辑"新截图自动加的边框"（不作用于当前标签）。"""
        from border import BorderDialog, load_border_default
        from border import save_border_default as bd_save
        canvas = self.canvas
        size = canvas.base_pixmap.size() if canvas else QSize(640, 400)
        dlg = BorderDialog(self, load_border_default(), size)
        if dlg.exec() == QDialog.Accepted:
            settings = dlg.settings()
            settings["auto"] = True
            bd_save(settings)
            self.statusBar().showMessage(
                tr("已设为默认边框，之后每次新截图会自动加"), 4000)

    def _zoom_step(self, factor: float):
        canvas = self.canvas
        if canvas is None:
            return
        canvas.fit_mode = False                    # 手动缩放 → 退出适应模式
        canvas.set_zoom(canvas.zoom * factor)

    def _set_zoom(self, zoom: float):
        canvas = self.canvas
        if canvas is not None:
            canvas.fit_mode = False                # 指定缩放 → 退出适应模式
            canvas.set_zoom(zoom)

    def fit_to_window(self):
        scroll = self.scroll
        canvas = self.canvas
        if canvas is not None and scroll is not None:
            self._fit_canvas(canvas, scroll)

    # ---------- 会话（记住上次的截图）----------
    def session_tabs(self, for_background: bool = False) -> list:
        """导出本窗口所有标签（未改动的历史标签直接复用磁盘文件）。"""
        out = []
        for i in range(self.tabs.count()):
            scroll = self.tabs.widget(i)
            canvas = scroll.widget() if isinstance(scroll, QScrollArea) else None
            if not isinstance(canvas, Canvas):
                continue
            sz = canvas.image_size()
            shapes_list = list(canvas.shapes)
            serialized = []
            for sh in shapes_list:
                d = shape_to_dict(sh)
                if d:
                    serialized.append(d)
            entry = {
                "title": self.tabs.tabText(i),
                "zoom": float(canvas.zoom),
                "uid": canvas._session_uid,
                "rev": canvas._pixmap_rev,
                "dpr": float(canvas.dpr),
                "size": [sz.width(), sz.height()],
                "created_at": getattr(canvas, "_created_at", ""),
                "pinned": bool(getattr(canvas, "_pinned", False)),
                "serialized_shapes": serialized,
            }
            if (canvas._session_file is not None
                    and canvas._saved_rev == canvas._pixmap_rev
                    and canvas._session_file.exists()):
                entry["cached_path"] = str(canvas._session_file)
            elif for_background:
                entry["image"] = canvas.base_pixmap.toImage()
            else:
                entry["pixmap"] = canvas.base_pixmap
                entry["shapes"] = shapes_list
            out.append(entry)
        return out

    def restore_session(self, tabs: list):
        """批量把上次的标签放回来（延迟加载历史图，不逐个切页/重排）。"""
        if not tabs:
            return
        self.tabs.blockSignals(True)
        self.tabs.setUpdatesEnabled(False)
        try:
            for tab in tabs:
                pix = tab.get("pixmap")
                if pix is not None:
                    canvas = self.add_canvas(
                        pix, tab.get("title"),
                        apply_defaults=False, switch_to=False)
                else:
                    canvas = self.add_canvas(
                        None, tab.get("title"),
                        apply_defaults=False, switch_to=False,
                        canvas_kwargs={
                            "lazy_path": tab.get("lazy_path"),
                            "lazy_size": tab.get("lazy_size"),
                            "lazy_dpr": tab.get("lazy_dpr", 1.0),
                            "session_uid": tab.get("uid", ""),
                            "session_rev": tab.get("rev", 0),
                        })
                if tab.get("created_at"):
                    canvas._created_at = str(tab["created_at"])
                canvas._pinned = bool(tab.get("pinned", False))
                for sh in tab.get("shapes", []):
                    canvas.shapes.append(sh)
                try:
                    canvas.set_zoom(float(tab.get("zoom", 1.0) or 1.0))
                except Exception:                  # noqa: BLE001
                    pass
        finally:
            self.tabs.setUpdatesEnabled(True)
            self.tabs.blockSignals(False)

        last = self.tabs.count() - 1
        if last >= 0:
            self.tabs.setCurrentIndex(last)
            self._on_tab_changed(last)
        self._update_empty_state()
        self._refresh_actions()

    def notify_session_saved(self):
        """让主程序知道"内容变了，该更新会话缓存了"。"""
        self.session_dirty.emit()

    def add_canvas(self, pixmap: QPixmap | None, title: str | None = None, *,
                   apply_defaults: bool = True, switch_to: bool = True,
                   canvas_kwargs: dict | None = None) -> Canvas:
        """新增一个截图标签页。"""
        canvas = Canvas(pixmap, **(canvas_kwargs or {}))
        canvas.tool = self._shared["tool"]
        canvas.color = QColor(self._shared["color"])
        canvas.pen_width = self._shared["pen_width"]
        canvas.fill = self._shared["fill"]
        canvas.mosaic_blur = self._shared["mosaic_blur"]
        canvas.highlight_rect = self._shared["highlight_rect"]
        canvas.font_size = self._shared["font_size"]
        if self._shared.get("font_family"):
            canvas.font_family = self._shared["font_family"]
        canvas.step_diameter = self._shared["step_diameter"]
        canvas.set_float_style(**self._shared.get("float_style", {}))
        canvas.set_tool_cursor()
        canvas.shapes_changed.connect(self._refresh_actions)
        canvas.shapes_changed.connect(self.session_dirty)
        canvas.float_changed.connect(self._refresh_actions)
        canvas.context_action.connect(self._on_canvas_context)
        canvas.color_picked.connect(self._on_color_picked)
        canvas.selection_changed.connect(self._on_selection_changed)
        canvas.escape_idle.connect(self._on_canvas_escape)  # 非选择工具先退回选择，空闲再关闭
        canvas.zoom_changed.connect(lambda z, c=canvas: self._on_canvas_zoom(c, z))

        scroll = QScrollArea()
        canvas._scroll_area = scroll            # 拖动查看时要用它调滚动条
        scroll.setWidget(canvas)
        scroll.setWidgetResizable(False)
        scroll.setAlignment(Qt.AlignCenter)

        import time as _time
        sz = canvas.image_size()
        default_title = tr("截图 {}").format(_time.strftime("%m-%d %H:%M:%S"))
        idx = self.tabs.addTab(scroll, title or default_title)
        # 悬停信息由自定义缩略图预览浮窗统一展示，避免原生 ToolTip 抢占
        # 自定义关闭按钮（自带图标在深色主题下几乎看不见）
        close_btn = QToolButton()
        close_btn.setObjectName("tabclose")
        close_btn.setFixedSize(16, 16)
        close_btn.setText("✕")
        close_btn.setToolTip(tr("关闭此标签 (Ctrl+W)"))
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(lambda _=False, page=scroll: self._close_page(page))
        self.tabs.tabBar().setTabButton(idx, QTabBar.RightSide, close_btn)

        if switch_to:
            self._gallery_mode = False       # 新截图要显示画布，从预览页退出
            self._return_to_gallery = False
            self.tabs.setCurrentIndex(idx)
            self._fit_canvas(canvas, scroll)
        if apply_defaults:
            # 设为默认的水印 / 边框：新截图自动加上（可 Ctrl+Z 撤销）
            defaults = load_default()
            if defaults.get("auto"):
                canvas.push_undo()
                canvas.shapes.append(WatermarkShape(defaults,
                                                    canvas.base_pixmap.size()))
            try:
                from border import load_border_default
                bcfg = load_border_default()
                if bcfg.get("auto"):
                    canvas.apply_border(bcfg)  # 内部会 push_undo，可撤销
            except Exception:                  # noqa: BLE001
                pass
        if switch_to:
            self._update_empty_state()         # 有标签了：收起空状态、放开菜单
            self.session_dirty.emit()
        return canvas

    def showEvent(self, e):
        """首次打开多图编辑器先给照片墙；开始工作后的新增截图不打断编辑。"""
        super().showEvent(e)
        if not getattr(self, "_default_view_decided", False):
            self._default_view_decided = True
            if self.tabs.count() > 1:
                # 先让编辑窗口、菜单和全局热键拿到一帧；照片墙的缩略图
                # 在下一批事件里再开始，避免启动第一条用户输入被抢在后面。
                QTimer.singleShot(80, self.preview_all)

    def closeEvent(self, e):
        """关窗口前把会话存一次。

        不然窗口一关、标签就没了，之后点「显示编辑器」只能得到空白窗口 ——
        用户会觉得"历史不见了"（就是这么被反馈的）。
        """
        self._hide_tab_preview()
        try:
            self.closing.emit()
        except Exception:                          # noqa: BLE001
            pass
        super().closeEvent(e)

    def retranslate(self):
        """语言切换后刷新界面文案（画布与标注不受影响）。

        做法是"把当前显示的文案再翻译一次"：i18n 内部有译文→原文的反查，
        所以英文/繁体文本也能翻译回目标语言，反复切换不会错乱。
        """
        from i18n import tr as _tr
        self.setWindowTitle(_tr("PyShot 编辑器"))
        # 瀑布流预览页的文案（数量那行是格式化过的，通用扫描翻不回来）
        try:
            self.gallery.retranslate()
        except Exception:                          # noqa: BLE001
            pass
        # 通用扫描：按钮 / 标签 / 复选框 / 分组框的文本与提示
        for w in self.findChildren(object):
            try:
                if hasattr(w, "text") and callable(getattr(w, "setText", None)):
                    txt = w.text()
                    if txt:
                        w.setText(_tr(txt))
                if hasattr(w, "setToolTip"):
                    tip = w.toolTip()
                    if tip:
                        w.setToolTip(_tr(tip))
            except Exception:                      # noqa: BLE001
                continue
        # 工具轨道与状态栏
        try:
            for tid, name, tip in TOOLS:
                btn = self.tool_buttons.get(tid)
                if btn is not None:
                    btn.setToolTip(_tr("{} — {}", _tr(name), _tr(tip)))
            self.set_tool(self.tool)
        except Exception:                          # noqa: BLE001
            pass

    def close_tab(self, idx: int):
        page = self.tabs.widget(idx)
        if page is not None:
            self._close_page(page)

    def _close_page(self, page):
        idx = self.tabs.indexOf(page)
        if idx < 0:
            return
        self._hide_tab_preview()
        self.tabs.removeTab(idx)
        self._update_empty_state()
        page.setParent(None)
        page.deleteLater()
        if self.tabs.count() > 0:
            self._on_tab_changed(self.tabs.currentIndex())
        else:
            self._refresh_actions()
        self.tabs_closed.emit()

    def _close_pages(self, pages: list):
        if not pages:
            return
        self.tabs.blockSignals(True)
        try:
            for page in pages:
                idx = self.tabs.indexOf(page)
                if idx >= 0:
                    self.tabs.removeTab(idx)
                    page.setParent(None)
                    page.deleteLater()
        finally:
            self.tabs.blockSignals(False)
        self._update_empty_state()
        if self.tabs.count() > 0:
            self._on_tab_changed(self.tabs.currentIndex())
        else:
            self._refresh_actions()
        self.tabs_closed.emit()

    def _show_tab_menu(self, idx: int, global_pos: QPoint):
        if not (0 <= idx < self.tabs.count()):
            return
        menu = QMenu(self)
        act_rename = menu.addAction(tr("重命名标签…"))
        act_rename.triggered.connect(lambda: self._rename_tab(idx))
        menu.addSeparator()
        act_close = menu.addAction(tr("关闭此标签 (Ctrl+W)").split(" (")[0])
        act_close.triggered.connect(lambda: self.close_tab(idx))
        act_others = menu.addAction(tr("关闭其他标签"))
        act_others.setEnabled(self.tabs.count() > 1)
        act_others.triggered.connect(
            lambda: self._close_pages([
                self.tabs.widget(i) for i in range(self.tabs.count()) if i != idx
            ]))
        act_right = menu.addAction(tr("关闭右侧标签"))
        act_right.setEnabled(idx < self.tabs.count() - 1)
        act_right.triggered.connect(
            lambda: self._close_pages([
                self.tabs.widget(i) for i in range(idx + 1, self.tabs.count())
            ]))
        act_all = menu.addAction(tr("关闭全部标签"))
        act_all.triggered.connect(
            lambda: self._close_pages([
                self.tabs.widget(i) for i in range(self.tabs.count())
            ]))
        menu.addSeparator()
        act_gallery = menu.addAction(tr("全部截图"))
        act_gallery.triggered.connect(self.preview_all)
        menu.exec(global_pos)

    def _rename_tab(self, idx: int):
        if not (0 <= idx < self.tabs.count()):
            return
        old_title = self.tabs.tabText(idx)
        new_title, ok = QInputDialog.getText(
            self, tr("重命名标签…").rstrip("…"), tr("输入新标签名称"), text=old_title)
        if ok and new_title.strip():
            self.tabs.setTabText(idx, new_title.strip())
            self._update_current_tab_button()
            self.session_dirty.emit()

    def _ensure_tab_preview(self):
        if getattr(self, "_bar_preview", None) is None:
            pv = QFrame(self, Qt.ToolTip | Qt.FramelessWindowHint)
            pv.setObjectName("tabpreview")
            lay = QVBoxLayout(pv)
            lay.setContentsMargins(8, 8, 8, 8)
            lay.setSpacing(4)
            img_lab = QLabel(pv)
            img_lab.setAlignment(Qt.AlignCenter)
            cap_lab = QLabel(pv)
            cap_lab.setObjectName("tabpreviewcap")
            cap_lab.setAlignment(Qt.AlignCenter)
            lay.addWidget(img_lab)
            lay.addWidget(cap_lab)
            self._bar_preview = pv
            self._bar_preview_img = img_lab
            self._bar_preview_cap = cap_lab
        return self._bar_preview

    def _poll_tab_bar_hover(self):
        """可靠轮询标签栏悬停状态：不依赖 QTabBar 子控件事件传递。

        悬停 0.6 秒才弹缩略图：点标签切换时鼠标必然扫过标签栏，一换就弹
        看起来就是"一切换就弹窗"；切完标签后再静默 0.4 秒，点击/拖动期间
        也不弹（按着鼠标就弹窗最烦人）。
        """
        if (not self.isVisible() or not self.isActiveWindow()
                or self.tabs.count() == 0
                or not self.tabs.tabBar().isVisible()
                or QApplication.activePopupWidget() is not None
                or QApplication.mouseButtons() != Qt.NoButton):
            self._hover_tab_idx = -1
            self._hover_since = 0.0
            self._hide_tab_preview()
            return
        tbar = self.tabs.tabBar()
        pos = tbar.mapFromGlobal(QCursor.pos())
        idx = tbar.tabAt(pos) if tbar.rect().contains(pos) else -1
        if idx < 0:
            self._hover_tab_idx = -1
            self._hover_since = 0.0
            self._hide_tab_preview()
            return
        now = time.perf_counter()
        if idx != self._hover_tab_idx:
            self._hover_tab_idx = idx
            self._hover_since = now
            self._hide_tab_preview()          # 换到别的标签：先收起旧预览
            return
        if now < getattr(self, "_tab_preview_suppress", 0.0):
            return                            # 刚切换完标签：先别弹
        if now - self._hover_since < TAB_PREVIEW_DELAY_SEC:
            return                            # 悬停还没停够
        pv = getattr(self, "_bar_preview", None)
        if pv is not None and pv.isVisible():
            return
        r = tbar.tabRect(idx)
        anchor = tbar.mapToGlobal(QPoint(r.left(), r.bottom() + 4))
        if enabled():
            log("标签预览", f"触发 idx={idx} pos=({pos.x()},{pos.y()}) "
                           f"anchor=({anchor.x()},{anchor.y()})")
        self._show_tab_preview_for(idx, anchor)

    def _show_tab_preview_for(self, idx: int, anchor: QPoint):
        if not (0 <= idx < self.tabs.count()):
            if enabled():
                log("标签预览", f"跳过 idx越界={idx}/{self.tabs.count()}")
            self._hide_tab_preview()
            return
        scroll = self.tabs.widget(idx)
        c = scroll.widget() if isinstance(scroll, QScrollArea) else None
        if not isinstance(c, Canvas):
            if enabled():
                log("标签预览", f"跳过 非Canvas={type(c)}")
            self._hide_tab_preview()
            return
        thumb = c.thumbnail_pixmap(280, 190)
        if thumb.isNull():
            if enabled():
                log("标签预览", f"跳过 缩略图为空 loaded={c.is_loaded()} lazy={c._lazy_path} file={c._session_file}")
            self._hide_tab_preview()
            return
        pv = self._ensure_tab_preview()
        self._bar_preview_img.setPixmap(thumb)
        sz = c.image_size()
        created = getattr(c, "_created_at", "")
        cap = f"{self.tabs.tabText(idx)} · {sz.width()}×{sz.height()}"
        if created:
            cap += f" · {created}"
        self._bar_preview_cap.setText(cap)
        pv.adjustSize()
        scr = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        sg = scr.availableGeometry() if scr else QRect(0, 0, 1920, 1080)
        px = min(max(sg.left() + 4, anchor.x()), sg.right() - pv.width() - 4)
        py = anchor.y()
        if py + pv.height() > sg.bottom() - 4:
            py = max(sg.top() + 4, anchor.y() - pv.height() - 36)
        pv.move(px, py)
        pv.show()
        pv.raise_()
        if enabled():
            log("标签预览", f"已显示 idx={idx} rect=({px},{py},{pv.width()}x{pv.height()}) thumb={thumb.width()}x{thumb.height()}")

    def _hide_tab_preview(self):
        pv = getattr(self, "_bar_preview", None)
        if pv is not None:
            pv.hide()

    def _show_tab_list_popup(self, anchor=None):
        """右侧标签列表弹窗：鼠标移到任意条目上即快速显示缩略图预览。"""
        if self.tabs.count() == 0:
            return
        from PySide6.QtWidgets import QListWidget, QListWidgetItem

        popup = QFrame(self, Qt.Popup | Qt.FramelessWindowHint)
        popup.setObjectName("tablistpopup")
        p_lay = QVBoxLayout(popup)
        p_lay.setContentsMargins(4, 4, 4, 4)

        lst = QListWidget(popup)
        lst.setMouseTracking(True)
        lst.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        p_lay.addWidget(lst)

        preview = QFrame(self, Qt.ToolTip | Qt.FramelessWindowHint)
        preview.setObjectName("tabpreview")
        pv_lay = QVBoxLayout(preview)
        pv_lay.setContentsMargins(8, 8, 8, 8)
        pv_lay.setSpacing(4)
        pv_img = QLabel(preview)
        pv_img.setAlignment(Qt.AlignCenter)
        pv_cap = QLabel(preview)
        pv_cap.setObjectName("tabpreviewcap")
        pv_cap.setAlignment(Qt.AlignCenter)
        pv_lay.addWidget(pv_img)
        pv_lay.addWidget(pv_cap)

        cur = self.tabs.currentIndex()
        for i in range(self.tabs.count()):
            scroll = self.tabs.widget(i)
            c = scroll.widget() if isinstance(scroll, QScrollArea) else None
            sz_str = ""
            if isinstance(c, Canvas):
                sz = c.image_size()
                sz_str = f"  ({sz.width()}×{sz.height()})"
            prefix = "✓ " if i == cur else "   "
            item = QListWidgetItem(f"{prefix}{self.tabs.tabText(i)}{sz_str}")
            item.setData(Qt.UserRole, i)
            lst.addItem(item)
        lst.setCurrentRow(cur)

        w = 250
        row_h = 30
        h = min(400, max(60, self.tabs.count() * row_h + 14))
        popup.resize(w, h)

        anchor = anchor or self._tab_list_btn
        btn_br = anchor.mapToGlobal(
            QPoint(anchor.width(), anchor.height()))
        scr = QGuiApplication.screenAt(btn_br) or QGuiApplication.primaryScreen()
        sg = scr.availableGeometry() if scr else QRect(0, 0, 1920, 1080)
        px = min(max(sg.left() + 4, btn_br.x() - w), sg.right() - w - 4)
        py = btn_br.y() + 2
        if py + h > sg.bottom() - 4:
            py = anchor.mapToGlobal(QPoint(0, 0)).y() - h - 2
        py = max(sg.top() + 4, py)
        popup.move(px, py)

        def _show_preview(item):
            if item is None:
                preview.hide()
                return
            idx = int(item.data(Qt.UserRole))
            scroll = self.tabs.widget(idx)
            c = scroll.widget() if isinstance(scroll, QScrollArea) else None
            if not isinstance(c, Canvas):
                preview.hide()
                return
            thumb = c.thumbnail_pixmap(280, 190)
            if thumb.isNull():
                preview.hide()
                return
            pv_img.setPixmap(thumb)
            sz = c.image_size()
            created = getattr(c, "_created_at", "")
            cap = f"{self.tabs.tabText(idx)} · {sz.width()}×{sz.height()}"
            if created:
                cap += f" · {created}"
            pv_cap.setText(cap)
            preview.adjustSize()
            # 优先放在列表左侧，左侧空间不足时放到右侧
            vx = popup.x() - preview.width() - 8
            if vx < sg.left() + 4:
                vx = min(popup.x() + popup.width() + 8, sg.right() - preview.width() - 4)
            vy = min(max(sg.top() + 4, popup.y()), sg.bottom() - preview.height() - 4)
            preview.move(vx, vy)
            preview.show()

        def _pick(item):
            if item is not None:
                self.tabs.setCurrentIndex(int(item.data(Qt.UserRole)))
            preview.hide()
            popup.close()

        lst.itemEntered.connect(_show_preview)
        lst.itemClicked.connect(_pick)
        lst.itemActivated.connect(_pick)
        popup.destroyed.connect(preview.deleteLater)
        old_hide = popup.hideEvent

        def _on_hide(ev):
            preview.hide()
            old_hide(ev)

        popup.hideEvent = _on_hide
        self._tab_list_popup = popup
        self._tab_preview_tip = preview
        popup.show()
        _show_preview(lst.currentItem())

    def _on_tab_changed(self, idx: int):
        # 刚切换完标签：先别弹悬停预览（用户可能还想连点下一个）
        self._tab_preview_suppress = time.perf_counter() + TAB_PREVIEW_SUPPRESS_SEC
        self._hide_tab_preview()
        self._update_current_tab_button()
        canvas = self.canvas
        if canvas is None:
            return
        canvas.ensure_loaded()
        # 新标签沿用当前工具/颜色/线宽/字号
        canvas.tool = self._shared["tool"]
        canvas.color = QColor(self._shared["color"])
        canvas.pen_width = self._shared["pen_width"]
        canvas.fill = self._shared["fill"]
        canvas.mosaic_blur = self._shared["mosaic_blur"]
        canvas.highlight_rect = self._shared["highlight_rect"]
        canvas.font_size = self._shared["font_size"]
        if self._shared.get("font_family"):
            canvas.font_family = self._shared["font_family"]
        canvas.step_diameter = self._shared["step_diameter"]
        canvas.set_float_style(**self._shared.get("float_style", {}))
        canvas.set_tool_cursor()
        self.zoom_label.setText(f"{round(canvas.zoom * 100)}%")
        self._refresh_swatch_state()
        self._refresh_actions()
        self._refresh_size_label()
        self._on_selection_changed(canvas._selected)

        QTimer.singleShot(0, self._autofit_current)
    def _on_canvas_zoom(self, canvas: Canvas, zoom: float):
        if canvas is self.canvas:
            self.zoom_label.setText(f"{round(zoom * 100)}%")
            self._refresh_size_label()

    def _refresh_size_label(self):
        canvas = self.canvas
        if canvas is None:
            return
        sz = canvas.image_size()
        self.size_label.setText(f"{sz.width()} × {sz.height()} px")

    # ---------- 工具栏 ----------
    # 工具分组（用细线分隔），让工具轨道有清晰的层级
    _TOOL_GROUPS = [
        ["select"],
        ["rect", "ellipse", "line", "arrow", "pen"],
        ["step", "text", "highlight", "mosaic"],
        ["pick", "crop"],
        ["pan"],
    ]

    def _build_toolbar(self) -> QWidget:
        """左侧工具条：包一层滚动区，免得工具条把窗口的最小高度顶死。

        以前 13 个工具竖着排要 640px，窗口最小高度被顶到 782px —— 屏幕矮一点
        就没法把编辑器压小。现在工具条可以滚（鼠标滚轮也行），窗口能压到很矮；
        另外「视图 → 显示左侧工具条」可以整条收起。
        """
        bar = QFrame()
        bar.setObjectName("sidebar")
        bar.setAttribute(Qt.WA_StyledBackground, True)
        bar.setFrameShape(QFrame.NoFrame)      # 去掉默认立体边框
        v = QVBoxLayout(bar)
        # 左右留 3px：这样"44px 按钮 + 3+3" = 50px，正好塞进"56px 轨道 - 6px 滚动条"
        v.setContentsMargins(4, 8, 4, 8)
        v.setSpacing(2)
        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(True)
        self.tool_buttons = {}
        tips = {tid: (name, tip) for tid, name, tip in TOOLS}
        first_group = True
        for group in self._TOOL_GROUPS:
            if not first_group:
                sep = QFrame()
                sep.setObjectName("railsep")
                sep.setFrameShape(QFrame.HLine)
                v.addWidget(sep)
            first_group = False
            for tid in group:
                name, tip = tips[tid]
                btn = QToolButton()
                btn.setObjectName("toolbtn")
                btn.setIcon(make_tool_icon(tid))
                btn.setIconSize(QSize(20, 20))
                btn.setFixedSize(36, 36)
                btn.setToolButtonStyle(Qt.ToolButtonIconOnly)
                btn.setToolTip(tr("{} — {}", tr(name), tr(tip)))
                btn.setCheckable(True)
                btn.setCursor(Qt.PointingHandCursor)
                btn.clicked.connect(lambda checked, t=tid: self.set_tool(t))
                self.tool_group.addButton(btn)
                self.tool_buttons[tid] = btn
                v.addWidget(btn, 0, Qt.AlignHCenter)
        self.tool_buttons["select"].setChecked(True)
        v.addStretch(1)

        scroll = QScrollArea()
        scroll.setObjectName("railscroll")
        scroll.setWidget(bar)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setFixedWidth(RAIL_WIDTH)
        # 只保证"能放下两三个按钮"，剩下的交给滚动 —— 这就是窗口能压矮的关键
        scroll.setMinimumHeight(RAIL_MIN_H)
        scroll.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.tool_rail = bar
        self.tool_scroll = scroll
        return scroll

    def _action_button(self, action: QAction) -> QToolButton:
        """把一个 QAction 包成普通按钮（用于流式顶栏）。"""
        btn = QToolButton()
        btn.setObjectName("topbtn")
        btn.setDefaultAction(action)
        btn.setCursor(Qt.PointingHandCursor)
        return btn

    _CTRL_H = 30          # 顶栏控件统一高度（对齐的关键）

    def _group(self, *widgets) -> QWidget:
        """把若干控件打包成"原子组"：换行时整组一起走，不会被拆散。"""
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        for w in widgets:
            h.addWidget(w)
        return box

    def _labeled(self, text: str, widget: QWidget) -> QWidget:
        """标签 + 控件的原子组（垂直居中，换行时不会分开）。"""
        lab = QLabel(text)
        lab.setAlignment(Qt.AlignVCenter | Qt.AlignRight)
        return self._group(lab, widget)

    def _top_sep(self) -> QFrame:
        """顶栏分组之间的细竖分隔线（与控件等高居中）。"""
        sep = QFrame()
        sep.setObjectName("topsep")
        sep.setFrameShape(QFrame.VLine)
        sep.setFixedSize(1, 20)
        return sep

    def _build_topbar(self):
        """现代化双层顶栏：
        - 第一层（操作栏）：高频全局动作（截图 / 撤销重做 / 上下文确认 / 输出操作）
        - 第二层（属性栏）：单排快速色板 + 按当前工具自动显隐的参数控件
        """
        bar = QWidget()
        self._topbar = bar
        bar.setObjectName("topbar")
        bar.setAttribute(Qt.WA_StyledBackground, True)
        outer = QVBoxLayout(bar)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---------- 第一层：主操作栏 ----------
        action_host = QWidget()
        action_host.setObjectName("actionbar")
        action_host.setAttribute(Qt.WA_StyledBackground, True)
        a_lay = QHBoxLayout(action_host)
        a_lay.setContentsMargins(12, 7, 12, 7)
        a_lay.setSpacing(8)

        btn_shot = QPushButton(tr("截图"))
        btn_shot.setObjectName("primarybtn")
        btn_shot.setIcon(make_icon("camera", off_color="#ffffff", on_color="#ffffff"))
        btn_shot.setIconSize(QSize(16, 16))
        btn_shot.setFixedHeight(self._CTRL_H)
        btn_shot.setToolTip(tr("截取新区域\n会自动最小化编辑器，截完回到这里新增标签"))
        btn_shot.setCursor(Qt.PointingHandCursor)
        btn_shot.clicked.connect(self.capture_requested)
        self.btn_shot = btn_shot
        a_lay.addWidget(btn_shot)
        a_lay.addWidget(self._top_sep())

        self.act_undo = QAction(tr("撤销"), self)
        self.act_undo.setToolTip(tr("撤销 (Ctrl+Z)"))
        self.act_undo.triggered.connect(lambda: self.canvas and self.canvas.undo())
        self.act_redo = QAction(tr("重做"), self)
        self.act_redo.setToolTip(tr("重做 (Ctrl+Y)"))
        self.act_redo.triggered.connect(lambda: self.canvas and self.canvas.redo())

        undo_btn = self._icon_button("undo", tr("撤销 (Ctrl+Z)"),
                                     lambda: self.canvas and self.canvas.undo())
        redo_btn = self._icon_button("redo", tr("重做 (Ctrl+Y)"),
                                     lambda: self.canvas and self.canvas.redo())
        self.btn_undo, self.btn_redo = undo_btn, redo_btn
        a_lay.addWidget(self._group(undo_btn, redo_btn))

        # 上下文确认胶囊（仅在裁剪或浮动粘贴时显示）
        self.act_crop_ok = QAction(tr("应用裁剪"), self)
        self.act_crop_ok.setToolTip(tr("应用裁剪框 (Enter)"))
        self.act_crop_ok.triggered.connect(
            lambda: self.canvas and self.canvas.apply_crop())

        self._ctx_crop_box = QWidget()
        cc_lay = QHBoxLayout(self._ctx_crop_box)
        cc_lay.setContentsMargins(4, 0, 0, 0)
        cc_lay.setSpacing(6)
        btn_crop_ok = QPushButton(tr("应用裁剪"))
        btn_crop_ok.setObjectName("ctxok")
        btn_crop_ok.setFixedHeight(28)
        btn_crop_ok.setCursor(Qt.PointingHandCursor)
        btn_crop_ok.clicked.connect(lambda: self.canvas and self.canvas.apply_crop())
        btn_crop_no = QPushButton(tr("取消"))
        btn_crop_no.setObjectName("ctxcancel")
        btn_crop_no.setFixedHeight(28)
        btn_crop_no.setCursor(Qt.PointingHandCursor)
        btn_crop_no.clicked.connect(lambda: self.canvas and self.canvas.cancel_crop())
        cc_lay.addWidget(btn_crop_ok)
        cc_lay.addWidget(btn_crop_no)
        self._ctx_crop_box.setVisible(False)
        a_lay.addWidget(self._ctx_crop_box)

        self._ctx_float_box = QWidget()
        cf_lay = QHBoxLayout(self._ctx_float_box)
        cf_lay.setContentsMargins(4, 0, 0, 0)
        cf_lay.setSpacing(6)
        btn_fl_ok = QPushButton(tr("固定粘贴的图"))
        btn_fl_ok.setObjectName("ctxok")
        btn_fl_ok.setFixedHeight(28)
        btn_fl_ok.setCursor(Qt.PointingHandCursor)
        btn_fl_ok.clicked.connect(self.commit_pasted)
        btn_fl_no = QPushButton(tr("取消粘贴"))
        btn_fl_no.setObjectName("ctxcancel")
        btn_fl_no.setFixedHeight(28)
        btn_fl_no.setCursor(Qt.PointingHandCursor)
        btn_fl_no.clicked.connect(self.discard_pasted)
        cf_lay.addWidget(btn_fl_ok)
        cf_lay.addWidget(btn_fl_no)
        self._ctx_float_box.setVisible(False)
        a_lay.addWidget(self._ctx_float_box)

        a_lay.addStretch(1)

        act_copy = QAction(tr("复制"), self)
        act_copy.setToolTip(tr("复制到剪贴板 (Ctrl+C)"))
        act_copy.triggered.connect(self.copy_to_clipboard)
        act_pin = QAction(tr("贴图"), self)
        act_pin.setToolTip(tr("把当前结果钉在屏幕最上层（Snipaste 风格）"))
        act_pin.triggered.connect(self.pin_to_screen)
        act_wm = QAction(tr("水印"), self)
        act_wm.setToolTip(
            tr("水印：文字与图片可各自开关（也可同时用）\n"
            "九宫格位置或平铺、各自调不透明度、可旋转与设边距\n"
            "还能「应用并设为默认」，之后新截图自动加"))
        act_wm.triggered.connect(self.add_watermark)
        act_border = QAction(tr("边框"), self)
        act_border.setToolTip(
            tr("加边框（对应 FSCapture 的「特效 → 边缘」）\n"
            "单线/双线/虚线/圆角/投影阴影/立体浮雕/边缘渐隐/拍立得白边\n"
            "边框加在图片外面，图会变大；可 Ctrl+Z 撤销"))
        act_border.triggered.connect(self.add_border)

        for act in (act_copy, act_pin, act_wm, act_border):
            a_lay.addWidget(self._action_button(act))
        a_lay.addWidget(self._top_sep())

        btn_save = QPushButton(tr("保存"))
        btn_save.setObjectName("savebtn")
        btn_save.setFixedHeight(self._CTRL_H)
        btn_save.setToolTip(tr("保存为文件 (Ctrl+S)"))
        btn_save.setCursor(Qt.PointingHandCursor)
        btn_save.clicked.connect(self.save_as)
        a_lay.addWidget(btn_save)

        btn_prefs = QToolButton()
        btn_prefs.setObjectName("prefsbtn")
        btn_prefs.setText("⚙")
        btn_prefs.setFixedSize(self._CTRL_H, self._CTRL_H)
        btn_prefs.setStyleSheet("padding: 0px; font-size: 15px;")
        btn_prefs.setToolTip(tr("打开偏好设置 (Ctrl+,)"))
        btn_prefs.setCursor(Qt.PointingHandCursor)
        btn_prefs.clicked.connect(self.open_preferences)
        a_lay.addWidget(btn_prefs)
        outer.addWidget(action_host)

        # ---------- 第二层：精简上下文属性栏 ----------
        prop_host = QWidget()
        prop_host.setObjectName("propbar")
        prop_host.setAttribute(Qt.WA_StyledBackground, True)
        p_lay = FlowLayout(prop_host, margin=6, spacing=10)
        p_lay.setContentsMargins(12, 5, 12, 5)

        color_label = QLabel(tr("颜色"))
        color_label.setAlignment(Qt.AlignVCenter)
        self.current_color_btn = QPushButton()
        self.current_color_btn.setObjectName("currentColor")
        self.current_color_btn.setFixedSize(22, 22)
        self.current_color_btn.setCursor(Qt.PointingHandCursor)
        self.current_color_btn.clicked.connect(self._pick_color)

        # 精简单排 10 个常用圆形色板 + 展开调色盘
        quick_colors = [
            PALETTE[0], PALETTE[1], PALETTE[2], PALETTE[3], PALETTE[4],
            PALETTE[5], PALETTE[6], PALETTE[8], PALETTE[10], PALETTE[16],
        ]
        palette_box = QWidget()
        pgrid = QHBoxLayout(palette_box)
        pgrid.setContentsMargins(0, 0, 0, 0)
        pgrid.setSpacing(4)
        self.color_buttons = []
        self._quick_palette = quick_colors
        for hexs in quick_colors:
            b = QPushButton()
            b.setObjectName("swatch")
            b.setFixedSize(18, 18)
            b.setStyleSheet(f"background:{hexs};")
            b.setToolTip(hexs)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda checked, c=hexs: self.set_color(QColor(c)))
            pgrid.addWidget(b)
            self.color_buttons.append(b)
        more_palette = QPushButton("▾")
        more_palette.setObjectName("swatchMore")
        more_palette.setFixedSize(18, 18)
        more_palette.setToolTip(tr("更多颜色…（基本颜色 + 自定义颜色）"))
        more_palette.setCursor(Qt.PointingHandCursor)
        more_palette.clicked.connect(self._pick_from_palette)
        pgrid.addWidget(more_palette)
        more = QPushButton("…")
        more.setObjectName("swatchMore")
        more.setFixedSize(18, 18)
        more.setToolTip(tr("自定义颜色"))
        more.setCursor(Qt.PointingHandCursor)
        more.clicked.connect(self._pick_color)
        pgrid.addWidget(more)

        self._grp_color = self._group(color_label, self.current_color_btn, palette_box)
        p_lay.addWidget(self._grp_color)
        self._refresh_swatch_state()

        self.width_spin = SpinBox()
        self.width_spin.setRange(1, 20)
        self.width_spin.setValue(self._shared["pen_width"])
        self.width_spin.setFixedHeight(26)
        self.width_spin.setFixedWidth(58)
        self.width_spin.valueChanged.connect(self._on_width_changed)
        self._grp_width = self._labeled(tr("线宽"), self.width_spin)
        p_lay.addWidget(self._grp_width)

        self.font_combo = QComboBox()
        self.font_combo.setFixedHeight(26)
        self.font_combo.setMaximumWidth(148)
        self.font_combo.setToolTip(tr("选择文字字体"))
        self._font_combo_loaded = False
        self.font_combo.addItem("Microsoft YaHei")
        self.font_combo.currentTextChanged.connect(self._on_font_family_text_changed)
        self._grp_font_family = self._labeled(tr("字体"), self.font_combo)
        p_lay.addWidget(self._grp_font_family)

        self.font_spin = SpinBox()
        self.font_spin.setRange(10, 96)
        self.font_spin.setValue(self._shared["font_size"])
        self.font_spin.setFixedHeight(26)
        self.font_spin.setFixedWidth(58)
        self.font_spin.valueChanged.connect(self._on_font_changed)
        self._grp_font = self._labeled(tr("字号"), self.font_spin)
        p_lay.addWidget(self._grp_font)

        self.step_spin = SpinBox()
        self.step_spin.setRange(16, 240)
        self.step_spin.setSingleStep(2)
        self.step_spin.setSuffix(" px")
        self.step_spin.setValue(int(self._shared["step_diameter"]))
        self.step_spin.setFixedHeight(26)
        self.step_spin.setFixedWidth(76)
        self.step_spin.setToolTip(tr("序号圆的大小\n选中已有序号时可直接调整它的大小"))
        self.step_spin.valueChanged.connect(self._on_step_size_changed)
        self._grp_step = self._labeled(tr("序号"), self.step_spin)
        p_lay.addWidget(self._grp_step)

        self.btn_fill = QToolButton()
        self.btn_fill.setObjectName("filltoggle")
        self.btn_fill.setText(tr("填充"))
        self.btn_fill.setToolTip(tr("半透明填充（矩形/椭圆）"))
        self.btn_fill.setCheckable(True)
        self.btn_fill.setChecked(self._shared["fill"])
        self.btn_fill.setFixedHeight(26)
        self.btn_fill.setCursor(Qt.PointingHandCursor)
        self.btn_fill.toggled.connect(self._on_fill_changed)
        p_lay.addWidget(self.btn_fill)

        self.btn_blur = QToolButton()
        self.btn_blur.setObjectName("filltoggle")
        self.btn_blur.setText(tr("平滑模糊"))
        self.btn_blur.setToolTip(tr("切换像素马赛克 / 平滑模糊"))
        self.btn_blur.setCheckable(True)
        self.btn_blur.setChecked(self._shared["mosaic_blur"])
        self.btn_blur.setFixedHeight(26)
        self.btn_blur.setCursor(Qt.PointingHandCursor)
        self.btn_blur.toggled.connect(self._on_blur_changed)
        p_lay.addWidget(self.btn_blur)

        self.btn_hl_rect = QToolButton()
        self.btn_hl_rect.setObjectName("filltoggle")
        self.btn_hl_rect.setText(tr("矩形高亮"))
        self.btn_hl_rect.setToolTip(tr("切换自由涂抹 / 拉框矩形高亮（适合整行整列标亮）"))
        self.btn_hl_rect.setCheckable(True)
        self.btn_hl_rect.setChecked(self._shared["highlight_rect"])
        self.btn_hl_rect.setFixedHeight(26)
        self.btn_hl_rect.setCursor(Qt.PointingHandCursor)
        self.btn_hl_rect.toggled.connect(self._on_hl_rect_changed)
        p_lay.addWidget(self.btn_hl_rect)

        self._prop_bar = prop_host
        outer.addWidget(prop_host)

        self._build_statusbar_zoom()
        self._sync_context_controls()
        return bar

    def _icon_button(self, icon_name: str, tip: str, fn) -> QToolButton:
        btn = QToolButton()
        btn.setObjectName("topbtn")
        btn.setIcon(make_icon(icon_name))
        btn.setIconSize(QSize(18, 18))
        btn.setFixedSize(self._CTRL_H + 4, self._CTRL_H)
        btn.setToolTip(tip)
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(fn)
        return btn

    def _build_statusbar_zoom(self):
        """状态栏：当前截图选择器 + 工具，右侧缩放胶囊。"""
        sb = self.statusBar()
        sb.setSizeGripEnabled(False)      # 去掉右下角的多余手柄
        self.current_tab_btn = QToolButton()
        self.current_tab_btn.setObjectName("currentTabButton")
        self.current_tab_btn.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.current_tab_btn.setCursor(Qt.PointingHandCursor)
        self.current_tab_btn.setMinimumWidth(150)
        self.current_tab_btn.setMaximumWidth(280)
        self.current_tab_btn.setFixedHeight(24)
        self.current_tab_btn.clicked.connect(
            lambda: self._show_tab_list_popup(self.current_tab_btn))
        sb.addWidget(self.current_tab_btn)
        self.tool_name_label = QLabel()
        self.tool_name_label.setObjectName("toolname")
        self.tool_name_label.setText(tr("工具：选择"))
        sb.addWidget(self.tool_name_label)
        self.size_label = QLabel("")
        self.size_label.setObjectName("sizelabel")
        sb.addPermanentWidget(self.size_label)
        zoom_group = QWidget()
        zoom_group.setObjectName("zoomgroup")
        zoom_group.setAttribute(Qt.WA_StyledBackground, True)
        zlay = QHBoxLayout(zoom_group)
        zlay.setContentsMargins(6, 2, 6, 2)
        zlay.setSpacing(2)

        def _zbtn(text, tip, fn, width=28):
            b = QPushButton(text)
            b.setObjectName("zoombtn")
            b.setFixedSize(width, 24)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            return b

        zoom_out = _zbtn("−", tr("缩小 (Ctrl+滚轮)"),
                         lambda: self.canvas and self.canvas.set_zoom(self.canvas.zoom / 1.2))
        self.zoom_label = QLabel("100%")
        self.zoom_label.setObjectName("zoomlabel")
        self.zoom_label.setMinimumWidth(46)
        self.zoom_label.setAlignment(Qt.AlignCenter)
        zoom_in = _zbtn("＋", tr("放大 (Ctrl+滚轮)"),
                        lambda: self.canvas and self.canvas.set_zoom(self.canvas.zoom * 1.2))
        zlay.addWidget(zoom_out)
        zlay.addWidget(self.zoom_label)
        zlay.addWidget(zoom_in)
        sep = QFrame()
        sep.setObjectName("zoomsep")
        sep.setFrameShape(QFrame.VLine)
        zlay.addWidget(sep)
        zlay.addWidget(_zbtn("100%", tr("实际像素 (1:1)"),
                             lambda: self.canvas and self.canvas.set_zoom(1.0), width=44))
        zlay.addWidget(_zbtn(tr("适应"), tr("缩放以适应窗口"),
                             self._zoom_fit, width=44))
        sb.addPermanentWidget(zoom_group)

    def _build_shortcuts(self):
        # 注意：Ctrl+Z / Ctrl+Y / Ctrl+S / Ctrl+C / Ctrl+W / Ctrl+O 这些
        # **已经由菜单栏的 QAction 提供**，这里不能再注册一遍 ——
        # 同一个窗口里两个动作用同一个按键序列会被 Qt 判为"歧义"，
        # 结果是**两个都不触发**（Ctrl+Z 失效就是这么来的）。
        # 这里只放菜单里没有的：重做备选键、切标签、以及单字母工具键。
        for seq, fn in [
            ("Ctrl+Shift+Z", lambda: self.canvas and self.canvas.redo()),
            ("Ctrl+Tab", lambda: self.tabs.setCurrentIndex(
                (self.tabs.currentIndex() + 1) % max(1, self.tabs.count()))),
        ]:
            a = QAction(self)
            a.setShortcut(QKeySequence(seq))
            a.triggered.connect(fn)
            self.addAction(a)
        # 工具快捷键（输入框获焦时不抢按键）
        for key, tid in zip("VRELAPSTHMIC", [t[0] for t in TOOLS]):
            a = QAction(self)
            a.setShortcut(QKeySequence(key))
            a.triggered.connect(
                lambda checked=False, t=tid: self._trigger_tool_shortcut(t))
            self.addAction(a)

    def set_hotkey_hint(self, hotkey: str, fullhotkey: str = ""):
        """把当前生效的全局热键告知编辑器（截图按钮提示 + 帮助里也要用）。"""
        self.hotkey_hint = hotkey or ""
        self.full_hotkey_hint = fullhotkey or ""
        if not hasattr(self, "btn_shot"):
            return
        suffix = f"（{hotkey}）" if hotkey else ""
        self.btn_shot.setToolTip(
            tr("截取新区域{}\n会自动最小化编辑器，截完回到这里新增标签", suffix))

    # ---------- 行为 ----------
    def _trigger_tool_shortcut(self, tid: str):
        fw = QApplication.focusWidget()
        if isinstance(fw, (QPlainTextEdit, QLineEdit)):
            return
        self.set_tool(tid)

    def set_tool(self, tid: str):
        canvas = self.canvas
        if canvas is not None:
            canvas._commit_text()
        if tid != "pick":
            self._prev_tool = tid
        self._shared["tool"] = tid
        # 应用到所有标签，仅重绘当前可见画布
        cur = self.canvas
        for i in range(self.tabs.count()):
            c = self.tabs.widget(i).widget()
            if isinstance(c, Canvas):
                c.tool = tid
                if tid != "crop":
                    c._crop_rect = None
                c._selected = None
                c._hover_pos = None
                if c is cur:
                    c.set_tool_cursor()
                    c.update()
        self.tool_buttons[tid].setChecked(True)
        # 工具条可滚动：用快捷键/取色切回来的工具也要滚进可见区
        try:
            if getattr(self, "tool_scroll", None) is not None:
                self.tool_scroll.ensureWidgetVisible(self.tool_buttons[tid], 0, 12)
        except Exception:                          # noqa: BLE001
            pass
        self._refresh_actions()
        name = dict((t, n) for t, n, _ in TOOLS).get(tid, tid)
        self.tool_name_label.setText(tr("工具：") + tr(name))

    def _on_color_picked(self, color: QColor):
        self._refresh_swatch_state()
        self.statusBar().showMessage(
            tr("已取色") + f" {color.name().upper()}" + tr("，切回")
            + tr(dict((t, n) for t, n, _ in TOOLS)[self._prev_tool]) + tr(" 工具"),
            3000)
        self.set_tool(self._prev_tool)  # 取色后自动切回之前的工具

    def set_color(self, color: QColor):
        self._shared["color"] = QColor(color)
        for i in range(self.tabs.count()):
            c = self.tabs.widget(i).widget()
            if isinstance(c, Canvas):
                c.color = QColor(color)
        canvas = self.canvas
        sel = canvas._selected if canvas is not None else None
        if (canvas is not None and sel is not None and sel in canvas.shapes
                and not isinstance(sel, (WatermarkShape, MosaicShape))):
            canvas.push_undo()
            sel.color = QColor(color)
            canvas.update()
            canvas.shapes_changed.emit()
        self._refresh_swatch_state()

    def _on_width_changed(self, v: int):
        self._shared["pen_width"] = v
        for i in range(self.tabs.count()):
            c = self.tabs.widget(i).widget()
            if isinstance(c, Canvas):
                c.pen_width = v
        canvas = self.canvas
        sel = canvas._selected if canvas is not None else None
        if (canvas is not None and sel is not None and sel in canvas.shapes
                and not isinstance(sel, (TextShape, HighlightShape, WatermarkShape))
                and int(sel.width) != int(v)):
            canvas.push_undo()
            sel.width = max(1, int(v))
            canvas.update()
            canvas.shapes_changed.emit()

    def _on_hl_rect_changed(self, on: bool):
        self._shared["highlight_rect"] = bool(on)
        for i in range(self.tabs.count()):
            c = self.tabs.widget(i).widget()
            if isinstance(c, Canvas):
                c.highlight_rect = bool(on)
        self._sync_context_controls()

    def _on_blur_changed(self, on: bool):
        self._shared["mosaic_blur"] = bool(on)
        for i in range(self.tabs.count()):
            c = self.tabs.widget(i).widget()
            if isinstance(c, Canvas):
                c.mosaic_blur = bool(on)
        canvas = self.canvas
        sel = canvas._selected if canvas is not None else None
        if (canvas is not None and isinstance(sel, MosaicShape)
                and sel in canvas.shapes and bool(sel.blur) != bool(on)):
            canvas.push_undo()
            sel.blur = bool(on)
            canvas.update()
            canvas.shapes_changed.emit()

    def _on_fill_changed(self, on: bool):
        self._shared["fill"] = bool(on)
        for i in range(self.tabs.count()):
            c = self.tabs.widget(i).widget()
            if isinstance(c, Canvas):
                c.fill = bool(on)
        canvas = self.canvas
        sel = canvas._selected if canvas is not None else None
        if (canvas is not None and isinstance(sel, RectShape)
                and sel in canvas.shapes and bool(sel.fill) != bool(on)):
            canvas.push_undo()
            sel.fill = bool(on)
            canvas.update()
            canvas.shapes_changed.emit()

    def _populate_font_combo(self):
        self._font_combo_loaded = True
        from PySide6.QtGui import QFontDatabase
        fams = QFontDatabase.families()
        cur = self._shared.get("font_family") or "Microsoft YaHei"
        self.font_combo.blockSignals(True)
        self.font_combo.clear()
        self.font_combo.addItems(fams)
        idx = self.font_combo.findText(cur)
        if idx >= 0:
            self.font_combo.setCurrentIndex(idx)
        self.font_combo.blockSignals(False)

    def _on_font_family_text_changed(self, fam: str):
        if fam:
            self._on_font_family_changed(QFont(fam))

    def _on_font_family_changed(self, font: QFont):
        fam = font.family()
        self._shared["font_family"] = fam
        for i in range(self.tabs.count()):
            c = self.tabs.widget(i).widget()
            if isinstance(c, Canvas):
                c.font_family = fam
        canvas = self.canvas
        shape = canvas._selected if canvas is not None else None
        if isinstance(shape, TextShape) and shape in canvas.shapes and shape.family != fam:
            canvas.push_undo()
            shape.family = fam
            canvas.update()
            canvas.shapes_changed.emit()

    def _on_font_changed(self, v: int):
        """字号：作用于新文字，同时实时调整**选中的文字**（和序号大小一致的手感）。"""
        self._shared["font_size"] = v
        for i in range(self.tabs.count()):
            c = self.tabs.widget(i).widget()
            if isinstance(c, Canvas):
                c.font_size = v
        canvas = self.canvas
        shape = canvas._selected if canvas is not None else None
        if isinstance(shape, TextShape) and shape in canvas.shapes:
            if int(shape.font_size) != int(v):
                canvas.push_undo()
                shape.font_size = max(8, int(v))
                canvas.update()
                canvas.shapes_changed.emit()

    def _on_step_size_changed(self, v: int):
        """序号大小：作用于新序号，同时也实时调整选中的序号。"""
        self._shared["step_diameter"] = v
        for i in range(self.tabs.count()):
            c = self.tabs.widget(i).widget()
            if isinstance(c, Canvas):
                c.step_diameter = v
        canvas = self.canvas
        if canvas is not None:
            canvas.resize_selected_step(v)

    def _on_selection_changed(self, shape):
        """选中序号时把它的实际大小同步到控件上（控件即所见：新序号也用这个值）。"""
        if not hasattr(self, "step_spin"):
            return
        if isinstance(shape, TextShape):
            if hasattr(self, "font_spin"):
                self.font_spin.blockSignals(True)
                self.font_spin.setValue(max(10, min(96, int(shape.font_size))))
                self.font_spin.blockSignals(False)
            if hasattr(self, "font_combo"):
                if not getattr(self, "_font_combo_loaded", False):
                    self._populate_font_combo()
                self.font_combo.blockSignals(True)
                idx = self.font_combo.findText(shape.family or "Microsoft YaHei")
                if idx >= 0:
                    self.font_combo.setCurrentIndex(idx)
                self.font_combo.blockSignals(False)
        if isinstance(shape, StepShape):
            d = int(round(shape.diameter))
            self.step_spin.blockSignals(True)
            self.step_spin.setValue(d)
            self.step_spin.blockSignals(False)
            self._shared["step_diameter"] = d
            for i in range(self.tabs.count()):
                c = self.tabs.widget(i).widget()
                if isinstance(c, Canvas):
                    c.step_diameter = d
        self._sync_context_controls()

    def _refresh_swatch_state(self):
        canvas = self.canvas
        cur = canvas.color.name() if canvas is not None else self._shared["color"].name()
        palette_src = getattr(self, "_quick_palette", PALETTE)
        for b, hexs in zip(self.color_buttons, palette_src):
            b.setProperty("selected", QColor(hexs).name() == cur)
            b.style().unpolish(b)
            b.style().polish(b)
        # 当前颜色按钮：背景就是当前色，提示里带上色值
        try:
            name = QColor(self._shared["color"]).name()
            border_col = current_theme()["border_strong"]
            self.current_color_btn.setStyleSheet(
                f"background:{name}; border:2px solid {border_col};"
                "border-radius:8px;")
            self.current_color_btn.setToolTip(tr("当前颜色") + f"  {name}")
        except Exception:                          # noqa: BLE001
            pass

    def _pick_from_palette(self):
        """打开大调色板（系统拾色盘风格）。"""
        dlg = ColorPaletteDialog(self, self._shared["color"])
        if dlg.exec() == QDialog.Accepted:
            self.set_color(dlg.selected())

    def _pick_color(self):
        current = self.canvas.color if self.canvas is not None else self._shared["color"]
        c = QColorDialog.getColor(current, self, "选择颜色")
        if c.isValid():
            self.set_color(c)

    def _fit_canvas(self, canvas: Canvas, scroll: QScrollArea):
        """让新标签的图片适配可视区（小图不放大超过 100%）。"""
        sz = canvas.image_size()
        iw = max(1, sz.width() / canvas.dpr)
        ih = max(1, sz.height() / canvas.dpr)
        vw = scroll.viewport().width()
        vh = scroll.viewport().height()
        if vw > 80 and vh > 80:
            zx = (vw - 24) / iw
            zy = (vh - 24) / ih
        else:
            screen = QGuiApplication.primaryScreen().availableGeometry()
            zx = (screen.width() * 0.85 - 190) / iw
            zy = (screen.height() * 0.85 - 120) / ih
        target = min(1.0, max(0.1, min(zx, zy)))
        canvas.fit_mode = True                     # 这就是「适应窗口」
        # 滞回：适配本身会让画布尺寸变化 → 滚动条出现/消失 → 视口又变一点，
        # 阈值太小就会来回抖（实测差约 2.4%）。差异小于 3% 视为已经合身。
        if abs(canvas.zoom - target) < 0.03:
            return
        canvas.set_zoom(target)                    # 它会清掉 fit_mode
        canvas.fit_mode = True                     # 适应窗口：再置回

    def resizeEvent(self, e):
        """窗口尺寸变化时，处于"适应模式"的标签跟着重新适配。

        用防抖：拖动窗口会连续触发 resizeEvent，攒一下再算一次。
        """
        super().resizeEvent(e)
        if getattr(self, "_fitting", False):
            return
        if getattr(self, "_resize_timer", None) is None:
            self._resize_timer = QTimer(self)
            self._resize_timer.setSingleShot(True)
            self._resize_timer.timeout.connect(self._autofit_current)
        self._resize_timer.start(60)

    def _autofit_current(self):
        """把当前标签按窗口重新适配（仅当它处于适应模式）。"""
        if getattr(self, "_fitting", False):
            return
        canvas, scroll = self.canvas, self.scroll
        if canvas is None or scroll is None or not getattr(canvas, "fit_mode",
                                                           False):
            return
        self._fitting = True
        try:
            self._fit_canvas(canvas, scroll)
        finally:
            self._fitting = False

    def _zoom_fit(self):
        """缩放画布以适应当前窗口可视区。"""
        canvas, scroll = self.canvas, self.scroll
        if canvas is None or scroll is None:
            return
        iw = max(1, canvas.base_pixmap.width() / canvas.dpr)
        ih = max(1, canvas.base_pixmap.height() / canvas.dpr)
        zx = (scroll.viewport().width() - 24) / iw
        zy = (scroll.viewport().height() - 24) / ih
        canvas.set_zoom(min(4.0, max(0.1, min(zx, zy))))

    def _sync_context_controls(self):
        """按当前工具/选中图形动态显示属性栏与上下文按钮，避免满屏无效控件。"""
        canvas = self.canvas
        tid = canvas.tool if canvas is not None else self._shared.get("tool", "select")
        sel = canvas._selected if canvas is not None else None
        floating = bool(canvas and canvas.has_float())

        if hasattr(self, "_ctx_crop_box"):
            self._ctx_crop_box.setVisible(tid == "crop" and not floating)
        if hasattr(self, "_ctx_float_box"):
            self._ctx_float_box.setVisible(floating)

        show_color = tid in ("rect", "ellipse", "line", "arrow", "pen", "step", "text", "highlight") or (
            tid == "select" and sel is not None
        )
        show_width = tid in ("rect", "ellipse", "line", "arrow", "pen", "step", "highlight", "mosaic") or (
            tid == "select" and sel is not None and not isinstance(sel, TextShape)
        )
        show_font = tid == "text" or (tid == "select" and isinstance(sel, TextShape))
        show_step = tid == "step" or (tid == "select" and isinstance(sel, StepShape))
        show_fill = tid in ("rect", "ellipse") or (tid == "select" and isinstance(sel, RectShape))
        show_blur = tid == "mosaic" or (tid == "select" and isinstance(sel, MosaicShape))
        show_hl_rect = tid == "highlight"
        if tid == "highlight" and hasattr(self, "btn_hl_rect") and self.btn_hl_rect.isChecked():
            show_width = False   # 矩形高亮块无需线宽

        if hasattr(self, "_grp_color"):
            self._grp_color.setVisible(show_color)
        if hasattr(self, "_grp_width"):
            self._grp_width.setVisible(show_width)
        if show_font and hasattr(self, "font_combo") and not getattr(self, "_font_combo_loaded", False):
            self._populate_font_combo()
        if hasattr(self, "_grp_font_family"):
            self._grp_font_family.setVisible(show_font)
        if hasattr(self, "_grp_font"):
            self._grp_font.setVisible(show_font)
        if hasattr(self, "_grp_step"):
            self._grp_step.setVisible(show_step)
        if hasattr(self, "btn_fill"):
            self.btn_fill.setVisible(show_fill)
        if hasattr(self, "btn_blur"):
            self.btn_blur.setVisible(show_blur)
        if hasattr(self, "btn_hl_rect"):
            self.btn_hl_rect.setVisible(show_hl_rect)
        if hasattr(self, "_prop_bar"):
            self._prop_bar.setVisible(any((show_color, show_width, show_font, show_step, show_fill, show_blur, show_hl_rect)))

    def _refresh_actions(self):
        canvas = self.canvas
        has_undo = bool(canvas and canvas._undo_stack)
        has_redo = bool(canvas and canvas._redo_stack)
        self.act_undo.setEnabled(has_undo)
        self.act_redo.setEnabled(has_redo)
        if hasattr(self, "btn_undo"):
            self.btn_undo.setEnabled(has_undo)
        if hasattr(self, "btn_redo"):
            self.btn_redo.setEnabled(has_redo)
        self.act_crop_ok.setEnabled(bool(canvas and canvas.tool == "crop"))
        # 浮动粘贴的两个动作只在真的有个浮动图时才可用
        floating = bool(canvas and canvas.has_float())
        self.act_paste_ok.setEnabled(floating)
        self.act_paste_cancel.setEnabled(floating)
        # 图层/再制/旋转要有选中的图形才有意义
        has_sel = bool(canvas and canvas._selected is not None
                       and canvas._selected in canvas.shapes)
        for act in (self.act_front, self.act_back, self.act_up, self.act_down,
                    self.act_dup, self.act_rotate, self.act_rotate0):
            act.setEnabled(has_sel)
        self._sync_context_controls()

    def copy_to_clipboard(self):
        canvas = self.canvas
        if canvas is None:
            return
        canvas._commit_text()
        QApplication.clipboard().setPixmap(canvas.render_result())
        self.statusBar().showMessage(tr("已复制到剪贴板"), 2000)

    def pin_to_screen(self):
        canvas = self.canvas
        if canvas is None:
            return
        canvas._commit_text()
        self.pin_requested.emit(canvas.render_result())

    # ---------- 水印 ----------
    def add_watermark(self):
        """打开水印设置对话框，把水印加到当前标签（可撤销、可拖动）。"""
        canvas = self.canvas
        if canvas is None:
            return
        dlg = WatermarkDialog(self, load_default(), canvas.base_pixmap.size())
        if dlg.exec() != QDialog.Accepted:
            return
        settings = dlg.settings()
        if settings.get("auto"):
            saved = save_default(settings)
            msg = ("已设为默认水印，之后每次新截图会自动添加"
                   if saved else "已设为默认水印（本次运行有效，配置写入失败）")
            self.statusBar().showMessage(msg, 4000)
        self.apply_watermark(canvas, settings)

    def apply_watermark(self, canvas: Canvas, settings: dict):
        canvas.push_undo()
        canvas.shapes.append(WatermarkShape(settings, canvas.base_pixmap.size()))
        canvas.update()
        canvas.shapes_changed.emit()

    # ---------- 边框（FSCapture 的「特效 → 边缘」）----------
    def add_border(self):
        """打开边框对话框，给当前标签加边框（图会变大，可撤销）。

        注意：这里导入的是**真实名字**，不要用 `as` 起别名 ——
        合并成单文件时本地 import 会被删掉，别名就悬空了（曾因此崩过）。
        """
        canvas = self.canvas
        if canvas is None:
            return
        from border import BorderDialog, load_border_default
        from border import save_border_default
        dlg = BorderDialog(self, load_border_default(),
                           canvas.base_pixmap.size())
        if dlg.exec() != QDialog.Accepted:
            return
        settings = dlg.settings()
        if dlg.save_as_default():
            settings["auto"] = True
            saved = save_border_default(settings)
            self.statusBar().showMessage(
                "已设为默认边框，之后每次新截图会自动加"
                if saved else "已设为默认边框（本次运行有效，配置写入失败）",
                4000)
        if not self.apply_border(canvas, settings):
            self.statusBar().showMessage(tr("边框宽度为 0，未做改动"), 3000)
        else:
            self._fit_canvas(canvas, self.tabs.currentWidget())

    def apply_border(self, canvas: Canvas, settings: dict) -> bool:
        ok = canvas.apply_border(settings)
        if ok:
            self.statusBar().showMessage(
                tr("已加边框：") + f"{canvas.base_pixmap.width()}×"
                f"{canvas.base_pixmap.height()} px", 4000)
        return ok

    def quick_save_dir(self) -> Path:
        try:
            saved = get_setting("quick_save_dir", "")
            if saved:
                return Path(str(saved))
        except Exception:                          # noqa: BLE001
            pass
        pics = Path.home() / "Pictures"
        return (pics / "PyShot") if pics.is_dir() else (Path.home() / "PyShot")

    def choose_quick_save_dir(self):
        cur = str(self.quick_save_dir())
        folder = QFileDialog.getExistingDirectory(self, tr("选择快速保存目录"), cur)
        if not folder:
            return
        try:
            set_setting("quick_save_dir", folder)
        except Exception:                          # noqa: BLE001
            pass
        self.statusBar().showMessage(tr("快速保存目录已设为：") + folder, 4000)

    def quick_save(self):
        canvas = self.canvas
        if canvas is None:
            return
        canvas._commit_text()
        folder = self.quick_save_dir()
        folder.mkdir(parents=True, exist_ok=True)
        import datetime
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        path = folder / f"PyShot_{stamp}.png"
        img = canvas.render_result().toImage()
        img.setDevicePixelRatio(1.0)
        img.save(str(path), "PNG")
        self.statusBar().showMessage(tr("已快速保存：") + str(path), 5000)

    def save_as(self):
        canvas = self.canvas
        if canvas is None:
            return
        canvas._commit_text()
        idx = self.tabs.currentIndex() + 1
        default = f"screenshot-{idx}.png"
        path, _ = QFileDialog.getSaveFileName(
            self, tr("保存截图"), default,
            tr("PNG 图片 (*.png);;JPEG 图片 (*.jpg);;BMP 图片 (*.bmp)"))
        if not path:
            return
        img = canvas.render_result().toImage()
        if path.lower().endswith((".jpg", ".jpeg")):
            # JPEG 无透明通道，补白底；先归一化 dpr 以免按逻辑尺寸缩小
            img.setDevicePixelRatio(1.0)
            bg = QPixmap(img.size())
            bg.fill(QColor("white"))
            p = QPainter(bg)
            p.drawPixmap(0, 0, QPixmap.fromImage(img))
            p.end()
            bg.save(path, "JPG", 92)
        else:
            img.setDevicePixelRatio(1.0)   # PNG 存原始像素，不带 dpr 元数据
            img.save(path)
        self.statusBar().showMessage(tr("已保存：") + path, 4000)

    def _on_canvas_escape(self):
        c = self.canvas
        if c is not None and c.tool != "select":
            self.set_tool("select")
            return
        if getattr(self, "_return_to_gallery", False) and self.tabs.count() > 0:
            self._return_to_gallery = False
            self.preview_all(preserve=True)
            return
        self.close()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self._on_canvas_escape()
            return
        super().keyPressEvent(e)

    def wheelEvent(self, e):
        # 正在摆放浮动粘贴时，Ctrl+滚轮改缩放浮层（比画布缩放更常用；
        # 想缩放画布先 Enter/Esc 结束摆放）
        if (e.modifiers() & Qt.ControlModifier and self.canvas is not None
                and self.canvas.has_float()):
            factor = 1.15 if e.angleDelta().y() > 0 else 1 / 1.15
            self.canvas.scale_float(factor)
            e.accept()
            return
        if e.modifiers() & Qt.ControlModifier and self.canvas is not None:
            canvas = self.canvas
            scroll = self.scroll
            delta = e.angleDelta().y()
            factor = 1.15 if delta > 0 else 1 / 1.15
            old_zoom = canvas.zoom
            if scroll is not None:
                vp = scroll.viewport()
                vp_pos = vp.mapFromGlobal(e.globalPosition().toPoint())
                c_pos = canvas.mapFromGlobal(e.globalPosition().toPoint())
                img_x = c_pos.x() / max(1e-6, old_zoom)
                img_y = c_pos.y() / max(1e-6, old_zoom)
            canvas.fit_mode = False           # 手动缩放 → 退出适应模式
            canvas.set_zoom(old_zoom * factor)
            if scroll is not None:
                new_zoom = canvas.zoom
                hbar = scroll.horizontalScrollBar()
                vbar = scroll.verticalScrollBar()
                hbar.setValue(int(round(img_x * new_zoom - vp_pos.x())))
                vbar.setValue(int(round(img_y * new_zoom - vp_pos.y())))
            e.accept()
            return
        super().wheelEvent(e)
