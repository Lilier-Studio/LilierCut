"""Project canvas, clip timing and caption inspector pages."""

from copy import deepcopy
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QListWidget,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

import canvas
from point_editor import PointEditor
import core
from tool_rail import ToolPage
import dialogue
import theme
from ai_ui import button, text
from rail_files import FileStep
from timeline import tc
from workspace import Check, Choice, Number, label


def number(name, low, high, value, suffix=""):
    field = Number()
    field.setAccessibleName(name)
    field.setRange(low, high)
    field.setValue(value)
    field.setSuffix(suffix)
    field.setKeyboardTracking(False)
    return field


class EditDialog(QDialog):
    def __init__(self, w, title):
        super().__init__(w)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle(title)
        self.setObjectName("aiEditor")
        self.w = w
        self.doc = w.d
        self.index = w.i
        self.form = QVBoxLayout(self)
        self.form.setContentsMargins(16, 16, 16, 16)
        self.form.setSpacing(8)
        self.status = text("")
        self.status.setMinimumHeight(40)
        self.applyBtn = button("应用", self.submit, True)

    def footer(self):
        self.form.addWidget(self.status)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(button("取消", self.reject))
        row.addWidget(self.applyBtn)
        self.form.addLayout(row)

    def commit(self, op, **kw):
        if self.w.d is not self.doc or (
            op not in ("aspect", "captions") and self.w.selection() != {self.index}
        ):
            self.status.setText("工程或选择已改变，请重新打开窗口")
        elif self.w.apply(op, **kw):
            self.accept()
            self.w.line.setFocus()
            self.w.note("已应用 · " + self.w.hint("undo", "撤销"))
        else:
            self.status.setText(self.w.statusBar().currentMessage() or "没有变化")


class TimingGraph(QWidget):
    def __init__(self):
        super().__init__()
        self.values = [100, 100, 100]
        self.setFixedHeight(118)
        self.setAccessibleName("速度曲线示意，横轴为源素材进度")

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.FIELD))
        p.setRenderHint(QPainter.Antialiasing)

        def y(v):
            return self.height() - 10 - round((self.height() - 20) * (v - 25) / 375)

        for rate in (100, 200, 300, 400):
            p.setPen(QColor(theme.GRID))
            p.drawLine(46, y(rate), self.width() - 10, y(rate))
            p.setPen(QColor(theme.MUTED))
            p.drawText(4, y(rate) + 5, f"{rate}%")
        p.setPen(QPen(QColor(theme.SKY), 2))
        points = [
            (46 + round(i * (self.width() - 58) / 2), y(rate))
            for i, rate in enumerate(self.values)
        ]
        for x, z in points:
            p.drawEllipse(x - 3, z - 3, 6, 6)
        for i in (0, 1):
            p.drawLine(*points[i], *points[i + 1])


