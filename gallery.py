# -*- coding: utf-8 -*-
"""gallery.py —— 编辑器里的「全部截图」瀑布流预览。

为什么单独一个模块
==================
编辑器主文件已经很大；这个视图相对独立（只依赖 i18n / style / Qt），
放单独文件既能用，也好测。

布局是**瀑布流**（masonry）
==========================
- 按可用宽度算列数（每列至少 GALLERY_MIN_W 宽），列宽均分；
- 卡片按原始顺序放进"当前最矮的那一列"（不是先按行摆）——
  这样不同高度的截图交错排下来，底部自然收得比较齐，不会出现大空洞；
- 窗口变窄/变宽时重新分列（去抖 60ms，避免拖拽窗口时反复重排）。

卡片点一下 → 在当前照片墙上弹出浮动大图；
再点大图 / 空白处 / Esc → 回到照片墙，原滚动位置不变；
照片墙的 Esc / 「返回编辑」按钮 → 发出 closed()。
"""
from PySide6.QtCore import Qt, QTimer, Signal, QPoint, QEvent
from PySide6.QtGui import QFontMetrics, QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QSizePolicy, QVBoxLayout,
                               QWidget, QToolButton)

from i18n import tr
from style import make_icon

GALLERY_MIN_W = 240          # 卡片最小宽度（决定一行能放几列）
GALLERY_GAP = 14                  # 卡片间距
GALLERY_PAD = 10                  # 卡片内边距
GALLERY_FOOTER_H = 46             # 标题 + 尺寸/时间两行的高度
# 分批渲染：上百张截图时一次性建卡片+解码缩略图会冻界面。
# 第一批立即建（打开就能看到内容），其余每次事件循环再补几张。
GALLERY_FIRST_BATCH = 6
GALLERY_BATCH = 6
PINNED_CARD_W = 180
PINNED_IMAGE_H = 84
PINNED_STRIP_H = PINNED_IMAGE_H + GALLERY_FOOTER_H + 30


