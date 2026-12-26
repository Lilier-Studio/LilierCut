"""AI editing workbench. Nothing changes on the timeline until the explicit Apply action."""

import json
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)
import ai_edit
import core
from audition import Audition
from ai_provider import Planner, PROVIDERS, request_data
from timeline import tc
from workspace import Check, Choice, label


def text(value, role=""):
    item = label(value, role)
    item.setWordWrap(True)
    return item


def button(title, fn, primary=False):
    obj = QPushButton(title)
    obj.setAutoDefault(False)
    if primary:
        obj.setObjectName("primary")
    obj.clicked.connect(fn)
    return obj


def column(layout, stretch):
    item = QVBoxLayout()
    item.setSpacing(8)
    layout.addLayout(item, stretch)
    return item


class SendReview(QDialog):
    def __init__(self, parent, provider, model, body, *, dialogue=False):
        super().__init__(parent)
        self.setWindowTitle("确认发送 · 可能产生 API 费用")
        self.resize(540, 390)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.addWidget(text(f"发送至 {provider}  ·  {model}", "section"))
        layout.addWidget(
            text(
                "本次会发送下方所有对白文字、编号和指令，不附音视频或文件路径。请先确认有权分享这些文字。"
                if dialogue
                else "下方是将发送的指令和片段摘要。另附固定剪辑规则，不附媒体或文件名。请检查指令中是否含有个人信息。"
            )
        )
        payload = json.loads(json.loads(body)["messages"][1]["content"])
        self.details = QPlainTextEdit()
        self.details.setAccessibleName("本次请求内容")
        self.details.setReadOnly(True)
        self.details.setPlainText(json.dumps(payload, ensure_ascii=False, indent=2))
        layout.addWidget(self.details)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("发送一次")
        cancel = buttons.button(QDialogButtonBox.Cancel)
        cancel.setText("取消")
        cancel.setDefault(True)
        cancel.setFocus()
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class Assistant(QDialog):
    def __init__(self, w):
        super().__init__(w)
        self.w = w
        self.setWindowTitle("AI 剪辑 · 利莉尔")
        self.setObjectName("aiEditor")
        self.resize(858, 584)
        self.setMinimumSize(740, 488)
        self.source = None
        self.proposal = None
        self.draft = None
        self.draftSource = None
        self.plan = None
        self.pending = False
        self.provider = Planner(self)
        self.audio = Audition(w, self)
        self.provider.ready.connect(self.prepare)
        self.provider.failed.connect(self.fail)
        self.previewTimer = QTimer(self)
        self.previewTimer.setSingleShot(True)
        self.previewTimer.timeout.connect(self.render)
        self.frameToken = 0
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 16)
        outer.setSpacing(12)
        self.scope = text("", "section")
        top = QHBoxLayout()
        top.addWidget(self.scope, 1)
        self.dialogueBtn = button("对白剪辑…", self.open_dialogue)
        top.addWidget(self.dialogueBtn)
        outer.addLayout(top)
        split = QHBoxLayout()
        split.setSpacing(16)
        outer.addLayout(split, 1)
        left = column(split, 4)
        right = column(split, 6)
        left.addWidget(text("剪辑方式", "section"))
        self.mode = Choice()
        self.mode.setAccessibleName("剪辑方式")
        for title, key in [
            ("本地 · 缓推与淡入", "push"),
            ("本地 · 压缩长停顿", "pauses"),
            ("本地 · 每段取中间 2 秒", "montage"),
        ]:
            self.mode.addItem(title, key)
        self.mode.addItem("本地 · 配乐自动避让", "duck")
        self.mode.addItem("本地 · 检测并拆分镜头", "scenes")
        self.mode.addItem("本地 · 按镜头长度补转场", "cut_rhythm")
        for key in PROVIDERS:
            self.mode.addItem(key + " · 自然语言剪辑", key)
        left.addWidget(self.mode)
        self.info = text("")
        left.addWidget(self.info)
        self.settings = QWidget()
        fields = QFormLayout(self.settings)
        fields.setContentsMargins(0, 0, 0, 0)
        fields.setSpacing(8)
        self.model = QLineEdit()
        self.model.setMaxLength(96)
        self.model.setAccessibleName("模型 ID")
        fields.addRow("模型 ID", self.model)
        self.key = QLineEdit()
        self.key.setMaxLength(512)
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setAccessibleName("API Key，仅本次窗口使用")
        self.key.setPlaceholderText("仅本窗口使用，关闭即清空")
        fields.addRow("API Key", self.key)
        left.addWidget(self.settings)
        self.gaps = QWidget()
        form = QFormLayout(self.gaps)
        form.setContentsMargins(0, 0, 0, 0)
        self.minimum = QSpinBox()
        self.padding = QSpinBox()
        for obj, name, value, low, high in [
            (self.minimum, "最短停顿", 18, 6, 300),
            (self.padding, "两端各保留", 4, 0, 60),
        ]:
            obj.setAccessibleName(name)
            obj.setRange(low, high)
            obj.setValue(value)
            obj.setSuffix(" 帧")
            form.addRow(name, obj)
            obj.valueChanged.connect(self.invalidate)
        left.addWidget(self.gaps)
        self.duck = QWidget()
        form = QFormLayout(self.duck)
        form.setContentsMargins(0, 0, 0, 0)
        self.voice = Choice()
        self.voice.setAccessibleName("人声参考片段")
        self.voice.addItems(["片段 1", "片段 2"])
        self.voice.currentIndexChanged.connect(self.invalidate)
        form.addRow("人声参考", self.voice)
        self.level = QSpinBox()
        self.level.setAccessibleName("配乐压低至")
        self.level.setRange(0, 199)
        self.level.setValue(25)
        self.level.setSuffix(" %")
        self.level.valueChanged.connect(self.invalidate)
        form.addRow("配乐压低至", self.level)
        left.addWidget(self.duck)
        self.prompt = QPlainTextEdit()
        self.prompt.setAccessibleName("剪辑指令")
        self.prompt.setPlaceholderText(
            "例如：画面从 100% 缓推到 112%，前 15 帧淡入，有声音的片段音量降到 75%。"
        )
        self.exampleText = self.prompt.placeholderText()
        self.prompt.setTabChangesFocus(True)
        self.prompt.setMinimumHeight(72)
        left.addWidget(self.prompt, 1)
        self.examples = Choice()
        self.examples.setAccessibleName("填入示例指令")
        self.examples.addItems(
            ["填入示例指令…", "缓推、调色与音量", "按节奏取段", "压缩停顿并淡入"]
        )
        self.examples.activated.connect(self.example)
        left.addWidget(self.examples)
        self.targets = QListWidget()
        self.targets.setAccessibleName("所选片段，按起点排序")
        left.addWidget(self.targets, 1)
        self.analyze = Check("附上本地检测的切点（单段原速视频）")
        self.analyze.toggled.connect(self.invalidate)
        left.addWidget(self.analyze)
        self.privacy = text("")
        left.addWidget(self.privacy)
        self.generate = button("生成方案", self.generate_plan)
        left.addWidget(self.generate)
        right.addWidget(text("改动清单 · 确认前不改工程", "section"))
        self.steps = QListWidget()
        self.steps.setAccessibleName("改动清单，选择一项定位对比帧")
        self.steps.setWordWrap(True)
        self.steps.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.steps.setMinimumHeight(88)
        self.steps.currentRowChanged.connect(self.locate)
        right.addWidget(self.steps, 1)
        pictures = QHBoxLayout()
        pictures.setSpacing(8)
        self.images = []
        for name in ("当前工程", "应用后"):
            item = column(pictures, 1)
            item.addWidget(text(name, "section"))
            image = label("—", "aiFrame")
            image.setAlignment(Qt.AlignCenter)
            image.setAccessibleName(name + "预览")
            image.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            image.setFixedHeight(120)
            self.images.append(image)
            item.addWidget(image)
        right.addLayout(pictures)
        nav = QHBoxLayout()
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setAccessibleName("同帧对比位置")
        self.slider.valueChanged.connect(self.schedule)
        self.clock = label(tc(0, self.w.d), "data")
        nav.addWidget(self.slider, 1)
        nav.addWidget(self.clock)
        right.addLayout(nav)
        self.status = text("")
        self.status.setMinimumHeight(40)
        self.status.setAccessibleName("剪辑方案状态")
        outer.addWidget(self.status)
        footer = QHBoxLayout()
        self.revise = button("继续调整方案", self.revise_plan)
        footer.addWidget(self.revise)
        self.listenBefore = button("试听原版", lambda: self.listen(self.source))
        self.listenAfter = button(
            "试听方案", lambda: self.listen(self.proposal.document)
        )
        self.stopAudio = button("停止试听", lambda: self.audio.stop("试听已停止"))
        self.stopAudio.hide()
        self.audio.changed.connect(self.audio_state)
        for item in (self.listenBefore, self.listenAfter, self.stopAudio):
            footer.addWidget(item)
        footer.addStretch()
        self.discard = button("丢弃方案", self.discard_plan)
        self.closeBtn = button("关闭", self.reject)
        self.applyBtn = button("应用全部", self.apply_plan, True)
        for item in (self.discard, self.closeBtn, self.applyBtn):
            footer.addWidget(item)
        outer.addLayout(footer)
        self.mode.currentIndexChanged.connect(self.configure)
        for signal in (
            self.model.textChanged,
            self.key.textChanged,
            self.prompt.textChanged,
        ):
            signal.connect(self.invalidate)
        self.configure()
        self.sync()

    def example(self, index):
        if index:
            self.prompt.setPlainText(
                [
                    "所有画面缓推至 112%，对比度 108%，前 15 帧淡入，有声片段音量设为 75%。",
                    "同轨按顺序每个片段取中间 1 秒，最后一段取中间 2 秒，不足则保留整段，去掉空隙。",
                    "去掉内部停顿，保留其余内容，开头 10 帧画面淡入。 ",
                ][index - 1]
            )
            self.examples.setCurrentIndex(0)
            self.prompt.setFocus()

    def open_dialogue(self):
        from dialogue_ui import open_dialogue

        self.audio.stop()
        open_dialogue(self.w, self)

    def audio_state(self, message):
        self.stopAudio.setVisible(self.audio.active)
        self.listenBefore.setVisible(not self.audio.active)
        self.listenAfter.setVisible(not self.audio.active)
        if message:
            self.status.setText(message)

    def listen(self, doc):
        if self.proposal:
            self.audio.play(doc, self.slider.value(), core.canvas.rate(doc) * 10)

    def configure(self):
        self.reset()
        key = self.mode.currentData()
        remote = key in PROVIDERS
        self.key.setText("")
        self.prompt.clear()
        self.model.setText(PROVIDERS[key][1] if remote else "")
        self.analyze.setChecked(False)
        for obj in (
            self.settings,
            self.prompt,
            self.examples,
            self.revise,
            self.analyze,
        ):
            obj.setVisible(remote)
        self.targets.setMaximumHeight(46 if remote else 16777215)
        self.gaps.setVisible(key == "pauses")
        self.duck.setVisible(key == "duck")
        self.info.setText(
            {
                "push": "给每个画面添加缓推和淡入关键帧。缩放增加 12 个百分点，前 15 帧从透明淡入。",
                "scenes": "本地查找画面硬切，将单段原速视频按切点拆开，不丢帧。最多分析 10 分钟。闪光或快速运动可能被误判。",
                "cut_rhythm": "同轨连续片段按长度补缓动叠化。保留已有转场，跳过过短镜头；不分析剧情或节拍。",
                "duck": "选择两条轨道上的有声片段。按参考片段的音量变化，为另一段配乐写入自动压低和恢复关键帧，不识别说话内容。",
                "pauses": "按原声波形粗剪单片段内的低音量区间。保留两端余量并紧排，可能误剪轻声，请核对切点。",
                "montage": "按起点排序，同轨每段取中间最多 60 帧，从第一段起紧排。其他片段不移动。",
            }.get(
                key,
                "可组合调色、关键帧、内置效果、裁边、变速及同轨编排。模型看不到画面或对白。",
            )
        )
        self.privacy.setText(
            "仅发指令和摘要，不附媒体和路径。"
            if remote
            else "本地规则 · 不联网，不消耗 API 额度"
        )
        self.generate.setText("核对并请求方案…" if remote else "生成本地方案")
        self.status.setText("生成后可逐条查看改动，拖动滑块对比画面。")

    def sync(self):
        w = self.w
        try:
            ids = ai_edit.targets(w.d, w.selection(), w.line.locked)
            message = f"选中 {len(ids)} 段   ·   {core.canvas.rate(self.w.d)} fps   ·   片段按起点、轨道编号"
        except ValueError as exc:
            ids = ()
            message = str(exc)
        if (
            self.source is not None and (self.source is not w.d or self.indices != ids)
        ) or (
            self.draft is not None
            and (self.draftSource is not w.d or self.indices != ids)
        ):
            self.fail("工程、选择或轨道锁定已变化，旧方案已丢弃。")
        self.scope.setText(message)
        self.dialogueBtn.setEnabled(
            len(ids) == 1 and self.w.d[ids[0]]["audio"] and not self.pending
        )
        self.generate.setEnabled(bool(ids) and not self.pending)
        self.ids = ids
        self.targets.clear()
        for number, index in enumerate(ids, 1):
            c = w.d[index]
            self.targets.addItem(
                f"{number}   T{c['track'] + 1}    {tc(c['start'], self.w.d)}    {c['length']} 帧"
            )

    def reset(self, keep_draft=False):
        self.audio.stop()
        self.listenBefore.setEnabled(False)
        self.listenAfter.setEnabled(False)
        ids = getattr(self, "ids", ())
        self.dialogueBtn.setEnabled(
            len(ids) == 1 and ids[0] < len(self.w.d) and self.w.d[ids[0]]["audio"]
        )
        self.provider.stop()
        self.w.cancel("aiScenes")
        self.previewTimer.stop()
        self.frameToken += 1
        for i, image in enumerate(self.images):
            self.w.cancel(f"aiFrame{i}")
            image.setText("—")
        self.source = None
        self.pending = False
        self.proposal = None
        self.plan = None
        self.revise.setEnabled(False)
        if not keep_draft:
            self.draft = None
            self.draftSource = None
            self.prompt.setPlaceholderText(self.exampleText)
            if self.mode.currentData() in PROVIDERS:
                self.generate.setText("核对并请求方案…")
        self.steps.clear()
        self.clock.setText(tc(self.w.f, self.w.d))
        self.slider.setEnabled(False)
        self.applyBtn.setEnabled(False)
        self.discard.setEnabled(False)
        self.discard.setText("丢弃方案")
        self.generate.setEnabled(bool(getattr(self, "ids", ())))

    def revise_plan(self):
        if not self.proposal or self.mode.currentData() not in PROVIDERS:
            return
        self.draft = self.plan
        self.draftSource = self.source
        self.reset(keep_draft=True)
        self.prompt.clear()
        self.prompt.setPlaceholderText("例如：缩放改为 106%，保留其余操作。")
        self.prompt.setFocus()
        self.generate.setText("核对并请求调整…")
        self.discard.setEnabled(True)
        self.status.setText(
            "调整未应用的方案。下次请求会附上已校验的上版步骤，不发送聊天历史。"
        )

    def invalidate(self):
        if self.source is not None:
            self.fail("输入已变化，请重新生成。")

    def discard_plan(self):
        self.fail(
            "请求已取消，已发送的请求仍可能计费。"
            if self.provider.reply is not None
            else "操作已取消，工程未改变。"
        )

    def fail(self, reason):
        self.reset()
        self.status.setText(reason)

    def done(self, result):
        self.reset()
        self.key.setText("")
        self.prompt.clear()
        super().done(result)

    def generate_plan(self):
        self.reset(keep_draft=True)
        w = self.w
        try:
            if w.line.drag or w.view.origin:
                raise ValueError("请先结束拖动")
            if w.playing:
                w.seek(w.f)
            self.indices = ai_edit.targets(w.d, w.selection(), w.line.locked)
            self.source = w.d
            self.frame = w.f
            key = self.mode.currentData()
            if key == "scenes" or (key in PROVIDERS and self.analyze.isChecked()):
                if len(self.indices) != 1:
                    raise ValueError("镜头检测请单选一个原速视频片段")
                clip = w.d[self.indices[0]]
                args = ai_edit.scene_command(clip, core.canvas.rate(self.w.d))
                self.pending = True
                self.dialogueBtn.setEnabled(False)
                self.generate.setEnabled(False)
                self.discard.setEnabled(True)
                self.discard.setText("停止检测")
                self.status.setText("正在本地检测画面切换，尚未向外发送数据…")
                w.job(
                    "aiScenes",
                    args,
                    self.detected,
                    lambda _: self.fail("无法分析画面，请检查视频或 FFmpeg"),
                )
                return
            if key not in PROVIDERS:
                self.prepare(
                    ai_edit.recipe(
                        key,
                        w.d,
                        self.indices,
                        w.waves,
                        self.minimum.value(),
                        self.padding.value(),
                        self.voice.currentIndex() + 1,
                        self.level.value(),
                    )
                )
                return
            self.request_plan()
        except (ValueError, OSError) as exc:
            self.fail(str(exc))

    def detected(self, data):
        if self.source is None:
            return
        self.pending = False
        clip = self.source[self.indices[0]]
        try:
            cuts = ai_edit.scene_cuts(clip, data)
            if self.mode.currentData() == "scenes":
                self.prepare(ai_edit.split_scenes(clip, cuts))
            else:
                self.request_plan(cuts)
        except ValueError as exc:
            self.fail(str(exc))

    def request_plan(self, cuts=None):
        w = self.w
        key = self.mode.currentData()
        try:
            summary = ai_edit.summary(w.d, self.indices, w.f, w.waves)
            if cuts is not None:
                summary["clips"][0]["cuts"] = cuts
            req, body = request_data(
                key,
                self.model.text().strip(),
                self.key.text().strip(),
                self.prompt.toPlainText(),
                summary,
                self.draft,
            )
            review = SendReview(self, key, self.model.text(), body)
            accepted = review.exec()
            review.deleteLater()
            if not accepted or self.source is not w.d:
                self.fail("未发送请求。")
                return
            self.pending = True
            self.dialogueBtn.setEnabled(False)
            self.discard.setEnabled(True)
            self.discard.setText("停止请求")
            self.generate.setEnabled(False)
            self.status.setText(f"正在等待 {key} 返回剪辑方案… 最长 60 秒")
            self.provider.send(req, body)
        except (ValueError, OSError) as exc:
            self.fail(str(exc))

    def prepare(self, plan):
        if self.source is None:
            return
        self.pending = False
        try:
            self.proposal = ai_edit.propose(
                self.source, self.indices, plan, self.w.waves
            )
        except (ValueError, OSError) as exc:
            self.fail("无法生成方案 · " + str(exc))
            return
        result = self.proposal
        self.plan = plan
        self.draft = None
        self.draftSource = None
        self.prompt.setPlaceholderText(self.exampleText)
        self.revise.setEnabled(True)
        if self.mode.currentData() in PROVIDERS:
            self.generate.setText("核对并重新生成…")
        self.steps.addItems(result.lines)
        for i, line in enumerate(result.lines):
            self.steps.item(i).setToolTip(line)
        self.generate.setEnabled(True)
        self.discard.setEnabled(True)
        self.discard.setText("丢弃方案")
        self.applyBtn.setEnabled(True)
        self.dialogueBtn.setEnabled(
            len(self.indices) == 1 and self.source[self.indices[0]]["audio"]
        )
        self.listenBefore.setEnabled(any(c["audio"] for c in self.source))
        self.listenAfter.setEnabled(any(c["audio"] for c in result.document))
        self.slider.setEnabled(True)
        start = min(self.source[i]["start"] for i in self.indices)
        end = max(
            d[i]["start"] + d[i]["length"]
            for d, ids in (
                (self.source, self.indices),
                (result.document, result.selection),
            )
            for i in ids
        )
        self.slider.setRange(start, end - 1)
        self.slider.setValue(self.frame if start <= self.frame < end else start)
        self.schedule()
        self.status.setText(
            f"{len(result.lines)} 项变更说明   ·   工程总长 {tc(core.duration(self.source), self.w.d)} → {tc(core.duration(result.document), self.w.d)}   ·   可一次撤销\n从对比帧试听原版或方案，最长 10 秒。"
        )

    def locate(self, row):
        if self.proposal and 0 <= row < len(self.proposal.frames):
            self.slider.setValue(self.proposal.frames[row])

    def schedule(self):
        self.audio.stop()
        self.clock.setText(tc(self.slider.value(), self.w.d))
        self.frameToken += 1
        if self.proposal:
            for image in self.images:
                image.setText("合成中…")
            self.previewTimer.start(100)

    def render(self):
        if not self.proposal:
            return
        frame = self.slider.value()
        token = self.frameToken
        for i, doc in enumerate((self.source, self.proposal.document)):

            def show(data, image=self.images[i]):
                if token != self.frameToken:
                    return
                im = QImage.fromData(data)
                if im.isNull():
                    image.setText("预览失败")
                else:
                    image.setPixmap(
                        QPixmap.fromImage(im).scaled(
                            image.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
                        )
                    )

            if frame >= core.duration(doc):
                self.images[i].setText("已到片尾")
                continue
            visible = [c for c in doc if c["start"] <= frame < c["start"] + c["length"]]
            if not any(c["kind"] not in ("audio","sound") for c in visible):
                levels = [
                    f"T{c['track'] + 1}  音量 {core.value_at(c, frame, 'gain')}%"
                    for c in visible
                    if c["audio"]
                ]
                self.images[i].setText("\n".join(levels[:4]) or "该帧没有片段")
                continue
            try:
                args = core.command(doc, "-", 360, frame, 1)
                self.w.job(f"aiFrame{i}", args, show, lambda _, fn=show: fn(b""))
            except (ValueError, OSError):
                show(b"")

    def apply_plan(self):
        if not self.proposal:
            return
        try:
            self.w.apply_proposal(self.source, self.indices, self.proposal)
        except (ValueError, OSError) as exc:
            self.fail(str(exc))
            return
        self.accept()
        self.w.line.setFocus()


def open_assistant(w):
    if w.playing:
        w.seek(w.f)
    if w.assistant is None:
        w.assistant = Assistant(w)
    dlg = w.assistant
    dlg.reset()
    dlg.sync()
    dlg.configure()
    dlg.open()
