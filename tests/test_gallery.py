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

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])

from editor import EditorWindow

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
win = EditorWindow(solid(400, 300, "#ffdddd"))
win.resize(1400, 900)
win.show()
app.processEvents()

# 再加 5 张同尺寸截图（共 6 张）：同尺寸才好断言"瀑布流列高均衡"
for i in range(5):
    win.add_canvas(solid(500, 320, "#ddffdd"), f"第{i + 2}张")
app.processEvents()
check("六个标签页就绪", win.tabs.count() == 6, str(win.tabs.count()))

win.preview_all()
app.processEvents()
check("预览页已显示", win.stack.currentWidget() is win.gallery)
check("全部截图是可勾选的视图模式", win.act_gallery.isCheckable()
      and win.act_gallery.isChecked())
check("预览页记录 6 张", win.gallery.item_count() == 6,
      str(win.gallery.item_count()))
cards = win.gallery.cards()
check("瀑布流里渲染出 6 张卡片", len(cards) == 6, str(len(cards)))
check("卡片带缩略图（不是空 pixmap）",
      all(not c.img.pixmap().isNull() for c in cards))
titles = sorted(c.title.toolTip() for c in cards)
tab_titles = sorted(win.tabs.tabText(i) for i in range(win.tabs.count()))
check("卡片标题与标签页一致", titles == tab_titles, str(titles))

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
check("瀑布流按最矮列分配（同尺寸卡片列高差 < 一张卡片）",
      spread < card_h, f"列高={heights} 差={spread} 卡片高={card_h}")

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
check("离开照片墙后视图菜单取消勾选", not win.act_gallery.isChecked())

# 同一个菜单项 / 快捷键动作负责双向切换，不再是单独的“预览功能”。
win.act_gallery.trigger()
app.processEvents()
check("勾选全部截图进入照片墙", win.stack.currentWidget() is win.gallery
      and win.act_gallery.isChecked())
win.act_gallery.trigger()
app.processEvents()
check("取消勾选全部截图返回画布", win.stack.currentWidget() is win.tabs
      and not win.act_gallery.isChecked())

# ---------- 5) 空编辑器不开预览 ----------
empty = EditorWindow()
empty.resize(800, 600)
empty.show()
app.processEvents()
empty.preview_all()
check("没有标签时不进预览页", empty.stack.currentWidget() is empty.empty_page)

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

# 切回画布应停止后台加载
QTest.keyClick(big.gallery, Qt.Key_Escape)
app.processEvents()
check("退出预览后停止分批加载",
      big.gallery._build_timer.isActive() is False)

# ---------- 5.2) 切标签后的悬停预览静默 ----------
import time as _time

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
