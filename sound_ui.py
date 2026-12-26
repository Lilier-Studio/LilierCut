"""Native mix envelope and project marker inspector pages."""

from PySide6.QtCore import QPointF, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QFormLayout, QHBoxLayout, QLineEdit, QListWidget, QWidget

import core
from tool_rail import ToolPage, Form
import cue_points
import fades
import theme
from ai_ui import button, text
from audition import Audition
from basics_ui import number
from timeline import tc
from workspace import Choice, label


class Envelope(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(84)
        self.setAccessibleName("淡化系数曲线，不含原始音量及关键帧")
        self.lines = []

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.FIELD))
        p.setRenderHint(QPainter.Antialiasing)
        for level in (0, 50, 100):
            y = 70 - round(level * 0.56)
            p.setPen(QColor(theme.MUTED))
            p.drawText(7, y + 4, f"{level}%")
            p.setPen(QColor(theme.GRID))
            p.drawLine(48, y, self.width() - 10, y)
        for c, begin, count, color in self.lines:
            points = QPolygonF()
            width = self.width() - 58
            for x in range(width + 1):
                local = begin + x * count / width
                points.append(QPointF(48 + x, 70 - 56 * fades.gain(c, local)))
            p.setPen(QPen(QColor(color), 2))
            p.drawPolyline(points)


