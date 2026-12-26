"""Qt editors for a local-space polygon and a Bezier speed profile."""

from copy import deepcopy

from PySide6.QtCore import QPointF, QRectF, Qt, Signal, QSignalBlocker
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QKeySequence
from shortcuts import DEFAULTS
from PySide6.QtWidgets import QWidget, QHBoxLayout, QVBoxLayout, QPushButton
from workspace import Choice, Number, label
import theme
import retime


class Plot(QWidget):
    changed = Signal()

    def __init__(self, points, curve, keys):
        super().__init__()
        self.keys = keys
        self.curve = curve
        self.points = deepcopy(points)
        self.active = 1
        self.drag = self.image = None
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(
            "源进度与速度曲线" if curve else "遮罩路径，片段局部坐标"
        )
        self.setFixedHeight(206 if curve else 270)
        self.setMinimumWidth(210 if curve else 480)
        self.setMouseTracking(True)
        self.setAccessibleDescription(
            "方向键微调，Shift 加速，Esc 取消拖动"
            + "".join(
                f"，{keys[k]} {name}"
                for k, name in (("insert_node", "插入"), ("remove_node", "删除"))
                if keys[k]
            )
        )

    def area(self):
        if self.curve:
            return QRectF(self.rect().adjusted(49, 12, -14, -26))
        box = QRectF(self.rect().adjusted(10, 10, -10, -10))
        if self.image:
            size = self.image.size().scaled(box.size().toSize(), Qt.KeepAspectRatio)
            box.setSize(size)
            box.moveCenter(QRectF(self.rect()).center())
        return box

    def pos(self, x, y):
        r = self.area()
        return QPointF(
            r.left() + r.width() * x / 1000,
            r.top() + r.height() * ((400 - y) / 375 if self.curve else y / 1000),
        )

    def handles(self):
        for i, p in enumerate(self.points):
            yield i, 1, self.pos(*p[:2])
        if self.curve:
            for i, p in enumerate(self.points):
                for k, j in ((2, i - 1), (3, i + 1)):
                    if 0 <= j < len(self.points) and self.active in (i, j):
                        yield i, k, self.pos((2 * p[0] + self.points[j][0]) / 3, p[k])

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(theme.FIELD))
        r = self.area()
        if self.curve:
            p.setFont(theme.font(12))
            for value in (25, 100, 200, 300, 400):
                y = self.pos(0, value).y()
                p.setPen(QColor(theme.MUTED))
                p.drawText(
                    QRectF(0, y - 10, 43, 20),
                    Qt.AlignRight | Qt.AlignVCenter,
                    f"{value}%",
                )
                p.setPen(QColor(theme.GRID))
                p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            for t in range(0, 1001, 250):
                x = self.pos(t, 0).x()
                p.setPen(QColor(theme.GRID))
                p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
                p.setPen(QColor(theme.MUTED))
                p.drawText(
                    QRectF(min(x - 22, self.width() - 46), r.bottom() + 3, 44, 20),
                    Qt.AlignCenter,
                    f"{t // 10}%",
                )
        elif self.image:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(r.toRect(), self.image)
        else:
            p.setPen(QColor(theme.EDGE_COLOR))
            p.drawRect(r)
        line = QPainterPath(self.pos(*self.points[0][:2]))
        for a, b in zip(self.points, self.points[1:]):
            if self.curve:
                line.cubicTo(
                    self.pos((a[0] * 2 + b[0]) / 3, a[3]),
                    self.pos((a[0] + b[0] * 2) / 3, b[2]),
                    self.pos(*b[:2]),
                )
            else:
                line.lineTo(self.pos(*b))
        if not self.curve:
            line.closeSubpath()
            color = QColor(theme.SKY)
            color.setAlpha(35)
            p.fillPath(line, color)
        for color, width in ((theme.DARK, 4), (theme.SKY, 2)):
            p.setPen(QPen(QColor(color), width))
            p.drawPath(line)
        for i, k, q in reversed(list(self.handles())):
            if k != 1:
                p.setPen(QPen(QColor(theme.MIST), 1, Qt.DashLine))
                p.drawLine(q, self.pos(*self.points[i][:2]))
            p.setPen(QPen(QColor(theme.DARK), 2))
            p.setBrush(
                QColor(
                    theme.HEAD
                    if self.active == i and k == 1
                    else theme.SKY
                    if k == 1
                    else theme.MIST
                )
            )
            size = 6 if k == 1 else 4
            if k == 1:
                p.drawEllipse(q, size, size)
            else:
                p.drawRect(QRectF(q.x() - size, q.y() - size, 2 * size, 2 * size))
        if self.hasFocus():
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(theme.SKY), 2))
            p.drawRect(self.rect().adjusted(1, 1, -1, -1))

    def hit(self, pos):
        return next(
            ((i, k) for i, k, q in self.handles() if (q - pos).manhattanLength() <= 13),
            None,
        )

    def coords(self, pos):
        r = self.area()
        x = min(1, max(0, (pos.x() - r.left()) / r.width()))
        y = min(1, max(0, (pos.y() - r.top()) / r.height()))
        return round(x * 1000), round(400 - y * 375 if self.curve else y * 1000)

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        hit = self.hit(e.position())
        if hit:
            self.active, k = hit
            self.drag = deepcopy(self.points), k
            self.changed.emit()
        elif self.area().contains(e.position()):
            self.insert(*self.coords(e.position()))

    def mouseMoveEvent(self, e):
        if not self.drag:
            self.setCursor(
                Qt.OpenHandCursor if self.hit(e.position()) else Qt.CrossCursor
            )
            return
        self.setCursor(Qt.ClosedHandCursor)
        self.move_node(*self.coords(e.position()), self.drag[1])

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.drag:
            self.move_node(*self.coords(e.position()), self.drag[1])
            self.drag = None

    def move_node(self, x, y, k=1):
        i = self.active
        point = self.points[i]
        if self.curve and k == 1:
            x = (
                max(self.points[i - 1][0] + 1, min(self.points[i + 1][0] - 1, x))
                if 0 < i < len(self.points) - 1
                else point[0]
            )
            for j in (2, 3):
                point[j] = max(25, min(400, point[j] + y - point[1]))
        if k == 1:
            point[0] = max(0, min(1000, x))
        point[k] = max(25, min(400, y)) if self.curve else max(0, min(1000, y))
        self.changed.emit()

    def insert(self, x=None, y=None):
        if len(self.points) >= (12 if self.curve else 64):
            return
        i = self.active
        if self.curve:
            if x is None:
                i = min(i, len(self.points) - 2)
                a, b = self.points[i : i + 2]
                x = (a[0] + b[0]) // 2
                y = round(retime.velocity(a, b, 0.5))
            if any(p[0] == x for p in self.points):
                return
            i = sum(p[0] < x for p in self.points) - 1
            node = [x, y, y, y]
        else:
            a, b = self.points[i], self.points[(i + 1) % len(self.points)]
            node = [x, y] if x is not None else [(u + v) // 2 for u, v in zip(a, b)]
        self.points.insert(i + 1, node)
        self.active = i + 1
        self.changed.emit()

    def remove(self):
        if self.curve and self.active in (0, len(self.points) - 1):
            return
        if len(self.points) > (2 if self.curve else 3):
            self.points.pop(self.active)
            self.active = min(self.active, len(self.points) - 1)
            self.changed.emit()

    def cancel(self):
        if not self.drag:
            return False
        self.points = self.drag[0]
        self.drag = None
        self.changed.emit()
        return True

    def focusOutEvent(self, e):
        self.cancel()
        super().focusOutEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape and self.cancel():
            return
        key = QKeySequence(e.keyCombination()).toString()
        if key and key == self.keys["remove_node"]:
            return self.remove()
        if key and key == self.keys["insert_node"]:
            return self.insert()
        steps = {
            Qt.Key_Up: (0, -1),
            Qt.Key_Down: (0, 1),
            Qt.Key_Left: (-1, 0),
            Qt.Key_Right: (1, 0),
        }
        if e.key() in steps:
            dx, dy = steps[e.key()]
            scale = 10 if e.modifiers() & Qt.ShiftModifier else 1
            x, y = self.points[self.active][:2]
            self.move_node(x + dx * scale, y + dy * scale * (-1 if self.curve else 1))
            return
        super().keyPressEvent(e)


class PointEditor(QWidget):
    changed = Signal()

    def __init__(self, points, curve=False, *, keys=DEFAULTS):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.plot = Plot(points, curve, keys)
        layout.addWidget(self.plot)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.selector = Choice()
        self.selector.setAccessibleName("当前节点")
        self.selector.setMinimumWidth(95)
        row.addWidget(self.selector)
        self.add = QPushButton("插入点")
        self.drop = QPushButton("删除点")
        self.add.setToolTip(("插入点    " + keys["insert_node"]).rstrip())
        self.drop.setToolTip(("删除点    " + keys["remove_node"]).rstrip())
        self.add.clicked.connect(lambda: self.plot.insert())
        self.drop.clicked.connect(self.plot.remove)
        for b in (self.add, self.drop):
            b.setAutoDefault(False)
            row.addWidget(b)
        row.addStretch()
        self.fields = []
        if curve:
            self.selector.setMinimumWidth(70)
        for j, name in enumerate(
            ("源进度", "速度", "入柄", "出柄") if curve else ("X", "Y")
        ):
            box = Number()
            box.setAccessibleName(name)
            box.setRange(25, 400) if curve and j else box.setRange(0, 1000)
            box.set_unit("%" if curve and j else "‰")
            box.setMinimumWidth(84)
            box.setKeyboardTracking(False)
            if curve:
                row = QHBoxLayout()
                layout.addLayout(row)
            elif j:
                row.addSpacing(6)
            row.addWidget(label(name, "muted"))
            row.addWidget(box, 1)
            self.fields.append(box)
            box.valueChanged.connect(lambda value, k=j: self.update_value(k, value))
        self.selector.currentIndexChanged.connect(self.select)
        self.plot.changed.connect(self.sync)
        self.sync()

    def select(self, index):
        if index >= 0:
            self.plot.active = index
            self.sync()

    def update_value(self, k, value):
        p = self.plot
        x, y = p.points[p.active][:2]
        p.move_node(value if k == 0 else x, value if k else y, k or 1)

    def sync(self):
        p = self.plot
        i, n = p.active, len(p.points)
        with QSignalBlocker(self.selector):
            if self.selector.count() != n:
                self.selector.clear()
                self.selector.addItems([f"节点 {j + 1}" for j in range(n)])
            self.selector.setCurrentIndex(i)
        self.add.setEnabled(
            n < (12 if p.curve else 64)
            and (
                not p.curve
                or p.points[min(n - 1, i + 1)][0] - p.points[min(n - 2, i)][0] > 1
            )
        )
        self.drop.setEnabled(0 < i < n - 1 if p.curve else n > 3)
        for j, box in enumerate(self.fields):
            with QSignalBlocker(box):
                box.setEnabled(
                    not p.curve
                    or not (
                        (j == 0 and i in (0, n - 1))
                        or (j == 2 and not i)
                        or (j == 3 and i == n - 1)
                    )
                )
                box.setValue(p.points[i][j])
        p.update()
        self.changed.emit()
