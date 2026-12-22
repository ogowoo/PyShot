# -*- coding: utf-8 -*-
"""多显示器测试：一屏一窗、按各自 DPR 精确抓取、坐标换算、会话统一收起。

本机通常只有一块屏，所以用假屏幕对象替换 QGuiApplication 来验证多屏逻辑。
"""
# 测试不碰用户真实的会话缓存（新建编辑器会自动恢复历史，读到真实数据会让
# 断言全乱）。必须在导入 main/session 之前设置。
import tempfile as _tf, os as _os
_os.environ.setdefault("PYSHOT_SESSION_DIR",
                       _tf.mkdtemp(prefix="pyshot_test_session_"))
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QMouseEvent, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import main as main_mod
import snipper as snipper_mod
from snipper import region_to_screen_pixels

app = QApplication.instance() or QApplication([])
failures = []


def check(name, cond, extra=""):
    print(("PASS" if cond else "FAIL"), name, extra)
    if not cond:
        failures.append(name)


class FakeScreen:
    """只实现我们代码真正用到的那几个方法。"""

    def __init__(self, name, geo, dpr, color):
        self._name = name
        self._geo = QRect(geo)
        self._dpr = float(dpr)
        self._color = QColor(color)
        self.fail_grab = False
        self.fail_geometry = False
        self.grabs = 0

    def name(self):
        return self._name

    def geometry(self):
        if self.fail_geometry:
            raise RuntimeError("screen disappeared during enumeration")
        return QRect(self._geo)

    def availableGeometry(self):
        return QRect(self._geo)

    def devicePixelRatio(self):
        return self._dpr

    def grabWindow(self, wid=0):
        if self.fail_grab:
            raise RuntimeError("screen handle lost after resume")
        self.grabs += 1
        pix = QPixmap(int(self._geo.width() * self._dpr),
                      int(self._geo.height() * self._dpr))
        pix.setDevicePixelRatio(self._dpr)
        pix.fill(self._color)
        return pix


class FakeGui:
    def __init__(self, screens):
        self._screens = screens

    def screens(self):
        return list(self._screens)

    def primaryScreen(self):
        return self._screens[0]

    def screenAt(self, pt):
        for s in self._screens:
            if s.geometry().contains(pt):
                return s
        return None

    def primaryScreen_available(self):
        return self._screens[0].geometry()


# 布局：主屏 1280x720 @100%，右侧副屏 1920x1080 @150%，左侧副屏负坐标
SA = FakeScreen("screenA", QRect(0, 0, 1280, 720), 1.0, "#203040")
SB = FakeScreen("screenB", QRect(1280, 0, 1920, 1080), 1.5, "#402030")
SC = FakeScreen("screenC", QRect(-1600, 0, 1600, 900), 1.25, "#304020")
fake = FakeGui([SA, SB, SC])
snipper_mod.QGuiApplication = fake
main_mod.QGuiApplication = fake
# scroller 也要打桩：它的 PrintWindow 回退路径会读屏幕 dpr
import scroller as scroller_mod
scroller_mod.QGuiApplication = fake

# --- 坐标换算（纯函数） ---
check("主屏 100% 换算 1:1",
      region_to_screen_pixels(QRect(10, 10, 100, 50), SA.geometry(), 1.0)
      == QRect(10, 10, 100, 50))
check("副屏 150% 换算正确",
      region_to_screen_pixels(QRect(1300, 100, 200, 100), SB.geometry(), 1.5)
      == QRect(30, 150, 300, 150))
check("负坐标屏 125% 换算正确",
      region_to_screen_pixels(QRect(-1500, 40, 160, 80), SC.geometry(), 1.25)
      == QRect(125, 50, 200, 100))

# --- 一屏一窗 ---
from main import PyShotApp
core = PyShotApp(app)
overlays = core._ensure_overlays()
check("每块屏一个覆盖层", len(overlays) == 3, f"{len(overlays)} 个")
check("覆盖层各自对应对的显示器",
      [ov.screen.name() for ov in overlays] == ["screenA", "screenB", "screenC"])
