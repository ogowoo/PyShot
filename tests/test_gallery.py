# -*- coding: utf-8 -*-
"""全部截图瀑布流预览测试（编辑器「视图 → 预览全部截图」）。

覆盖：
- 打开预览页：栈切到 gallery、卡片数量 = 标签数
- 瀑布流：宽窗口下分多列，卡片按"最矮列"分配（同尺寸卡片列高应均衡）
- 点卡片 → 切到对应标签页并退出预览
- Esc → 回到画布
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

# ---------- 3) 点卡片 → 切到对应标签并退出预览 ----------
target = next(c for c in cards if c.idx == 3)
QTest.mouseClick(target, Qt.LeftButton)
app.processEvents()
check("点卡片后回到画布", win.stack.currentWidget() is win.tabs)
check("切到了被点的标签", win.tabs.currentIndex() == 3,
      str(win.tabs.currentIndex()))

# ---------- 4) Esc 退出预览 ----------
win.preview_all()
app.processEvents()
check("再次打开预览", win.stack.currentWidget() is win.gallery)
QTest.keyClick(win.gallery, Qt.Key_Escape)
app.processEvents()
check("Esc 返回画布", win.stack.currentWidget() is win.tabs)

# ---------- 5) 空编辑器不开预览 ----------
empty = EditorWindow()
empty.resize(800, 600)
empty.show()
app.processEvents()
empty.preview_all()
check("没有标签时不进预览页", empty.stack.currentWidget() is empty.empty_page)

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
