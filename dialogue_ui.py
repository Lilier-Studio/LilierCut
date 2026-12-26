"""Review a transcript against one selected clip. The model can only suggest exclusions."""

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

import ai_edit
import core
import dialogue
import theme
import transitions
from ai_provider import PROVIDERS, Planner, request_data
from ai_ui import SendReview, button, column, text
from audition import Audition
from timeline import tc
from workspace import Check, Choice


class Dialogue(QDialog):
    def __init__(self, w, parent):
        super().__init__(parent)
        self.setWindowTitle("对白剪辑 · 利莉尔")
        self.setObjectName("dialogue")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(944, 574)
        self.setMinimumSize(788, 540)
        self.w = w
        self.source = w.d
        self.fps = getattr(w.d, "fps", 30)
        self.index = w.i
        self.clip = w.d[w.i]
        self.cues = []
        self.pieces = []
        self.omitted = set()
        self.history = []
        self.busy = False
        self.audio = Audition(w, self)
        self.provider = Planner(self)
        self.provider.ready.connect(self.receive)
        self.provider.failed.connect(self.error)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        top = QHBoxLayout()
        top.addWidget(
            text(
                f"T{self.clip['track'] + 1}   ·   {tc(self.clip['start'], self.source)}   ·   {self.clip['length']} 帧",
                "section",
            ),
            1,
        )
        self.base = Choice()
        self.base.setAccessibleName("导入字幕时间基准")
        self.base.addItems(["字幕从片段开头计时", "字幕从原素材开头计时"])
        self.load = button("导入 SRT…", self.choose_file)
        self.transcribe = button("本地转写（实验）…", self.choose_model)
        self.transcribe.setToolTip("选择已有的 whisper.cpp 模型；不会下载或上传音频")
        for item in (self.base, self.load, self.transcribe):
            top.addWidget(item)
        layout.addLayout(top)
        split = QHBoxLayout()
        split.setSpacing(16)
        layout.addLayout(split, 1)
        left = column(split, 6)
        right = column(split, 4)
        self.heading = text("勾选要保留的句子 · 时间码相对片段开头", "section")
        left.addWidget(self.heading)
        search = QHBoxLayout()
        self.find = QLineEdit()
        self.find.setAccessibleName("查找对白，回车定位下一句")
        self.find.setPlaceholderText("查找对白 · Enter 定位下一句")
        self.find.setClearButtonEnabled(True)
        self.find.returnPressed.connect(self.find_next)
        self.nextBtn = button("下一句", self.find_next)
        self.correct = button("校对文字…", self.correct_text)
        for widget in (self.find, self.nextBtn, self.correct):
            search.addWidget(widget)
        left.addLayout(search)
        self.list = QListWidget()
        self.list.setAccessibleName("逐句保留，方向键选择，空格切换，双击试听")
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setWordWrap(True)
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.itemChanged.connect(self.edited)
        self.list.currentRowChanged.connect(self.select)
        self.list.itemDoubleClicked.connect(self.listen)
        left.addWidget(self.list, 1)
        tools = QHBoxLayout()
        self.repeat = button("去相邻重复", self.dedupe)
        self.restore = button("全部保留", lambda: self.set_omitted(set()))
        self.previous = button("上一步", self.back)
        self.play = button("试听此句", self.listen)
        self.stop = button("停止试听", lambda: self.audio.stop())
        self.stop.hide()
        self.audio.changed.connect(self.audio_status)
        for item in (self.repeat, self.restore, self.previous, self.play, self.stop):
            tools.addWidget(item)
        left.addLayout(tools)
        self.compact = Check("收紧句间空白及首尾")
        self.pad = QSpinBox()
        self.pad.setRange(0, 30)
        self.pad.setValue(3)
        self.pad.setSuffix(" 帧")
        self.pad.setAccessibleName("每句两端各保留帧数")
        self.pad.setEnabled(False)
        self.compact.toggled.connect(self.pad.setEnabled)
        self.compact.toggled.connect(self.update_plan)
        self.pad.valueChanged.connect(self.update_plan)
        row = QHBoxLayout()
        row.addWidget(self.compact)
        row.addStretch()
        row.addWidget(text("两端各留"))
        row.addWidget(self.pad)
        left.addLayout(row)
        right.addWidget(text("选句建议", "section"))
        self.mode = Choice()
        self.mode.setAccessibleName("选句服务")
        self.mode.addItem("本地 · 手动与去重")
        self.mode.addItems(list(PROVIDERS))
        right.addWidget(self.mode)
        self.local = text(
            "导入 UTF-8 字幕，或使用已有模型在本机转写。\n\n去重只取消勾选相邻的相同长句，保留最后一次。可逐句改回。\n\n默认只剪掉取消勾选的语句，不动字幕外的画面。开启收紧后，未标注的内容也可能被剪掉。"
        )
        right.addWidget(self.local)
        self.cloud = QWidget()
        form = QFormLayout(self.cloud)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(8)
        self.model = QLineEdit()
        self.model.setAccessibleName("选句模型 ID")
        self.key = QLineEdit()
        self.key.setMaxLength(512)
        self.model.setMaxLength(96)
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setAccessibleName("选句 API Key，仅本窗口使用")
        self.key.setPlaceholderText("不保存，关闭即清空")
        form.addRow("模型 ID", self.model)
        form.addRow("API Key", self.key)
        self.prompt = QPlainTextEdit()
        self.prompt.setTabChangesFocus(True)
        self.prompt.setAccessibleName("对白取舍要求")
        self.prompt.setPlainText(
            "删去口误和重复表达，保留最后一次完整表达、必要限定和结论。"
        )
        self.prompt.setMinimumHeight(64)
        self.prompt.setMaximumHeight(96)
        form.addRow(self.prompt)
        form.addRow(
            text(
                "确认后发送本片段全部对白文字和编号，不附音视频。AI 只建议勾选，不直接剪辑。"
            )
        )
        self.ask = button("核对对白并请求建议…", self.request)
        form.addRow(self.ask)
        right.addWidget(self.cloud)
        right.addStretch()
        self.summary = text("", "speechDuration")
        self.summary.setMinimumHeight(36)
        right.addWidget(self.summary)
        self.preview = button("试听剪后衔接", self.listen_cut)
        self.preview.setToolTip("从当前句所在剪后位置前 1 秒起，试听所选片段最多 10 秒")
        right.addWidget(self.preview)
        self.mode.currentIndexChanged.connect(self.configure)
        self.status = text(
            "请导入与当前片段对应的字幕。未勾选的句子将从音画中一起剪去。"
        )
        self.status.setMinimumHeight(36)
        layout.addWidget(self.status)
        footer = QHBoxLayout()
        self.export = button("另存剪后 SRT…", self.save)
        self.export.setToolTip("仅导出本段对白，按剪后工程时间码定位，不写入视频")
        footer.addWidget(self.export)
        footer.addStretch()
        self.cancel = button("停止任务", self.abort)
        self.cancel.hide()
        self.applyBtn = button("应用剪辑", self.apply_plan, True)
        footer.addWidget(self.cancel)
        footer.addWidget(button("关闭", self.reject))
        footer.addWidget(self.applyBtn)
        layout.addLayout(footer)
        self.configure()
        self.update_plan()
        self.load.setFocus()

    def configure(self):
        name = self.mode.currentText()
        self.key.setText("")
        self.model.setText(PROVIDERS[name][1] if name in PROVIDERS else "")
        self.local.setVisible(name not in PROVIDERS)
        self.cloud.setVisible(name in PROVIDERS)

    def valid(self):
        if self.w.d is not self.source or ai_edit.targets(
            self.w.d, self.w.selection(), self.w.line.locked
        ) != (self.index,):
            raise ValueError("工程或选区已变化，请关闭后重新打开对白剪辑")

    def choose_file(self):
        path = QFileDialog.getOpenFileName(self, "导入对白字幕", "", "SubRip (*.srt)")[
            0
        ]
        if not path:
            return
        try:
            self.valid()
            cues = dialogue.read_srt(
                path, self.clip, self.base.currentIndex() == 1, self.fps
            )
            self.populate(cues, self.base.currentText())
        except (OSError, ValueError) as exc:
            self.error(str(exc))

    def choose_model(self):
        path = QFileDialog.getOpenFileName(
            self, "选择可信的本地 whisper.cpp 模型", "", "Whisper (*.bin)"
        )[0]
        if not path:
            return
        try:
            self.valid()
            args = dialogue.whisper_command(self.clip, path, self.fps)
            self.set_busy(True)
            self.status.setText("正在本地转写原声，原有勾选将在转写成功后替换…")
            self.w.job(
                "speechText",
                args,
                self.transcribed,
                lambda _: self.error(
                    "转写失败，请检查 FFmpeg 的 whisper 滤镜及模型格式"
                ),
            )
        except (OSError, ValueError) as exc:
            self.error(str(exc))

    def transcribed(self, data):
        try:
            self.valid()
            self.populate(
                dialogue.parse(data, self.clip, fps=self.fps),
                "本地转写 · 请校对时间与文字",
            )
        except ValueError as exc:
            self.error(str(exc))

    def populate(self, cues, origin):
        self.audio.stop()
        self.cues = cues
        self.history.clear()
        self.find.clear()
        self.compact.setChecked(False)
        self.omitted = set()
        self.heading.setText(f"{len(cues)} 句 · {origin} · 勾选保留")
        with QSignalBlocker(self.list):
            self.list.clear()
            for _ in cues:
                item = QListWidgetItem(self.list)
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            self.list.setCurrentRow(0)
        self.set_busy(False)
        self.set_omitted(set(), remember=False)
        self.status.setText(
            "列表显示片段内时间码。空格切换保留，双击试听。其他轨道和后续片段不会跟随移动。"
        )
        self.list.setFocus()

    def edited(self, item):
        omitted = self.omitted.copy()
        if item.checkState() == Qt.Checked:
            omitted.discard(self.list.row(item))
        else:
            omitted.add(self.list.row(item))
        self.set_omitted(omitted)

    def find_next(self):
        query = self.find.text().strip().casefold()
        if not query or not self.cues:
            return
        first = self.list.currentRow() + 1
        for offset in range(len(self.cues)):
            index = (first + offset) % len(self.cues)
            if query in self.cues[index].text.casefold():
                self.list.setCurrentRow(index)
                self.list.scrollToItem(self.list.item(index))
                self.status.setText(f"已定位到第 {index + 1} 句，未改变勾选。")
                return
        self.status.setText("没有匹配的对白。")

    def correct_text(self):
        i = self.list.currentRow()
        if i < 0:
            return
        self.audio.stop()
        dlg = QDialog(self)
        dlg.setWindowTitle(f"校对第 {i + 1} 句 · 不改变原声和时间")
        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(16, 16, 16, 16)
        field = QPlainTextEdit()
        field.setAccessibleName("对白文字")
        field.setPlainText(self.cues[i].text)
        field.setTabChangesFocus(True)
        layout.addWidget(field)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("确认校对")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        layout.addWidget(buttons)
        dlg.resize(420, 192)
        if dlg.exec():
            body = field.toPlainText().strip()
            if (
                not body
                or len(body) > 1000
                or "-->" in body
                or any(not s.strip() for s in body.splitlines())
            ):
                self.status.setText(
                    "请填写 1–1000 字的对白，不含空行或时间戳。原文未改变。"
                )
            elif body != self.cues[i].text:
                self.history = (self.history + [(self.omitted, (i, self.cues[i]))])[
                    -100:
                ]
                self.cues[i] = replace(self.cues[i], text=body)
                self.set_omitted(self.omitted, False)
                self.status.setText(
                    "已校对文字。请在关闭或应用前另存 SRT；工程不保存对白文字。"
                )
        dlg.deleteLater()

    def set_omitted(self, omitted, remember=True):
        if remember and omitted != self.omitted:
            self.history = (self.history + [(self.omitted, None)])[-100:]
        self.omitted = omitted
        with QSignalBlocker(self.list):
            for i, cue in enumerate(self.cues):
                item = self.list.item(i)
                off = i in omitted
                item.setCheckState(Qt.Unchecked if off else Qt.Checked)
                item.setForeground(QBrush(QColor(theme.WARN if off else theme.TEXT)))
                flag = "剪去" if off else "保留"
                item.setText(
                    f"{i + 1:02}   {tc(cue.start, self.source)}   {flag}    {' '.join(cue.text.splitlines())}"
                )
                item.setToolTip(
                    f"{tc(cue.start, self.source)} – {tc(cue.end - 1, self.source)} · {flag}"
                )
        self.status.setText("请核对保留范围和衔接。应用前不会改变工程。")
        self.update_plan()

    def dedupe(self):
        repeats = dialogue.duplicates(self.cues)
        self.set_omitted(self.omitted | repeats)
        if repeats:
            self.list.setCurrentRow(min(repeats))
            self.status.setText(
                f"找到 {len(repeats)} 句相邻重复，已标记剪去较早的句子，请核对。"
            )
        else:
            self.status.setText("没有找到相邻的相同长句，未修改勾选。")

    def back(self):
        if self.history:
            previous, correction = self.history.pop()
            if correction is not None:
                i, cue = correction
                self.cues[i] = cue
                self.list.setCurrentRow(i)
            self.set_omitted(previous, False)

    def update_plan(self):
        self.audio.stop()
        self.pieces = []
        ready = bool(self.cues) and not self.busy
        for obj in (
            self.repeat,
            self.restore,
            self.ask,
            self.play,
            self.compact,
            self.find,
            self.nextBtn,
            self.correct,
        ):
            obj.setEnabled(ready)
        self.pad.setEnabled(ready and self.compact.isChecked())
        self.previous.setEnabled(ready and bool(self.history))
        self.summary.setText("尚未载入对白")
        if self.cues:
            try:
                length = self.clip["length"]
                self.pieces = dialogue.ranges(
                    self.cues,
                    self.omitted,
                    length,
                    self.compact.isChecked(),
                    self.pad.value(),
                )
                after = sum(end - left for left, end in self.pieces)
                self.summary.setText(
                    f"保留 {len(self.cues) - len(self.omitted)}/{len(self.cues)} 句 · 减少 {length - after} 帧\n{tc(length, self.source)} → {tc(after, self.source)}"
                )
            except ValueError as exc:
                self.summary.setText(str(exc))
        self.applyBtn.setEnabled(
            ready and bool(self.pieces) and self.pieces != [[0, self.clip["length"]]]
        )
        self.preview.setEnabled(self.applyBtn.isEnabled())
        self.export.setEnabled(ready and bool(self.pieces))

    def select(self, row):
        self.audio.stop()

    def audio_status(self, message):
        self.stop.setVisible(self.audio.active)
        self.play.setVisible(not self.audio.active)
        self.status.setText(message or "试听已停止")

    def listen(self):
        row = self.list.currentRow()
        if row >= 0:
            cue = self.cues[row]
            self.audio.play(
                [dict(transitions.plain(self.clip), start=0, track=0)],
                cue.start,
                cue.end - cue.start,
            )

    def listen_cut(self):
        try:
            self.valid()
            clip = dict(transitions.plain(self.clip), start=0, track=0)
            doc = core.edit(
                [clip],
                "sequence",
                indices=[0],
                shots=[[0, a, b] for a, b in self.pieces],
            )
            current = self.cues[self.list.currentRow()].start
            at = sum(max(0, min(current, b) - a) for a, b in self.pieces)
            self.audio.play(doc, max(0, at - self.fps), self.fps * 10)
        except ValueError as exc:
            self.error(str(exc))

    def set_busy(self, value):
        self.busy = value
        self.cancel.setVisible(value)
        for obj in (
            self.list,
            self.base,
            self.load,
            self.transcribe,
            self.mode,
            self.cloud,
        ):
            obj.setEnabled(not value)
        self.update_plan()

    def error(self, message):
        self.set_busy(False)
        self.status.setText(message)

    def abort(self):
        self.provider.stop()
        self.w.cancel("speechText")
        self.error("已停止。保留上次勾选，已发送的请求仍可能产生费用。")

    def request(self):
        try:
            self.audio.stop()
            self.valid()
            name = self.mode.currentText()
            data = {
                "sentences": [
                    {
                        "id": i + 1,
                        "text": cue.text,
                        "frames": cue.end - cue.start,
                        "omit": i in self.omitted,
                    }
                    for i, cue in enumerate(self.cues)
                ]
            }
            req, body = request_data(
                name,
                self.model.text().strip(),
                self.key.text().strip(),
                self.prompt.toPlainText(),
                data,
                dialogue=True,
            )
            review = SendReview(self, name, self.model.text(), body, dialogue=True)
            accepted = review.exec()
            review.deleteLater()
            if not accepted:
                self.status.setText("未发送对白，保留原有勾选。")
                return
            self.valid()
            self.set_busy(True)
            self.status.setText("正在等待选句建议，最长 60 秒…")
            self.provider.send(req, body)
        except ValueError as exc:
            self.error(str(exc))

    def receive(self, answer):
        try:
            self.valid()
            omitted = dialogue.decisions(answer, len(self.cues))
        except ValueError as exc:
            self.error(str(exc))
            return
        self.set_busy(False)
        self.set_omitted(omitted)
        if omitted:
            self.list.setCurrentRow(min(omitted))
        self.status.setText(
            f"AI 建议剪去 {len(omitted)} 句。可逐句改回或点「上一步」恢复，尚未应用。"
        )

    def save(self):
        path = QFileDialog.getSaveFileName(
            self, "按剪后工程时间码另存字幕", "", "SubRip (*.srt)"
        )[0]
        if not path:
            return
        try:
            self.valid()
            target = Path(path if path.lower().endswith(".srt") else path + ".srt")
            dialogue.write_srt(
                target,
                dialogue.remap(self.cues, self.pieces, self.clip["start"]),
                self.fps,
            )
            self.status.setText("已另存当前方案的字幕。后续更改勾选需重新另存。")
        except FileExistsError:
            self.error("文件已存在，请另选新文件名，不覆盖原字幕。")
        except (OSError, ValueError) as exc:
            self.error(str(exc))

    def apply_plan(self):
        try:
            self.valid()
            plan = {
                "steps": [
                    {"op": "sequence", "shots": [[1, a, b] for a, b in self.pieces]}
                ]
            }
            proposal = ai_edit.propose(self.source, (self.index,), plan)
            self.w.apply_proposal(self.source, (self.index,), proposal)
        except (ValueError, OSError) as exc:
            self.error(str(exc))
            return
        self.accept()
        self.w.line.setFocus()

    def done(self, result):
        self.audio.stop()
        self.provider.stop()
        self.w.cancel("speechText")
        self.key.setText("")
        self.prompt.clear()
        super().done(result)


def open_dialogue(w, parent=None):
    try:
        ids = ai_edit.targets(w.d, w.selection(), w.line.locked)
        if len(ids) != 1 or not w.d[ids[0]]["audio"]:
            raise ValueError("对白剪辑请单选带声音的视频或音频")
        if w.line.drag or w.view.origin:
            raise ValueError("请先结束拖动或按 Esc 取消")
    except ValueError as exc:
        w.note(str(exc))
        return
    if w.playing:
        w.seek(w.f)
    dlg = Dialogue(w, parent or w)
    if parent:
        dlg.accepted.connect(parent.accept)
    dlg.open()
    return dlg
