"""Per-interval easing. Time and value handles share the same percentage scale."""

from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QColor, QPainter, QPen, QPainterPath
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QWidget,
    QVBoxLayout,
    QLabel,
)
from core import keyframes, offset, interval_curve, channels, CURVES
from timeline import tc
import theme


class Graph(QWidget):
    def __init__(self, mode, controls):
        super().__init__()
        self.mode = mode
        self.controls = controls
        self.handle = None
        self.setMinimumSize(300, 174)
        self.setAccessibleName("插值曲线 · 可通过下方数值框调节控制点")
        self.setMouseTracking(True)

    def area(self):
        return QRectF(self.rect()).adjusted(16, 12, -16, -12)

    def point(self, x, y):
        r = self.area()
        return QPointF(r.left() + x * r.width(), r.bottom() - y * r.height())

    def handles(self):
        return [
            self.point(
                self.controls[i + 2].value() / 100, self.controls[i].value() / 100
            )
            for i in range(2)
        ]

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.RULER))
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(theme.GRID), 1))
        p.drawRect(self.area())
        for i in range(1, 4):
            p.drawLine(self.point(i / 4, 0), self.point(i / 4, 1))
            p.drawLine(self.point(0, i / 4), self.point(1, i / 4))
        start, end = self.point(0, 0), self.point(1, 1)
        path = QPainterPath(start)
        mode = self.mode.currentData()
        if mode == "custom":
            a, b = self.handles()
            p.setPen(QPen(QColor(theme.MIST), 1))
            p.drawLine(start, a)
            p.drawLine(b, end)
            p.setBrush(QColor(theme.HEAD))
            for h in [a, b]:
                p.drawEllipse(h, 5, 5)
            path.cubicTo(a, b, end)
        elif mode == "smooth":
            path.cubicTo(self.point(1 / 3, 0), self.point(2 / 3, 1), end)
        else:
            if mode == "hold":
                path.lineTo(self.point(1, 0))
            path.lineTo(end)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(theme.SKY), 2))
        p.drawPath(path)

    def hit(self, pt):
        if self.mode.currentData() == "custom":
            return next(
                (
                    i
                    for i, h in enumerate(self.handles())
                    if (pt - h).manhattanLength() <= 14
                ),
                None,
            )

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.handle = self.hit(e.position())

    def mouseMoveEvent(self, e):
        if self.handle is not None:
            r = self.area()
            self.controls[self.handle + 2].setValue(
                round(100 * (e.position().x() - r.left()) / r.width())
            )
            self.controls[self.handle].setValue(
                round(100 * (r.bottom() - e.position().y()) / r.height())
            )
        else:
            self.setCursor(
                Qt.SizeAllCursor
                if self.hit(e.position()) is not None
                else Qt.ArrowCursor
            )

    def mouseReleaseEvent(self, e):
        self.handle = None


def edit_interval(w):
    from workspace import Choice, Number

    c = w.d[w.i]
    channel = w.keyChannel
    frame = w.f
    times = keyframes(c, channel)
    if frame not in times[:-1]:
        return
    if w.playing:
        w.seek(frame)
    current = interval_curve(c, channel, offset(c) + frame - c["start"])
    dlg = QDialog(w)
    dlg.setWindowTitle(channels(c)[channel] + " · 分段插值")
    col = QVBoxLayout(dlg)
    col.setContentsMargins(16, 16, 16, 16)
    col.addWidget(
        QLabel(tc(frame, w.d) + "   至   " + tc(times[times.index(frame) + 1], w.d))
    )
    mode = Choice()
    mode.setAccessibleName("分段插值方式")
    for k, name in CURVES.items():
        mode.addItem(name, k)
    mode.addItem("自定义三次贝塞尔", "custom")
    mode.setCurrentIndex(
        mode.findData(current if isinstance(current, str) else "custom")
    )
    controls = [Number() for _ in range(4)]
    graph = Graph(mode, controls)
    col.addWidget(graph)
    col.addWidget(mode)
    form = QGridLayout()
    form.setHorizontalSpacing(8)
    form.setVerticalSpacing(4)
    form.addWidget(QLabel("控制点"), 0, 0)
    form.addWidget(QLabel("时间"), 0, 1)
    form.addWidget(QLabel("进度"), 0, 2)
    values = current[:] if isinstance(current, list) else [0, 100]
    if len(values) == 2:
        values.extend([33, 67])
    for i, text in enumerate(["起点手柄", "终点手柄"]):
        form.addWidget(QLabel(text), i + 1, 0)
        for index, colnum, role in [(i + 2, 1, "时间"), (i, 2, "进度")]:
            field = controls[index]
            field.setAccessibleName(text + role)
            field.setToolTip(text + role + " · 0 … 100%")
            field.setRange(0, 100)
            field.set_unit("%")
            field.setAlignment(Qt.AlignRight)
            field.setFixedHeight(24)
            field.setValue(values[index])
            field.valueChanged.connect(graph.update)
            form.addWidget(field, i + 1, colnum)
    col.addLayout(form)

    def change():
        for field in controls:
            field.setEnabled(mode.currentData() == "custom")
        graph.update()

    change()
    mode.currentIndexChanged.connect(change)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Ok).setObjectName("confirm")
    buttons.button(QDialogButtonBox.Ok).setText("应用到此段")
    buttons.button(QDialogButtonBox.Cancel).setText("取消")
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    col.addWidget(buttons)
    if dlg.exec():
        values = [field.value() for field in controls]
        if isinstance(current, list) and len(current) == 2 and values[2:] == [33, 67]:
            # Preserve the exact thirds of existing 0.3 curves.
            values = values[:2]
        w.apply(
            "interval",
            channel=channel,
            frame=frame,
            mode=values if mode.currentData() == "custom" else mode.currentData(),
        )
    dlg.deleteLater()
