"""Edit an authorized native effect on a copy of the selected clip or cut."""

from PySide6.QtCore import QEvent, QPoint, QRect, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QColorDialog,
    QDialog,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QSlider,
    QVBoxLayout,
)

import aex_host
import core
import transitions as tx
from ai_ui import button, text
from timeline import tc
from workspace import Check, Choice, Number, label


class ParameterValue(QDoubleSpinBox):
    def event(self, event):
        # A newly opened dialog can receive a key before Qt moves focus out
        # of the timeline. Keep the first step and any typed input here.
        if event.type() == QEvent.ShortcutOverride:
            event.accept()
            return True
        return super().event(event)


class ColorFrame(QLabel):
    sampled = Signal(QColor)
    hoverColor = Signal(str)

    def __init__(self):
        super().__init__("正在试算…")
        self.setObjectName("aiFrame")
        self.setFixedSize(480, 270)
        self.setAlignment(Qt.AlignCenter)
        self.setAccessibleName("原生插件合成预览")
        self.source = None

    def display(self, frame, picking):
        pix = QPixmap.fromImage(frame).scaled(
            self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
        self.setPixmap(pix)
        if picking:
            self.source = frame
            self.area = QRect(
                (self.width() - pix.width()) // 2,
                (self.height() - pix.height()) // 2,
                pix.width(),
                pix.height(),
            )
            self.setCursor(Qt.CrossCursor)
            self.setMouseTracking(True)
            self.setFocusPolicy(Qt.StrongFocus)
            self.setFocus()
            self.point = self.area.center()
            self.inspect(self.point)

    def clearPicker(self):
        self.source = None
        self.unsetCursor()
        self.setMouseTracking(False)
        self.setFocusPolicy(Qt.NoFocus)
        self.update()

    def inspect(self, point, take=False):
        if self.source is None or not self.area.contains(point):
            return
        self.point = point
        p = point - self.area.topLeft()
        x = int((p.x() + 0.5) * self.source.width() / self.area.width())
        y = int((p.y() + 0.5) * self.source.height() / self.area.height())
        color = self.source.pixelColor(x, y)
        self.update()
        self.hoverColor.emit(
            color.name().upper() if color.alpha() else "透明区域，请重新取色"
        )
        if take and color.alpha():
            self.sampled.emit(color)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.source is not None:
            painter = QPainter(self)
            for radius, color in ((6, Qt.black), (5, Qt.white)):
                painter.setPen(color)
                painter.drawEllipse(self.point, radius, radius)
            painter.end()

    def mouseMoveEvent(self, event):
        self.inspect(event.position().toPoint())

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.inspect(event.position().toPoint(), True)

    def keyPressEvent(self, event):
        steps = {
            Qt.Key_Left: (-1, 0),
            Qt.Key_Right: (1, 0),
            Qt.Key_Up: (0, -1),
            Qt.Key_Down: (0, 1),
        }
        if self.source is not None and event.key() in steps:
            self.inspect(self.point + QPoint(*steps[event.key()]))
        elif self.source is not None and event.key() in (
            Qt.Key_Return,
            Qt.Key_Enter,
            Qt.Key_Space,
        ):
            self.inspect(self.point, True)
        else:
            super().keyPressEvent(event)


def swatch(widget, value):
    color = QColor.fromRgb(int(value))
    pix = QPixmap(14, 14)
    pix.fill(color)
    widget.setIcon(QIcon(pix))
    widget.setText(color.name().upper())


def color_key(plugin):
    required = {
        "1": ("Color Keep", 4),
        "2": ("Threshold", 10),
        "22": ("Number of Colors", 1),
        "23": ("Enable Replace", 4),
        "24": ("Use Color 1", 4),
        "25": ("Use Replace Color 1", 4),
        "26": ("Color 1", 5),
        "27": ("Replace Color 1", 5),
    }
    return all(
        k in plugin.controls
        and (plugin.controls[k].name, plugin.controls[k].kind) == spec
        for k, spec in required.items()
    )


def edit_current(w):
    ids = sorted(w.selection(), key=lambda i: w.d[i]["start"])
    if len(ids) in (1, 2):
        c = w.d[ids[0]]
        fx = (c if len(ids) == 1 else c.get(tx.OUT, {})).get("aex")
        if fx:
            plugin = aex_host.active(fx)
            if plugin:
                AexDialog(w, plugin).open()
                return
            from PySide6.QtWidgets import QMessageBox

            prompt = QMessageBox(w)
            prompt.setWindowTitle("AEX 未授权")
            prompt.setText(f"请重新试算相同文件，或移除效果。\nSHA-256  {fx['sha256']}")
            search = prompt.addButton("插件检查…", QMessageBox.AcceptRole)
            remove = prompt.addButton("移除效果", QMessageBox.DestructiveRole)
            prompt.addButton(QMessageBox.Cancel)
            prompt.setDefaultButton(search)
            prompt.exec()
            if prompt.clickedButton() is remove:
                if len(ids) == 1:
                    w.apply("aex", value=None)
                else:
                    w.apply("transition", kind="remove")
            if prompt.clickedButton() is not search:
                return
            from plugin_ui import PluginCheck

            PluginCheck(w, digest=fx["sha256"]).open()
            return
    w.pluginCheck.trigger()


class AexDialog(QDialog):
    def __init__(self, w, plugin):
        super().__init__(w)
        self.w, self.doc, self.plugin = w, w.d, plugin
        self.ids = sorted(w.selection(), key=lambda i: w.d[i]["start"])
        self.cut = plugin.transition
        self.op = "transition" if self.cut else "aex"
        self.clip = w.d[self.ids[0]]
        self.old = self.clip.get(tx.OUT, {}) if self.cut else self.clip
        current = self.old.get("aex", {})
        self.params = (
            dict(current["params"]) if current.get("sha256") == plugin.digest else {}
        )
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setObjectName("aiEditor")
        name = plugin.path.stem
        self.setWindowTitle("AEX 原生转场" if self.cut else "AEX 原生效果")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        header = QHBoxLayout()
        title = label(name, "section")
        title.setTextFormat(Qt.PlainText)
        title.setToolTip(str(plugin.path))
        title.setMaximumWidth(310)
        header.addWidget(title, 1)
        header.addWidget(
            label(f"T{self.clip['track'] + 1}   ·   CPU   ·   8 位", "data")
        )
        layout.addLayout(header)
        self.picking = None
        self.image = ColorFrame()
        self.image.sampled.connect(self.sample)
        self.image.hoverColor.connect(
            lambda s: self.status.setText(
                f"插件输入   {s}   ·   点击取色或方向键移动，回车确定，Esc 取消"
            )
        )
        layout.addWidget(self.image)
        row = QHBoxLayout()
        self.scrub = QSlider(Qt.Horizontal)
        self.scrub.setAccessibleName("预览帧")
        self.time = label("", "data")
        row.addWidget(self.scrub, 1)
        row.addWidget(self.time)
        layout.addLayout(row)
        self.frames = Number()
        if self.cut:
            self.frames.setRange(3, 120)
            self.frames.setValue(
                self.old.get(
                    "frames", min(15, 2 * min(w.d[i]["length"] for i in self.ids))
                )
            )
            self.frames.setSuffix(" 帧")
            self.frames.setAccessibleName("转场时长")
            row = QHBoxLayout()
            row.addWidget(text("时长"))
            row.addWidget(self.frames)
            row.addWidget(text("进度随转场变化 · 对齐与缓动可在转场面板调整"), 1)
            layout.addLayout(row)
        row = QHBoxLayout()
        self.choice = Choice()
        self.choice.setAccessibleName("插件参数")
        self.choice.setMaximumWidth(270)
        self.olm = color_key(plugin)
        self.keep = (
            "1" in plugin.controls
            and plugin.controls["1"].name == "Enabled Color Num"
            and "2" in plugin.controls
            and plugin.controls["2"].kind == 5
            and plugin.controls["2"].name == "Color"
        )
        self.separate = None
        if self.olm:
            self.keyBar(layout, not current)
        if self.olm or self.keep:
            self.layerOption(layout, not current)
        for key, p in plugin.controls.items():
            if not (self.cut and key == "1"):
                name = "容差   Threshold" if self.olm and key == "2" else p.name
                self.choice.addItem(f"{key}   {name}", key)
        if self.olm or self.keep:
            self.choice.setCurrentIndex(self.choice.findData("2"))
        self.value = ParameterValue()
        self.value.setAccessibleName("参数值")
        self.value.setKeyboardTracking(False)
        self.value.setMinimumWidth(115)
        self.popup = Choice()
        self.popup.setAccessibleName("参数选项")
        self.popup.setMaximumWidth(170)
        self.toggle = Check("开启")
        self.color = button("", self.pick)
        self.color.setAccessibleName("选择颜色")
        self.dropper = button("取色", lambda: self.startPick(self.choice.currentData()))
        self.dropper.setToolTip("从当前片段进入插件前的画面取色")
        self.reset = button("重置", self.restore)
        self.reset.setToolTip("恢复当前参数的插件默认值")
        row.addWidget(self.choice, 1)
        for widget in (
            self.value,
            self.popup,
            self.toggle,
            self.color,
            self.dropper,
            self.reset,
        ):
            row.addWidget(widget)
        layout.addLayout(row)
        self.status = text("")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setMinimumHeight(38)
        self.status.setMaximumWidth(480)
        layout.addWidget(self.status)
        row = QHBoxLayout()
        self.remove = button(
            "移除转场" if self.cut else "移除效果", lambda: self.submit(True)
        )
        self.remove.setVisible("aex" in self.old)
        row.addWidget(self.remove)
        row.addStretch()
        row.addWidget(button("取消", self.reject))
        replace = (self.cut and self.old) or current
        self.applyBtn = button(
            ("替换" if replace else "应用") + ("转场" if self.cut else "效果"),
            lambda: self.submit(False),
            True,
        )
        row.addWidget(self.applyBtn)
        layout.addLayout(row)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.render)
        self.limit = QTimer(self)
        self.limit.setSingleShot(True)
        self.limit.timeout.connect(self.timeout)
        self.scrub.valueChanged.connect(self.schedule)
        self.frames.valueChanged.connect(self.plan)
        self.choice.currentIndexChanged.connect(self.selectParameter)
        self.value.valueChanged.connect(self.change)
        self.popup.activated.connect(lambda index: self.change(index + 1))
        self.toggle.toggled.connect(lambda on: self.change(int(on)))
        self.plan()
        self.choice.setFocus()
        if (self.olm or self.keep) and not current and self.planDoc is not None:
            self.startPick("26" if self.olm else "2")

    def selectParameter(self):
        if self.picking:
            self.plan()
        else:
            self.select()

    def keyBar(self, layout, fresh):
        row = QHBoxLayout()
        self.sourceColor = button("", lambda: self.chooseKey("26"))
        self.sourceColor.setAccessibleName("原色")
        self.targetColor = button("", lambda: self.chooseKey("27"))
        self.targetColor.setAccessibleName("替换色")
        self.targetColor.setToolTip("选择新颜色，同时开启第 1 组换色并保留选色")
        self.eyedrop = button("吸取原色", lambda: self.startPick("26"))
        self.eyedrop.setToolTip("从当前片段进入插件前的画面取色")
        self.replaceColor = Check("换色")
        for widget in (
            self.eyedrop,
            self.sourceColor,
            label("换成", "data"),
            self.targetColor,
            self.replaceColor,
        ):
            row.addWidget(widget)
        layout.addLayout(row)
        if fresh:
            self.params.update({"1": 1, "2": 0.05})
        self.replaceColor.toggled.connect(self.setReplace)

    def layerOption(self, layout, fresh):
        self.separate = Check("保留原画，选色预合成到上轨")
        self.separate.setToolTip(
            "仅适用于无转场、无 AEX 的视频或图片。声音保留在原轨。"
        )
        self.separate.setEnabled(
            fresh
            and self.clip["kind"] in ("video", "image")
            and not tx.attached(self.clip)
        )
        self.separate.toggled.connect(self.splitLayer)
        layout.addWidget(self.separate)

    def splitLayer(self, on):
        if on and self.olm:
            self.params.update({"1": 1, "24": 1, "22": max(1, self.param("22"))})
        if on and self.keep:
            self.params["1"] = max(1, self.param("1"))
        self.plan()

    def setReplace(self, on):
        self.params["25"] = int(on)
        if on:
            self.params.update(
                {"1": 1, "23": 1, "24": 1, "22": max(1, self.params.get("22", 1))}
            )
        self.plan()

    def chooseKey(self, key):
        result = QColorDialog.getColor(QColor.fromRgb(int(self.param(key))), self)
        if result.isValid():
            self.params[key] = result.rgb() & 0xFFFFFF
            if key == "27":
                self.setReplace(True)
            else:
                self.plan()

    def param(self, key):
        return self.params.get(key, self.plugin.controls[key].default)

    def startPick(self, key):
        if self.picking:
            self.plan()
            return
        if self.planDoc is None:
            return
        self.picking = key
        self.dropper.setText("取消取色")
        if self.olm:
            self.eyedrop.setText("取消取色")
        self.schedule()

    def sample(self, color):
        self.params[self.picking] = color.rgb() & 0xFFFFFF
        self.plan()

    def reject(self):
        if self.picking:
            self.plan()
        else:
            super().reject()

    def select(self):
        key = self.choice.currentData()
        p = self.plugin.controls.get(key)
        self.reset.setEnabled(bool(p))
        self.choice.setEnabled(bool(p))
        self.value.setVisible(bool(p and not p.choices and p.kind not in (4, 5)))
        self.popup.setVisible(bool(p and p.choices))
        self.toggle.setVisible(bool(p and p.kind == 4))
        self.color.setVisible(bool(p and p.kind == 5))
        self.dropper.setVisible(bool(p and p.kind == 5 and not self.cut))
        if not p:
            return
        v = self.params.get(key, p.default)
        if p.choices:
            self.popup.clear()
            self.popup.addItems(list(p.choices))
            self.popup.setCurrentIndex(int(v) - 1)
        elif p.kind == 5:
            swatch(self.color, v)
        elif p.kind == 4:
            with QSignalBlocker(self.toggle):
                self.toggle.setChecked(bool(v))
        else:
            with QSignalBlocker(self.value):
                self.value.setDecimals(0 if p.kind in (1, 7) else 4)
                self.value.setRange(p.low, p.high)
                self.value.setSingleStep(
                    1 if p.kind in (1, 7) or p.high - p.low >= 20 else 0.01
                )
                self.value.setValue(v)
                self.value.setToolTip(f"{p.name}   {p.low:g} – {p.high:g}")

    def pick(self):
        result = QColorDialog.getColor(QColor(self.color.text()), self)
        if result.isValid():
            self.change(result.rgb() & 0xFFFFFF)
            self.select()

    def change(self, v):
        self.params[self.choice.currentData()] = v
        self.plan()

    def restore(self):
        self.params.pop(self.choice.currentData(), None)
        self.select()
        self.plan()

    def options(self):
        fx = {"sha256": self.plugin.digest, "params": dict(self.params)}
        if self.cut:
            return {
                "kind": "aex",
                "aex": fx,
                "frames": self.frames.value(),
                "align": self.old.get("align", "center"),
                "inside": self.old.get("inside", True),
                "ease": self.old.get("ease", "linear"),
            }
        if self.separate and self.separate.isChecked():
            return {"value": fx, "track": self.clip["track"] + 1}
        return {"value": fx}

    def plan(self, *_):
        self.cancel()
        if self.picking:
            self.picking = None
            self.dropper.setText("取色")
            if self.olm:
                self.eyedrop.setText("吸取原色")
            self.image.clearPicker()
            self.choice.setFocus()
        self.select()
        if self.olm:
            swatch(self.sourceColor, self.param("26"))
            swatch(self.targetColor, self.param("27"))
            with QSignalBlocker(self.replaceColor):
                self.replaceColor.setChecked(
                    all(self.param(k) for k in ("1", "23", "24", "25", "22"))
                )
        if self.separate:
            if self.separate.isChecked() and not self.param("1"):
                with QSignalBlocker(self.separate):
                    self.separate.setChecked(False)
            if self.separate.isEnabled():
                self.applyBtn.setText(
                    "分层并预合成" if self.separate.isChecked() else "应用效果"
                )
        self.applyBtn.setEnabled(False)
        self.planDoc = None
        try:
            target = {"indices": self.ids} if self.cut else {"i": self.ids[0]}
            doc = core.edit(self.doc, self.op, **target, **self.options())
            if (
                self.clip["track"] in self.w.line.locked
                or self.options().get("track") in self.w.line.locked
            ):
                raise ValueError("轨道已锁定，请先解锁")
            start, end = (
                tx.span(doc[self.ids[0]])
                if self.cut
                else (self.clip["start"], self.clip["start"] + self.clip["length"])
            )
        except ValueError as exc:
            self.failed(str(exc))
            return
        self.planDoc = doc
        with QSignalBlocker(self.scrub):
            at = (
                self.scrub.value()
                if self.scrub.maximum() > 0 and self.scrub.property("ready")
                else ((start + end - 1) // 2 if self.cut else self.w.f)
            )
            self.scrub.setRange(start, end - 1)
            self.scrub.setValue(at)
            self.scrub.setProperty("ready", True)
        self.schedule()

    def schedule(self, *_):
        self.cancel()
        self.applyBtn.setEnabled(False)
        if self.picking:
            self.image.clearPicker()
            self.image.setText("正在读取插件输入…")
        if self.planDoc is not None or self.picking:
            self.time.setText(tc(self.scrub.value(), self.doc))
            self.status.setText("正在合成预览…")
            self.timer.start(150)

    def render(self):
        try:
            if self.picking:
                args = core.command(
                    self.doc, "-", 270, self.scrub.value(), 1, aex_source=self.ids[0]
                )
            else:
                args = core.command(self.planDoc, "-", 270, self.scrub.value(), 1)
        except (OSError, ValueError) as exc:
            self.failed(str(exc))
            return
        self.limit.start(30000)
        self.w.job("aexStill", args, self.show_frame, self.failed)

    def show_frame(self, data):
        self.limit.stop()
        image = QImage()
        if not image.loadFromData(data):
            self.failed("没有收到有效画面，请检查素材或插件")
            return
        self.image.display(image, self.picking)
        if self.picking:
            return
        self.applyBtn.setEnabled(self.planDoc != self.doc)
        self.status.setText(
            "上轨只保留选色 · 应用后可直接给复合片段添加下一个效果"
            if self.separate and self.separate.isChecked()
            else "ColorKeep 只保留选色 · 要替换颜色，请使用 OLMColorKey"
            if self.keep
            else "只保留选色 · 勾选保留原画可叠回背景"
            if self.olm and self.param("1") and self.separate.isEnabled()
            else "预览已更新 · 应用后可" + self.w.hint("undo", "撤销")
            if self.plugin.changed or self.params
            else "默认参数未改变测试画面，请调整参数并核对预览。"
        )

    def failed(self, message):
        self.limit.stop()
        self.image.setText("无法预览")
        self.status.setText(message[-180:] or "插件异常退出")
        self.applyBtn.setEnabled(False)

    def timeout(self):
        self.cancel()
        self.failed("插件预览超时，已停止。请调整参数或取消。")

    def submit(self, remove):
        if self.w.d is not self.doc or self.w.selection() != set(self.ids):
            self.failed("所选片段已更改，请重新打开")
            return
        args = (
            ({"kind": "remove"} if self.cut else {"value": None})
            if remove
            else self.options()
        )
        if self.w.apply(self.op, **args):
            self.accept()

    def cancel(self):
        self.timer.stop()
        self.limit.stop()
        self.w.cancel("aexStill")

    def done(self, result):
        self.cancel()
        super().done(result)
