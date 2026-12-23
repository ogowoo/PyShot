# -*- coding: utf-8 -*-
"""标注图形对象：矩形 / 椭圆 / 直线 / 箭头 / 画笔 / 文字 / 序号 / 高亮 / 马赛克。

所有图形使用图像像素坐标（与底图一致），由画布负责缩放。
"""
import copy
import math

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (QColor, QFont, QPainter, QPainterPath, QPen, QPixmap,
                           QTransform)


class Shape:
    """所有标注图形的基类。"""

    def __init__(self, color: QColor, width: int):
        self.color = QColor(color)
        self.width = max(1, int(width))
        # 旋转角度（度，顺时针）。绘制/命中/手柄都绕**外接矩形中心**旋转；
        # 图形自身的坐标仍按"未旋转"存，这样 move_by / apply_rect 都不用改。
        self.rotation = 0.0

    # --- 子类需实现 ---
    def draw(self, painter: QPainter, canvas):
        raise NotImplementedError

    def bounding_rect(self) -> QRectF:
        raise NotImplementedError

    def move_by(self, dx: float, dy: float):
        raise NotImplementedError

    def contains(self, pos: QPointF, tol: float = 6.0) -> bool:
        return self.bounding_rect().adjusted(-tol, -tol, tol, tol).contains(pos)

    # --- 旋转 ---
    def center(self) -> QPointF:
        return self.bounding_rect().center()

    def rotate_by(self, degrees: float):
        self.rotation = (self.rotation + float(degrees)) % 360.0

    def world_to_local(self, pos: QPointF) -> QPointF:
        """世界坐标 → 图形自身坐标（把点反向转回未旋转的位置）。"""
        if not self.rotation:
            return QPointF(pos)
        c = self.center()
        rad = math.radians(-self.rotation)
        dx, dy = pos.x() - c.x(), pos.y() - c.y()
        return QPointF(c.x() + dx * math.cos(rad) - dy * math.sin(rad),
                       c.y() + dx * math.sin(rad) + dy * math.cos(rad))

    def rotated_corners(self) -> list:
        """外接矩形四角旋转后的世界坐标（左上、右上、右下、左下）。"""
        r = self.bounding_rect()
        pts = [r.topLeft(), r.topRight(), r.bottomRight(), r.bottomLeft()]
        if not self.rotation:
            return [QPointF(p) for p in pts]
        c = r.center()
        rad = math.radians(self.rotation)
        out = []
        for p in pts:
            dx, dy = p.x() - c.x(), p.y() - c.y()
            out.append(QPointF(c.x() + dx * math.cos(rad) - dy * math.sin(rad),
                               c.y() + dx * math.sin(rad) + dy * math.cos(rad)))
        return out

    def rotated_handles(self) -> list:
        """8 个缩放手柄（旋转后）+ 1 个旋转手柄；线段类（2 个端点）只返回 2 个端点。"""
        local = self.handles()
        if not local:
            return []
        if not self.rotation:
            pts = list(local)
        else:
            c = self.bounding_rect().center()
            rad = math.radians(self.rotation)
            pts = []
            for p in local:
                dx, dy = p.x() - c.x(), p.y() - c.y()
                pts.append(QPointF(
                    c.x() + dx * math.cos(rad) - dy * math.sin(rad),
                    c.y() + dx * math.sin(rad) + dy * math.cos(rad)))
        if len(pts) < 8:
            return pts
        r = self.bounding_rect()
        top_mid = QPointF((pts[0].x() + pts[2].x()) / 2.0,
                          (pts[0].y() + pts[2].y()) / 2.0)
        # 旋转手柄放在"上边中点再往外一点"的方向上
        rad = math.radians(self.rotation - 90.0)
        dist = max(18.0, r.height() * 0.12)
        pts.append(QPointF(top_mid.x() + dist * math.cos(rad),
                           top_mid.y() + dist * math.sin(rad)))
        return pts

    def apply_rotation_and_resize(self, index: int, pos: QPointF,
                                  keep_aspect: bool = False):
        """拖某个手柄：0~7 缩放、8 旋转（由画布调用）。

        未旋转时行为和以前完全一致（对角固定）。旋转之后，角手柄改为
        **以中心等比缩放**（避免坐标系斜着时"越拖越歪"）；边中手柄在图形
        自身坐标里缩放。
        """
        if index == 8:                              # 旋转手柄
            c = self.center()
            angle = math.degrees(math.atan2(pos.y() - c.y(), pos.x() - c.x()))
            self.rotate_by(angle - (self.rotation - 90.0))
            return
        if self.rotation and index in (0, 2, 4, 6):  # 旋转后角手柄：绕中心等比
            r = self.bounding_rect()
            c = r.center()
            d0 = math.hypot(r.width(), r.height()) / 2.0
            d1 = math.hypot(pos.x() - c.x(), pos.y() - c.y())
            if d0 > 0.5 and d1 > 0.5:
                k = d1 / d0
                self.apply_rect(QRectF(c.x() - r.width() * k / 2.0,
                                       c.y() - r.height() * k / 2.0,
                                       max(4.0, r.width() * k),
                                       max(4.0, r.height() * k)))
            return
        self.resize_by_handle(index, self.world_to_local(pos), keep_aspect)

    # --- 通用 ---
    def pen(self) -> QPen:
        pen = QPen(self.color, self.width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        pen.setCosmetic(False)
        return pen

    def clone(self):
        return copy.deepcopy(self)

    def transform(self, t: QTransform):
        """按仿射变换搬运几何（画布翻转/旋转/改尺寸时用）。

        默认实现用外接矩形：对矩形/椭圆/高亮/马赛克/序号都正确；
        线段、画笔、文字各自覆盖（否则会被"外接框化"变形）。
        """
        self.apply_rect(t.mapRect(self.bounding_rect()))

    def translate(self, dx: float, dy: float):
        """整体平移（裁剪时使用）。默认按 move_by 处理。"""
        self.move_by(dx, dy)

    # ---------- 缩放手柄 ----------
    # 顺序：0左上 1上中 2右上 3右中 4右下 5下中 6左下 7左中
    def handles(self) -> list:
        """可拖拽的缩放句柄（默认按外接矩形给 8 个；返回空列表表示不可缩放）。"""
        r = self.bounding_rect()
        if r.isNull() or r.width() < 1 or r.height() < 1:
            return []
        x0, y0, x1, y1 = r.left(), r.top(), r.right(), r.bottom()
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        return [QPointF(x0, y0), QPointF(cx, y0), QPointF(x1, y0),
                QPointF(x1, cy), QPointF(x1, y1), QPointF(cx, y1),
                QPointF(x0, y1), QPointF(x0, cy)]

    def resize_by_handle(self, index: int, pos: QPointF,
                         keep_aspect: bool = False):
        """把第 index 个句柄拖到 pos。keep_aspect=True 时角手柄保持原宽高比。"""
        r = self.bounding_rect()
        x0, y0, x1, y1 = r.left(), r.top(), r.right(), r.bottom()
        if index in (0, 1, 2):
            y0 = pos.y()
        elif index in (4, 5, 6):
            y1 = pos.y()
        if index in (0, 6, 7):
            x0 = pos.x()
        elif index in (2, 3, 4):
            x1 = pos.x()
        if keep_aspect and index in (0, 2, 4, 6) and r.height() > 0.5:
            aspect = r.width() / r.height()
            w, h = abs(x1 - x0), abs(y1 - y0)
            if w / max(1e-6, h) > aspect:
                h = w / aspect
            else:
                w = h * aspect
            if index == 0:
                x0, y0 = x1 - w, y1 - h
            elif index == 2:
                x1, y0 = x0 + w, y1 - h
            elif index == 4:
                x1, y1 = x0 + w, y0 + h
            else:
                x0, y1 = x1 - w, y0 + h
        new = QRectF(QPointF(min(x0, x1), min(y0, y1)),
                     QPointF(max(x0, x1), max(y0, y1)))
        self.apply_rect(new)

    def apply_rect(self, rect: QRectF):
        """把图形拉伸到新的外接矩形（子类按自身语义实现）。"""
        self.move_by(rect.topLeft().x() - self.bounding_rect().left(),
                     rect.topLeft().y() - self.bounding_rect().top())


class RectShape(Shape):
    def __init__(self, color, width, rect: QRectF, fill=False):
        super().__init__(color, width)
        self.rect = QRectF(rect).normalized()
        self.fill = fill

    def apply_rect(self, rect: QRectF):
        self.rect = QRectF(rect).normalized()

    def draw(self, painter, canvas):
        painter.setPen(self.pen())
        if self.fill:
            c = QColor(self.color)
            c.setAlpha(60)
            painter.setBrush(c)
        else:
            painter.setBrush(Qt.NoBrush)
        painter.drawRect(self.rect)

    def bounding_rect(self):
        return self.rect

    def move_by(self, dx, dy):
        self.rect.translate(dx, dy)

    def contains(self, pos: QPointF, tol: float = 6.0) -> bool:
        outer = self.rect.adjusted(-tol, -tol, tol, tol)
        if not outer.contains(pos):
            return False
        if self.fill:
            return True
        pad = tol + self.width * 0.6
        inner = self.rect.adjusted(pad, pad, -pad, -pad)
        return not (inner.isValid() and inner.contains(pos))


class EllipseShape(RectShape):
    def draw(self, painter, canvas):
        painter.setPen(self.pen())
        if self.fill:
            c = QColor(self.color)
            c.setAlpha(60)
            painter.setBrush(c)
        else:
            painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(self.rect)


class LineShape(Shape):
    def __init__(self, color, width, p1: QPointF, p2: QPointF):
        super().__init__(color, width)
        self.p1 = QPointF(p1)
        self.p2 = QPointF(p2)

    def handles(self):
        return [QPointF(self.p1), QPointF(self.p2)]

    def resize_by_handle(self, index: int, pos: QPointF,
                         keep_aspect: bool = False):
        anchor = self.p2 if index == 0 else self.p1
        target = QPointF(pos)
        if keep_aspect:
            d = target - anchor
            ang = round(math.atan2(d.y(), d.x()) / (math.pi / 4))
            length = math.hypot(d.x(), d.y())
            target = anchor + QPointF(
                length * math.cos(ang * math.pi / 4),
                length * math.sin(ang * math.pi / 4))
        if index == 0:
            self.p1 = target
        else:
            self.p2 = target

    def contains(self, pos: QPointF, tol: float = 6.0) -> bool:
        # 按点到线段的实际距离命中，避免斜线外接矩形空白处误选中
        vx, vy = self.p2.x() - self.p1.x(), self.p2.y() - self.p1.y()
        wx, wy = pos.x() - self.p1.x(), pos.y() - self.p1.y()
        seg_len2 = vx * vx + vy * vy
        t = 0.0 if seg_len2 < 1e-6 else max(0.0, min(1.0, (wx * vx + wy * vy) / seg_len2))
        px, py = self.p1.x() + t * vx, self.p1.y() + t * vy
        return math.hypot(pos.x() - px, pos.y() - py) <= tol + self.width * 0.6

    def apply_rect(self, rect: QRectF):
        # 直线按外接矩形拉伸两个端点（保持方向）
        old = self.bounding_rect()
        if old.width() < 0.5 and old.height() < 0.5:
            return
        sx = rect.width() / old.width() if old.width() > 0.5 else 1.0
        sy = rect.height() / old.height() if old.height() > 0.5 else 1.0
        self.p1 = QPointF(rect.left() + (self.p1.x() - old.left()) * sx,
                          rect.top() + (self.p1.y() - old.top()) * sy)
        self.p2 = QPointF(rect.left() + (self.p2.x() - old.left()) * sx,
                          rect.top() + (self.p2.y() - old.top()) * sy)

    def draw(self, painter, canvas):
        painter.setPen(self.pen())
        painter.drawLine(self.p1, self.p2)

    def bounding_rect(self):
        return QRectF(self.p1, self.p2).normalized()

    def move_by(self, dx, dy):
        self.p1 += QPointF(dx, dy)
        self.p2 += QPointF(dx, dy)

    def transform(self, t: QTransform):
        """直线/箭头：两个端点各自变换（否则 90° 旋转会被外接框压扁）。"""
        self.p1 = t.map(self.p1)
        self.p2 = t.map(self.p2)


class ArrowShape(LineShape):
    """带箭头头部的直线。"""

    def draw(self, painter, canvas):
        painter.setPen(self.pen())
        painter.drawLine(self.p1, self.p2)
        angle = math.atan2(self.p2.y() - self.p1.y(), self.p2.x() - self.p1.x())
        head = 8 + self.width * 3.0
        spread = math.radians(25)
        for sign in (1, -1):
            a = angle + math.pi + sign * spread
            tip = QPointF(self.p2.x() + head * math.cos(a),
                          self.p2.y() + head * math.sin(a))
            painter.drawLine(self.p2, tip)


class PenShape(Shape):
    """自由画笔轨迹。"""

    def __init__(self, color, width, points=None):
        super().__init__(color, width)
        self.points = [QPointF(p) for p in (points or [])]

    def add_point(self, p: QPointF):
        self.points.append(QPointF(p))

    def draw(self, painter, canvas):
        if len(self.points) < 2:
            if self.points:
                painter.setPen(self.pen())
                painter.drawPoint(self.points[0])
            return
        path = QPainterPath(self.points[0])
        for p in self.points[1:]:
            path.lineTo(p)
        painter.setPen(self.pen())
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(path)

    def bounding_rect(self):
        if not self.points:
            return QRectF()
        xs = [p.x() for p in self.points]
        ys = [p.y() for p in self.points]
        return QRectF(min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)

    def apply_rect(self, rect: QRectF):
        old = self.bounding_rect()
        if old.width() < 1 or old.height() < 1 or not self.points:
            return
        sx = rect.width() / old.width()
        sy = rect.height() / old.height()
        self.points = [QPointF(rect.left() + (p.x() - old.left()) * sx,
                               rect.top() + (p.y() - old.top()) * sy)
                       for p in self.points]

    def move_by(self, dx, dy):
        d = QPointF(dx, dy)
        self.points = [p + d for p in self.points]

    def transform(self, t: QTransform):
        """画笔：每个点都跟着变换，形状不会被"外接框化"。"""
        self.points = [t.map(p) for p in self.points]


class TextShape(Shape):
    def __init__(self, color, width, pos: QPointF, text: str, font_size: int,
                 family: str = "", box_width: float = 0.0):
        super().__init__(color, width)
        self.pos = QPointF(pos)
        self.text = text
        self.font_size = max(8, int(font_size))
        self.family = family or ""      # 空 = 用默认字体（微软雅黑）
        self.bold = True
        self.box_width = max(0.0, float(box_width or 0.0))   # >0 时按该宽度自动换行重排

    def font(self) -> QFont:
        f = QFont(self.family or "Microsoft YaHei")
        f.setPixelSize(self.font_size)
        f.setBold(self.bold)
        return f

    def draw(self, painter, canvas):
        painter.setFont(self.font())
        metrics = painter.fontMetrics()
        if self.box_width > 0:
            flags = Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop
            r = QRectF(self.pos.x(), self.pos.y() - metrics.ascent(),
                       self.box_width, 100000.0)
            painter.setPen(QPen(QColor(255, 255, 255, 200)))
            for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                painter.drawText(r.translated(ox, oy), flags, self.text)
            painter.setPen(QPen(self.color))
            painter.drawText(r, flags, self.text)
            return
        # 无固定宽度：逐行绘制
        for i, line in enumerate(self.text.split("\n")):
            y = self.pos.y() + i * metrics.lineSpacing()
            painter.setPen(QPen(QColor(255, 255, 255, 200)))
            for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                painter.drawText(QPointF(self.pos.x() + ox, y + oy), line)
            painter.setPen(QPen(self.color))
            painter.drawText(QPointF(self.pos.x(), y), line)

    def bounding_rect(self):
        metrics = _metrics(self.font())
        if self.box_width > 0:
            from PySide6.QtCore import QRect
            br = metrics.boundingRect(
                QRect(0, 0, max(12, int(round(self.box_width))), 100000),
                Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop, self.text)
            w = max(self.box_width, float(br.width()))
            h = max(float(metrics.lineSpacing()), float(br.height()))
            return QRectF(self.pos.x() - 2, self.pos.y() - metrics.ascent() - 2,
                          w + 6, h + 6)
        lines = self.text.split("\n")
        w = max((metrics.horizontalAdvance(s) for s in lines), default=0)
        h = metrics.lineSpacing() * len(lines)
        return QRectF(self.pos.x() - 2, self.pos.y() - metrics.ascent() - 2,
                      w + 6, h + 6)

    def resize_by_handle(self, index: int, pos: QPointF,
                         keep_aspect: bool = False):
        """左右边及四角默认拉动文本框宽度并自动换行重排；按住 Shift 拖角手柄可等比缩放字号，上下中手柄调整字号。"""
        r = self.bounding_rect()
        if index in (3, 7) or (index in (0, 2, 4, 6) and not keep_aspect):
            if index in (2, 3, 4):
                self.box_width = max(24.0, pos.x() - r.left() - 4.0)
            else:
                new_w = max(24.0, r.right() - pos.x() - 4.0)
                self.pos.setX(r.right() - new_w - 4.0)
                self.box_width = new_w
            return
        super().resize_by_handle(index, pos, True if index in (0, 2, 4, 6) else keep_aspect)

    def apply_rect(self, rect: QRectF):
        """缩放文字：按高度比例改字号（8~400），有换行框宽时等比缩放框宽。"""
        old = self.bounding_rect()
        if old.height() < 2:
            return
        ratio = rect.height() / old.height()
        self.font_size = int(min(400, max(8, round(self.font_size * ratio))))
        if self.box_width > 0 and old.width() > 2:
            self.box_width = max(24.0, self.box_width * (rect.width() / old.width()))
        metrics = _metrics(self.font())
        self.pos = QPointF(rect.left() + 2,
                           rect.top() + 2 + metrics.ascent())

    def move_by(self, dx, dy):
        self.pos += QPointF(dx, dy)

    def transform(self, t: QTransform):
        """文字：只搬位置、不改字号（翻转/旋转画布后文字要保持原来的大小）。"""
        self.pos = t.map(self.pos)


def _metrics(font: QFont):
    from PySide6.QtGui import QFontMetrics
    return QFontMetrics(font)


class StepShape(Shape):
    """序号步骤：圆形底 + 数字，做操作指引的核心工具。

    直径（diameter）独立可调，数字大小自动跟随直径，保证任何尺寸下都居中好看。
    """

    def __init__(self, color, width, center: QPointF, number: int,
                 font_size: int = 20, diameter: float | None = None):
        super().__init__(color, width)
        self.center = QPointF(center)
        self.number = int(number)
        self.font_size = max(8, int(font_size))
        # 未指定直径时按字号推算（兼容旧调用）
        self.diameter = float(diameter) if diameter else max(24.0, self.font_size * 1.8)

    @property
    def radius(self):
        return self.diameter / 2.0

    def digit_pixel_size(self) -> int:
        """数字字号：跟随直径，但不超过设定的字号上限。"""
        return max(8, int(min(self.diameter * 0.62, self.font_size * 1.8)))

    def set_diameter(self, diameter: float):
        self.diameter = max(16.0, float(diameter))

    def draw(self, painter, canvas):
        r = self.radius
        rect = QRectF(self.center.x() - r, self.center.y() - r, r * 2, r * 2)
        painter.setPen(QPen(QColor(255, 255, 255), max(2, self.width)))
        painter.setBrush(self.color)
        painter.drawEllipse(rect)
        font = QFont("Microsoft YaHei")
        font.setPixelSize(self.digit_pixel_size())
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QPen(QColor(255, 255, 255)))
        painter.drawText(rect, Qt.AlignCenter, str(self.number))

    def bounding_rect(self):
        r = self.radius
        return QRectF(self.center.x() - r, self.center.y() - r, r * 2, r * 2)

    def apply_rect(self, rect: QRectF):
        """缩放序号：改直径，圆心跟随。"""
        self.center = rect.center()
        self.set_diameter(max(rect.width(), rect.height()))

    def contains(self, pos, tol=6.0):
        return (math.hypot(pos.x() - self.center.x(),
                           pos.y() - self.center.y()) <= self.radius + tol)

    def move_by(self, dx, dy):
        self.center += QPointF(dx, dy)