class FadePage(ToolPage):
    def __init__(self, w):
        super().__init__(w, "音频淡化 · 利莉尔")
        self.ids = sorted(w.selection())
        self.dual = len(self.ids) == 2
        self.mix = Audition(w, self)
        self.plan = None
        self.clip = self.doc[self.index]
        if self.dual:
            a, b, self.span = fades.overlap(self.doc, self.ids)
            self.begin = b["start"]
            title = f"交叉淡化   T{a['track'] + 1} 淡出 → T{b['track'] + 1} 淡入   ·   重叠 {self.span} 帧"
            hint = "仅替换重叠区两端的淡化，不移动片段。应用后可单独调整。"
        else:
            self.begin = self.clip["start"]
            self.span = self.clip["length"]
            title = f"T{self.clip['track'] + 1}   ·   {tc(self.begin, self.doc)}   ·   {self.span} 帧"
            hint = "淡化叠加在原音量上，设为 0 帧关闭。"
        self.form.addWidget(text(title, "section"))
        self.form.addWidget(text(hint))
        self.graph = Envelope()
        self.form.addWidget(self.graph)
        self.fields = []
        self.curves = []
        for side, name in enumerate(("交叉淡化",) if self.dual else ("淡入", "淡出")):
            controls = QHBoxLayout()
            controls.addWidget(label(name, "muted"))
            if not self.dual:
                edge = fades.edges(self.clip)[side]
                field = number(
                    name + "时长",
                    0,
                    min(self.span, fades.LIMIT),
                    fades.length(edge),
                    " 帧",
                )
                controls.addWidget(field, 1)
                self.fields.append(field)
                field.valueChanged.connect(self.sync)
            curve = Choice()
            curve.setAccessibleName(name + "曲线")
            for key, title in fades.CURVES.items():
                curve.addItem(title, key)
            selected = "sine" if self.dual else edge[3] if edge else "linear"
            curve.setCurrentIndex(curve.findData(selected))
            curve.setToolTip(name + "曲线")
            controls.addWidget(curve, 1)
            self.form.addLayout(controls)
            self.curves.append(curve)
            curve.currentIndexChanged.connect(self.sync)
        self.curve = self.curves[0]
        actions = QHBoxLayout()
        self.listen = button(
            "试听重叠区" if self.dual else "试听开头", lambda: self.play(False)
        )
        self.tail = button("试听结尾", lambda: self.play(True))
        actions.addWidget(self.listen)
        if not self.dual:
            actions.addWidget(self.tail)
        self.stop = button("停止", lambda: self.mix.stop("试听已停止"))
        actions.addWidget(self.stop)
        if not self.dual:
            self.reset = button("清除淡化", self.clear)
            self.actions.addWidget(self.reset)
        self.outer.insertLayout(1, actions)
        self.footer()
        self.mix.changed.connect(self.message)
        self.sync()

    def clear(self):
        for field in self.fields:
            with QSignalBlocker(field):
                field.setValue(0)
        self.sync()

    def options(self):
        if self.dual:
            return {"curve": self.curve.currentData()}
        return {
            "incoming": self.fields[0].value(),
            "outgoing": self.fields[1].value(),
            "curve": self.curve.currentData(),
            "tail_curve": self.curves[1].currentData(),
        }

    def sync(self):
        self.mix.stop()
        self.plan = None
        self.graph.lines = []
        try:
            if self.dual:
                self.plan = core.edit(
                    self.doc, "crossfade", indices=self.ids, **self.options()
                )
                a, b, n = fades.overlap(self.plan, self.ids)
                self.graph.lines = [
                    (a, a["length"] - n, n, theme.SKY),
                    (b, 0, n, theme.READY),
                ]
                message = f"蓝线淡出，绿线淡入 · {tc(self.begin, self.doc)} 至 {tc(self.begin + n - 1, self.doc)}"
            else:
                self.reset.setEnabled(any(f.value() for f in self.fields))
                self.plan = core.edit(self.doc, "fade", self.index, **self.options())
                self.graph.lines = [(self.plan[self.index], 0, self.span, theme.SKY)]
                message = "试听工程混音，每次最多 10 秒。"
            if self.curve.currentData() == "sine" and self.dual:
                message += "\n相同声音叠加时中部可能偏响，可改用线性。"
            self.status.setText(message)
        except (ValueError, OSError) as exc:
            self.status.setText(str(exc))
        self.graph.update()
        self.applyBtn.setEnabled(self.plan is not None and self.plan != self.doc)
        self.listen.setEnabled(self.plan is not None)
        self.tail.setEnabled(self.plan is not None)
        self.stop.setEnabled(False)

    def message(self, msg):
        self.stop.setEnabled(self.mix.active)
        if msg:
            self.status.setText(msg)

    def play(self, tail):
        if self.plan is None:
            return
        count = min(self.span, core.canvas.rate(self.doc) * 10)
        start = self.begin + (self.span - count if tail else 0)
        self.mix.play(self.plan, start, count)

    def submit(self):
        if self.doc is not self.w.d or set(self.ids) != self.w.selection():
            self.status.setText("选择已改变，请重新打开音频淡化")
            return
        if self.applyBtn.isEnabled() and self.apply(
            "crossfade" if self.dual else "fade", **self.options()
        ):
            self.accept()
            self.w.line.setFocus()
            self.w.note("已应用音频淡化 · " + self.w.hint("undo", "撤销"))
        else:
            self.status.setText(self.w.statusBar().currentMessage() or "没有变化")

    def dispose(self):
        self.mix.stop()
        super().dispose()


def open_fade(w):
    if not w.fadeAction.isEnabled() or w.line.drag or w.view.origin:
        return None
    if len(w.selection()) == 2:
        try:
            fades.overlap(w.d, sorted(w.selection()))
        except ValueError as exc:
            w.note(str(exc))
            return None
    if w.playing:
        w.seek(w.f)
    return w.rail.open("淡化")