class TimePage(ToolPage):
    def __init__(self, w):
        super().__init__(w, "时间调整 · 利莉尔")
        c = w.d[w.i]
        self.frame = w.f
        self.form.addWidget(
            text(
                f"T{c['track'] + 1}   ·   当前 {tc(w.f, self.doc)}   ·   长度 {c['length']} 帧",
                "section",
            )
        )
        self.mode = Choice()
        self.mode.setAccessibleName("时间模式")
        self.mode.addItem(
            "恢复正放" if c.get("reverse") else "倒放 · 画面与原声", "reverse"
        )
        if not c.get("reverse"):
            self.mode.addItem("插入定格 · 当前画面", "freeze")
            self.mode.addItem("曲线变速 · 三点控制", "ramp")
            self.mode.addItem("曲线变速 · 贝塞尔节点", "bezier")
        profile = c.get("ramp", [100, 200, 100])
        if "ramp" in c:
            self.mode.setCurrentIndex(
                self.mode.findData("bezier" if isinstance(profile, dict) else "ramp")
            )
        self.form.addWidget(self.mode)
        self.hold = number("定格长度", 1, 18000, canvas.rate(self.doc), " 帧")
        self.form.addWidget(self.hold)
        self.curve = PointEditor(
            profile["points"]
            if isinstance(profile, dict)
            else [[0, 100, 100, 100], [500, 200, 200, 200], [1000, 100, 100, 100]],
            True,
            keys=w.shortcuts.keys,
        )
        self.form.addWidget(self.curve)
        self.curve.changed.connect(self.sync)
        self.graph = TimingGraph()
        self.form.addWidget(self.graph)
        self.controls = QWidget()
        row = QFormLayout(self.controls)
        row.setContentsMargins(0, 0, 0, 0)
        self.rates = []
        for i, name in enumerate(("起点", "中点", "终点")):
            field = number(
                name + "速度",
                25,
                400,
                (profile if isinstance(profile, list) else [100, 200, 100])[i],
                " %",
            )
            row.addRow(name, field)
            self.rates.append(field)
            field.valueChanged.connect(self.sync)
        self.form.addWidget(self.controls)
        self.hint = text("")
        self.form.addWidget(self.hint)
        self.footer()
        self.mode.currentIndexChanged.connect(self.sync)
        self.hold.valueChanged.connect(self.sync)
        self.sync()

    def options(self):
        return {
            "reverse": {},
            "freeze": {"frame": self.frame, "length": self.hold.value()},
            "bezier": {"points": self.curve.plot.points},
            "ramp": {"rates": [f.value() for f in self.rates]},
        }[self.mode.currentData()]

    def sync(self):
        mode = self.mode.currentData()
        self.curve.setVisible(mode == "bezier")
        self.controls.setVisible(mode == "ramp")
        self.graph.setVisible(mode == "ramp")
        self.graph.values = [f.value() for f in self.rates]
        self.graph.update()
        self.hold.setVisible(mode == "freeze")
        self.hint.setText(
            {
                "reverse": "在现有素材范围内反转原速音画，动画保持工程时间。单段最多 300 帧。",
                "freeze": "在播放头插入静音定格，同轨后续片段顺延。其他轨道和字幕不动。",
                "bezier": "横轴为源进度。单击加点，拖方柄调速，方向键微调。音调随速变化。",
                "ramp": "按源素材进度分段近似，音调随速度改变。需要至少 24 帧的原速片段；同轨后续片段不移动。",
            }[mode]
        )
        try:
            d = core.edit(
                self.doc,
                "ramp" if mode == "bezier" else mode,
                self.index,
                **self.options(),
            )
            length = d[self.index]["length"] if mode != "freeze" else self.hold.value()
            self.status.setText(
                f"{'插入' if mode == 'freeze' else '调整后'} {length} 帧 · 工程总长 {tc(core.duration(d), self.doc)}"
            )
            self.applyBtn.setEnabled(d != self.doc)
        except (ValueError, OSError) as exc:
            self.status.setText(str(exc))
            self.applyBtn.setEnabled(False)

    def submit(self):
        self.commit(
            "ramp" if self.mode.currentData() == "bezier" else self.mode.currentData(),
            **self.options(),
        )


class CanvasPage(ToolPage):
    def __init__(self, w):
        super().__init__(w, "工程画幅与帧率")
        self.aspect = Choice()
        self.aspect.setAccessibleName("工程画幅")
        for key, title in zip(canvas.ASPECTS, ("横屏", "竖屏", "方形", "横屏", "竖屏")):
            self.aspect.addItem(f"{key}   ·   {title}", key)
        self.aspect.setCurrentIndex(self.aspect.findData(canvas.aspect(w.d)))
        self.form.addWidget(self.aspect)
        self.rate = Choice()
        self.rate.setAccessibleName("工程帧率")
        for fps in canvas.RATES:
            self.rate.addItem(f"{fps} fps", fps)
        self.rate.setCurrentIndex(self.rate.findData(canvas.rate(w.d)))
        unlocked = not (
            w.d
            or canvas.lanes(w.d)
            or getattr(w.d, "points", [])
            or getattr(w.d, "marks", [None, None]) != [None, None]
        )
        self.rate.setEnabled(unlocked)
        self.form.addWidget(self.rate)
        self.form.addWidget(
            text(
                "导入素材前可选择帧率。"
                if unlocked
                else "时间轴已有内容。请新建空工程选择其他帧率。"
            )
        )
        self.rate.currentIndexChanged.connect(self.sync)
        self.fill = Check("填满画幅（居中裁切所有画面）")
        self.fill.setChecked(getattr(w.d, "fill", False))
        self.fill.toggled.connect(self.sync)
        self.form.addWidget(self.fill)
        self.footer()
        self.aspect.currentIndexChanged.connect(self.sync)
        self.sync()

    def sync(self):
        ratio = self.aspect.currentData()
        x, y = canvas.ASPECTS[ratio]
        desc = (
            "裁掉超出比例的画面边缘，源文件不变。"
            if self.fill.isChecked()
            else "完整显示原画面，比例不一致时会留黑边。"
        )
        self.status.setText(
            f"短边 1080 时为 {1080 * x // min(x, y)} × {1080 * y // min(x, y)} · {self.rate.currentData()} fps\n{desc}"
        )
        self.applyBtn.setEnabled(
            self.rate.currentData() != canvas.rate(self.doc)
            or ratio != canvas.aspect(self.doc)
            or self.fill.isChecked() != getattr(self.doc, "fill", False)
        )

    def submit(self):
        self.commit(
            "aspect",
            fps=self.rate.currentData(),
            value=self.aspect.currentData(),
            fill=self.fill.isChecked(),
        )