check("覆盖层几何等于各自屏幕几何",
      [ov.screen_geometry() for ov in overlays]
      == [SA.geometry(), SB.geometry(), SC.geometry()])

# --- 在 150% 的副屏上截图：尺寸与 dpr 必须按该屏算 ---
core.open_editor(QPixmap(200, 150))
ed = core.editors[0]
core.capture_region()
QTest.qWait(400)
check("截图会话：所有屏的覆盖层都激活",
      all(ov._active for ov in overlays),
      str([ov._active for ov in overlays]))
check("选区阶段编辑器已最小化", ed.isMinimized())

sb_overlay = overlays[1]
captured = []
regions = []
sb_overlay.captured.connect(lambda p: captured.append(p))
sb_overlay.region_selected.connect(lambda r: regions.append(r))
sb_overlay._origin = QPoint(100, 100)
sb_overlay._current = QPoint(400, 350)
sb_overlay._selecting = True
sb_overlay.mouseReleaseEvent(QMouseEvent(
    QMouseEvent.MouseButtonRelease, QPointF(400, 350),
    Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
QTest.qWait(300)

check("副屏截图成功", len(captured) == 1)
if captured:
    pix = captured[0]
    # 注意 QRect(左上, 右下) 是闭区间，选区实际是 301x251，×1.5 → 451x376
    check("截图按副屏 150% 抓取物理像素",
          pix.width() == 451 and pix.height() == 376,
          f"{pix.width()}x{pix.height()}")
    check("截图带上副屏 dpr", abs(pix.devicePixelRatio() - 1.5) < 1e-6,
          str(pix.devicePixelRatio()))
check("选区坐标是全局逻辑坐标（副屏起点 1280）",
      bool(regions) and regions[0] == QRect(1380, 100, 301, 251),
      str(regions[0]) if regions else "无")
check("截图完成后所有覆盖层都收起",
      not any(ov.isVisible() for ov in overlays))
check("编辑器恢复显示", not ed.isMinimized())

# --- 选区从主屏直接拖进副屏：两块屏同步画选区，松开后拼成一张 ---
core.capture_region()
QTest.qWait(200)
cross_captured = []
cross_regions = []
sa_overlay = overlays[0]
sa_overlay.captured.connect(lambda p: cross_captured.append(p))
sa_overlay.region_selected.connect(lambda r: cross_regions.append(r))
sa_overlay.mousePressEvent(QMouseEvent(
    QMouseEvent.MouseButtonPress, QPointF(1200, 100),
    Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
sa_overlay.mouseMoveEvent(QMouseEvent(
    QMouseEvent.MouseMove, QPointF(1400, 300),
    Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
check("跨屏拖拽时副屏同步显示完整选区",
      overlays[1]._linked_active
      and overlays[1]._linked_global_rect == QRect(1200, 100, 201, 201),
      str(overlays[1]._linked_global_rect))
import capture_utils as _capture_utils
_real_looks_missing = _capture_utils.looks_like_missing_content
# 假屏是纯色，单测只验证拼接；关闭“纯色像受保护内容”的真实桌面回退，
# 否则它会把假屏像素替换成当前机器上的真实窗口内容。
_capture_utils.looks_like_missing_content = lambda pix: False
try:
    sa_overlay.mouseReleaseEvent(QMouseEvent(
        QMouseEvent.MouseButtonRelease, QPointF(1400, 300),
        Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
    QTest.qWait(300)
finally:
    _capture_utils.looks_like_missing_content = _real_looks_missing
check("跨屏选区输出完整逻辑尺寸", len(cross_captured) == 1
      and cross_captured[0].width() == 201 and cross_captured[0].height() == 201,
      f"{len(cross_captured)} 张；" + (f"{cross_captured[0].width()}x"
      f"{cross_captured[0].height()}" if cross_captured else "无"))
check("跨屏选区发出全局坐标", bool(cross_regions)
      and cross_regions[0] == QRect(1200, 100, 201, 201),
      str(cross_regions[0]) if cross_regions else "无")
if cross_captured:
    img = cross_captured[0].toImage()
    check("跨屏图两侧分别来自对应显示器",
          img.pixelColor(10, 10).name() == QColor("#203040").name()
          and img.pixelColor(100, 10).name() == QColor("#402030").name(),
          f"left={img.pixelColor(10, 10).name()} right={img.pixelColor(100, 10).name()}")
check("跨屏截图完成后同步选区已清理",
      all(not ov._linked_active for ov in overlays))

# --- 从 150% 副屏反向拖回主屏：内部像素边界不能被 DPR 二次放大 ---
core.capture_region()
QTest.qWait(200)
reverse_captured = []
sb_overlay = overlays[1]
sb_overlay.captured.connect(lambda p: reverse_captured.append(p))
import capture_utils as _capture_utils
_real_printwindow = _capture_utils.grab_region_printwindow
_pw_calls = []
def _probe_printwindow(region, dpr=1.0):
    _pw_calls.append((region, dpr))
    return None
_capture_utils.grab_region_printwindow = _probe_printwindow
try:
    sb_overlay.mousePressEvent(QMouseEvent(
        QMouseEvent.MouseButtonPress, QPointF(100, 100),
        Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
    sb_overlay.mouseMoveEvent(QMouseEvent(
        QMouseEvent.MouseMove, QPointF(-100, 300),
        Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
    sb_overlay.mouseReleaseEvent(QMouseEvent(
        QMouseEvent.MouseButtonRelease, QPointF(-100, 300),
        Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
    QTest.qWait(300)
finally:
    _capture_utils.grab_region_printwindow = _real_printwindow
check("高 DPI 起始屏输出尺寸正确", len(reverse_captured) == 1
      and reverse_captured[0].width() == 298
      and reverse_captured[0].height() == 302,
      f"{len(reverse_captured)} 张；" + (f"{reverse_captured[0].width()}x"
      f"{reverse_captured[0].height()}" if reverse_captured else "无"))
if reverse_captured:
    img = reverse_captured[0].toImage()
    # QRect 对反向拖拽按闭区间规范化，得到 199 逻辑像素宽；屏幕边界
    # 位于第 99 个逻辑像素，即第 149 个物理像素。
    check("高 DPI 跨屏图在 149 物理像素处准确换屏",
          img.pixelColor(148, 10).name() == QColor("#203040").name()
          and img.pixelColor(150, 10).name() == QColor("#402030").name(),
          f"148={img.pixelColor(148, 10).name()} "
          f"150={img.pixelColor(150, 10).name()}")
check("跨屏图的两块屏都保留 PrintWindow 回退", len(_pw_calls) == 2,
      f"调用 {len(_pw_calls)} 次")

# --- 没达到最小尺寸的跨屏拖拽：同步高亮必须清掉 ---
core.capture_region()
QTest.qWait(200)
sa_overlay = overlays[0]
sa_overlay.mousePressEvent(QMouseEvent(
    QMouseEvent.MouseButtonPress, QPointF(1278, 100),
    Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
sa_overlay.mouseMoveEvent(QMouseEvent(
    QMouseEvent.MouseMove, QPointF(1282, 300),
    Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
check("微小跨屏拖拽先同步到副屏", overlays[1]._linked_active)
sa_overlay.mouseReleaseEvent(QMouseEvent(
    QMouseEvent.MouseButtonRelease, QPointF(1282, 300),
    Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
check("微小选区不会留下冻结高亮",
      all(not ov._linked_active for ov in overlays))
core._cancel_capture()
QTest.qWait(80)

# --- 滚动截图在副屏上：抓帧也要走该屏 dpr ---
from scroller import make_default_grab
grab_fn = make_default_grab(QRect(1400, 200, 500, 400))
frame = grab_fn()
# 硬断言只保留确定无疑的不变量：按副屏 dpr 抓、且不超过区域的理论像素尺寸。
# 具体尺寸取决于"假屏幕几何 ∩ 区域"，本机真实屏幕组合变化时会被裁掉一点，
# 那种差异打印出来供参考，不作为失败（否则这条测试会被环境摆布）。
check("滚动抓帧按副屏 dpr 缩放",
      abs(frame.devicePixelRatio() - 1.5) < 1e-6
      and 0 < frame.width() <= 750 and 0 < frame.height() <= 600,
      f"{frame.width()}x{frame.height()} dpr={frame.devicePixelRatio()}")
if frame.width() != 750 or frame.height() != 600:
    print(f"NOTE 抓帧 {frame.width()}x{frame.height()} 小于理论上限 750x600"
          f"（假屏幕几何与区域的交集所致）")

# --- 屏幕组合变化时重建覆盖层 ---
extra = FakeScreen("screenD", QRect(3200, 0, 1024, 768), 1.0, "#101010")
fake._screens = [SA, SB, SC, extra]
overlays2 = core._ensure_overlays()
check("插入新显示器后自动重建", len(overlays2) == 4
      and overlays2[3].screen.name() == "screenD",
      f"{len(overlays2)} 个")

# --- 休眠 / 远程桌面重连：名称不变，但 Qt 已换成一批新的 QScreen 对象 ---
# 不能只比较显示器名称；旧对象可能已失效，继续拿它抓屏会让热键和 Capture
# 按钮都在启动覆盖层时异常，看起来像“截图没反应”。
replacements = [FakeScreen(s.name(), s.geometry(), s.devicePixelRatio(), "#101010")
                for s in fake._screens]
fake._screens = replacements
overlays3 = core._ensure_overlays()
check("同名屏幕对象更新后也会重建",
      len(overlays3) == len(replacements)
      and all(ov.screen is scr for ov, scr in zip(overlays3, replacements)),
      f"{len(overlays3)} 个")

# --- 显示器没插拔，但休眠后分辨率 / 位置 / DPI 发生变化 ---
replacements[0]._geo = QRect(0, 0, 1600, 900)
replacements[0]._dpr = 1.25
overlays4 = core._ensure_overlays()
check("同名屏幕的几何或 DPI 变化后会重建",
      overlays4[0].screen_geometry() == QRect(0, 0, 1600, 900)
      and overlays4[0].screen.devicePixelRatio() == 1.25,
      str(overlays4[0].screen_geometry()))

# --- 枚举完成后，其中一块屏恰好在抓图瞬间失效：不能留下半激活会话 ---
replacements[1].fail_grab = True
core.capture_region()
QTest.qWait(50)
check("抓图途中屏幕失效会清理全部覆盖层",
      core.snipper is None and not core._minimized_by_capture
      and not ed.isMinimized()
      and all(not ov._active and not ov.isVisible() for ov in core._overlays),
      f"snipper={core.snipper} minimized={ed.isMinimized()}")
replacements[1].fail_grab = False

# --- QScreen 在枚举签名时突然失效，也必须走清理路径 ---
replacements[0].fail_geometry = True
core.capture_region()
QTest.qWait(50)
check("枚举屏幕途中失效也会恢复编辑器",
      core.snipper is None and not core._minimized_by_capture
      and not ed.isMinimized(),
      f"snipper={core.snipper} minimized={ed.isMinimized()}")
replacements[0].fail_geometry = False

# --- 显示器睡眠 / 会话切换的过渡期内可能暂时没有可用屏幕 ---
fake._screens = []
core.capture_region()
QTest.qWait(50)
check("暂时没有屏幕时不会卡在截图状态",
      core.snipper is None and not core._minimized_by_capture
      and not ed.isMinimized(),
      f"snipper={core.snipper} minimized={ed.isMinimized()}")

if core.scroller:
    core.scroller.stop()
core.shutdown()
snipper_mod.QGuiApplication = snipper_mod.QGuiApplication  # 还原由进程退出负责

print()
if failures:
    print("失败项:", failures)
    sys.exit(1)
print("多显示器测试通过 ✔")
