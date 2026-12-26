"""Mouse and keyboard tools in normalized source coordinates."""

import math
import copy
from PySide6.QtCore import Qt, QPointF, QRectF, QSize
from PySide6.QtGui import QPainter, QColor, QPen, QPainterPath, QTransform
from PySide6.QtWidgets import QWidget
import theme


class Canvas(QWidget):
    def __init__(self, studio):
        super().__init__()
        self.s = studio
        self.img = None
        self.drag = None
        self.selected = -1
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(320, 180)
        self.setAccessibleName(
            "素材预览和控制点，方向键微调，Delete 移除节点，Esc 取消拖动"
        )
        self.setCursor(Qt.CrossCursor)

    def area(self):
        size = (self.img.size() if self.img else QSize(16, 9)).scaled(
            self.width() - 16, self.height() - 16, Qt.KeepAspectRatio
        )
        return QRectF(
            (self.width() - size.width()) / 2,
            (self.height() - size.height()) / 2,
            size.width(),
            size.height(),
        )

    def transform(self):
        t = QTransform()
        s = self.s
        m = s.current() if s.page() == 0 else None
        if m:
            r = self.area()
            t.translate(
                r.x() + r.width() * m.get("x", 50) / 100,
                r.y() + r.height() * m.get("y", 50) / 100,
            )
            t.rotate(m.get("angle", 0))
            t.scale(m.get("width", 100) / 100, m.get("height", 100) / 100)
            t.translate(-r.center().x(), -r.center().y())
        return t

    def pt(self, xy):
        r = self.area()
        return self.transform().map(
            QPointF(
                r.left() + r.width() * xy[0] / 1000, r.top() + r.height() * xy[1] / 1000
            )
        )

    def pos(self, e):
        r = self.area()
        pos = e.position()
        if self.s.page() == 0 and self.s.tool.currentIndex() in (0, 4, 5):
            pos = self.transform().inverted()[0].map(pos)
        q = pos - r.topLeft()
        return [
            min(1000, max(0, round(1000 * v / n)))
            for v, n in ((q.x(), r.width()), (q.y(), r.height()))
        ]

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.BASE))
        if not self.img:
            return
        p.setRenderHints(QPainter.SmoothPixmapTransform | QPainter.Antialiasing)
        r = self.area()
        p.drawImage(r, self.img)
        if self.s.result.isChecked():
            return
        if self.hasFocus():
            p.setPen(QPen(QColor(theme.SKY), 2))
            p.drawRect(r.adjusted(-2, -2, 2, 2))

        def dot(q, color=theme.SKY, square=False):
            p.setPen(QPen(QColor(theme.DARK), 1.5))
            p.setBrush(QColor(color))
            if square:
                p.drawRect(QRectF(q.x() - 4, q.y() - 4, 8, 8))
            else:
                p.drawEllipse(q, 5, 5)
            p.setBrush(Qt.NoBrush)

        def line():
            p.setPen(QPen(QColor(theme.SKY), 1.5))
            p.setBrush(Qt.NoBrush)

        s = self.s
        line()
        if s.page() == 0:
            m = s.current()
            if not m:
                return
            if m["type"] in ("pen", "free") and m.get("points"):
                pts = m["points"]
                path = QPainterPath(self.pt(pts[0]))
                for a, b in zip(pts, pts[1:] + pts[:1]):
                    path.cubicTo(self.pt(a[4:]), self.pt(b[2:]), self.pt(b))
                p.setPen(QPen(QColor(theme.DARK), 3))
                p.drawPath(path)
                line()
                p.drawPath(path)
                if m["type"] == "pen":
                    for i, a in enumerate(pts):
                        q = self.pt(a)
                        for side in (2, 4):
                            u = self.pt(a[side:])
                            if (u - q).manhattanLength() > 3:
                                line()
                                p.drawLine(q, u)
                                dot(u, theme.MIST, True)
                        dot(q, theme.HEAD if i == self.selected else theme.SKY)
            if s.tool.currentIndex() in (1, 2, 3):
                center = self.pt([500, 500])
                p.save()
                p.translate(center)
                p.rotate(m.get("angle", 0))
                dx = r.width() * m.get("width", 100) / 300
                dy = r.height() * m.get("height", 100) / 300
                line()
                if m["type"] in ("ellipse", "circle"):
                    if m["type"] == "circle":
                        dx = min(r.width(), r.height()) * m.get("width", 100) / 300
                        dy = min(r.width(), r.height()) * m.get("height", 100) / 300
                    p.drawEllipse(QRectF(-dx, -dy, 2 * dx, 2 * dy))
                else:
                    p.drawRect(QRectF(-dx, -dy, 2 * dx, 2 * dy))
                dot(QPointF(dx, dy), theme.SKY, True)
                dot(QPointF(0, -dy), theme.SKY)
                dot(QPointF(0, 0), theme.HEAD)
                p.restore()
            for stroke in m.get("strokes", []):
                p.setPen(
                    QPen(
                        QColor(theme.ERROR if stroke["erase"] else theme.SKY),
                        stroke["width"] * r.height() / 1080,
                        Qt.SolidLine,
                        Qt.RoundCap,
                    )
                )
                p.setOpacity(0.55)
                p.drawPolyline([self.pt(a) for a in stroke["points"]])
        elif s.page() == 1:
            track = s.track()
            if track:
                for j in range(len(track["origin"])):
                    qs = [
                        self.pt(s.normalized(v["points"][j]))
                        for _, v in sorted(
                            track["samples"].items(), key=lambda x: int(x[0])
                        )
                    ]
                    p.setPen(QPen(QColor(theme.HEAD), 1.5))
                    p.drawPolyline(qs)
            for j, xy in enumerate(s.points):
                q = self.pt(xy)
                for field, style in ((s.radius, Qt.SolidLine), (s.search, Qt.DashLine)):
                    d = field.value() * r.height() / 540
                    p.setPen(QPen(QColor(theme.DARK), 3))
                    p.drawRect(QRectF(q.x() - d, q.y() - d, 2 * d, 2 * d))
                    p.setPen(QPen(QColor(theme.SKY), 1.5, style))
                    p.drawRect(QRectF(q.x() - d, q.y() - d, 2 * d, 2 * d))
                dot(q, theme.HEAD if j == self.selected else theme.SKY)
        elif s.ai.currentData() == "object" and s.f == s.prompt_frame:
            if s.box:
                rect = QRectF(self.pt(s.box), self.pt(s.box[2:])).normalized()
                p.setPen(QPen(QColor(theme.DARK), 3))
                p.drawRect(rect)
                line()
                p.drawRect(rect)
            for a in s.prompts:
                dot(self.pt(a), theme.SKY if a[2] else theme.ERROR)

    def vertices(self):
        if self.s.page() == 1:
            return self.s.points
        if self.s.page() == 2:
            return self.s.prompts
        return (self.s.current() or {}).get("points", [])

    def mousePressEvent(self, e):
        s = self.s
        if (
            not s.ready
            or not self.img
            or s.result.isChecked()
            or s.task
            or not self.area().contains(e.position())
        ):
            return
        self.setFocus()
        xy = self.pos(e)
        pts = self.vertices()
        self.snapshot = copy.deepcopy((s.masks, s.points, s.box, s.prompts))
        tool = s.tool.currentIndex()
        self.selected = -1
        if s.page() == 1 or (s.page() == 0 and tool == 0):
            for j, a in enumerate(pts):
                for k in [0, 2, 4] if len(a) == 6 else [0]:
                    if (self.pt(a[k:]) - e.position()).manhattanLength() < 12:
                        self.selected = j
                        self.drag = ("node", xy, k)
                        if e.button() == Qt.RightButton:
                            self.delete_node()
                        self.update()
                        return
        if s.page() == 0:
            m = s.current()
            if not m:
                return
            if tool == 0 and m["type"] in ("pen", "free"):
                pts = m.setdefault("points", [])
                pts.append(xy * 3)
                self.selected = len(pts) - 1
                self.drag = ("new" if m["type"] == "pen" else "free", xy, 0)
            elif tool in (1, 2, 3):
                self.drag = ("transform", xy, tool)
            elif tool in (4, 5):
                m.setdefault("strokes", []).append(
                    dict(width=s.brush.value(), erase=tool == 5, points=[xy])
                )
                self.drag = ("brush", xy, 0)
            elif tool == 6:
                col = self.img.pixelColor(
                    round(xy[0] * (self.img.width() - 1) / 1000),
                    round(xy[1] * (self.img.height() - 1) / 1000),
                ).name()
                m["colors"] = list(dict.fromkeys(m.get("colors", []) + [col]))[-24:]
                s.colors.setText(" ".join(m["colors"]))
                s.changed()
                return
            else:
                return
        elif s.page() == 1:
            s.points.append(xy)
            self.selected = len(s.points) - 1
            self.drag = ("node", xy, 0)
        else:
            if not s.mark_frame():
                return
            mode = s.promptTool.currentIndex()
            if mode == 2:
                s.box = xy * 2
                self.drag = ("box", xy, 0)
            else:
                s.prompts.append([*xy, int(mode != 1)])
                self.selected = len(s.prompts) - 1
                self.drag = ("paint" if mode == 3 else "node", xy, 0)
        self.update()

    def mouseMoveEvent(self, e):
        if not self.drag:
            return
        s = self.s
        what, start, k = self.drag
        xy = self.pos(e)
        pts = self.vertices()
        m = s.current()
        if what == "node":
            a = pts[self.selected]
            if k == 0 and len(a) == 6:
                for i in range(2, 6):
                    a[i] += xy[i % 2] - a[i % 2]
            a[k : k + 2] = xy
        elif what == "new":
            a = pts[-1]
            a[2:] = [2 * a[0] - xy[0], 2 * a[1] - xy[1], *xy]
        elif what == "free" and len(pts) < 4096:
            if math.dist(xy, pts[-1][:2]) > 5:
                pts.append(xy * 3)
        elif what == "transform":
            old = self.snapshot[0][s.list.currentIndex()]
            for i, key in enumerate(
                (("x", "y"), ("width", "height"), ("angle",))[k - 1]
            ):
                lo, hi, default = s.ranges[key]
                m[key] = min(
                    hi,
                    max(
                        lo,
                        old.get(key, default)
                        + round((xy[i] - start[i]) * (0.1 if k == 1 else 0.36)),
                    ),
                )
            s.sync_values()
        elif what == "brush":
            m["strokes"][-1]["points"].append(xy)
        elif what == "box":
            s.box = [min(a, b) for a, b in zip(start, xy)] + [
                max(a, b) for a, b in zip(start, xy)
            ]
        elif what == "paint" and len(pts) < 64 and math.dist(xy, pts[-1][:2]) > 18:
            pts.append([*xy, 1])
        self.update()

    def mouseReleaseEvent(self, e):
        if self.drag:
            self.drag = None
            self.s.changed()

    def delete_node(self):
        if 0 <= self.selected < len(self.vertices()):
            self.vertices().pop(self.selected)
            self.selected = -1
            self.drag = None
            self.s.changed()

    def cancel(self):
        if self.drag:
            s = self.s
            s.masks, s.points, s.box, s.prompts = self.snapshot
            self.drag = None
            s.sync_values()
            self.update()

    def focusOutEvent(self, e):
        self.cancel()
        super().focusOutEvent(e)

    def keyPressEvent(self, e):
        if self.drag and e.key() == Qt.Key_Escape:
            self.cancel()
            return
        if not self.s.ready or self.s.task or self.s.result.isChecked():
            return super().keyPressEvent(e)
        if e.key() == Qt.Key_Insert:
            pts = self.vertices()
            if self.s.page() == 1:
                pts.append([500, 500])
            elif self.s.page() == 2:
                if not self.s.mark_frame():
                    return
                pts.append([500, 500, 1])
            elif self.s.current() and self.s.current()["type"] in ("pen", "free"):
                pts = self.s.current().setdefault("points", [])
                pts.append([500, 500] * 3)
            else:
                return
            self.selected = len(pts) - 1
            self.s.changed()
            return
        if self.s.page() == 2 and (
            self.s.ai.currentData() != "object" or self.s.f != self.s.prompt_frame
        ):
            return super().keyPressEvent(e)
        if e.key() == Qt.Key_Delete:
            self.delete_node()
            return
        direction = {
            Qt.Key_Left: (-1, 0),
            Qt.Key_Right: (1, 0),
            Qt.Key_Down: (0, 1),
            Qt.Key_Up: (0, -1),
        }.get(e.key())
        pts = self.vertices()
        if e.key() in (Qt.Key_PageUp, Qt.Key_PageDown) and pts:
            self.selected = (
                self.selected + (1 if e.key() == Qt.Key_PageDown else -1)
            ) % len(pts)
            self.update()
            return
        if direction and 0 <= self.selected < len(pts):
            a = pts[self.selected]
            for i in range(6 if len(a) == 6 else 2):
                a[i] += direction[i % 2] * (
                    10 if e.modifiers() & Qt.ShiftModifier else 1
                )
            self.s.changed()
        else:
            super().keyPressEvent(e)