class _GalleryCard(QFrame):
    """一张缩略图卡片：图 + 标题 + 尺寸/时间。单击弹出浮动大图。"""

    activated = Signal(int)
    pin_toggled = Signal(int)
    desktop_pin_requested = Signal(int)
    delete_requested = Signal(int)

    def __init__(self, idx: int, title: str, thumb: QPixmap,
                 size_text: str, created: str, elide_w: int, parent=None,
                 pinned: bool = False):
        super().__init__(parent)
        self.idx = idx
        self.setObjectName("galleryCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(GALLERY_PAD, GALLERY_PAD, GALLERY_PAD, GALLERY_PAD)
        lay.setSpacing(6)

        self.img = QLabel()
        self.img.setObjectName("galleryImg")
        self.img.setAlignment(Qt.AlignCenter)
        self.img.setScaledContents(False)
        if thumb is not None and not thumb.isNull():
            self.img.setPixmap(thumb)

        name = title or tr("截图")
        self.title = QLabel()
        self.title.setObjectName("galleryTitle")
        self.title.setText(QFontMetrics(self.title.font()).elidedText(
            name, Qt.ElideRight, max(40, elide_w)))
        self.title.setToolTip(name)

        self.pin_btn = QToolButton()
        self.pin_btn.setObjectName("galleryPin")
        self.pin_btn.setIcon(make_icon("pin"))
        self.pin_btn.setFixedSize(22, 22)
        self.pin_btn.setCheckable(True)
        self.pin_btn.setChecked(bool(pinned))
        self.pin_btn.setCursor(Qt.PointingHandCursor)
        self.pin_btn.setToolTip(tr("取消照片墙置顶") if pinned else tr("照片墙置顶"))
        self.pin_btn.clicked.connect(lambda: self.pin_toggled.emit(self.idx))

        self.desktop_btn = QToolButton()
        self.desktop_btn.setObjectName("galleryDesktopPin")
        self.desktop_btn.setIcon(make_icon("window"))
        self.desktop_btn.setFixedSize(22, 22)
        self.desktop_btn.setCursor(Qt.PointingHandCursor)
        self.desktop_btn.setToolTip(tr("钉到桌面"))
        self.desktop_btn.clicked.connect(
            lambda: self.desktop_pin_requested.emit(self.idx))

        self.delete_btn = QToolButton()
        self.delete_btn.setObjectName("galleryDelete")
        self.delete_btn.setIcon(make_icon("trash"))
        self.delete_btn.setFixedSize(22, 22)
        self.delete_btn.setCursor(Qt.PointingHandCursor)
        self.delete_btn.setToolTip(tr("删除截图 (Delete)"))
        self.delete_btn.clicked.connect(lambda: self.delete_requested.emit(self.idx))

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(3)
        title_row.addWidget(self.title, 1)
        title_row.addWidget(self.pin_btn)
        title_row.addWidget(self.desktop_btn)
        title_row.addWidget(self.delete_btn)

        meta = size_text + (f" · {created}" if created else "")
        self.meta = QLabel()
        self.meta.setObjectName("galleryMeta")
        self.meta.setText(QFontMetrics(self.meta.font()).elidedText(
            meta, Qt.ElideRight, max(40, elide_w)))

        lay.addWidget(self.img)
        lay.addLayout(title_row)
        lay.addWidget(self.meta)
        self.setToolTip(name)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.activated.emit(self.idx)
        super().mouseReleaseEvent(e)


class _PreviewImage(QLabel):
    """大图与中央空白共用一个点击面，点一下就关闭悬浮预览。"""

    clicked = Signal()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit()
            e.accept()
            return
        super().mouseReleaseEvent(e)


class _GalleryPreview(QFrame):
    """照片墙内部的轻量悬浮层：大图居中，四周压暗，不另开顶层窗口。"""

    closed = Signal()
    edit_requested = Signal()
    delete_requested = Signal()
    navigate = Signal(int, int)  # 方向向量：左(-1,0)、右(1,0)、上(0,-1)、下(0,1)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("galleryPreview")
        self.setFocusPolicy(Qt.StrongFocus)
        self._pixmap = QPixmap()
        self._title_text = ""
        self._meta_text = ""

        root = QVBoxLayout(self)
        self._root = root
        root.setContentsMargins(24, 18, 24, 24)
        root.setSpacing(12)

        head = QHBoxLayout()
        self._head = head
        head.setSpacing(10)
        self.title = QLabel()
        self.title.setObjectName("galleryPreviewTitle")
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.title.setMinimumWidth(1)
        self.meta = QLabel()
        self.meta.setObjectName("galleryPreviewMeta")
        self.edit = QPushButton(tr("编辑此截图 (Enter)"))
        self.edit.setObjectName("galleryPreviewEdit")
        self.edit.setCursor(Qt.PointingHandCursor)
        self.edit.clicked.connect(self.edit_requested)
        self.back = QPushButton(tr("返回全部截图 (Esc)"))
        self.back.setObjectName("galleryPreviewBack")
        self.back.setCursor(Qt.PointingHandCursor)
        self.back.clicked.connect(self.closed)
        head.addWidget(self.title, 1)
        head.addWidget(self.meta)
        head.addWidget(self.edit)
        head.addWidget(self.back)
        root.addLayout(head)

        self.image = _PreviewImage()
        self.image.setObjectName("galleryPreviewImage")
        self.image.setAlignment(Qt.AlignCenter)
        self.image.setMinimumSize(1, 1)
        self.image.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.image.clicked.connect(self.closed)
        root.addWidget(self.image, 1)

        self.hint = QLabel(tr("←→顺序 · ↑↓位置 · 单击返回 · Enter 编辑"))
        self.hint.setObjectName("galleryPreviewMeta")
        self.hint.setAlignment(Qt.AlignCenter)
        root.addWidget(self.hint)

    def set_content(self, title: str, meta: str, pixmap: QPixmap):
        self._title_text = title or tr("截图")
        self._meta_text = meta
        self.title.setToolTip(self._title_text)
        self._pixmap = QPixmap(pixmap)
        self._update_header()
        self._update_pixmap()

    def clear(self):
        self._pixmap = QPixmap()
        self.image.clear()

    def _update_pixmap(self):
        if self._pixmap.isNull():
            self.image.clear()
            return
        # QPixmap 的 width/height 是物理像素；预览布局使用逻辑尺寸，避免
        # 150% / 200% DPI 的截图被意外放大一倍。
        dpr = float(self._pixmap.devicePixelRatio() or 1.0)
        logical_w = max(1.0, self._pixmap.width() / dpr)
        logical_h = max(1.0, self._pixmap.height() / dpr)
        avail_w = max(32, self.image.width() - 8)
        avail_h = max(32, self.image.height() - 8)
        # 小图保持 100%，不为了填满窗口而放大；只有超出可用区域的大图
        # 才等比缩小到窗口内。
        scale = min(1.0, avail_w / logical_w, avail_h / logical_h)
        target_w = max(1, round(logical_w * scale))
        target_h = max(1, round(logical_h * scale))
        shown = self._pixmap.scaled(
            max(1, round(target_w * dpr)), max(1, round(target_h * dpr)),
            Qt.KeepAspectRatio, Qt.SmoothTransformation)
        shown.setDevicePixelRatio(dpr)
        self.image.setPixmap(shown)

    def _update_header(self):
        """窄窗口优先保住两个完整按钮，标题和元信息可以让位。"""
        compact = self.width() < 720
        tiny = self.width() < 460
        pad = 12 if compact else 24
        self._root.setContentsMargins(pad, 12 if compact else 18, pad,
                                      12 if compact else 24)
        self._head.setSpacing(6 if compact else 10)
        self.edit.setText(tr("编辑") if compact else tr("编辑此截图 (Enter)"))
        self.back.setText(tr("全部截图") if compact else tr("返回全部截图 (Esc)"))
        self.edit.setToolTip(tr("编辑此截图 (Enter)"))
        self.back.setToolTip(tr("返回全部截图 (Esc)"))
        self.meta.setVisible(not compact and bool(self._meta_text))
        self.meta.setText(self._meta_text)
        self.title.setVisible(not tiny)
        self.hint.setVisible(self.height() >= 320)
        margins = self._root.contentsMargins()
        reserved = (margins.left() + margins.right()
                    + self.edit.sizeHint().width() + self.back.sizeHint().width()
                    + self._head.spacing() * 4)
        if self.meta.isVisible():
            reserved += self.meta.sizeHint().width()
        available = max(24, self.width() - reserved)
        self.title.setText(self.title.fontMetrics().elidedText(
            self._title_text, Qt.ElideRight, available))

    def retranslate(self):
        self.hint.setText(tr("←→顺序 · ↑↓位置 · 单击返回 · Enter 编辑"))
        self._update_header()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._update_header()
        self._update_pixmap()

    def showEvent(self, e):
        super().showEvent(e)
        self._update_header()
        self._update_pixmap()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.closed.emit()
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.delete_requested.emit()
            e.accept()
            return
        if e.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            vector = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0),
                      Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}[e.key()]
            self.navigate.emit(*vector)
            e.accept()
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.edit_requested.emit()
            e.accept()
            return
        if e.key() == Qt.Key_Escape:
            self.closed.emit()
            e.accept()
            return
        super().keyPressEvent(e)