class BeatPage(Form):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.w = owner.w
        self.doc = owner.doc
        self.index = self.w.i
        self.at = []
        self.form.addWidget(label("自动踩点 · 所选片段", "section"))
        self.spacing = Choice()
        self.spacing.setAccessibleName("最小节拍间距")
        for name, ms in [("密集", 180), ("常规", 330), ("稀疏", 600)]:
            self.spacing.addItem(f"{name}   ·   至少 {ms} ms", ms)
        self.spacing.setCurrentIndex(1)
        self.spacing.currentIndexChanged.connect(self.clear)
        self.form.addWidget(self.spacing)
        self.scan = button("分析节奏", self.run)
        self.form.addWidget(self.scan)
        self.list = QListWidget()
        self.list.setAccessibleName("节拍候选，取消勾选可排除")
        self.form.addWidget(self.list, 1)
        self.list.itemChanged.connect(self.sync)
        self.applyBtn = button("添加标记", self.submit, True)
        self.footer()
        self.clear()

    def clear(self):
        self.at = []
        self.list.clear()
        self.applyBtn.setEnabled(False)
        self.status.setText("本地分析声音起点，不上传音频。")

    def run(self):
        from speech_ui import run_task
        import beat_analysis

        doc, index, gap = self.doc, self.index, self.spacing.currentData()
        run_task(
            self,
            "分析片段节奏",
            lambda p, c: beat_analysis.analyze(doc, index, gap, p, c),
            self.ready,
        )

    def ready(self, frames):
        current = {row[0] for row in cue_points.rows(self.doc)}
        self.at = [f for f in frames if f not in current]
        with QSignalBlocker(self.list):
            self.list.clear()
            for n, f in enumerate(self.at):
                self.list.addItem(f"{tc(f, self.doc)}    节拍 {n + 1}")
                item = self.list.item(n)
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked)
        self.sync()

    def sync(self):
        self.selected = [
            f
            for j, f in enumerate(self.at)
            if self.list.item(j).checkState() == Qt.Checked
        ]
        self.applyBtn.setEnabled(False)
        if not self.at:
            self.status.setText("未找到新的节拍，请尝试更密的间距。")
            return
        try:
            core.edit(self.doc, "point", action="beats", frames=self.selected)
            self.status.setText(f"将添加 {len(self.selected)} 个节拍，保留已有标记。")
            self.applyBtn.setEnabled(True)
        except ValueError as error:
            self.status.setText(str(error))

    def submit(self):
        if self.doc is self.w.d:
            self.owner.save_point(action="beats", frames=self.selected)

    def reject(self):
        self.owner.pop()


