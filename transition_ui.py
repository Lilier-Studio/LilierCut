"""Non-destructive transition editor for one cut or a run of adjacent clips."""

from PySide6.QtCore import QEvent, QElapsedTimer, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QGridLayout,
    QHBoxLayout,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
)

import canvas
import core
import transitions as tx
from timeline import tc
from transition_gallery import TransitionGallery
from workspace import (
    button,
    Check,
    Choice,
    FocusedButton,
    GlassPanel,
    Header,
    Number,
    label,
    stack,
)


def open_transition(w):
    if w.line.drag or w.view.origin:
        w.note("请先结束拖动或按 Esc 取消")
        return
    panel = w.transitionPanel
    panel.dock.show()
    panel.dock.raise_()
    panel.sync()
    if panel.context is None:
        w.note(panel.status.text())
        return
    panel.start_preview()
    return panel


class TransitionPanel(GlassPanel):
    """Edit one draft and preview it without changing the project playhead."""

    def options(self):
        return {
            "kind": self.kind.currentData(),
            "frames": self.frames.value(),
            "align": self.align.currentData(),
            "inside": self.inside.isChecked(),
            "ease": self.ease.currentData(),
            "replace": not self.batch or self.replace.isChecked(),
        }

    def __init__(self, w, right):
        super().__init__("inspector")
        self.w = w
        self.setMinimumWidth(282)
        self.dock = w.dock("转场", self, Qt.RightDockWidgetArea)
        Header("转场", "transition", self.dock)
        w.tabifyDockWidget(right, self.dock)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(6)
        self.status = label("", "section")
        self.status.setWordWrap(True)
        heading = QHBoxLayout()
        heading.addWidget(self.status, 1)
        self.retry = FocusedButton("重试缩略图")
        self.retry.setToolTip("部分缩略图生成失败，请检查 FFmpeg 后重试")
        self.retry.hide()
        heading.addWidget(self.retry)
        layout.addLayout(heading)
        self.kind = TransitionGallery(w)
        self.kind.previewFailed.connect(self.retry.show)
        self.retry.clicked.connect(self.retry.hide)
        self.retry.clicked.connect(self.kind.retry)
        self.dock.visibilityChanged.connect(self.retry.hide)
        self.scroll = self.kind
        self.tiles = self.kind.tiles
        self.dock.visibilityChanged.connect(self.kind.visibility)
        layout.addWidget(self.kind, 1)
        self.box, form = stack()
        layout.addWidget(self.box)
        form.setSpacing(4)
        grid = QGridLayout()
        grid.setSpacing(4)
        self.align = Choice()
        self.ease = Choice()
        for box, items in ((self.align, tx.ALIGN), (self.ease, tx.EASING)):
            box.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            for value, name in items.items():
                box.addItem(name, value)
        self.frames = Number()
        self.frames.setRange(3, 120)
        self.frames.set_unit("帧")
        self.frames.setValue(15)
        self.frames.setToolTip("3–120 帧")
        self.frames.setFixedWidth(76)
        for col, (title, field) in enumerate(
            (("对齐", self.align), ("缓动", self.ease), ("时长", self.frames))
        ):
            field.setAccessibleName("转场" + title)
            caption = label(title, "muted")
            caption.setBuddy(field)
            grid.addWidget(caption, 0, col)
            grid.addWidget(field, 1, col)
        grid.setColumnStretch(0, 11)
        grid.setColumnStretch(1, 10)
        form.addLayout(grid)
        self.inside = Check("重复边界帧，保留片段内画面")
        self.inside.setChecked(True)
        form.addWidget(self.inside)
        self.replace = Check()
        form.addWidget(self.replace)
        row = QHBoxLayout()
        self.preview = FocusedButton("预演")
        self.preview.setToolTip("在节目监视器中静音循环当前切点")
        self.preview.clicked.connect(lambda: self.start_preview(loop=True))
        self.applyBtn = FocusedButton("应用转场")
        self.applyBtn.setObjectName("primary")
        self.applyBtn.clicked.connect(lambda: w.apply("transition", **self.options()))
        row.addWidget(self.preview)
        row.addWidget(self.applyBtn)
        self.parameters = FocusedButton("编辑 AEX 参数…")
        self.parameters.clicked.connect(lambda: w.aexAction.trigger())
        form.addWidget(self.parameters)
        self.remove = FocusedButton("移除转场")
        self.remove.clicked.connect(lambda: w.apply("transition", kind="remove"))
        row.insertWidget(0, self.remove)
        form.addLayout(row)
        self.context = None
        self.batch = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.render)
        self.token = 0
        self.loopTimer = QTimer(self)
        self.loopTimer.setTimerType(Qt.PreciseTimer)
        self.loopTimer.timeout.connect(self.tick)
        self.clock = QElapsedTimer()
        self.pixels = None
        self.looping = False
        self.active = False
        self.plan = None
        self.build_transport()
        self.dock.visibilityChanged.connect(self.visibility)
        for box in (self.kind, self.align, self.ease):
            box.currentIndexChanged.connect(self.changed)
        self.frames.valueChanged.connect(self.changed)
        self.replace.toggled.connect(self.changed)
        self.inside.toggled.connect(self.changed)
        self.kind.group.idClicked.connect(self.preview_selection)

    def build_transport(self):
        self.bar = QWidget()
        self.bar.setFixedHeight(36)
        row = QHBoxLayout(self.bar)
        row.setContentsMargins(8, 0, 8, 0)
        row.setSpacing(6)
        self.time = label("", "time")
        self.time.setMinimumWidth(
            self.time.fontMetrics().horizontalAdvance("00:00:00:000")
        )
        row.addWidget(self.time)
        self.cut = Choice()
        self.cut.setAccessibleName("预览切点，不改变应用范围")
        self.cut.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.cut.setMaximumWidth(190)
        self.cut.currentIndexChanged.connect(self.changed)
        row.addWidget(self.cut, 2)
        self.loop = FocusedButton("循环预演")
        self.loop.setToolTip("静音循环当前切点，不移动时间轴播放头")
        self.loop.clicked.connect(self.toggle_loop)
        row.addWidget(self.loop)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setAccessibleName("转场预览帧")
        self.slider.valueChanged.connect(self.schedule)
        row.addWidget(self.slider, 3)
        row.addWidget(button("close", "退出转场预演    Esc", self.stop_preview))
        self.w.centralWidget().layout().addWidget(self.bar)
        self.bar.hide()

    def visibility(self, visible):
        if not visible:
            self.stop_preview()

    def eventFilter(self, obj, event):
        if self.active and event.type() in (QEvent.ShortcutOverride, QEvent.KeyPress):
            if (
                obj == self.slider
                and event.type() == QEvent.ShortcutOverride
                and event.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Home, Qt.Key_End)
            ):
                event.accept()
                return True
            if (
                event.key() == Qt.Key_Escape
                and isinstance(obj, QWidget)
                and obj.window() in (self.w, self.dock)
                and not QApplication.activePopupWidget()
                and not self.w.line.drag
                and not self.w.view.origin
            ):
                if obj == self.frames and self.frames.lineEdit().isModified():
                    return False
                event.accept()
                if event.type() == QEvent.KeyPress:
                    self.stop_preview()
                return True
        return super().eventFilter(obj, event)

    def stop_preview(self):
        if not self.active:
            return
        self.active = False
        QApplication.instance().removeEventFilter(self)
        self.timer.stop()
        self.token += 1
        self.stop_loop()
        self.w.cancel("txStill")
        self.w.view.transitionImage = None
        self.w.view.update()
        self.bar.hide()
        self.w.transportBar.show()

    def preview_selection(self):
        if not self.active:
            self.start_preview()

    def changed(self):
        if self.context is None:
            return
        self.validate()
        if self.dock.isVisible() and self.isVisible():
            self.start_preview()

    def validate(self):
        try:
            self.plan = core.edit(
                self.w.d,
                "transition",
                indices=sorted(self.w.selection()),
                **self.options(),
            )
        except ValueError as exc:
            self.plan = None
            self.stop_preview()
            self.status.setText(str(exc))
            self.applyBtn.setEnabled(False)
            self.preview.setEnabled(False)
            return
        self.preview.setEnabled(not self.looping)
        changed = sum(
            a.get(tx.OUT) != b.get(tx.OUT) for a, b in zip(self.w.d, self.plan)
        )
        self.applyBtn.setEnabled(bool(changed))
        self.applyBtn.setText(f"应用 {changed} 处" if self.batch else "应用转场")
        i, j = self.pairs[self.cut.currentIndex()]
        a, b = self.plan[i], self.plan[j]
        left, end = tx.span(a)
        tail, head = tx.handles(a, b)
        detail = ""
        if self.batch and tx.OUT in self.w.d[i] and not self.replace.isChecked():
            detail = "保留原转场 · " + tx.title(a[tx.OUT])
        elif tail or head:
            detail = f"重复尾帧 {tail} 帧、首帧 {head} 帧"
        elif not self.inside.isChecked():
            detail = "可能包含已裁掉的画面"
        title = (
            self.draft_summary if changed and self.w.activeTransition else self.summary
        )
        if self.batch:
            title = f"T{a['track'] + 1}   ·   {len(self.pairs)} 个切点   ·   {tc(b['start'], self.doc)}"
        self.status.setText(title + ("\n" + detail if detail else ""))
        self.slider.setToolTip(
            f"{tc(left, self.w.d)} – {tc(end - 1, self.w.d)} · 方向键逐帧"
        )
        with QSignalBlocker(self.slider):
            self.slider.setRange(left, end - 1)
            self.slider.setValue((left + end) // 2)

    def start_preview(self, *, loop=False):
        w = self.w
        if self.context is None or not self.plan or w.line.drag or w.view.origin:
            return
        if w.playing:
            w.seek(w.f)
        self.stop_loop()
        if not self.active:
            self.active = True
            QApplication.instance().installEventFilter(self)
            w.transportBar.hide()
            self.bar.show()
        self.previewSize = canvas.dimensions(self.plan, 270)
        self.schedule()
        if loop:
            self.toggle_loop()

    def schedule(self):
        if not self.active:
            return
        self.stop_loop()
        self.token += 1
        self.w.cancel("txStill")
        self.time.setText("合成中…")
        self.timer.start(90)

    def show_frame(self, image):
        self.w.view.transitionImage = image
        self.w.view.update()
        self.time.setText(tc(self.slider.value(), self.w.d))

    def failed(self):
        self.stop_preview()
        self.status.setText("预演失败，请检查素材和 FFmpeg 后重试")
        self.applyBtn.setEnabled(False)

    def sync(self):
        ids = sorted(self.w.selection())
        if self.active and self.doc is not self.w.d:
            self.stop_preview()
        self.doc = self.w.d
        try:
            pairs = tx.cuts(self.w.d, ids)
        except ValueError as exc:
            self.stop_preview()
            self.context = self.plan = None
            self.status.setText(
                "单击转场条编辑已有转场\n按住 Ctrl 选同轨相接的 2–24 段来添加"
                if len(ids) < 2
                else str(exc)
            )
            self.box.setEnabled(False)
            self.kind.setEnabled(True)
            self.kind.set_plugin({})
            if self.kind.currentData() == "aex":
                self.kind.setCurrentIndex(0)
            self.inside.hide()
            self.replace.hide()
            self.remove.hide()
            self.parameters.hide()
            return
        self.batch = len(pairs) > 1
        existing = sum(tx.OUT in self.w.d[i] for i, _ in pairs)
        first, second = (self.w.d[i] for i in pairs[0])
        locked = first["track"] in self.w.line.locked
        self.box.setEnabled(not locked)
        self.kind.setEnabled(not locked)
        self.inside.show()
        target = f"{len(pairs)} 个切点"
        if existing and not self.batch:
            spec = first[tx.OUT]
            target = f"{tx.title(spec)} {spec['frames']} 帧"
        self.summary = f"T{first['track'] + 1}   ·   {target}   ·   {tc(second['start'], self.w.d)}"
        self.draft_summary = f"T{first['track'] + 1}   ·   {tc(second['start'], self.w.d)}   ·   修改尚未应用"
        self.replace.setVisible(self.batch and bool(existing))
        self.replace.setText(f"替换已有 {existing} 个转场")
        self.remove.setVisible(bool(existing))
        self.parameters.setVisible(not self.batch and "aex" in first.get(tx.OUT, {}))
        self.remove.setText(f"移除 {existing} 处" if self.batch else "移除转场")
        context = [
            (i, self.w.d[i]["path"], self.w.d[i]["start"], self.w.d[i].get(tx.OUT))
            for i in ids
        ]
        if context == self.context and not locked:
            if not self.active:
                self.validate()
            return
        self.stop_preview()
        self.plan = None
        browse = self.context is None and not existing and not locked
        self.context = None
        self.pairs = pairs
        self.cut.clear()
        for k, (i, j) in enumerate(pairs, 1):
            present = " · 已有" if tx.OUT in self.doc[i] else ""
            self.cut.addItem(
                f"切点 {k}   {tc(self.doc[j]['start'], self.doc)}{present}"
            )
        self.cut.setCurrentIndex(
            next((k for k, (i, _) in enumerate(pairs) if tx.OUT not in self.doc[i]), 0)
        )
        self.cut.setVisible(self.batch)
        old = first.get(tx.OUT, {})
        self.kind.set_plugin({} if self.batch else old)
        if not browse or self.kind.currentData() == "aex":
            kind = old.get("kind")
            self.kind.setCurrentIndex(
                0 if self.batch and kind == "aex" else max(0, self.kind.findData(kind))
            )
        for key in ("align", "ease"):
            field = getattr(self, key)
            field.setCurrentIndex(max(0, field.findData(old.get(key))))
        self.frames.setValue(
            old.get("frames", min(15, 2 * min(first["length"], second["length"])))
        )
        self.inside.setChecked(self.batch or old.get("inside", True))
        self.replace.setChecked(False)
        if locked:
            self.status.setText(self.summary + "\n轨道已锁定，请先解锁")
            return
        self.context = context
        self.validate()

    def stop_loop(self):
        if not self.looping:
            return
        self.looping = False
        self.loopTimer.stop()
        self.pixels = None
        self.token += 1
        self.w.cancel("txLoop")
        self.loop.setText("循环预演")
        self.preview.setEnabled(True)

    def toggle_loop(self):
        if self.looping:
            pending = self.pixels is None
            self.stop_loop()
            if pending:
                self.schedule()
            return
        if not self.active or not self.plan:
            return
        self.timer.stop()
        self.token += 1
        token = self.token
        self.w.cancel("txStill")
        self.last_frame = None
        self.looping = True
        self.loop.setText("停止预演")
        self.preview.setEnabled(False)
        self.time.setText("合成中…")
        self.count = self.slider.maximum() - self.slider.minimum() + 1

        def ready(data):
            if token != self.token:
                return
            w, h = self.previewSize
            if len(data) != w * h * 3 * self.count:
                self.stop_loop()
                self.failed()
                return
            self.pixels = memoryview(data)
            self.clock.start()
            self.tick()
            self.loopTimer.start(16)
            self.applyBtn.setEnabled(self.plan != self.doc)

        try:
            args = core.command(
                self.plan, "-", 270, self.slider.minimum(), self.count, loop_frames=True
            )
            self.w.job("txLoop", args, ready, lambda _: ready(b""))
        except (ValueError, OSError):
            ready(b"")

    def tick(self):
        if self.pixels is None:
            return
        # Hold both ends briefly so short transitions don't flash on every repeat.
        relative = min(
            self.count - 1,
            max(
                0,
                (self.clock.elapsed() * core.canvas.rate(self.doc) // 1000)
                % (self.count + 18)
                - 9,
            ),
        )
        frame = self.slider.minimum() + relative
        if frame == self.slider.value() and self.last_frame == frame:
            return
        w, h = self.previewSize
        stride = w * h * 3
        block = self.pixels[relative * stride : (relative + 1) * stride]
        image = QImage(block, w, h, w * 3, QImage.Format_RGB888)
        with QSignalBlocker(self.slider):
            self.slider.setValue(frame)
        self.last_frame = frame
        self.show_frame(image.copy())

    def render(self):
        token = self.token

        def show(data):
            if token != self.token:
                return
            image = QImage.fromData(data)
            if image.isNull():
                self.failed()
            else:
                self.show_frame(image)
                self.applyBtn.setEnabled(self.plan != self.doc)

        try:
            self.w.job(
                "txStill",
                core.command(self.plan, "-", 270, self.slider.value(), 1),
                show,
                lambda _: show(b""),
            )
        except (ValueError, OSError):
            show(b"")
