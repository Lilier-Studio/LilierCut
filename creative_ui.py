"""Native motion, sound and look editors, with isolated drafts."""

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QFileDialog, QFormLayout, QHBoxLayout, QLabel, QSizePolicy
from ai_ui import button, text
from basics_ui import EditDialog, number
from audition import Audition
from workspace import Choice, FocusedButton
import creative
import core


def load_templates(w):
    path = QFileDialog.getOpenFileName(
        w, "载入数据模板包", "", "Lilier 模板包 (*.lilierpack)"
    )[0]
    if not path:
        return
    try:
        rows = creative.load_pack(path)
        titles = {k: v for k, v in rows.items() if v["kind"] == "title"}
        if titles:
            w.titlePanel.import_titles(titles)
    except (OSError, ValueError, RecursionError) as exc:
        w.note(f"无法载入模板包 · {str(exc)[:105]}")
        return
    w.templates = rows
    w.filters.reload_templates()
    w.note(f"已载入 {len(rows)} 个模板 · 文字预设保存在本机，音效和滤镜仅当前会话")


def combo(options, key, name):
    box = Choice()
    box.setAccessibleName(name)
    for code, title in options.items():
        box.addItem(title, code)
    box.setCurrentIndex(box.findData(key))
    return box


def pack_row(w, form, kind, fields):
    rows = {name: v for name, v in w.templates.items() if v["kind"] == kind}
    if not rows:
        return
    pick = combo({"": "从模板包套用…", **{k: k for k in rows}}, "", "从模板包套用")
    pick.setSizeAdjustPolicy(Choice.AdjustToMinimumContentsLengthWithIcon)
    pick.setMinimumContentsLength(10)

    def apply(i):
        if i <= 0:
            return
        name = pick.itemData(i)
        for key, widget in fields.items():
            value = rows[name][key]
            if isinstance(widget, Choice):
                widget.setCurrentIndex(widget.findData(value))
            else:
                widget.setValue(value)
        pick.setCurrentIndex(0)

    pick.activated.connect(apply)
    form.addRow("模板包", pick)


def preview(width, height):
    box = QLabel()
    box.setObjectName("aiFrame")
    box.setAlignment(Qt.AlignCenter)
    box.setFixedSize(width, height)
    box.setAccessibleName("合成预览")
    return box


def show_image(box, pix):
    box.setPixmap(
        pix.scaled(
            box.size() * box.devicePixelRatioF(),
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation,
        )
    )
    pix = box.pixmap()
    pix.setDevicePixelRatio(box.devicePixelRatioF())
    box.setPixmap(pix)


class TitleFrame(QLabel):
    def __init__(self):
        super().__init__()
        self.setObjectName("aiFrame")
        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setMinimumHeight(38)
        self.setMaximumHeight(207)
        self.setWordWrap(True)
        self.setAccessibleName("文字图层预览")
        self.original = None

    def setText(self, message):
        self.original = None
        super().setText(message)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.original is not None:
            show_image(self, self.original)