class HighlightShape(Shape):
    """荧光笔高亮：支持自由笔触涂抹，同时兼容旧版矩形高亮。"""

    def __init__(self, color, width, rect: QRectF | None = None, points=None):
        super().__init__(color, width)
        self.points = [QPointF(p) for p in points] if points is not None else None
        self.rect = QRectF(rect).normalized() if rect is not None else QRectF()

    def add_point(self, p: QPointF):
        if self.points is None:
            self.points = []
        self.points.append(QPointF(p))

    def _stroke_width(self) -> float:
        return max(14.0, float(self.width) * 5.0)

    def draw(self, painter, canvas):
        c = QColor(self.color)
        c.setAlpha(95)
        if self.points is not None:
            if not self.points:
                return
            pen = QPen(c, self._stroke_width(), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            pen.setCosmetic(False)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            if len(self.points) == 1:
                painter.drawPoint(self.points[0])
                return
            path = QPainterPath(self.points[0])
            for pt in self.points[1:]:
                path.lineTo(pt)
            painter.drawPath(path)
            return
        painter.setPen(Qt.NoPen)
        painter.setBrush(c)
        painter.drawRect(self.rect)

    def bounding_rect(self):
        if self.points is not None:
            if not self.points:
                return QRectF()
            pad = self._stroke_width() / 2.0
            xs = [p.x() for p in self.points]
            ys = [p.y() for p in self.points]
            return QRectF(min(xs) - pad, min(ys) - pad,
                          max(xs) - min(xs) + pad * 2,
                          max(ys) - min(ys) + pad * 2)
        return self.rect

    def apply_rect(self, rect: QRectF):
        if self.points is None:
            self.rect = QRectF(rect).normalized()
            return
        old = self.bounding_rect()
        if old.width() < 1 or old.height() < 1 or not self.points:
            return
        sx = rect.width() / old.width()
        sy = rect.height() / old.height()
        self.points = [QPointF(rect.left() + (p.x() - old.left()) * sx,
                               rect.top() + (p.y() - old.top()) * sy)
                       for p in self.points]

    def move_by(self, dx, dy):
        if self.points is not None:
            d = QPointF(dx, dy)
            self.points = [p + d for p in self.points]
        else:
            self.rect.translate(dx, dy)

    def transform(self, t: QTransform):
        if self.points is not None:
            self.points = [t.map(p) for p in self.points]
        else:
            super().transform(t)


class MosaicShape(Shape):
    """马赛克 / 平滑模糊：绘制时将底图对应区域像素化或平滑模糊。"""

    PIXEL = 12

    def __init__(self, color, width, rect: QRectF, blur: bool = False):
        super().__init__(color, width)
        self.rect = QRectF(rect).normalized()
        self.blur = bool(blur)

    def draw(self, painter, canvas):
        direct = getattr(canvas, "_thumbnail_direct", None)
        if direct is not None:
            # 缩略图快速路径：底图已经缩小。马赛克从这张小图取像素，
            # 不再通过 canvas.base_pixmap 触发整图解码。
            img, sx, sy = direct
            mapped = QRectF(self.rect.x() * sx, self.rect.y() * sy,
                            self.rect.width() * sx, self.rect.height() * sy)
            r = mapped.toAlignedRect().intersected(img.rect())
            if r.isEmpty():
                return
            region = QPixmap.fromImage(img.copy(r))
            px = max(4, min(48, int(getattr(self, "width", 3) or 3) * 3))
            w = max(1, r.width() // px)
            h = max(1, r.height() // px)
            small = region.scaled(w, h, Qt.IgnoreAspectRatio,
                                  Qt.SmoothTransformation)
            mode = Qt.SmoothTransformation if getattr(self, "blur", False) else Qt.FastTransformation
            blocky = small.scaled(r.size(), Qt.IgnoreAspectRatio, mode)
            blocky.setDevicePixelRatio(1.0)
            painter.save()
            painter.setTransform(QTransform())  # r 已经是缩略图设备坐标
            painter.drawPixmap(QRectF(r), blocky, QRectF(blocky.rect()))
            painter.restore()
            return
        src = canvas.base_pixmap
        r = self.rect.toAlignedRect().intersected(src.rect())
        if r.isEmpty():
            return
        region = src.copy(r)
        region.setDevicePixelRatio(1.0)     # 避免源 dpr 影响贴图尺寸
        px = max(4, min(48, int(getattr(self, "width", 3) or 3) * 3))
        w = max(1, r.width() // px)
        h = max(1, r.height() // px)
        small = region.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        mode = Qt.SmoothTransformation if getattr(self, "blur", False) else Qt.FastTransformation
        blocky = small.scaled(r.size(), Qt.IgnoreAspectRatio, mode)
        blocky.setDevicePixelRatio(1.0)
        # 用显式目标/源矩形，坐标系与图形一致（图像物理像素）
        painter.drawPixmap(QRectF(r), blocky, QRectF(blocky.rect()))

    def bounding_rect(self):
        return self.rect

    def move_by(self, dx, dy):
        self.rect.translate(dx, dy)


class WatermarkShape(Shape):
    """水印（文字/图片、九宫格或平铺、旋转、透明度）。

    非破坏性：和水印相关的参数都在这里，可以随时删除/撤销，不影响底图。
    """

    def __init__(self, settings: dict, image_size, offset=None):
        super().__init__(QColor(settings.get("color", "#ffffff")),
                         int(settings.get("font_size", 28)))
        self.settings = dict(settings)
        self.image_size = QSize(int(image_size.width()),
                                int(image_size.height()))
        self.offset = QPointF(offset) if offset else QPointF(0, 0)
        self._bounds = None

    def _size(self):
        from watermark import watermark_size
        return watermark_size(self.settings, self.image_size)

    def draw(self, painter, canvas):
        from watermark import draw_watermark
        draw_watermark(painter, self.settings, self.image_size, self.offset)

    def bounding_rect(self):
        from watermark import placements
        size = self._size()
        pts = placements(self.settings, self.image_size, size)
        if not pts:
            return QRectF()
        if self.settings.get("position") == 9:      # 平铺：整幅都算
            return QRectF(0, 0, self.image_size.width(), self.image_size.height())
        pt = pts[0] + self.offset
        # 旋转后用一个足够大的外接矩形，保证点选/移动手感
        r = max(size.width(), size.height())
        return QRectF(pt.x(), pt.y(), size.width(), size.height()).adjusted(
            -(r - size.width()) / 2, -(r - size.height()) / 2,
            (r - size.width()) / 2, (r - size.height()) / 2)

    def move_by(self, dx, dy):
        self.offset += QPointF(dx, dy)
        self._bounds = None

    def transform(self, t: QTransform):
        """水印：只搬偏移位置（翻转/旋转画布不该改水印字号）。"""
        if self.offset is None:
            self.offset = QPointF(0.0, 0.0)
        self.offset = t.map(self.offset)
        self._bounds = None

    def apply_rect(self, rect: QRectF):
        """缩放水印：按高度比例调整字号或图片大小，并跟到新位置。"""
        old = self.bounding_rect()
        if old.height() < 2 or old.width() < 2:
            return
        ratio = max(0.1, min(8.0, rect.height() / old.height()))
        if self.settings.get("kind") == "image":
            self.settings["image_scale"] = max(
                0.02, min(1.0, float(self.settings.get("image_scale", 0.2)) * ratio))
        else:
            self.settings["font_size"] = int(min(
                400, max(8, round(int(self.settings.get("font_size", 28)) * ratio))))
        self._bounds = None
        new = self.bounding_rect()
        self.offset += QPointF(rect.left() - new.left(), rect.top() - new.top())


def clone_shapes(shapes):
    return copy.deepcopy(shapes)
