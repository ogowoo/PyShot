# -*- coding: utf-8 -*-
"""全部截图瀑布流预览测试（编辑器「视图 → 预览全部截图」）。

覆盖：
- 打开预览页：栈切到 gallery、卡片数量 = 标签数
- 瀑布流：宽窗口下分多列，卡片按"最矮列"分配（同尺寸卡片列高应均衡）
- 点卡片 → 弹出浮动大图，照片墙和当前标签都不变
- 再点大图 / Esc → 返回照片墙；照片墙再按 Esc → 回到画布
- 空编辑器：没有标签时不开预览
- 三语：标题会跟着语言变
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYSHOT_LANG", "zh_CN")
os.environ["PYSHOT_SKIP_DEPS"] = "1"
HERE = Path(__file__).resolve().parent.parent   # 项目根（本文件在 tests/ 里）
sys.path.insert(0, str(HERE))

_tmp = Path(tempfile.mkdtemp(prefix="pyshot_gallery_"))
os.environ["PYSHOT_SESSION_DIR"] = str(_tmp / "session")

import i18n

i18n.SETTINGS_PATH = _tmp / "settings.json"
i18n.reset_cache()

from PySide6.QtCore import Qt, QRectF, QPoint, QPointF
from PySide6.QtGui import QColor, QPixmap, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QListWidget, QMessageBox
from unittest.mock import patch

app = QApplication.instance() or QApplication([])

from editor import EditorWindow
from gallery import GalleryView, _GalleryPreview, _GalleryCard
from shapes import RectShape

failures = []


def check(name, cond, extra=""):
    print(("PASS" if cond else "FAIL"), name, extra)
    if not cond:
        failures.append(name)


def solid(w, h, color="#ddeeff") -> QPixmap:
    p = QPixmap(w, h)
    p.fill(QColor(color))
    return p


# ---------- 1) 打开预览：栈切页 + 卡片数量 ----------
win = EditorWindow(solid(500, 320, "#ffdddd"))
win.resize(1400, 900)
win.show()
app.processEvents()

# 再加 5 张同尺寸截图（共 6 张）：同尺寸才好断言"瀑布流列高均衡"
for i in range(5):
    win.add_canvas(solid(500, 320, "#ddffdd"), f"第{i + 2}张")
app.processEvents()
check("六个标签页就绪", win.tabs.count() == 6, str(win.tabs.count()))

# ---------- 0.1) 编辑默认无标签栏，紧凑选择器负责切换 ----------
check("编辑默认隐藏传统标签栏", not win.tabs.tabBar().isVisible())
check("紧凑截图选择器显示当前位置", win.current_tab_btn.isVisible()
      and "6 / 6" in win.current_tab_btn.text(), win.current_tab_btn.text())
win.current_tab_btn.click()
app.processEvents()
popup = getattr(win, "_tab_list_popup", None)
lst = popup.findChild(QListWidget) if popup is not None else None
check("紧凑选择器能弹出截图列表", popup is not None and lst is not None
      and lst.count() == 6)
if lst is not None:
    lst.itemClicked.emit(lst.item(2))
    app.processEvents()
check("从紧凑选择器切换截图", win.tabs.currentIndex() == 2
      and "3 / 6" in win.current_tab_btn.text(), win.current_tab_btn.text())
win.set_tab_bar_visible(True, persist=False)
app.processEvents()
check("可选传统标签栏恢复后隐藏紧凑选择器",
      win.tabs.tabBar().isVisible() and not win.current_tab_btn.isVisible())
win.set_tab_bar_visible(False, persist=False)
app.processEvents()

win.preview_all()
app.processEvents()
check("预览页已显示", win.stack.currentWidget() is win.gallery)
check("照片墙隐藏全部绘图工具与状态栏",
      not win._topbar.isVisible() and not win.tool_scroll.isVisible()
      and not win.statusBar().isVisible())
check("全部截图是可勾选的视图模式", win.act_gallery.isCheckable()
      and win.act_gallery.isChecked())
check("预览页记录 6 张", win.gallery.item_count() == 6,
      str(win.gallery.item_count()))
check("最新截图排在照片墙最前面", win.gallery._items[0]["idx"] == 5,
      str([item["idx"] for item in win.gallery._items]))
cards = win.gallery.cards()
check("瀑布流里渲染出 6 张卡片", len(cards) == 6, str(len(cards)))
check("卡片带缩略图（不是空 pixmap）",
      all(not c.img.pixmap().isNull() for c in cards))
titles = sorted(c.title.toolTip() for c in cards)
tab_titles = sorted(win.tabs.tabText(i) for i in range(win.tabs.count()))
check("卡片标题与标签页一致", titles == tab_titles, str(titles))

# ---------- 1.1) 两种 PIN：照片墙置顶 + 钉到桌面 ----------
card = next(c for c in cards if c.idx == 2)
card.pin_btn.click()
app.processEvents()
check("照片墙置顶后该卡片排到最前",
      win.tabs.widget(2).widget()._pinned
      and win.gallery._items[0]["idx"] == 2)
check("照片墙置顶状态进入会话导出",
      win.session_tabs()[2]["pinned"] is True)
restored_pin = EditorWindow()
restored_pin.restore_session(win.session_tabs())
check("照片墙置顶状态可恢复",
      restored_pin.tabs.widget(2).widget()._pinned is True)
restored_pin.close()
pinned_card = next(c for c in win.gallery.cards() if c.idx == 2)
check("置顶卡片进入独立固定区",
      win.gallery.pinned_scroll.isVisible()
      and pinned_card in win.gallery.pinned_inner.findChildren(_GalleryCard)
      and pinned_card not in win.gallery.inner.findChildren(_GalleryCard))
check("置顶卡片使用紧凑尺寸",
      pinned_card.width() == 200 and pinned_card.height() == 130
      and win.gallery.pinned_scroll.height() == 160,
      f"card={pinned_card.width()}x{pinned_card.height()} "
      f"strip={win.gallery.pinned_scroll.height()}")
win.gallery.scroll.verticalScrollBar().setValue(
    win.gallery.scroll.verticalScrollBar().maximum())
app.processEvents()
check("普通瀑布流滚动时置顶卡片仍留在窗口前部",
      pinned_card.isVisible() and win.gallery.pinned_scroll.isVisible())
desktop_pins = []
win.pin_requested.connect(desktop_pins.append)
card = next(c for c in win.gallery.cards() if c.idx == 3)
previous_tab = win.tabs.currentIndex()
card.desktop_btn.click()
app.processEvents()
check("照片墙可直接钉到桌面且不切换标签",
      len(desktop_pins) == 1 and not desktop_pins[0].isNull()
      and win.tabs.currentIndex() == previous_tab
      and win.stack.currentWidget() is win.gallery)
card = next(c for c in win.gallery.cards() if c.idx == 2)
card.pin_btn.click()
app.processEvents()
check("取消置顶后恢复最新截图在最前", win.gallery._items[0]["idx"] == 5)
check("取消置顶后卡片回到普通瀑布流",
      not win.gallery.pinned_scroll.isVisible()
      and any(c.idx == 2 for c in win.gallery.inner.findChildren(_GalleryCard)))
# 全部置顶时只显示固定区，不留下空的纵向滚动区。
for i in range(win.tabs.count()):
    win.tabs.widget(i).widget()._pinned = True
win._refresh_gallery()
app.processEvents()
check("全部置顶时不显示空的普通滚动区",
      win.gallery.pinned_scroll.isVisible() and not win.gallery.scroll.isVisible()
      and len(win.gallery.cards()) == 6)
# 窗口收窄到必须横向滚动，把纵向滚轮事件直接发到卡片按钮上。
win.resize(700, 650)
win.gallery.pinned_scroll.setFixedWidth(300)
QTest.qWait(50)
app.processEvents()
hbar = win.gallery.pinned_scroll.horizontalScrollBar()
hbar.setValue(0)
card = win.gallery.pinned_inner.findChildren(_GalleryCard)[0]
local = card.pin_btn.rect().center()
wheel = QWheelEvent(QPointF(local), QPointF(card.pin_btn.mapToGlobal(local)),
                    QPoint(0, 0), QPoint(0, -120), Qt.NoButton,
                    Qt.NoModifier, Qt.NoScrollPhase, False)
QApplication.sendEvent(card.pin_btn, wheel)
app.processEvents()
check("置顶卡片按钮上的滚轮会驱动横向滚动", hbar.value() > 0,
      f"scroll={hbar.value()} max={hbar.maximum()}")
for i in range(win.tabs.count()):
    win.tabs.widget(i).widget()._pinned = False
win._refresh_gallery()
app.processEvents()
cards = win.gallery.cards()

# ---------- 2) 瀑布流：多列 + 按最矮列分配 ----------
cols_box = win.gallery.cols_box
col_widgets = [cols_box.itemAt(i).widget() for i in range(cols_box.count())
               if cols_box.itemAt(i).widget() is not None]
check("宽窗口下分成多列（瀑布流）", len(col_widgets) >= 3,
      f"{len(col_widgets)} 列")
heights = []
for w in col_widgets:
    lay = w.layout()
    total = 0
    for i in range(lay.count()):
        it = lay.itemAt(i).widget()
        if it is not None:
            total += it.height() + 14
    heights.append(total)
card_h = max(c.height() for c in cards)
spread = (max(heights) - min(heights)) if heights else 0
check("瀑布流按最矮列分配（同尺寸列高差不超过一张卡+间距）",
      spread <= card_h + 14, f"列高={heights} 差={spread} 卡片高={card_h}")

# ---------- 3) 点卡片 → 浮动大图；再点大图 → 返回照片墙 ----------
target = next(c for c in cards if c.idx == 3)
previous_tab = win.tabs.currentIndex()
QTest.mouseClick(target, Qt.LeftButton)
app.processEvents()
check("点卡片后仍留在照片墙", win.stack.currentWidget() is win.gallery)
check("点卡片弹出对应浮动大图",
      win.gallery.preview_visible() and win.gallery.preview_index() == 3,
      f"visible={win.gallery.preview_visible()} idx={win.gallery.preview_index()}")
check("浮动预览不改变当前编辑标签", win.tabs.currentIndex() == previous_tab,
      str(win.tabs.currentIndex()))
# 方向键在大图内直接切换，首尾不循环。
QTest.keyClick(win.gallery._preview, Qt.Key_Left)
app.processEvents()
check("大图左方向键按新顺序切到上一张",
      win.gallery.preview_visible() and win.gallery.preview_index() == 4
      and win.gallery._preview._title_text == win.tabs.tabText(4),
      f"idx={win.gallery.preview_index()}")
QTest.keyClick(win.gallery._preview, Qt.Key_Right)
app.processEvents()
check("大图右方向键切到下一张", win.gallery.preview_index() == 3,
      str(win.gallery.preview_index()))
# 上下空间导航由后面的固定坐标布局单独覆盖，避免受真实创建时间影响。
win.gallery.activated.emit(5)
QTest.keyClick(win.gallery._preview, Qt.Key_Left)
app.processEvents()
check("最新第一张继续按左不会循环到末尾", win.gallery.preview_index() == 5)
win.gallery.activated.emit(0)
QTest.keyClick(win.gallery._preview, Qt.Key_Right)
app.processEvents()
check("最旧最后一张继续按右会停住", win.gallery.preview_index() == 0)
win.gallery.activated.emit(3)
app.processEvents()
QTest.mouseClick(win.gallery._preview.image, Qt.LeftButton)
app.processEvents()
check("再点大图返回照片墙",
      not win.gallery.preview_visible()
      and win.stack.currentWidget() is win.gallery)

# Esc 采用分层返回：第一下关大图，第二下才离开照片墙。
QTest.mouseClick(target, Qt.LeftButton)
app.processEvents()
QTest.keyClick(win.gallery._preview, Qt.Key_Escape)
app.processEvents()
check("Esc 先关闭大图并保留照片墙",
      not win.gallery.preview_visible()
      and win.stack.currentWidget() is win.gallery)

# ---------- 4) 照片墙上的 Esc 退出预览 ----------
QTest.keyClick(win.gallery, Qt.Key_Escape)
app.processEvents()
check("照片墙 Esc 返回画布", win.stack.currentWidget() is win.tabs)
check("返回编辑后恢复绘图工具与状态栏",
      win._topbar.isVisible() and win.statusBar().isVisible()
      and win.tool_scroll.isVisible())
check("返回编辑后画布直接持有键盘焦点", QApplication.focusWidget() is win.canvas)
check("离开照片墙后视图菜单取消勾选", not win.act_gallery.isChecked())
# 不点鼠标，直接继续 Esc：画布与照片墙应能往返。
QTest.keyClick(win.canvas, Qt.Key_Escape)
app.processEvents()
check("无需点击即可用 Esc 回到照片墙", win.stack.currentWidget() is win.gallery)
QTest.keyClick(win.gallery, Qt.Key_Escape)
app.processEvents()
check("再次 Esc 回到编辑且焦点仍在画布",
      win.stack.currentWidget() is win.tabs
      and QApplication.focusWidget() is win.canvas)

# 同一个菜单项 / 快捷键动作负责双向切换，不再是单独的“预览功能”。
win.act_gallery.trigger()
app.processEvents()
check("勾选全部截图进入照片墙", win.stack.currentWidget() is win.gallery
      and win.act_gallery.isChecked())
win.act_gallery.trigger()
app.processEvents()
check("取消勾选全部截图返回画布", win.stack.currentWidget() is win.tabs
      and not win.act_gallery.isChecked())

# ---------- 4.1) 大图 Enter 进入编辑；空闲 Esc 返回照片墙 ----------
win.preview_all()
app.processEvents()
win.gallery.activated.emit(3)
app.processEvents()
check("进入大图准备编辑", win.gallery.preview_visible())
QTest.keyClick(win.gallery._preview, Qt.Key_Return)
app.processEvents()
check("Enter 直接进入被预览截图的编辑标签",
      win.stack.currentWidget() is win.tabs and win.tabs.currentIndex() == 3
      and not win.gallery.preview_visible(),
      f"tab={win.tabs.currentIndex()}")
check("从照片墙进入编辑后记录返回目标", win._return_to_gallery)
# 非选择工具仍先退回选择工具，不抢占既有的分层取消逻辑。
win.set_tool("rect")
QTest.keyClick(win.canvas, Qt.Key_Escape)
app.processEvents()
check("编辑操作中的第一次 Esc 仍优先退回选择工具",
      win.stack.currentWidget() is win.tabs and win.canvas.tool == "select")
QTest.keyClick(win.canvas, Qt.Key_Escape)
app.processEvents()
check("空闲编辑状态按 Esc 返回全部截图",
      win.stack.currentWidget() is win.gallery and win.act_gallery.isChecked())
QTest.keyClick(win.gallery, Qt.Key_Escape)
app.processEvents()

# ---------- 5) 空编辑器不开预览 ----------
empty = EditorWindow()
empty.resize(800, 600)
empty.show()
app.processEvents()
empty.preview_all()
check("没有标签时不进预览页", empty.stack.currentWidget() is empty.empty_page)

# ---------- 4.9) 首次打开：多图默认照片墙，单图仍直接编辑 ----------
startup = EditorWindow(solid(300, 200))
startup.add_canvas(solid(320, 220), "启动前第二张")
startup.resize(900, 650)
startup.show()
QTest.qWait(150)
app.processEvents()
check("首次打开多图默认进入照片墙",
      startup.stack.currentWidget() is startup.gallery
      and startup.act_gallery.isChecked())
startup.close_gallery()
startup.add_canvas(solid(340, 240), "编辑中新增")
app.processEvents()
check("首次视图确定后新增截图不打断编辑",
      startup.stack.currentWidget() is startup.tabs)
single = EditorWindow(solid(300, 200))
single.show()
QTest.qWait(50)
app.processEvents()
check("首次打开单图仍直接进入编辑", single.stack.currentWidget() is single.tabs)
single.close()
startup.close()

# ---------- 4.95) 编辑后重进照片墙：缩略图和大图都包含最新标注 ----------
edited = EditorWindow(solid(200, 100, "#ffffff"))
edited.show()
app.processEvents()
edited.add_canvas(solid(220, 120, "#eeeeee"), "第二张")
edited.preview_all()
app.processEvents()
card = next(c for c in edited.gallery.cards() if c.idx == 0)
before = card.img.pixmap().toImage().pixelColor(
    card.img.pixmap().width() // 2, card.img.pixmap().height() // 2).name()
edited.close_gallery()
edited.tabs.setCurrentIndex(0)
edited.canvas.shapes.append(RectShape(
    QColor("#ff0000"), 1, QRectF(0, 0, 200, 100), fill=True))
edited.canvas.shapes_changed.emit()
edited.preview_all()
app.processEvents()
card = next(c for c in edited.gallery.cards() if c.idx == 0)
after_pix = card.img.pixmap()
after = after_pix.toImage().pixelColor(
    after_pix.width() // 2, after_pix.height() // 2).name()
check("编辑标注后照片墙缩略图同步更新",
      before == "#ffffff" and after != before
      and QColor(after).red() > QColor(after).green(),
      f"before={before} after={after}")
edited.gallery.activated.emit(0)
app.processEvents()
full = edited.gallery._preview._pixmap
full_color = full.toImage().pixelColor(full.width() // 2, full.height() // 2).name()
check("编辑后浮动大图也显示最新标注",
      full_color == after and QColor(full_color).red() > QColor(full_color).green(),
      full_color)
edited.close()

# ---------- 4.96) 照片墙删除：确认、会话同步、Delete 键 ----------
deleted = EditorWindow(solid(300, 200))
deleted.add_canvas(solid(320, 220), "待删除第二张")
deleted.show()
QTest.qWait(200)
app.processEvents()
card = next(c for c in deleted.gallery.cards() if c.idx == 1)
with patch("editor.QMessageBox.question", return_value=QMessageBox.No):
    card.delete_btn.click()
app.processEvents()
check("取消删除确认不会移除截图", deleted.tabs.count() == 2)
card = next(c for c in deleted.gallery.cards() if c.idx == 0)
with patch("editor.QMessageBox.question", return_value=QMessageBox.Yes):
    card.delete_btn.click()
QTest.qWait(80)
app.processEvents()
check("卡片删除按钮会移除对应截图",
      deleted.tabs.count() == 1 and deleted.gallery.item_count() == 1
      and deleted.tabs.tabText(0) == "待删除第二张")
deleted.gallery.activated.emit(0)
app.processEvents()
with patch("editor.QMessageBox.question", return_value=QMessageBox.Yes):
    QTest.keyClick(deleted.gallery._preview, Qt.Key_Delete)
QTest.qWait(80)
app.processEvents()
check("大图 Delete 可删除最后一张并显示空状态",
      deleted.tabs.count() == 0 and deleted.gallery.item_count() == 0
      and deleted.gallery.empty.isVisible())
deleted.close()

# ---------- 5.0) 小窗口悬浮层：两个动作按钮必须完整可见 ----------

# 固定空间布局：中间卡片与上下行故意错开，验证不是按 idx 线性切换。
spatial = GalleryView()
for idx, x, y in [(0, 0, 0), (1, 200, 0), (2, 400, 0),
                  (3, 0, 220), (4, 200, 260), (5, 400, 220),
                  (6, 0, 480), (7, 200, 540)]:
    card = _GalleryCard(idx, str(idx), QPixmap(), "", "", 100, spatial.inner)
    card.setGeometry(x, y, 180, 100)
check("空间向上优先同列卡片", spatial._spatial_target(4, 0, -1) == 1)
check("空间向下优先同列卡片", spatial._spatial_target(4, 0, 1) == 7)
check("空间左右按相邻卡片切换", spatial._spatial_target(4, -1, 0) == 3
      and spatial._spatial_target(4, 1, 0) == 5)
check("空间方向没有卡片时保持当前", spatial._spatial_target(0, -1, 0) == 0)
spatial.close()

# ---------- 5.0) 小窗口悬浮层：两个动作按钮必须完整可见 ----------
small_preview = _GalleryPreview()
small_preview.resize(380, 300)
small_preview.show()
small_preview.set_content("一张标题特别长的截图", "4000 × 3000 · 第 1 / 20 张",
                          solid(400, 300))
app.processEvents()
check("窄窗口使用紧凑按钮文案",
      small_preview.edit.text() == "编辑"
      and small_preview.back.text() == "全部截图")
check("窄窗口编辑与返回按钮不被裁切",
      all(b.width() >= b.sizeHint().width()
          for b in (small_preview.edit, small_preview.back)),
      f"edit={small_preview.edit.width()}/{small_preview.edit.sizeHint().width()} "
      f"back={small_preview.back.width()}/{small_preview.back.sizeHint().width()}")
check("极窄窗口隐藏标题为按钮让位", not small_preview.title.isVisible())
small_preview.resize(1000, 700)
app.processEvents()
check("宽窗口恢复完整按钮与元信息",
      small_preview.edit.text() == "编辑此截图 (Enter)"
      and small_preview.back.text() == "返回全部截图 (Esc)"
      and small_preview.meta.isVisible())
small_preview.set_content("小图", "", solid(200, 120))
app.processEvents()
shown = small_preview.image.pixmap()
check("小图在大窗口中保持原始尺寸", shown.width() == 200 and shown.height() == 120,
      f"{shown.width()}x{shown.height()}")
small_preview.set_content("大图", "", solid(2000, 1000))
app.processEvents()
shown = small_preview.image.pixmap()
check("大图超出窗口时等比缩小适应",
      0 < shown.width() < 2000 and shown.height() == shown.width() // 2
      and shown.width() <= small_preview.image.width(),
      f"{shown.width()}x{shown.height()} / viewport={small_preview.image.width()}")
small_preview.close()

# ---------- 5.1) 上百张截图：分批渲染，不一次性冻住 ----------
big = EditorWindow(solid(320, 200))
big.resize(1200, 800)
big.show()
app.processEvents()
for i in range(39):
    big.add_canvas(solid(320, 200), f"批量{i + 2}")
app.processEvents()
check("批量窗口有 40 个标签", big.tabs.count() == 40, str(big.tabs.count()))

big.preview_all()
check("打开预览先不排版（等真实宽度，避免跳一下）",
      len(big.gallery.cards()) == 0 and big.gallery._last_geom is None)
app.processEvents()

# 直接触发一次立即排版，验证"分批"：同步阶段只建首批，剩下的靠事件循环补
big.gallery.stop_loading()
big.gallery._last_geom = None
big.gallery.relayout_now()
first = len(big.gallery.cards())
check("首批只渲染一部分（不是一次全建）",
      0 < first <= 12, f"首批 {first} 张")
# 跑几轮事件循环，剩下的分批补完
for _ in range(60):
    app.processEvents()
    QTest.qWait(5)
    if len(big.gallery.cards()) >= 40:
        break
check("分批补齐到全部 40 张", len(big.gallery.cards()) == 40,
      f"实际 {len(big.gallery.cards())}")
check("每张卡片都有缩略图",
      all(not c.img.pixmap().isNull() for c in big.gallery.cards()))

# 浮动预览往返不能重置照片墙滚动位置。
bar = big.gallery.scroll.verticalScrollBar()
bar.setValue(min(120, bar.maximum()))
scroll_before = bar.value()
big.gallery.activated.emit(3)
app.processEvents()
check("大照片墙也能打开浮动大图", big.gallery.preview_visible())
big.gallery.close_preview()
app.processEvents()
check("关闭大图保留照片墙滚动位置", bar.value() == scroll_before,
      f"before={scroll_before} after={bar.value()}")

# 从最旧、排在末部的截图进入编辑，再返回时直接定位并高亮该卡片。
big.gallery.activated.emit(0)
app.processEvents()
QTest.keyClick(big.gallery._preview, Qt.Key_Return)
app.processEvents()
bar.setValue(0)
QTest.keyClick(big.canvas, Qt.Key_Escape)
QTest.qWait(100)
app.processEvents()
current_card = next((c for c in big.gallery.cards() if c.idx == 0), None)
check("返回照片墙定位到最后编辑的截图",
      big.gallery._current_item_idx == 0 and current_card is not None
      and current_card.property("current") is True,
      f"idx={big.gallery._current_item_idx} scroll={bar.value()}")
if current_card is not None:
    viewport = big.gallery.scroll.viewport()
    center_y = (current_card.mapTo(viewport, QPoint(0, 0)).y()
                + current_card.height() // 2)
    check("目标卡片实际位于照片墙可视区内", 0 <= center_y < viewport.height(),
          f"center={center_y} viewport_h={viewport.height()}")
    # 强制重排一次，模拟恢复视图时顶栏/窗口尺寸变化；定位结果不能被覆盖。
    big.gallery._last_geom = None
    big.gallery._relayout()
    QTest.qWait(100)
    app.processEvents()
    current_card = next(c for c in big.gallery.cards() if c.idx == 0)
    center_y = (current_card.mapTo(viewport, QPoint(0, 0)).y()
                + current_card.height() // 2)
    check("瀑布流重排后目标卡片仍位于可视区", 0 <= center_y < viewport.height(),
          f"center={center_y} viewport_h={viewport.height()}")

# 切回画布应停止后台加载
QTest.keyClick(big.gallery, Qt.Key_Escape)
app.processEvents()
check("退出预览后停止分批加载",
      big.gallery._build_timer.isActive() is False,
      f"gallery={big._gallery_mode} build={big.gallery._build_timer.isActive()} "
      f"resize={big.gallery._resize_timer.isActive()} focus={QApplication.focusWidget()}")

# ---------- 5.2) 切标签后的悬停预览静默 ----------
import time as _time

win.set_tab_bar_visible(True, persist=False)
win.tabs.setCurrentIndex(0)
app.processEvents()
check("切标签后有一小段静默期（防一切换就弹窗）",
      win._tab_preview_suppress > _time.perf_counter())
check("切标签后预览浮窗是收起的",
      not (getattr(win, "_bar_preview", None) is not None
           and win._bar_preview.isVisible()))

# ---------- 6) 三语标题 ----------
# PYSHOT_LANG 的优先级高于 set_language（它是强制指定用的），先摘掉
_saved_lang = os.environ.pop("PYSHOT_LANG", None)
try:
    i18n.set_language("en")
    win.retranslate()                # 真实程序里 main._switch_language 会调它
    check("英文标题", win.gallery.heading.text() == "All Screenshots",
          win.gallery.heading.text())
    i18n.set_language("zh_TW")
    win.retranslate()
    check("繁体标题", win.gallery.heading.text() == "全部截圖",
          win.gallery.heading.text())
    i18n.set_language("zh_CN")
    win.retranslate()
    check("简中标题", win.gallery.heading.text() == "全部截图",
          win.gallery.heading.text())
finally:
    if _saved_lang is not None:
        os.environ["PYSHOT_LANG"] = _saved_lang

print()
if failures:
    print("失败项:", failures)
    sys.exit(1)
print("全部截图瀑布流预览测试通过 ✔")