class Captions(ToolPage):
    def __init__(self, w):
        super().__init__(w, "字幕轨道 · 工程时间")
        self.lane = min(w.line.captionLane, len(canvas.extras(w.d)))
        self.rows = deepcopy(canvas.captions(w.d, self.lane))
        self.current = -1
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.preview)
        self.token = 0
        top = QHBoxLayout()
        self.tracks = Choice()
        self.tracks.setAccessibleName("当前字幕轨")
        self.tracks.setMinimumWidth(110)
        for i in range(1 + len(canvas.extras(w.d))):
            self.tracks.addItem(f"字幕 CC{i + 1}", i)
        if self.tracks.count() < canvas.MAX_LANES:
            self.tracks.addItem(
                f"字幕 CC{self.tracks.count() + 1}（新建）", self.tracks.count()
            )
        self.tracks.setCurrentIndex(self.lane)
        top.addWidget(self.tracks)
        self.dropTrack = button("移除该轨…", self.drop_lane)
        top.addWidget(self.dropTrack)
        self.form.addLayout(top)
        self.load = button(
            "追加 SRT",
            lambda: self.push(FileStep(self, "追加字幕", self.import_srt, ".srt")),
        )
        self.save = button(
            "另存 SRT",
            lambda: self.push(
                FileStep(self, "另存当前整轨字幕", self.save_srt, ".srt", save=True)
            ),
        )
        self.add = button("播放头处新增", self.new)
        self.remove = button("删除本句", self.delete)
        files = QHBoxLayout()
        files.addWidget(self.load)
        files.addWidget(self.save)
        import caption_tools

        caption_tools.tools(self)
        self.list = QListWidget()
        self.list.setAccessibleName("字幕列表，起点和正文")
        self.list.setMinimumHeight(64)
        self.list.setMaximumHeight(230)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.ElideRight)
        self.form.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addWidget(self.add)
        row.addWidget(self.remove)
        self.form.addLayout(row)
        right = self.form
        self.image = label("", "aiFrame")
        self.image.setFixedSize(238, 134)
        self.image.setAlignment(Qt.AlignCenter)
        self.image.setAccessibleName("字幕预览，动效取句中帧")
        right.addWidget(self.image, 0, Qt.AlignHCenter)
        times = QFormLayout()
        self.start = number("字幕开始帧", 0, 9999998, 0)
        self.end = number("字幕结束帧（含）", 0, 9999998, 0)
        for name, field in (("开始帧", self.start), ("结束帧（含）", self.end)):
            times.addRow(name, field)
            field.valueChanged.connect(self.edit_row)

        self.body = QPlainTextEdit()
        self.body.setAccessibleName("字幕正文")
        self.body.setTabChangesFocus(True)
        self.body.setFixedHeight(58)
        self.body.textChanged.connect(self.edit_row)
        right.insertWidget(3, self.body)
        right.insertLayout(5, times)
        right.addWidget(label("整轨样式", "section"))
        size, color, margin, *options = canvas.style(w.d, self.lane)
        self.sizeField = number("字幕字号", 20, 120, size, " px")
        self.margin = number("字幕底距", 2, 80, margin, " %")
        self.color = Choice()
        self.color.setAccessibleName("字幕颜色")
        for k, v in canvas.COLORS.items():
            self.color.addItem(v, k)
        self.color.setCurrentIndex(self.color.findData(color))
        style = QFormLayout()
        style.addRow("字号", self.sizeField)
        style.addRow("颜色", self.color)
        style.addRow("底距", self.margin)
        right.addLayout(style)
        self.clock = options[2] if len(options) > 2 else {}
        effects = QFormLayout()
        for name, combo, k in zip(
            ("动效", "样式"), (self.motion, self.look), options or ["none", "plain"]
        ):
            effects.addRow(name, combo)
            combo.setCurrentIndex(combo.findData(k))
            combo.currentIndexChanged.connect(self.sync)
        right.addLayout(effects)
        right.addWidget(self.alignBtn)
        right.addLayout(files)
        right.addStretch()
        self.footer()
        self.sizeField.valueChanged.connect(self.sync)
        self.color.currentIndexChanged.connect(self.sync)
        self.margin.valueChanged.connect(self.sync)
        self.list.currentRowChanged.connect(self.select)
        self.tracks.currentIndexChanged.connect(self.switch_lane)
        self.rebuild(
            next((i for i, (a, b, _) in enumerate(self.rows) if a <= w.f < b), 0)
        )

    def switch_lane(self, lane):
        self.lane = lane
        existing = lane <= len(canvas.extras(self.doc))
        self.rows = deepcopy(canvas.captions(self.doc, lane)) if existing else []
        size, color, margin, *options = (
            canvas.style(self.doc, lane) if existing else [54, "white", 8 + lane * 10]
        )
        with (
            QSignalBlocker(self.sizeField),
            QSignalBlocker(self.color),
            QSignalBlocker(self.margin),
            QSignalBlocker(self.motion),
            QSignalBlocker(self.look),
        ):
            self.clock = options[2] if len(options) > 2 else {}
            for combo, k in zip((self.motion, self.look), options or ["none", "plain"]):
                combo.setCurrentIndex(combo.findData(k))
            self.sizeField.setValue(size)
            self.color.setCurrentIndex(self.color.findData(color))
            self.margin.setValue(margin)
        self.rebuild(
            next((i for i, (a, b, _) in enumerate(self.rows) if a <= self.w.f < b), 0)
        )

    def drop_lane(self):
        from caption_tools import Confirm

        self.push(
            Confirm(
                self,
                "移除字幕轨",
                f"移除 CC{self.lane + 1} 及其 {len(self.rows)} 句字幕？",
                "确认移除",
                lambda: self.commit("captions", lane=self.lane, remove=True),
            )
        )

    def options(self):
        return {
            "lane": self.lane,
            "rows": self.rows,
            "style": [
                self.sizeField.value(),
                self.color.currentData(),
                self.margin.value(),
            ]
            + (
                [self.motion.currentData(), self.look.currentData()]
                if self.motion.currentIndex() or self.look.currentIndex()
                else []
            )
            + ([self.clock] if self.clock and self.motion.currentIndex() else []),
        }

    def title(self, i):
        a, _, body = self.rows[i]
        return f"{tc(a, self.doc)}    {' '.join(body.splitlines())}"

    def rebuild(self, index):
        with QSignalBlocker(self.list):
            self.list.clear()
            self.list.addItems([self.title(i) for i in range(len(self.rows))])
            self.list.setCurrentRow(min(index, len(self.rows) - 1))
        self.select(self.list.currentRow())

    def select(self, index):
        self.current = index
        for obj in (self.start, self.end, self.body, self.remove):
            obj.setEnabled(index >= 0)
        a, b, body = self.rows[index] if index >= 0 else (0, 1, "")
        with (
            QSignalBlocker(self.start),
            QSignalBlocker(self.end),
            QSignalBlocker(self.body),
        ):
            self.start.setValue(a)
            self.end.setValue(b - 1)
            self.body.setPlainText(body)
        self.sync()

    def edit_row(self):
        if self.current < 0:
            return
        self.rows[self.current] = [
            self.start.value(),
            self.end.value() + 1,
            self.body.toPlainText(),
        ]
        self.list.item(self.current).setText(self.title(self.current))
        self.sync()

    def new(self):
        frame = self.w.f
        if any(a <= frame < b for a, b, _ in self.rows):
            self.status.setText("播放头处已有字幕，请先调整该句或移动播放头。")
            return
        end = min(
            [core.duration(self.doc), frame + 2 * canvas.rate(self.doc)]
            + [a for a, _, _ in self.rows if a > frame]
        )
        if end <= frame:
            self.status.setText("请先添加素材。")
            return
        row = [frame, end, "新字幕"]
        self.rows.append(row)
        self.rows.sort()
        self.rebuild(self.rows.index(row))
        self.body.setFocus()
        self.body.selectAll()

    def delete(self):
        if self.current >= 0:
            self.rows.pop(self.current)
            self.rebuild(self.current)

    def import_srt(self, path):
        try:
            cues = dialogue.read_srt(
                path, {"length": core.duration(self.doc)}, False, canvas.rate(self.doc)
            )
            rows = sorted(self.rows + [[c.start, c.end, c.text] for c in cues])
            core.edit(self.doc, "captions", rows=rows, lane=self.lane)
            self.rows = rows
            self.rebuild(0)
        except (ValueError, OSError) as exc:
            self.status.setText(str(exc))

    def save_srt(self, path):
        try:
            if any(
                "-->" in body or any(not line.strip() for line in body.split("\n"))
                for _, _, body in self.rows
            ):
                raise ValueError("SRT 正文不能含有空行或时间分隔符 -->")
            target = Path(path if path.lower().endswith(".srt") else path + ".srt")
            dialogue.write_srt(
                target, [dialogue.Cue(*row) for row in self.rows], canvas.rate(self.doc)
            )
            self.status.setText("已另存字幕文件。点击应用可将编辑写回工程。")
        except FileExistsError:
            self.status.setText("文件已存在，请改用新名称")
        except (ValueError, OSError) as exc:
            self.status.setText(str(exc))

    def sync(self):
        self.token += 1
        self.save.setEnabled(False)
        self.alignBtn.setEnabled(bool(self.rows) and any(c["audio"] for c in self.doc))
        self.proof.setEnabled(bool(self.rows))
        self.translate.setEnabled(bool(self.rows))
        self.recognize.setEnabled(bool(self.doc) and any(c["audio"] for c in self.doc))
        self.timer.stop()
        self.applyBtn.setEnabled(False)
        self.plan = None
        existing = self.lane <= len(canvas.extras(self.doc))
        dirty = (
            bool(self.rows)
            if not existing
            else (
                self.rows != canvas.captions(self.doc, self.lane)
                or (
                    bool(self.rows)
                    and self.options()["style"] != canvas.style(self.doc, self.lane)
                )
            )
        )
        self.tracks.setAccessibleName("当前字幕轨 · " + self.tracks.currentText())
        self.tracks.setEnabled(not dirty)
        self.dropTrack.setEnabled(existing and self.lane > 0 and not dirty)
        try:
            self.plan = core.edit(self.doc, "captions", **self.options())
            self.save.setEnabled(bool(self.rows))
            if self.rows and self.rows[-1][1] > core.duration(self.doc):
                raise ValueError("字幕超出工程时长，请调整结束帧或删除越界字幕")
            self.status.setText(
                f"CC{self.lane + 1}  ·  {len(self.rows)} 句    "
                + ("应用或取消后可切轨" if dirty else "可单独设置本轨样式")
            )
            self.applyBtn.setEnabled(
                self.plan != self.doc and (existing or bool(self.rows))
            )
            self.image.setText("合成中…" if self.rows else "请新增或导入字幕")
            if self.rows:
                self.timer.start(150)
        except (ValueError, OSError) as exc:
            self.image.setText("请检查字幕")
            self.status.setText(str(exc))

    def preview(self):
        token = self.token

        def show(data):
            if token != self.token:
                return
            pix = QPixmap()
            if pix.loadFromData(data):
                ratio = self.image.devicePixelRatioF()
                scaled = pix.scaled(
                    self.image.size() * ratio,
                    Qt.KeepAspectRatio,
                    Qt.SmoothTransformation,
                )
                scaled.setDevicePixelRatio(ratio)
                self.image.setPixmap(scaled)
            else:
                self.image.setText("字幕合成失败")
                self.applyBtn.setEnabled(False)

        try:
            self.w.job(
                "captionPreview",
                core.command(
                    self.plan,
                    "-",
                    360,
                    self.start.value()
                    + (
                        (self.end.value() - self.start.value()) // 2
                        if self.motion.currentIndex()
                        else 0
                    ),
                    1,
                ),
                show,
                lambda _: show(b""),
            )
        except (ValueError, OSError) as exc:
            show(b"")
            self.status.setText(str(exc))

    def submit(self):
        self.w.line.captionLane = self.lane
        self.commit("captions", **self.options())

    def dispose(self):
        self.token += 1
        self.timer.stop()
        self.w.cancel("captionPreview")
        super().dispose()


def open_time(w):
    if not w.timeAction.isEnabled():
        return None
    return w.rail.open("变速")


def choose_canvas(w):
    return w.rail.open("画幅")


def open_captions(w):
    if w.captionAction.isEnabled():
        return w.rail.open("字幕")
    return None
