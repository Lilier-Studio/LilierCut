"""Non-destructive clip framing: source handles and the actual composited frame."""

from PySide6.QtCore import QRectF, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

import canvas
import core
import theme
from ai_ui import button
from basics_ui import number
from tool_rail import ToolPage
from timeline import tc
from workspace import Check, label


class SourceBox(QWidget):
    changed = Signal(list)

    def __init__(self):
        super().__init__()
        self.setFixedSize(244, 150)
        self.setMouseTracking(True)
        self.setAccessibleName("原片裁剪框，下方可输入四边百分比")
        self.pix = QPixmap()
        self.margins = [0] * 4
        self.drag = None
        self.message = "读取原片…"

    def image_rect(self):
        if self.pix.isNull():
            return QRectF()
        size = self.pix.size().scaled(
            self.width() - 24, self.height() - 24, Qt.KeepAspectRatio
        )
        area = QRectF(0, 0, size.width(), size.height())
        area.moveCenter(QRectF(self.rect()).center())
        return area

    def box(self):
        area = self.image_rect()
        l, t, r, b = self.margins
        return area.adjusted(
            area.width() * l / 100,
            area.height() * t / 100,
            -area.width() * r / 100,
            -area.height() * b / 100,
        )

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.BASE))
        if self.pix.isNull():
            p.setPen(QColor(theme.MUTED))
            p.drawText(self.rect(), Qt.AlignCenter, self.message)
            return
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        area = self.image_rect()
        rect = self.box()
        p.drawPixmap(area, self.pix, QRectF(self.pix.rect()))
        p.fillRect(area, QColor(0, 0, 0, 156))
        p.save()
        p.setClipRect(rect)
        p.drawPixmap(area, self.pix, QRectF(self.pix.rect()))
        p.restore()
        if self.drag:
            p.setPen(QPen(QColor(theme.LIGHT), 1, Qt.DotLine))
            for n in (1, 2):
                x = rect.left() + n * rect.width() / 3
                y = rect.top() + n * rect.height() / 3
                p.drawLine(int(x), int(rect.top()), int(x), int(rect.bottom()))
                p.drawLine(int(rect.left()), int(y), int(rect.right()), int(y))
        for color, width in ((theme.DARK, 3), (theme.SKY, 1)):
            p.setPen(QPen(QColor(color), width))
            p.drawRect(rect)
        for x in (rect.left(), rect.center().x(), rect.right()):
            for y in (rect.top(), rect.center().y(), rect.bottom()):
                if x != rect.center().x() or y != rect.center().y():
                    p.fillRect(QRectF(x - 3, y - 3, 6, 6), QColor(theme.SKY))

    def hit(self, pos):
        rect = self.box()
        if self.pix.isNull() or not rect.adjusted(-8, -8, 8, 8).contains(pos):
            return ""
        x, y = pos.x(), pos.y()
        mode = ""
        if min(abs(x - rect.left()), abs(x - rect.right())) <= min(8, rect.width() / 3):
            mode = "l" if x < rect.center().x() else "r"
        if min(abs(y - rect.top()), abs(y - rect.bottom())) <= min(
            8, rect.height() / 3
        ):
            mode += "t" if y < rect.center().y() else "b"
        return mode or ("move" if rect.contains(pos) else "")

    def mousePressEvent(self, e):
        mode = self.hit(e.position())
        if e.button() == Qt.LeftButton and mode:
            self.drag = (mode, e.position(), self.margins.copy())
            self.update()

    def mouseMoveEvent(self, e):
        if not self.drag:
            mode = self.hit(e.position())
            cursors = {
                "lt": Qt.SizeFDiagCursor,
                "rb": Qt.SizeFDiagCursor,
                "lb": Qt.SizeBDiagCursor,
                "rt": Qt.SizeBDiagCursor,
                "l": Qt.SizeHorCursor,
                "r": Qt.SizeHorCursor,
                "t": Qt.SizeVerCursor,
                "b": Qt.SizeVerCursor,
                "move": Qt.SizeAllCursor,
            }
            self.setCursor(cursors.get(mode, Qt.ArrowCursor))
            return
        mode, origin, values = self.drag
        delta = e.position() - origin
        area = self.image_rect()
        dx = round(delta.x() * 100 / area.width())
        dy = round(delta.y() * 100 / area.height())
        l, t, r, b = values
        if mode == "move":
            dx = min(r, max(-l, dx))
            dy = min(b, max(-t, dy))
            new = [l + dx, t + dy, r - dx, b - dy]
        else:
            new = [
                max(0, min(95 - r, l + dx)) if "l" in mode else l,
                max(0, min(95 - b, t + dy)) if "t" in mode else t,
                max(0, min(95 - l, r - dx)) if "r" in mode else r,
                max(0, min(95 - t, b - dy)) if "b" in mode else b,
            ]
        if new != self.margins:
            self.changed.emit(new)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.drag = None
            self.update()

    def cancel_drag(self):
        if self.drag:
            values = self.drag[2]
            self.drag = None
            self.changed.emit(values)


