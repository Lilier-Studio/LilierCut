"""Non-destructive audio settings and loudness matching across selected clips."""

from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QLineEdit,
    QGridLayout,
    QHBoxLayout,
    QSlider,
)

import audio_fx as fx
import core
from tool_rail import ToolPage
import speech_tools
from ai_ui import button, text
from rail_files import FileStep
from audition import Audition
from basics_ui import number
from speech_ui import Model
from workspace import Choice, label


class AudioPage(ToolPage):
    def __init__(self, w):
        super().__init__(w, "音频处理")
        self.ids = sorted(w.selection())
        self.values = [fx.settings(self.doc[i]) for i in self.ids]
        self.first = self.ids.index(w.i)
        self.mix = Audition(w, self)
        self.fields = {}
        self.pending = None
        head = QHBoxLayout()
        self.form.addLayout(head)
        head.addWidget(
            label(
                f"已选 {len(self.ids)} 段   ·   T{self.doc[w.i]['track'] + 1}",
                "section",
            )
        )
        head.addStretch()
        self.reset = button("重置处理", self.clear)
        head.addWidget(self.reset)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(3)
        self.form.addLayout(grid)
        for j, (key, name, unit) in enumerate(
            [
                ("tone", "人声美化", ""),
                ("voice", "变声", ""),
                ("profile", "降噪类型", ""),
                ("noise", "降噪强度", " dB"),
                ("balance", "声像平衡", ""),
                ("pitch", "移调", " 半音"),
                ("trim", "响度补偿", " dB"),
            ]
        ):
            if key in ("tone", "voice", "profile"):
                field = Choice()
                field.setAccessibleName(name)
                for k, v in {"tone": fx.TONE, "voice": fx.VOICE, "profile": fx.NOISE}[
                    key
                ].items():
                    field.addItem(v, k)
                field.currentIndexChanged.connect(lambda _, k=key: self.change(k))
            else:
                if key == "trim":
                    field = QDoubleSpinBox()
                    field.setAccessibleName(name)
                    field.setRange(-36, 36)
                    field.setDecimals(1)
                    field.setSingleStep(0.1)
                    field.setKeyboardTracking(False)
                    field.setAlignment(Qt.AlignRight)
                    field.setFixedHeight(24)
                    field.setSuffix(unit)
                else:
                    field = number(name, *fx.LIMITS[key], 0, unit)
                field.valueChanged.connect(lambda _, k=key: self.change(k))
            self.fields[key] = field
            grid.addWidget(text(name), j, 0)
            grid.addWidget(field, j, 1)
            grid.setColumnStretch(1, 1)
        self.fields["balance"].setToolTip("−100 仅左声道，0 居中，100 仅右声道")
        self.fields["noise"].setToolTip("频谱降噪，0 关闭。建议从 8 dB 开始。")
        grid.addWidget(text("目标响度"), 7, 0)
        self.target = number("目标响度", -30, -10, -16, " LUFS")
        grid.addWidget(self.target, 7, 1)
        self.scan = button("统一所选片段响度", self.measure)
        self.form.addWidget(self.scan)
        self.form.addWidget(label("五段均衡器   ·   dB", "section"))
        bands = QGridLayout()
        bands.setHorizontalSpacing(1)
        self.form.addLayout(bands)
        for j, hz in enumerate(fx.BANDS):
            name = f"{hz} Hz" if hz < 1000 else f"{hz // 1000} kHz"
            slider = QSlider(Qt.Vertical)
            slider.setObjectName("eq")
            slider.setRange(-12, 12)
            slider.setAccessibleName(name + " 增益")
            slider.setFixedHeight(112)
            slider.setTickPosition(QSlider.TicksBothSides)
            slider.setTickInterval(6)
            bands.addWidget(slider, 0, j, Qt.AlignCenter)
            field = number(name + " 增益（dB）", -12, 12, 0)
            field.setMinimumWidth(38)
            self.fields[j] = field
            field.valueChanged.connect(slider.setValue)
            slider.valueChanged.connect(field.setValue)
            field.valueChanged.connect(lambda _, k=j: self.change(k))
            bands.addWidget(field, 1, j)
            bands.addWidget(label(name.replace(" ", ""), "data"), 2, j, Qt.AlignCenter)
        self.sliders = [bands.itemAtPosition(0, i).widget() for i in range(5)]
        controls = QHBoxLayout()
        self.outer.insertLayout(1, controls)
        self.before = button("处理前", lambda: self.play(self.doc))
        self.after = button("处理后", lambda: self.play(self.plan))
        self.stop = button("停止", self.stop_work)
        controls.addWidget(label("试听", "muted"))
        for obj in (self.before, self.after, self.stop):
            controls.addWidget(obj)
        self.footer()
        self.mix.changed.connect(self.message)
        self.reload()

    def reload(self):
        first = self.values[self.first]
        for k, field in self.fields.items():
            with QSignalBlocker(field):
                if isinstance(k, int):
                    field.setValue(first["eq"][k])
                    self.sliders[k].setValue(field.value())
                elif isinstance(field, Choice):
                    field.setCurrentIndex(field.findData(first[k]))
                else:
                    field.setValue(first[k] / 10 if k == "trim" else first[k])
        self.sync()

    def change(self, k):
        field = self.fields[k]
        for v in self.values:
            if k == "trim":
                v[k] = round(field.value() * 10)
            elif isinstance(k, int):
                v["eq"][k] = field.value()
            else:
                v[k] = (
                    field.currentData() if isinstance(field, Choice) else field.value()
                )
        self.sync()

    def clear(self):
        self.values = [fx.settings({}) for _ in self.ids]
        self.reload()

    def message(self, msg):
        self.stop.setEnabled(self.pending is not None or self.mix.active)
        if msg:
            self.status.setText(msg)

    def stop_work(self):
        self.pending = None
        self.w.cancel("levelMatch")
        self.mix.stop()
        self.scan.setEnabled(True)
        self.target.setEnabled(True)
        self.message("已停止")
        self.applyBtn.setEnabled(self.plan is not None and self.plan != self.doc)

    def sync(self):
        self.plan = None
        self.stop_work()
        try:
            self.plan = core.edit(
                self.doc, "audio_fx", indices=self.ids, values=self.values
            )
            self.message(
                "多选显示当前片段的设置，只同步改动的参数。试听当前片段。"
                if len(self.ids) > 1
                else "从播放头试听当前片段，最长 10 秒。"
            )
        except ValueError as e:
            self.message(str(e))
        self.reset.setEnabled(any(v != fx.settings({}) for v in self.values))
        if self.fields["profile"].currentIndex() and not self.fields["noise"].value():
            self.message("降噪强度为 0，当前关闭降噪。建议从 8 dB 开始。")
        self.after.setEnabled(self.plan is not None)
        self.applyBtn.setEnabled(self.plan is not None and self.plan != self.doc)

    def play(self, d):
        self.stop_work()
        c = d[self.index]
        frame = self.w.f - c["start"]
        start = frame if 0 <= frame < c["length"] else 0
        self.mix.play(
            fx.isolated(d, self.index),
            start,
            min(10 * core.canvas.rate(d), c["length"] - start),
        )

    def measure(self):
        self.stop_work()
        self.pending = []
        self.scan.setEnabled(False)
        self.target.setEnabled(False)
        self.applyBtn.setEnabled(False)
        self.next_clip()

    def next_clip(self):
        j = len(self.pending)
        if j == len(self.ids):
            for row, g in zip(self.values, self.pending):
                row["trim"] = g
            self.reload()
            self.message(
                f"已按 {self.target.value()} LUFS 计算 {j} 段补偿，限幅可能影响最终响度。"
            )
            return
        self.message(f"正在测量第 {j + 1} / {len(self.ids)} 段…")
        try:
            self.w.job(
                "levelMatch",
                fx.analyze(self.plan, self.ids[j]),
                self.measured,
                self.failed,
            )
        except (ValueError, OSError) as e:
            self.failed(str(e))

    def measured(self, data):
        try:
            self.pending.append(fx.correction(data, self.target.value()))
            self.next_clip()
        except ValueError as e:
            self.failed(str(e))

    def failed(self, msg):
        self.stop_work()
        self.message("测量未应用 · " + msg[:110])

    def submit(self):
        if (
            self.pending is None
            and self.w.d is self.doc
            and sorted(self.w.selection()) == self.ids
        ) and self.apply("audio_fx", values=self.values):
            self.accept()
            return
        self.message("请检查所选片段和轨道锁定状态")

    def dispose(self):
        self.stop_work()
        super().dispose()


