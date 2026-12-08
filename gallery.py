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

卡片点一下 → 发出 activated(标签下标)，由编辑器切到对应标签页。
Esc / 「返回编辑」按钮 → 发出 closed()。
"""
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics, QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QSizePolicy, QVBoxLayout,
                               QWidget)

from i18n import tr

GALLERY_MIN_W = 240          # 卡片最小宽度（决定一行能放几列）
GALLERY_GAP = 14                  # 卡片间距
GALLERY_PAD = 10                  # 卡片内边距
GALLERY_FOOTER_H = 46             # 标题 + 尺寸/时间两行的高度


class _GalleryCard(QFrame):
    """一张缩略图卡片：图 + 标题 + 尺寸/时间。单击打开对应标签。"""

    activated = Signal(int)

    def __init__(self, idx: int, title: str, thumb: QPixmap,
                 size_text: str, created: str, elide_w: int, parent=None):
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

        meta = size_text + (f" · {created}" if created else "")
        self.meta = QLabel()
        self.meta.setObjectName("galleryMeta")
        self.meta.setText(QFontMetrics(self.meta.font()).elidedText(
            meta, Qt.ElideRight, max(40, elide_w)))

        lay.addWidget(self.img)
        lay.addWidget(self.title)
        lay.addWidget(self.meta)
        self.setToolTip(name)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.activated.emit(self.idx)
        super().mouseReleaseEvent(e)


class GalleryView(QWidget):
    """瀑布流预览页：set_items() 喂数据，点卡片 → activated，Esc → closed。"""

    activated = Signal(int)
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("galleryView")
        self._items = []

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 8)
        root.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)
        self.heading = QLabel(tr("全部截图"))
        self.heading.setObjectName("galleryHeading")
        self.count = QLabel("")
        self.count.setObjectName("galleryMeta")
        self.hint = QLabel(tr("单击打开 · Esc 返回编辑"))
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

        self.scroll = QScrollArea()
        self.scroll.setObjectName("galleryScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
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

        # resize 去抖：拖窗口时不要每一帧都重建几十张卡片
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(60)
        self._resize_timer.timeout.connect(self._relayout)

    # ---------- 数据 ----------
    def set_items(self, items: list):
        """items: [{idx, title, thumb(QPixmap), size(str), created(str)}, ...]"""
        self._items = list(items)
        self.count.setText(tr("共 {} 张", len(self._items)))
        self._relayout()

    def item_count(self) -> int:
        return len(self._items)

    def retranslate(self):
        """切换语言后刷新本页文案（卡片内容由下次 set_items 重刷）。"""
        self.heading.setText(tr("全部截图"))
        self.hint.setText(tr("单击打开 · Esc 返回编辑"))
        self.back.setText(tr("返回编辑 (Esc)"))
        self.empty.setText(tr("没有可预览的截图"))
        self.count.setText(tr("共 {} 张", len(self._items)))

    def cards(self) -> list:
        """当前布局里的所有卡片（测试用）。"""
        return self.inner.findChildren(_GalleryCard)

    # ---------- 布局 ----------
    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._resize_timer.start()

    def showEvent(self, e):
        # 刚切到本页时 viewport 宽度还没算出来：等一帧再按真实宽度分列
        super().showEvent(e)
        self._resize_timer.start()

    def relayout_now(self):
        """立即按当前宽度重排（测试/需要精确时机时用；平时走去抖定时器）。"""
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

    def _relayout(self):
        self._clear_columns()
        if not self._items:
            self.scroll.hide()
            self.empty.show()
            return
        self.empty.hide()
        self.scroll.show()

        avail = max(1, self.scroll.viewport().width())
        cols = max(1, (avail + GALLERY_GAP) // (GALLERY_MIN_W + GALLERY_GAP))
        cols = min(cols, len(self._items))
        col_w = max(1, (avail - GALLERY_GAP * (cols - 1)) // cols)
        img_w = max(20, col_w - 2 * GALLERY_PAD)

        col_layouts, col_heights = [], []
        for _ in range(cols):
            w = QWidget()
            lay = QVBoxLayout(w)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(GALLERY_GAP)
            lay.addStretch(1)
            self.cols_box.addWidget(w, 1)
            col_layouts.append(lay)
            col_heights.append(0)

        for item in self._items:
            thumb = item.get("thumb")
            thumb = thumb if isinstance(thumb, QPixmap) else QPixmap()
            if not thumb.isNull() and thumb.width() > 0:
                img_h = max(1, round(img_w * thumb.height() / thumb.width()))
                shown = thumb.scaled(img_w, img_h, Qt.KeepAspectRatio,
                                     Qt.SmoothTransformation)
            else:
                img_h = round(img_w * 9 / 16)      # 没有缩略图：占个 16:9 空位
                shown = QPixmap()
            card = _GalleryCard(item.get("idx", 0), item.get("title", ""),
                                shown, item.get("size", ""),
                                item.get("created", ""), img_w)
            card.img.setFixedSize(img_w, img_h)
            card.setFixedHeight(img_h + GALLERY_FOOTER_H)
            card.activated.connect(self.activated)
            # 瀑布流：放进当前最矮的一列
            col = min(range(cols), key=lambda i: col_heights[i])
            col_layouts[col].insertWidget(col_layouts[col].count() - 1, card)
            col_heights[col] += img_h + GALLERY_FOOTER_H + GALLERY_GAP

        self.cols_box.addStretch(1)

    # ---------- 键盘 ----------
    def focus_first(self):
        self.setFocus(Qt.OtherFocusReason)
        self.scroll.verticalScrollBar().setValue(0)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.closed.emit()
            return
        super().keyPressEvent(e)