class FramingPage(ToolPage):
    def __init__(self, w):
        super().__init__(w, "裁剪与翻转 · 利莉尔")
        c = self.doc[self.index]
        self.frame = max(c["start"], min(w.f, c["start"] + c["length"] - 1))
        self.token = 0
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.render)
        self.source = SourceBox()
        self.result = label("正在合成…", "aiFrame")
        self.result.setFixedSize(self.source.size())
        self.result.setAlignment(Qt.AlignCenter)
        self.result.setAccessibleName("真实工程合成预览")
        panes = QVBoxLayout()
        panes.setSpacing(5)
        for title, widget in (
            ("原片 · 拖边裁剪，拖动内部平移", self.source),
            (
                f"合成 · {canvas.aspect(w.d)}  {tc(self.frame, self.doc)}",
                self.result,
            ),
        ):
            col = QVBoxLayout()
            header = label(title, "section")
            if widget is self.result:
                self.previewTitle = header
                self.readyTitle = title
            col.addWidget(header)
            col.addWidget(widget, 0, Qt.AlignHCenter)
            panes.addLayout(col)
        self.form.addLayout(panes)
        row = QHBoxLayout()
        self.fields = []
        for name in ("左", "上", "右", "下"):
            if name == "右":
                self.form.addLayout(row)
                row = QHBoxLayout()
            field = number(name + "侧裁剪百分比", 0, 95, 0, " %")
            field.setMinimumWidth(78)
            title = label(name, "data")
            title.setBuddy(field)
            row.addWidget(title)
            row.addWidget(field, 1)
            self.fields.append(field)
            field.valueChanged.connect(self.sync)
        self.form.addLayout(row)
        row = QHBoxLayout()
        self.mirror = Check("水平镜像")
        self.flip = Check("垂直翻转")
        for obj in (self.mirror, self.flip):
            row.addWidget(obj)
            obj.toggled.connect(self.sync)
        self.reset = button("重置", lambda: self.set_all(canvas.FULL_FRAME))
        self.actions.addWidget(self.reset)
        self.form.addLayout(row)
        self.footer()
        self.source.changed.connect(self.set_margins)
        self.set_all(c.get("framing", canvas.FULL_FRAME))
        source = core.source_tick(c, self.frame - c["start"]) // 100
        args = ["ffmpeg", "-nostdin", "-v", "error"]
        if c["kind"] != "image":
            args.extend(["-ss", str(source / canvas.rate(self.doc))])
        filters = "scale=848:520:force_original_aspect_ratio=decrease"
        if c["kind"] != "image":
            filters = f"fps={canvas.rate(self.doc)}," + filters
        args.extend(
            [
                "-i",
                c["path"],
                "-an",
                "-vf",
                filters,
                "-frames:v",
                "1",
                "-f",
                "image2pipe",
                "-c:v",
                "png",
                "-",
            ]
        )
        w.job("cropSource", args, self.original, lambda _: self.original(b""))

    def original(self, data):
        if not self.source.pix.loadFromData(data):
            self.source.message = "原片解码失败，请检查素材"
        self.source.update()

    def set_all(self, values):
        with QSignalBlocker(self.mirror), QSignalBlocker(self.flip):
            self.mirror.setChecked(values[4])
            self.flip.setChecked(values[5])
        self.set_margins(values[:4])

    def set_margins(self, margins):
        for field, value in zip(self.fields, margins):
            with QSignalBlocker(field):
                field.setValue(value)
        self.sync()

    def values(self):
        return [f.value() for f in self.fields] + [
            self.mirror.isChecked(),
            self.flip.isChecked(),
        ]

    def sync(self):
        self.token += 1
        self.timer.stop()
        self.applyBtn.setEnabled(False)
        self.previewTitle.setText(self.readyTitle + "   ·   更新中…")
        values = self.values()
        self.reset.setEnabled(tuple(values) != canvas.FULL_FRAME)
        try:
            canvas.validate_framing(self.doc[self.index], values)
        except ValueError as exc:
            self.previewTitle.setText(self.readyTitle)
            self.status.setText(str(exc))
            self.result.setText("请调整裁剪范围")
            return
        self.source.margins = values[:4]
        self.source.update()
        l, t, r, b = values[:4]
        self.status.setText(
            f"保留原片宽度 {100 - l - r}%、高度 {100 - t - b}% · 先裁剪再翻转，工程画幅和时长不变。"
        )
        self.timer.start(100)

    def render(self):
        token = self.token

        def ready(data):
            if token != self.token:
                return
            self.previewTitle.setText(self.readyTitle)
            pix = QPixmap()
            if not pix.loadFromData(data):
                self.result.setText("合成失败，请检查素材或裁剪范围")
                return
            self.result.setPixmap(
                pix.scaled(
                    self.result.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
                )
            )
            self.applyBtn.setEnabled(plan != self.doc)

        try:
            plan = core.edit(self.doc, "framing", self.index, value=self.values())
            self.w.job(
                "cropResult",
                core.command(plan, "-", 360, self.frame, 1),
                ready,
                lambda _: ready(b""),
            )
        except (ValueError, OSError) as exc:
            self.previewTitle.setText(self.readyTitle)
            self.result.setText("无法预览")
            self.status.setText(str(exc))

    def submit(self):
        if not self.source.drag and self.applyBtn.isEnabled():
            self.commit("framing", value=self.values())

    def reject(self):
        if self.source.drag:
            self.source.cancel_drag()
        else:
            super().reject()

    def dispose(self):
        self.token += 1
        self.timer.stop()
        self.w.cancel("cropSource")
        self.w.cancel("cropResult")
        super().dispose()


def open_framing(w):
    if w.frameAction.isEnabled() and not w.line.drag and not w.view.origin:
        return w.rail.open("裁剪")
    return None
