"""Clip grading, backed by the same integer channels as the keyframe editor."""

from math import atan2, cos, degrees, hypot, radians, sin

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QConicalGradient, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

import core
import theme
from workspace import GlassPanel, Header, ParameterSlider, button, group, label, stack


class ColorWheel(QWidget):
    """Angle controls hue rotation, distance controls saturation (halfway = 100%)."""

    def __init__(self, w):
        super().__init__()
        self.w = w
        self.hue, self.saturation = 0, 100
        self.origin = None
        self.setFixedSize(148, 148)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.CrossCursor)
        self.setAccessibleName("色相与饱和度色轮")
        self.setToolTip(
            "沿圆周调色相，向外增加饱和度。左右调色相，上下调饱和度，Esc 取消拖动。"
        )

    def sync(self, hue, saturation):
        if (hue, saturation) != (self.hue, self.saturation):
            self.hue, self.saturation = hue, saturation
            self.update()
        self.setAccessibleDescription(f"色相 {hue}°，饱和度 {saturation}%")

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            if not self.isEnabled():
                p.setOpacity(0.45)
            p.translate(self.width() / 2, self.height() / 2)
            p.scale(self.width() / 148, self.height() / 148)
            center = QPointF()
            spectrum = QConicalGradient(center, 0)
            for k in range(7):
                spectrum.setColorAt(k / 6, QColor.fromHsv((60 * k) % 360, 224, 245))
            p.setPen(Qt.NoPen)
            p.setBrush(spectrum)
            p.drawEllipse(center, 64, 64)
            fade = QRadialGradient(center, 64)
            fade.setColorAt(0, QColor(theme.LIGHT))
            fade.setColorAt(1, Qt.transparent)
            p.setBrush(fade)
            p.drawEllipse(center, 64, 64)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(20, 30, 50, 95), 1, Qt.DotLine))
            p.drawEllipse(center, 32, 32)
            for k in range(24):
                p.setPen(QPen(QColor(theme.MUTED), 1))
                p.drawLine(66, 0, 71 if k % 3 == 0 else 68, 0)
                p.rotate(15)
            if self.hasFocus():
                p.setPen(QPen(QColor(theme.FOCUS), 2))
                p.drawEllipse(center, 72, 72)
            angle = radians(self.hue)
            pos = QPointF(cos(angle), -sin(angle)) * (self.saturation * 0.32)
            p.setPen(QPen(QColor(theme.DARK), 1))
            p.drawLine(center, pos)
            for color, width in [(theme.DARK, 4), (theme.LIGHT, 2)]:
                p.setPen(QPen(QColor(color), width))
                p.drawEllipse(pos, 5, 5)

    def edit(self, hue, saturation):
        if (hue, saturation) != (self.hue, self.saturation):
            changed = self.w.apply(
                "color_wheel",
                frame=self.w.f,
                hue=hue,
                saturation=saturation,
                merge=self.origin,
            )
            if changed and self.origin is not None:
                self.last = self.w.d

    def pick(self, point):
        x, y = point.x() - self.width() / 2, self.height() / 2 - point.y()
        sat = min(200, round(hypot(x, y) * 148 / self.width() / 0.32))
        self.edit(round(degrees(atan2(y, x))) if sat else self.hue, sat)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.w.d:
            self.origin = self.w.d[self.w.i]
            self.last = None
            self.redo = self.w.redo.copy()
            self.undo = self.w.undo.copy()
            self.pick(event.position())

    def mouseMoveEvent(self, event):
        if self.origin is not None:
            self.pick(event.position())

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.origin is not None:
            self.pick(event.position())
            self.origin = self.last = self.redo = self.undo = None

    def event(self, event):
        if event.type() == QEvent.ShortcutOverride and event.key() in (
            Qt.Key_Left,
            Qt.Key_Right,
            Qt.Key_Up,
            Qt.Key_Down,
            Qt.Key_Escape,
        ):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self.origin is not None:
            self.origin = None
            if self.last is self.w.d:
                restore = [self.w.undo[-1]]
                self.w.undo = self.undo
                self.w.redo = self.redo
                self.w.history(restore, [])
            self.last = self.redo = self.undo = None
            return
        if event.key() in (Qt.Key_Left, Qt.Key_Right):
            delta = 1 if event.key() == Qt.Key_Right else -1
            self.edit(max(-180, min(180, self.hue + delta)), self.saturation)
        elif event.key() in (Qt.Key_Up, Qt.Key_Down):
            delta = 1 if event.key() == Qt.Key_Up else -1
            self.edit(self.hue, max(0, min(200, self.saturation + delta)))
        else:
            super().keyPressEvent(event)