class StemPage(ToolPage):
    def __init__(self, w):
        super().__init__(w, "人声分离")
        self.tracks = fx.stem_tracks(w.d, w.i, w.line.locked)
        a, b = self.tracks
        self.form.addWidget(label(f"T{a + 1}   人声       T{b + 1}   伴奏", "section"))
        self.form.addWidget(text("分离后原片段静音，新音轨保留声音处理。"))
        self.model = Model(self, speech_tools.VOCAL)
        self.form.addWidget(self.model)
        self.form.addWidget(label("输出文件夹", "section"))
        row = QHBoxLayout()
        self.directory = QLineEdit()
        self.directory.setAccessibleName("输出文件夹")
        self.directory.setPlaceholderText("粘贴文件夹路径")
        row.addWidget(self.directory, 1)
        row.addWidget(button("浏览…", self.browse))
        self.form.addLayout(row)
        self.status.setText("将写入两个新 WAV 文件，撤销剪辑会保留文件。")
        self.applyBtn.setText("开始分离")
        self.footer()

    def browse(self):
        self.push(
            FileStep(
                self,
                "选择输出文件夹",
                self.directory.setText,
                initial=self.directory.text(),
            )
        )

    def submit(self):
        folder = self.directory.text().strip()
        if not folder or not Path(folder).is_dir():
            self.status.setText("请填写有效的输出文件夹。")
            self.directory.setFocus()
            return
        doc, index = self.doc, self.index
        self.model.process(
            "正在分离人声与伴奏",
            lambda model, p, c: speech_tools.separate(
                doc, index, model, Path(folder), p, c
            ),
            lambda files: self.commit("stems", paths=files, tracks=self.tracks),
        )


def open_audio(w, stems=False):
    if (
        not (w.stemAction if stems else w.processAction).isEnabled()
        or w.line.drag
        or w.view.origin
    ):
        return
    return w.rail.open("人声分离" if stems else "音频")