class TitlePreview(QObject):
    def __init__(self, w, parent, values, scope):
        super().__init__(parent)
        self.w = w
        self.values = values
        self.scope = scope
        self.job = "titlePreview_" + scope
        self.frame = TitleFrame()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.delay = QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.timeout.connect(lambda: self.render(False))
        self.play = FocusedButton("预演入场")
        self.play.clicked.connect(lambda: self.render(True))
        self.play.setAccessibleName("预演文字入场动画，最多 120 帧")
        self.play.setToolTip("单独预演文字图层，最多 120 帧")
        self.data = None

    def stop(self, *_):
        self.delay.stop()
        self.timer.stop()
        self.w.cancel(self.job)
        self.data = None

    def changed(self, error=""):
        self.stop()
        scope = self.scope
        action = "预演出场" if scope == "exit" else "预演入场"
        self.play.setVisible(scope != "style")
        self.play.setText(action)
        self.play.setAccessibleName(action + "动画")
        self.play.setToolTip(action + "动画，超过 120 帧时抽帧预演")
        self.play.setEnabled(
            scope != "style"
            and not error
            and self.values().get(scope, "none") != "none"
        )
        if error:
            self.frame.setText(error)
        elif self.frame.isVisible():
            if not self.frame.original:
                self.frame.setText("正在预览…")
            self.delay.start(150)

    def render(self, play):
        self.stop()
        self.fps = core.canvas.rate(self.w.d)
        opts = self.values()
        try:
            tmp = core.edit(
                [], "aspect", fps=self.fps, value=core.canvas.aspect(self.w.d)
            )
            # Preview just the selected direction, independently of clip duration.
            for key in ("entrance", "exit"):
                if not play or key != self.scope:
                    opts.pop(key, None)
            duration = "outro" if self.scope == "exit" else "intro"
            total = opts.get(duration, 15) + 1 if play else 1
            count = min(120, total)
            if (
                self.scope == "layout"
                and opts.get("layout", {}).get("loop", "none") != "none"
            ):
                count = total = min(120, self.fps * 2)
            self.interval = max(1, round(1000 * total / (self.fps * count)))
            if play:
                opts[duration] = count - 1
            doc = core.edit(
                tmp, "layer", kind="title", start=0, track=0, length=count, **opts
            )
            start = 0
            args = core.command(doc, "-", 270, start, count, loop_frames=True)
            self.w.job(
                self.job,
                args,
                self.ready,
                lambda _: self.frame.setText("预演失败，请检查文字和字体"),
            )
        except (ValueError, OSError):
            self.frame.setText("检查内容、字号或颜色")

    def ready(self, data):
        self.width_px, self.height_px = core.canvas.dimensions(self.w.d, 270)
        self.chunk = self.width_px * self.height_px * 3
        if not data or len(data) % self.chunk:
            self.frame.setText("未取得完整预演画面")
            return
        self.data = data
        self.pos = 0
        self.timer.start(self.interval)
        self.tick()

    def tick(self):
        if self.data is None:
            return
        raw = self.data[self.pos : self.pos + self.chunk]
        img = QImage(
            raw, self.width_px, self.height_px, self.width_px * 3, QImage.Format_RGB888
        )
        # Remove empty top/bottom margins for a readable single-line sample.
        if len(self.data) == self.chunk and self.scope != "layout":
            short = min(self.width_px, self.height_px)
            height = min(
                self.height_px,
                max(
                    short // 3,
                    round(
                        short
                        * self.values()["size"]
                        / 720
                        * len(self.values()["text"].split("\n"))
                    ),
                ),
            )
            img = img.copy(0, (self.height_px - height) // 2, self.width_px, height)
        self.frame.original = QPixmap.fromImage(img)
        show_image(self.frame, self.frame.original)
        self.pos += self.chunk
        if self.pos >= len(self.data):
            self.timer.stop()
            if self.scope == "layout" and len(self.data) > self.chunk:
                self.pos = 0
                self.timer.start(self.interval)
                return
            if len(self.data) > self.chunk:
                self.delay.start(250)
            self.data = None


class LookDialog(EditDialog):
    def __init__(self, w):
        super().__init__(w, "滤镜模板")
        self.setFixedWidth(512)
        c = self.doc[self.index]
        self.at = min(c["start"] + c["length"] - 1, max(c["start"], w.f))
        current = c.get("look", dict(id="teal", strength=75))
        self.image = preview(480, 270)
        self.form.addWidget(self.image)
        form = QFormLayout()
        self.form.addLayout(form)
        self.look = combo(creative.catalog()["look"], current["id"], "滤镜模板")
        self.strength = number("滤镜强度", 0, 100, current["strength"], " %")
        pack_row(w, form, "look", dict(id=self.look, strength=self.strength))
        form.addRow("风格", self.look)
        form.addRow("强度", self.strength)
        row = QHBoxLayout()
        self.compare = button("按住对比", lambda: None)
        self.compare.pressed.connect(lambda: self.render(True))
        self.compare.released.connect(lambda: self.render(False))
        row.addWidget(self.compare)
        row.addStretch()
        self.remove = button("移除滤镜", lambda: self.commit("look", value=None))
        self.remove.setEnabled("look" in c)
        row.addWidget(self.remove)
        self.form.addLayout(row)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(lambda: self.render(False))
        self.footer()
        self.look.currentIndexChanged.connect(self.changed)
        self.strength.valueChanged.connect(self.changed)
        self.changed()

    def value(self):
        return dict(id=self.look.currentData(), strength=self.strength.value())

    def changed(self, *_):
        self.w.cancel("lookPreview")
        self.applyBtn.setEnabled(False)
        self.timer.start(120)

    def render(self, original):
        self.timer.stop()
        self.w.cancel("lookPreview")
        self.applyBtn.setEnabled(False)
        self.status.setText("正在合成…")
        try:
            doc = core.edit(
                self.doc, "look", self.index, value=None if original else self.value()
            )
            cmd = core.command(doc, "-", 270, self.at, 1)

            def ready(data):
                pix = QPixmap()
                if not pix.loadFromData(data):
                    self.fail()
                    return
                show_image(self.image, pix)
                self.status.setText(
                    ("未套用模板" if original else "合成预览")
                    + f"   ·   第 {self.at} 帧   ·   保留已有调色和效果"
                )
                self.applyBtn.setEnabled(not original and doc != self.doc)

            self.w.job("lookPreview", cmd, ready, self.fail)
        except (ValueError, OSError):
            self.fail()

    def fail(self, *_):
        self.image.setText("暂无预览")
        self.status.setText("无法合成，请检查素材和外部插件授权。")

    def submit(self):
        self.commit("look", value=self.value())

    def done(self, result):
        self.timer.stop()
        self.w.cancel("lookPreview")
        super().done(result)


class SoundDialog(EditDialog):
    def __init__(self, w, edit=False):
        super().__init__(w, "编辑音效" if edit else "添加音效")
        self.setFixedWidth(408)
        self.editing = edit
        c = w.d[w.i] if edit else {}
        self.at = c["start"] if edit else w.f
        self.fps = core.canvas.rate(w.d)
        self.form.addWidget(
            text(f"第 {self.at} 帧    ·    {self.fps} fps    ·    本地合成", "section")
        )
        self.sound = combo(creative.SOUNDS, c.get("sound", "chime"), "音色")
        self.pitch = number("音高", -24, 24, c.get("pitch", 0), " 半音")
        self.length = number("音效时长", 1, 1200, c.get("length", self.fps), " 帧")
        self.length.setEnabled(not edit)
        form = QFormLayout()
        self.form.addLayout(form)
        pack_row(w, form, "sound", dict(sound=self.sound, pitch=self.pitch))
        form.addRow("音色", self.sound)
        form.addRow("音高", self.pitch)
        form.addRow("时长", self.length)
        self.listen = button("试听音效", self.play)
        self.form.addWidget(self.listen)
        self.player = Audition(w, self)
        self.player.changed.connect(self.notice)
        self.footer()
        self.applyBtn.setText("应用" if edit else "添加")
        self.sound.currentIndexChanged.connect(self.changed)
        self.pitch.valueChanged.connect(self.changed)
        self.length.valueChanged.connect(self.changed)
        self.changed()

    def notice(self, msg):
        self.listen.setText("停止试听" if self.player.active else "试听音效")
        self.status.setText(msg or self.hint)

    def changed(self, *_):
        self.player.stop()
        try:
            self.prepare()
        except (ValueError, OSError, IndexError):
            self.status.setText("无法生成音效，请检查轨道与时长")
            self.applyBtn.setEnabled(False)
            self.listen.setEnabled(False)

    def prepare(self):
        params = dict(sound=self.sound.currentData(), pitch=self.pitch.value())
        n = self.length.value()
        if self.editing:
            self.params = params
            self.track = self.doc[self.index]["track"]
            self.draft = core.edit(self.doc, "layer_style", self.index, **params)
        else:
            self.track = next(
                (
                    i
                    for i in range(min(core.track_count(self.doc) + 1, 64))
                    if i not in self.w.line.locked
                    and all(
                        c["track"] != i
                        or self.at >= c["start"] + c["length"]
                        or self.at + n <= c["start"]
                        for c in self.doc
                    )
                ),
                None,
            )
            if self.track is None:
                self.status.setText("没有空闲轨道，请缩短时长或解锁轨道")
                self.applyBtn.setEnabled(False)
                self.listen.setEnabled(False)
                return
            self.params = dict(
                kind="sound", start=self.at, length=n, track=self.track, **params
            )
            self.draft = core.edit(self.doc, "layer", **self.params)
        self.hint = f"T{self.track + 1}   ·   {n / self.fps:.2f} 秒   ·   " + (
            "已静音或未独奏"
            if not core.native.audible(self.doc, self.track)
            else "试听单独音效，最长 10 秒"
        )
        self.applyBtn.setEnabled(self.draft != self.doc)
        self.listen.setEnabled(True)
        self.notice("")

    def play(self):
        if self.player.active:
            self.player.stop()
            return
        target = self.draft[self.index if self.editing else -1]
        solo = core.Project([dict(target, start=0, track=0)])
        solo.fps = self.fps
        self.player.play(solo, 0, min(target["length"], 10 * self.fps))

    def submit(self):
        if self.editing:
            self.commit("layer_style", **self.params)
        elif self.doc is self.w.d and self.w.apply("layer", **self.params):
            self.accept()
            self.w.line.setFocus()
        else:
            self.status.setText("工程或可用轨道已变化，请重新打开")

    def done(self, result):
        self.player.stop()
        super().done(result)


def show(w, kind):
    if w.view.origin or w.line.drag:
        return
    if w.playing:
        w.seek(w.f)
    dlg = LookDialog(w) if kind == "look" else SoundDialog(w, kind == "edit")
    dlg.open()
    return dlg