class GradePanel(GlassPanel):
    def __init__(self, w, right):
        super().__init__("inspector")
        self.w = w
        self.setMinimumWidth(282)
        self.dock = w.dock("调色", self, Qt.RightDockWidgetArea)
        Header("调色", "color", self.dock)
        w.tabifyDockWidget(right, self.dock)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 6)
        layout.setSpacing(4)
        self.title = label("", "section")
        self.title.setMargin(7)
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        layout.addWidget(self.title)
        from tool_rail import Navigation
        from finish_ui import FinishPage, TABS

        self.indices = {}
        self.tabs = Navigation()
        self.tabs.setAccessibleName("调色与画质")
        for name in TABS:
            self.tabs.addTab(name)
        layout.addWidget(self.tabs)
        self.advanced = FinishPage(self)
        self.advanced.hide()
        layout.addWidget(self.advanced, 1)
        self.tabs.currentChanged.connect(self.switch)
        self.picture = False
        self.dock.visibilityChanged.connect(self.advanced.visibility)
        self.tabs.installEventFilter(self)

        self.scroll = QScrollArea()
        self.box, form = stack()
        form.setSpacing(6)
        self.scroll.setWidget(self.box)
        self.scroll.setWidgetResizable(True)
        layout.addWidget(self.scroll)
        w.resetColor = button(
            "reset", "重置调色并清除调色关键帧", lambda: w.apply("reset_color")
        )
        group(form, "color", "色相与饱和度", w.resetColor)
        row = QHBoxLayout()
        row.setContentsMargins(6, 0, 10, 0)
        row.setSpacing(8)
        self.keys = {}
        self.wheel = ColorWheel(w)
        row.addWidget(self.wheel, 1, Qt.AlignCenter)
        column = QVBoxLayout()
        column.setSpacing(4)
        for key in ("hue", "saturation"):
            field = w.fields[key]
            field.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            field.setFixedWidth(86)
            caption = QLabel(field.accessibleName())
            caption.setBuddy(field)
            name = QHBoxLayout()
            name.addWidget(caption, 1)
            name.addWidget(self.key_button(key))
            column.addLayout(name)
            column.addWidget(field)
            column.addSpacing(4)
        row.addLayout(column)
        form.addLayout(row)
        group(form, "props", "明暗")
        for key in ("brightness", "contrast"):
            field = w.fields[key]
            field.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            field.setFixedWidth(86)
            row = QHBoxLayout()
            row.setContentsMargins(8, 0, 10, 0)
            row.setSpacing(8)
            caption = QLabel(field.accessibleName())
            caption.setFixedWidth(42)
            caption.setBuddy(field)
            row.addWidget(caption)
            field.slider = ParameterSlider(w, field)
            row.addWidget(field.slider, 1)
            row.addWidget(self.key_button(key))
            row.addWidget(field)
            form.addLayout(row)
        form.addStretch()

    def eventFilter(self, obj, event):
        if (
            obj is self.tabs
            and event.type() == QEvent.KeyPress
            and event.key() == Qt.Key_Escape
            and self.tabs.currentIndex()
        ):
            self.advanced.reject()
            return True
        return super().eventFilter(obj, event)

    def switch(self, index):
        self.scroll.setVisible(self.picture and index == 0)
        self.advanced.switch(index)
        self.advanced.setVisible(self.picture and index > 0)

    def show_tool(self, index):
        self.dock.show()
        self.dock.raise_()
        self.tabs.setCurrentIndex(index)
        self.tabs.setFocus()

    def key_button(self, channel):
        def toggle():
            self.w.choose_channel(channel)
            self.w.toggleKey()

        control = button("key", core.CHANNELS[channel] + "关键帧", toggle)
        self.keys[channel] = control
        return control

    def reveal(self, channel):
        self.tabs.setCurrentIndex(0)
        self.dock.show()
        self.dock.raise_()
        self.scroll.ensureWidgetVisible(self.w.fields[channel], 0, 6)

    def sync(self, clip, editable):
        picture = clip and clip["kind"] not in ("audio", "sound")
        self.picture = bool(picture)
        self.scroll.setVisible(self.picture and self.tabs.currentIndex() == 0)
        self.advanced.bind(clip, editable)
        self.advanced.setVisible(self.picture and self.tabs.currentIndex() > 0)
        self.box.setEnabled(bool(picture and editable))
        if not picture:
            text = "音频片段不支持调色" if clip else "选择视频或图片以调色"
        elif len(self.w.selection()) > 1:
            text = "请单选一个画面片段"
        elif not editable:
            text = "轨道已锁定，请先解锁"
        else:
            text = self.w.cliptitle.text()
        if editable and self.tabs.currentIndex() and not self.advanced.isEnabled():
            text = "请选择视频、图片或调整图层"
        self.title.setText(text)
        self.title.setToolTip(clip["path"] if clip else "")

    def sync_frame(self):
        if (
            not self.w.playing
            and self.advanced.isVisible()
            and self.advanced.at != self.w.f
        ):
            self.advanced.change()
        fields = self.w.fields
        clip = self.w.d[self.w.i]
        inside = clip["start"] <= self.w.f < clip["start"] + clip["length"]
        for channel, control in self.keys.items():
            control.setEnabled(inside)
            marked = self.w.f in core.keyframes(clip, channel)
            if control.property("marked") != marked:
                control.setProperty("marked", marked)
                control.setIcon(theme.icon("marked" if marked else "key", theme.FOCUS))
                name = (
                    ("移除" if marked else "添加") + core.CHANNELS[channel] + "关键帧"
                )
                control.setAccessibleName(name)
                control.setToolTip(name)
        self.wheel.setEnabled(
            fields["hue"].isEnabled() and fields["saturation"].isEnabled()
        )
        self.wheel.sync(fields["hue"].value(), fields["saturation"].value())