class PointPage(ToolPage):
    def __init__(self, w):
        frame = w.f
        super().__init__(w, "时间轴标记 · 利莉尔")
        self.points = cue_points.rows(self.doc)
        self.end = core.duration(self.doc)
        self.form.addWidget(
            label(
                "工程标记 · 双击定位" if self.points else "暂无标记 · 应用后添加",
                "section",
            )
        )
        self.list = QListWidget()
        self.list.setAccessibleName("时间轴标记，双击定位")
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.ElideRight)
        self.list.setMinimumHeight(78)
        self.form.addWidget(self.list, 1)
        for at, note, color in self.points:
            self.list.addItem(
                f"{tc(at, self.doc)}    {cue_points.COLORS[color]}    "
                + ("（已越界）" if at >= self.end else "")
                + (note or "未命名")
            )
        row = QHBoxLayout()
        self.locate = button("定位", self.jump)
        row.addWidget(self.locate)
        self.create = button("在播放头新增", lambda: self.start_new(w.f))
        row.addWidget(self.create)
        row.addStretch()
        self.remove = button("删除", self.delete)
        row.addWidget(self.remove)
        self.form.addLayout(row)
        form = QFormLayout()
        self.form.addLayout(form)
        self.at = number("标记位置", 0, 19999997, frame, " 帧")
        self.note = QLineEdit()
        self.note.setAccessibleName("标记备注")
        self.note.setMaxLength(120)
        self.note.setPlaceholderText("可选，最多 120 字")
        self.color = Choice()
        self.color.setAccessibleName("标记颜色")
        for key, name in cue_points.COLORS.items():
            self.color.addItem(name, key)
        form.addRow("帧号", self.at)
        form.addRow("备注", self.note)
        form.addRow("颜色", self.color)
        self.form.addStretch()
        self.beats = button("自动踩点", lambda: self.push(BeatPage(self)))
        self.actions.addWidget(self.beats)
        self.sync_selection()
        self.footer()
        self.original = None
        self.at.valueChanged.connect(self.sync)
        self.note.textChanged.connect(self.sync)
        self.color.currentIndexChanged.connect(self.sync)
        self.list.currentRowChanged.connect(self.select)
        self.list.itemDoubleClicked.connect(self.jump)
        self.create.setEnabled(bool(w.d) and all(p[0] != w.f for p in self.points))
        index = next((i for i, p in enumerate(self.points) if p[0] == frame), None)
        if index is None and self.end:
            self.start_new(frame)
        elif self.points:
            self.list.setCurrentRow(index or 0)
        self.note.setFocus()
        self.note.selectAll()

    def sync_selection(self):
        w = self.w
        self.beats.setEnabled(
            bool(w.d and len(w.selection()) == 1 and w.d[w.i]["audio"] and not w.nested)
        )
        self.beats.setToolTip("选择一个带声音的片段，分析鼓点和重音")
        if self.child and (self.child.index != w.i or not self.beats.isEnabled()):
            self.pop()

    def start_new(self, frame):
        with QSignalBlocker(self.list):
            self.list.setCurrentRow(-1)
        self.load(None, frame, "", "sky")
        self.note.setFocus()

    def select(self, i):
        if i >= 0:
            self.load(self.points[i][0], *self.points[i])

    def load(self, original, at, note, color):
        self.original = original
        with (
            QSignalBlocker(self.at),
            QSignalBlocker(self.note),
            QSignalBlocker(self.color),
        ):
            self.at.setValue(at)
            self.note.setText(note)
            self.color.setCurrentIndex(self.color.findData(color))
        self.remove.setEnabled(original is not None)
        self.locate.setEnabled(original is not None and original < self.end)
        self.sync()

    def options(self):
        at = self.at.value()
        opts = {"note": self.note.text().strip(), "color": self.color.currentData()}
        if self.original is None:
            return dict(opts, action="add", frame=at)
        return dict(opts, action="update", frame=self.original, to=at)

    def sync(self):
        at = self.at.value()
        self.applyBtn.setEnabled(False)
        if at >= self.end:
            self.status.setText("超出工程范围，请调整帧号或删除标记。")
        elif self.original is None and len(self.points) >= cue_points.MAX_POINTS:
            self.status.setText("已达 2000 个标记，请先删除不需要的标记。")
        elif not self.note.text().strip().isprintable():
            self.status.setText("请移除备注中的不可打印字符。")
        elif any(t == at and t != self.original for t, _, _ in self.points):
            self.status.setText("此帧已有标记，请选择其他帧。")
        else:
            self.status.setText(
                f"{'新增' if self.original is None else '编辑'} · {tc(at, self.doc)}   /   共 {len(self.points)} 个标记"
            )
            self.applyBtn.setEnabled(
                self.original is None
                or [at, self.note.text().strip(), self.color.currentData()]
                != self.points[self.list.currentRow()]
            )

    def jump(self):
        if self.locate.isEnabled():
            self.w.seek(self.original)
            self.w.line.follow()
            self.accept()
            self.w.line.setFocus()

    def save_point(self, **opts):
        if self.w.d is not self.doc:
            self.status.setText("工程已更新，请重新打开标记列表")
            return
        if self.apply("point", **opts):
            self.accept()
            self.w.line.setFocus()
            self.w.note("标记已更新 · " + self.w.hint("undo", "撤销"))
        else:
            self.status.setText(self.w.statusBar().currentMessage() or "没有变化")

    def delete(self):
        self.save_point(action="remove", frame=self.original)

    def submit(self):
        if self.applyBtn.isEnabled():
            self.save_point(**self.options())


def open_points(w, frame=None):
    if w.line.drag or w.view.origin or not (w.d or cue_points.rows(w.d)):
        return None
    if w.playing:
        w.seek(w.f)
    page = w.rail.open("标记")
    at = w.f if frame is None else frame
    if page:
        index = next((i for i, p in enumerate(page.points) if p[0] == at), None)
        if index is not None:
            page.list.setCurrentRow(index)
        elif page.end:
            page.start_new(at)
        page.note.setFocus()
        page.note.selectAll()
    return page
