# -*- coding: utf-8 -*-
"""桌面 PIN：边缘/角落自由缩放，始终保持图片宽高比。"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QMouseEvent, QPixmap
from PySide6.QtWidgets import QApplication
from pinboard import PinWindow

app = QApplication.instance() or QApplication([])
failures = []


def check(name, cond, extra=""):
    print(("PASS" if cond else "FAIL"), name, extra)
    if not cond:
        failures.append(name)


def event(win, kind, local, button, buttons):
    local = QPointF(local)
    global_pos = win.mapToGlobal(local.toPoint())
    return QMouseEvent(kind, local, QPointF(global_pos), button, buttons,
                       Qt.NoModifier)


pix = QPixmap(400, 200)
pix.fill(QColor("#336699"))
win = PinWindow(pix, QPoint(100, 100))
win.show()
app.processEvents()
check("初始尺寸保持原图比例", win.width() == 400 and win.height() == 200,
      f"{win.width()}x{win.height()}")

# 右边向右拖 50：400x200 → 450x225，左边不动。
win.mousePressEvent(event(win, QMouseEvent.MouseButtonPress,
                          QPoint(398, 100), Qt.LeftButton, Qt.LeftButton))
win.mouseMoveEvent(event(win, QMouseEvent.MouseMove,
                         QPoint(448, 100), Qt.NoButton, Qt.LeftButton))
check("右边缘拖动按比例放大", win.width() == 450 and win.height() == 225,
      f"{win.width()}x{win.height()}")
check("右边缘缩放时左边固定", win.x() == 100 and win.y() == 100,
      f"pos={win.x()},{win.y()}")
win.mouseReleaseEvent(event(win, QMouseEvent.MouseButtonRelease,
                            QPoint(448, 100), Qt.LeftButton, Qt.NoButton))

# 左上向右下各拖 45：高度方向变化更大，450x225 → 360x180。
# 右下角必须固定，且比例仍为 2:1。
old_bottom_right = win.frameGeometry().bottomRight()
win.mousePressEvent(event(win, QMouseEvent.MouseButtonPress,
                          QPoint(1, 1), Qt.LeftButton, Qt.LeftButton))
win.mouseMoveEvent(event(win, QMouseEvent.MouseMove,
                         QPoint(46, 46), Qt.NoButton, Qt.LeftButton))
check("角落拖动仍保持原始宽高比", win.width() == 360 and win.height() == 180,
      f"{win.width()}x{win.height()}")
check("左上角缩放时右下角固定",
      abs(win.frameGeometry().bottomRight().x() - old_bottom_right.x()) <= 1
      and abs(win.frameGeometry().bottomRight().y() - old_bottom_right.y()) <= 1,
      f"before={old_bottom_right} after={win.frameGeometry().bottomRight()}")
win.mouseReleaseEvent(event(win, QMouseEvent.MouseButtonRelease,
                            QPoint(46, 46), Qt.LeftButton, Qt.NoButton))
win.close()

print()
if failures:
    print("失败项:", failures)
    sys.exit(1)
print("桌面 PIN 等比缩放测试通过 ✔")
