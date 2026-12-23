# -*- coding: utf-8 -*-
"""贴图钉板（Snipaste 风格）：把图片钉在屏幕最上层。

操作
====
- 左键拖拽：移动
- 拖动边缘 / 角落：自由调整大小，始终保持原始宽高比
- 滚轮：调整透明度
- Ctrl + 滚轮：缩放
- 双击 / Esc：关闭
- 右键：菜单（复制图片 / 重置 / 关闭）
"""
from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QAction, QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QWidget
from i18n import tr


class PinWindow(QWidget):
    closed = Signal(object)  # 参数为自身，便于宿主从列表移除

    def __init__(self, pixmap: QPixmap, pos: QPoint | None = None):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.Tool)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self._pix = QPixmap(pixmap)
        # 保留 dpr：按逻辑尺寸布局，绘制时铺满控件 → 100% 时 1:1 物理像素，不发虚
        self._dpr = float(self._pix.devicePixelRatio() or 1.0)
        self._scale = 1.0
        self._drag_pos: QPoint | None = None
        self._resize_edge = (0, 0)
        self._resize_start_geom = QRect()
        self._resize_start_scale = 1.0
        self._resize_global = QPoint()
        self.setMouseTracking(True)
        self.setWindowOpacity(1.0)
        self._apply_size()
        if pos is not None:
            self.move(pos)
        self.setCursor(Qt.SizeAllCursor)
        self.setToolTip(tr("拖动移动 · 边缘按比例缩放 · Ctrl+滚轮缩放\n滚轮调透明度 · 双击 / Esc 关闭"))

    # ---------- 外观 ----------
    def _base_size(self) -> tuple[int, int]:
        return (max(1, round(self._pix.width() / self._dpr)),
                max(1, round(self._pix.height() / self._dpr)))

    def _min_scale(self) -> float:
        w, h = self._base_size()
        return max(0.1, 24 / w, 24 / h)

    def _apply_size(self):
        base_w, base_h = self._base_size()
        w = max(24, round(base_w * self._scale))
        h = max(24, round(base_h * self._scale))
        self.resize(w, h)
        self.update()

    def _edge_at(self, pos: QPoint) -> tuple[int, int]:
        """返回 (水平方向, 垂直方向)：-1 左/上，+1 右/下，0 不在边缘。"""
        margin = 8
        x, y = pos.x(), pos.y()
        horizontal = (-1 if x <= margin else
                      1 if x >= self.width() - 1 - margin else 0)
        vertical = (-1 if y <= margin else
                    1 if y >= self.height() - 1 - margin else 0)
        return horizontal, vertical

    def _cursor_for_edge(self, edge: tuple[int, int]):
        h, v = edge
        if h and v:
            return Qt.SizeFDiagCursor if h == v else Qt.SizeBDiagCursor
        if h:
            return Qt.SizeHorCursor
        if v:
            return Qt.SizeVerCursor
        return Qt.SizeAllCursor

    def _resize_to(self, global_pos: QPoint):
        """按边缘位移缩放，始终保持原图宽高比，并固定对侧边/角。"""
        h, v = self._resize_edge
        start = self._resize_start_geom
        start_scale = self._resize_start_scale
        delta = global_pos - self._resize_global
        candidates = []
        if h:
            candidates.append(start_scale * (start.width() + h * delta.x())
                              / max(1, start.width()))
        if v:
            candidates.append(start_scale * (start.height() + v * delta.y())
                              / max(1, start.height()))
        if not candidates:
            return
        # 角落两方向不一致时，采用相对变化更明显的一边，避免来回跳比例。
        scale = max(candidates, key=lambda s: abs(s / start_scale - 1))
        scale = min(4.0, max(self._min_scale(), scale))
        base_w, base_h = self._base_size()
        new_w = max(24, round(base_w * scale))
        new_h = max(24, round(base_h * scale))
        x = start.x() + start.width() - new_w if h < 0 else start.x()
        y = start.y() + start.height() - new_h if v < 0 else start.y()
        self._scale = scale
        self.setGeometry(QRect(x, y, new_w, new_h))
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        # 缩小时平滑滤波，放大时保持像素锐利
        p.setRenderHint(QPainter.SmoothPixmapTransform, self._scale < 1.0)
        p.drawPixmap(self.rect(), self._pix)   # 目标矩形重载：按逻辑尺寸 1:1 铺满
        p.setPen(QPen(QColor(30, 136, 229), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))

    # ---------- 交互 ----------
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            edge = self._edge_at(e.position().toPoint())
            if edge != (0, 0):
                self._resize_edge = edge
                self._resize_start_geom = self.frameGeometry()
                self._resize_start_scale = self._scale
                self._resize_global = e.globalPosition().toPoint()
                self._drag_pos = None
            else:
                self._drag_pos = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
        elif e.button() == Qt.RightButton:
            self._show_menu(e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        if self._resize_edge != (0, 0) and e.buttons() & Qt.LeftButton:
            self._resize_to(e.globalPosition().toPoint())
        elif self._drag_pos is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag_pos)
        else:
            self.setCursor(self._cursor_for_edge(self._edge_at(e.position().toPoint())))

    def mouseReleaseEvent(self, e):
        self._drag_pos = None
        self._resize_edge = (0, 0)
        self.setCursor(self._cursor_for_edge(self._edge_at(e.position().toPoint())))

    def leaveEvent(self, e):
        if self._resize_edge == (0, 0):
            self.setCursor(Qt.SizeAllCursor)
        super().leaveEvent(e)

    def mouseDoubleClickEvent(self, e):
        self.close()

    def wheelEvent(self, e):
        steps = e.angleDelta().y() / 120
        if e.modifiers() & Qt.ControlModifier:
            self._scale = min(4.0, max(self._min_scale(), self._scale * (1.1 ** steps)))
            self._apply_size()
        else:
            self.setWindowOpacity(min(1.0, max(0.15, self.windowOpacity() + steps * 0.08)))

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close()

    # ---------- 菜单 ----------
    def _show_menu(self, global_pos: QPoint):
        menu = QMenu(self)
        act_copy = QAction(tr("复制图片"), self)
        act_copy.triggered.connect(
            lambda: QApplication.clipboard().setPixmap(self._pix))
        menu.addAction(act_copy)
        act_reset = QAction(tr("重置大小 / 透明度"), self)
        act_reset.triggered.connect(self._reset)
        menu.addAction(act_reset)
        menu.addSeparator()
        act_close = QAction(tr("关闭 (Esc)"), self)
        act_close.triggered.connect(self.close)
        menu.addAction(act_close)
        menu.exec(global_pos)

    def _reset(self):
        self._scale = 1.0
        self.setWindowOpacity(1.0)
        self._apply_size()

    def closeEvent(self, e):
        self.closed.emit(self)
        super().closeEvent(e)