class GalleryView(QWidget):
    """瀑布流照片墙：卡片 → activated，浮动大图 → 返回照片墙，Esc 分层退出。"""

    activated = Signal(int)
    edit_requested = Signal(int)
    pin_toggled = Signal(int)
    desktop_pin_requested = Signal(int)
    delete_requested = Signal(int)
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("galleryView")
        self._items = []
        self._current_item_idx = -1
        self._pending_focus_idx = -1

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 8)
        root.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)
        self.heading = QLabel(tr("全部截图"))
        self.heading.setObjectName("galleryHeading")
        self.count = QLabel("")
        self.count.setObjectName("galleryMeta")
        self.hint = QLabel(tr("单击放大 · Esc 返回编辑"))
        self.hint.setObjectName("galleryMeta")
        self.back = QPushButton(tr("返回编辑 (Esc)"))
        self.back.setObjectName("galleryBack")
        self.back.setCursor(Qt.PointingHandCursor)
        self.back.clicked.connect(self.closed)
        head.addWidget(self.heading)
        head.addWidget(self.count)
        head.addStretch(1)
        head.addWidget(self.hint)
        head.addWidget(self.back)
        root.addLayout(head)

        # 置顶区独立于纵向瀑布流：普通内容滚动时它始终留在窗口顶部。
        # 多张置顶用横向滚动，避免把主视图挤没。
        self.pinned_scroll = QScrollArea()
        self.pinned_scroll.setObjectName("galleryPinnedScroll")
        self.pinned_scroll.setWidgetResizable(True)
        self.pinned_scroll.setFrameShape(QFrame.NoFrame)
        self.pinned_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.pinned_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.pinned_scroll.setFixedHeight(PINNED_STRIP_H)
        self.pinned_inner = QWidget()
        self.pinned_inner.setObjectName("galleryPinnedInner")
        self.pinned_box = QHBoxLayout(self.pinned_inner)
        self.pinned_box.setContentsMargins(0, 4, 0, 4)
        self.pinned_box.setSpacing(GALLERY_GAP)
        self.pinned_scroll.setWidget(self.pinned_inner)
        for widget in (self.pinned_scroll, self.pinned_scroll.viewport(),
                       self.pinned_inner):
            self._enable_pinned_wheel(widget)
        root.addWidget(self.pinned_scroll)
        self.pinned_scroll.hide()
        self._normal_items = []

        self.scroll = QScrollArea()
        self.scroll.setObjectName("galleryScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # 滚动条常驻：否则"内容变多 → 滚动条出现 → 视口变窄 → 重新分列"，
        # 打开预览时会明显跳一下（卡片整体挪位）。
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.inner = QWidget()
        self.inner.setObjectName("galleryInner")
        self.cols_box = QHBoxLayout(self.inner)
        self.cols_box.setContentsMargins(0, 4, 0, 12)
        self.cols_box.setSpacing(GALLERY_GAP)
        self.scroll.setWidget(self.inner)
        root.addWidget(self.scroll, 1)

        self.empty = QLabel(tr("没有可预览的截图"))
        self.empty.setObjectName("galleryEmpty")
        self.empty.setAlignment(Qt.AlignCenter)
        root.addWidget(self.empty, 1)
        self.empty.hide()

        # 浮动预览是照片墙的子控件，而不是另一个顶层窗口：关闭后照片墙的
        # 列布局、分批加载状态和滚动位置都原样保留。
        self._preview = _GalleryPreview(self)
        self._preview.closed.connect(self.close_preview)
        self._preview.edit_requested.connect(self._request_preview_edit)
        self._preview.delete_requested.connect(self._request_preview_delete)
        self._preview.navigate.connect(self._navigate_preview)
        self._preview.hide()

        # resize 去抖：拖窗口时不要每一帧都重建几十张卡片
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(60)
        self._resize_timer.timeout.connect(self._relayout)

        # 分批建卡片的定时器（0ms：让出一次事件循环，界面就不会卡）
        self._build_timer = QTimer(self)
        self._build_timer.setSingleShot(True)
        self._build_timer.setInterval(0)
        self._build_timer.timeout.connect(self._build_batch)
        self._build = None            # 当前这轮布局的进度（列布局/列高/下标）
        self._last_geom = None        # 上次排完的 (列数, 列宽)：宽高没变就不重排
        self._last_count = -1
        self._built_all = False

    # ---------- 数据 ----------
    def set_items(self, items: list):
        """items: [{idx, title, thumb/thumb_fn, size(str), created(str)}, ...]

        thumb 可以是现成的 QPixmap；更推荐 thumb_fn（无参可调用）——
        缩略图在分批建卡片时才解码，上百张截图也不会卡在打开那一帧。

        排版**延后到下一帧**：刚 set_items 时 viewport 宽度往往还没定下来
        （尤其从菜单打开预览那一瞬间），先排一次再按真实宽度重排，就会
        出现"打开时卡片跳一下"。
        """
        self.close_preview()
        self._items = list(items)
        self.count.setText(tr("共 {} 张", len(self._items)))
        self._last_geom = None        # 数据变了：强制重排
        self._resize_timer.start(0)   # 下一帧再按真实宽度分列

    def item_count(self) -> int:
        return len(self._items)

    def _request_preview_edit(self):
        if self.preview_index() >= 0:
            self.edit_requested.emit(self.preview_index())

    def _request_preview_delete(self):
        if self.preview_index() >= 0:
            self.delete_requested.emit(self.preview_index())

    def _spatial_target(self, idx: int, dx: int, dy: int) -> int:
        """按卡片中心坐标找指定方向最近项；垂直偏移惩罚用于优先同列。"""
        cards = self.cards()
        current = next((c for c in cards if c.idx == idx), None)
        if current is None:
            return idx
        origin = current.mapTo(self, current.rect().center())
        best = None
        for card in cards:
            if card is current:
                continue
            center = card.mapTo(self, card.rect().center())
            primary = ((center.x() - origin.x()) * dx if dx else
                       (center.y() - origin.y()) * dy)
            if primary <= 0:
                continue
            secondary = (abs(center.y() - origin.y()) if dx else
                         abs(center.x() - origin.x()))
            # 同列/同行的偏移优先于斜向但略近的卡片；最后按 idx 稳定决胜。
            score = (primary + secondary * 3, secondary, primary, card.idx)
            if best is None or score < best[0]:
                best = (score, card.idx)
        return best[1] if best is not None else idx

    def _navigate_preview(self, dx: int, dy: int):
        """左右按原始顺序逐张切换；上下按瀑布流空间位置找最近卡片。"""
        if not self.preview_visible():
            return
        if dx:
            indices = [int(item.get("idx", 0)) for item in self._items]
            if self.preview_index() not in indices:
                return
            pos = indices.index(self.preview_index())
            target_pos = max(0, min(len(indices) - 1, pos + dx))
            target = indices[target_pos]
        else:
            target = self._spatial_target(self.preview_index(), dx, dy)
        if target != self.preview_index():
            self.activated.emit(target)

    def show_preview(self, idx: int, title: str, meta: str, pixmap: QPixmap):
        """在照片墙上显示一张完整截图；不切换标签，也不离开照片墙。"""
        self._preview_index = idx
        self._current_item_idx = idx
        self._mark_current_card()
        self._preview.set_content(title, meta, pixmap)
        self._preview.setGeometry(self.rect())
        self._preview.show()
        self._preview.raise_()
        self._preview.setFocus(Qt.OtherFocusReason)

    def close_preview(self):
        """只关闭浮动大图，保留照片墙本身及其滚动位置。"""
        if hasattr(self, "_preview"):
            self._preview.hide()
            self._preview.clear()
        self._preview_index = -1
        if hasattr(self, "scroll"):
            self.setFocus(Qt.OtherFocusReason)

    def preview_visible(self) -> bool:
        return bool(hasattr(self, "_preview") and self._preview.isVisible())

    def preview_index(self) -> int:
        return getattr(self, "_preview_index", -1)

    def focus_item(self, idx: int):
        """高亮并滚动到最后编辑的截图；尚未渲染的卡片等建到它再定位。"""
        self._current_item_idx = idx
        self._pending_focus_idx = idx
        self._mark_current_card()
        self.setFocus(Qt.OtherFocusReason)
        QTimer.singleShot(0, self._scroll_to_pending)

    def _mark_current_card(self):
        for card in self.cards():
            current = card.idx == self._current_item_idx
            if card.property("current") != current:
                card.setProperty("current", current)
                card.style().unpolish(card)
                card.style().polish(card)

    def _scroll_to_pending(self):
        idx = getattr(self, "_pending_focus_idx", -1)
        if idx < 0:
            return
        card = next((c for c in self.cards() if c.idx == idx), None)
        if card is None:
            return
        if card in self.pinned_inner.findChildren(_GalleryCard):
            self.pinned_scroll.ensureWidgetVisible(card, GALLERY_GAP, GALLERY_GAP)
            self._pending_focus_idx = -1
            self.setFocus(Qt.OtherFocusReason)
            return
        # ensureWidgetVisible 只做最小滚动，而且在分批布局尚未稳定时可能被
        # 后续重排覆盖。按内容坐标把目标卡片居中，结果更明确、可验证。
        self.cols_box.activate()
        self.inner.adjustSize()
        top = card.mapTo(self.inner, QPoint(0, 0)).y()
        target = top - max(0, (self.scroll.viewport().height() - card.height()) // 2)
        self.scroll.verticalScrollBar().setValue(target)
        self._pending_focus_idx = -1
        self.setFocus(Qt.OtherFocusReason)

    def retranslate(self):
        """切换语言后刷新本页文案（卡片内容由下次 set_items 重刷）。"""
        self.heading.setText(tr("全部截图"))
        self.hint.setText(tr("单击放大 · Esc 返回编辑"))
        self.back.setText(tr("返回编辑 (Esc)"))
        self.empty.setText(tr("没有可预览的截图"))
        self.count.setText(tr("共 {} 张", len(self._items)))
        self._preview.retranslate()

    def cards(self) -> list:
        """置顶区 + 普通瀑布流的全部卡片（测试与方向键共用）。"""
        return (self.pinned_inner.findChildren(_GalleryCard)
                + self.inner.findChildren(_GalleryCard))

    # ---------- 布局 ----------
    def _enable_pinned_wheel(self, widget):
        """让滚动区、卡片和按钮上的滚轮统一驱动横向滚动条。"""
        widget.setProperty("_gallery_pinned_wheel", True)
        widget.installEventFilter(self)

    def eventFilter(self, watched, event):
        if (event.type() == QEvent.Wheel
                and watched.property("_gallery_pinned_wheel") is True):
            bar = self.pinned_scroll.horizontalScrollBar()
            if bar.maximum() <= bar.minimum():
                return False
            pixel = event.pixelDelta()
            if pixel.x() or pixel.y():
                step = pixel.x() if pixel.x() else -pixel.y()
                bar.setValue(bar.value() + step)
            else:
                angle = event.angleDelta()
                step = angle.x() if angle.x() else -angle.y()
                distance = max(60, self.pinned_scroll.viewport().width() // 3)
                bar.setValue(bar.value() + round(step * distance / 120))
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.preview_visible():
            self._preview.setGeometry(self.rect())
        self._resize_timer.start()

    def showEvent(self, e):
        # 刚切到本页时 viewport 宽度还没算出来：等一帧再按真实宽度分列
        super().showEvent(e)
        self._resize_timer.start()

    def relayout_now(self):
        """立即按当前宽度重排（测试/需要精确时机时用；平时走去抖定时器）。

        正在分批加载时直接返回：打断重来等于把已经解好的缩略图扔掉重做。
        """
        if self._build is not None and not self._built_all:
            return
        self._relayout()

    def _clear_columns(self):
        while self.cols_box.count():
            it = self.cols_box.takeAt(0)
            w = it.widget()
            if w is not None:
                # 先摘掉父子关系再延后销毁：否则 findChildren / 布局会短暂
                # 看到新旧两批卡片（重排后数量翻倍）
                w.setParent(None)
                w.deleteLater()

    def _clear_pinned(self):
        while self.pinned_box.count():
            it = self.pinned_box.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _build_pinned(self):
        """重建固定置顶区，并返回留给下方瀑布流的项目。"""
        self._clear_pinned()
        pinned = [item for item in self._items if item.get("pinned")]
        self._normal_items = [item for item in self._items
                              if not item.get("pinned")]
        for item in pinned:
            card = self._make_card(item, PINNED_CARD_W, PINNED_IMAGE_H)
            self.pinned_box.addWidget(card)
        self.pinned_box.addStretch(1)
        self.pinned_scroll.setVisible(bool(pinned))

    def _make_card(self, item: dict, img_w: int,
                   fixed_img_h: int | None = None) -> _GalleryCard:
        thumb = None
        fn = item.get("thumb_fn")
        if callable(fn):
            try:
                thumb = fn()
            except Exception:              # noqa: BLE001
                thumb = None
        if not isinstance(thumb, QPixmap):
            raw = item.get("thumb")
            thumb = raw if isinstance(raw, QPixmap) else QPixmap()
        if not thumb.isNull() and thumb.width() > 0:
            img_h = (fixed_img_h if fixed_img_h is not None else
                     max(1, round(img_w * thumb.height() / thumb.width())))
            shown = thumb.scaled(img_w, img_h, Qt.KeepAspectRatio,
                                 Qt.SmoothTransformation)
        else:
            img_h = fixed_img_h or round(img_w * 9 / 16)
            shown = QPixmap()
        card = _GalleryCard(item.get("idx", 0), item.get("title", ""),
                            shown, item.get("size", ""),
                            item.get("created", ""), img_w,
                            pinned=bool(item.get("pinned", False)))
        card.img.setFixedSize(img_w, img_h)
        card.setFixedHeight(img_h + GALLERY_FOOTER_H)
        card.activated.connect(self.activated)
        card.pin_toggled.connect(self.pin_toggled)
        card.desktop_pin_requested.connect(self.desktop_pin_requested)
        card.delete_requested.connect(self.delete_requested)
        self._enable_pinned_wheel(card)
        for child in card.findChildren(QWidget):
            self._enable_pinned_wheel(child)
        return card

    def _relayout(self):
        avail = max(1, self.scroll.viewport().width())
        if not self._items:
            self._build_timer.stop()
            self._build = None
            self._clear_columns()
            self._clear_pinned()
            self.pinned_scroll.hide()
            self.scroll.hide()
            self.empty.show()
            return
        self._build_pinned()
        if not self._normal_items:
            # 全部都置顶时，只显示固定区，不留一个空的纵向滚动区。
            self._build_timer.stop()
            self._build = None
            self._clear_columns()
            self.scroll.hide()
            self.empty.hide()
            self._built_all = True
            if self._pending_focus_idx >= 0:
                QTimer.singleShot(0, self._scroll_to_pending)
            return
        cols = max(1, (avail + GALLERY_GAP) // (GALLERY_MIN_W + GALLERY_GAP))
        cols = min(cols, len(self._normal_items))
        col_w = max(1, (avail - GALLERY_GAP * (cols - 1)) // cols)
        geom = (cols, col_w)
        # 宽度只差几个像素时列数/列宽基本没变：卡片不用全部重建
        # （滚动条出现/消失会让视口差个几像素，重建一次就是"跳一下"）
        same_geom = (self._last_geom is not None
                     and geom[0] == self._last_geom[0]
                     and abs(geom[1] - self._last_geom[1]) <= 8)
        if same_geom and len(self._items) == self._last_count:
            return

        self.empty.hide()
        self.scroll.show()
        self._build_timer.stop()
        self._clear_columns()
        self._build = None
        self._built_all = False

        img_w = max(20, col_w - 2 * GALLERY_PAD)
        col_layouts = []
        for _ in range(cols):
            w = QWidget()
            lay = QVBoxLayout(w)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(GALLERY_GAP)
            lay.addStretch(1)
            self.cols_box.addWidget(w, 1)
            col_layouts.append(lay)
        self.cols_box.addStretch(1)

        self._build = {"layouts": col_layouts, "heights": [0] * cols,
                       "index": 0, "cols": cols, "img_w": img_w,
                       "items": self._normal_items}
        self._last_geom = geom
        self._last_count = len(self._items)
        if self._current_item_idx >= 0:
            # 重建列布局会替换所有卡片；新卡片生成后仍需重新定位。
            self._pending_focus_idx = self._current_item_idx
        # 先立即建一批，用户马上能看到内容；剩下的分帧补
        self._build_batch(GALLERY_FIRST_BATCH)

    def _build_batch(self, limit: int = GALLERY_BATCH):
        """建最多 limit 张卡片就返回，剩下的排队下一帧（避免大图集卡顿）。"""
        st = self._build
        if st is None:
            return
        cols = st["cols"]
        layouts = st["layouts"]
        heights = st["heights"]
        img_w = st["img_w"]
        items = st["items"]
        while st["index"] < len(items) and limit > 0:
            item = items[st["index"]]
            st["index"] += 1
            limit -= 1
            card = self._make_card(item, img_w)
            # 瀑布流：放进当前最矮的一列
            col = min(range(cols), key=lambda i: heights[i])
            layouts[col].insertWidget(layouts[col].count() - 1, card)
            heights[col] += card.height() + GALLERY_GAP
        self._mark_current_card()
        if self._pending_focus_idx >= 0:
            QTimer.singleShot(0, self._scroll_to_pending)
        if st["index"] >= len(items):
            self._built_all = True
            self._build_timer.stop()
            if self._current_item_idx >= 0:
                # 最后一批会改变列高、内容高度和滚动条上限；此时再定位一次，
                # 覆盖“找到目标时先滚了一点，但后续布局又把它挪走”的情况。
                self._pending_focus_idx = self._current_item_idx
                QTimer.singleShot(0, self._scroll_to_pending)
        elif not self._build_timer.isActive():
            self._build_timer.start(0)

    def stop_loading(self):
        """停止后台加载并关闭大图（切回画布时统一收尾）。"""
        self.close_preview()
        self._resize_timer.stop()
        self._build_timer.stop()
        self._build = None
        self._pending_focus_idx = -1

    # ---------- 键盘 ----------
    def focus_first(self):
        self.close_preview()
        self._pending_focus_idx = -1
        self._current_item_idx = -1
        self._mark_current_card()
        self.setFocus(Qt.OtherFocusReason)
        self.scroll.verticalScrollBar().setValue(0)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            if self._current_item_idx >= 0:
                self.delete_requested.emit(self._current_item_idx)
                e.accept()
                return
        if e.key() == Qt.Key_Escape:
            if self.preview_visible():
                self.close_preview()
            else:
                self.closed.emit()
            return
        super().keyPressEvent(e)
