"""Draft-only caption transcription, translation and correction commands."""

from PySide6.QtCore import Qt
import re
import json

from PySide6.QtWidgets import (
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
)

import ai_provider
import canvas
import speech_tools as speech
import text_render
from ai_ui import button, text
from tool_rail import Form
from speech_ui import Model, run_task
from workspace import Check, Choice

LANGS = {
    "auto": "自动识别",
    "zh": "中文",
    "en": "英语",
    "ja": "日语",
    "ko": "韩语",
    "fr": "法语",
    "de": "德语",
    "es": "西班牙语",
}


def pick(title, items):
    obj = Choice()
    obj.setAccessibleName(title)
    for k, v in items.items():
        obj.addItem(v, k)
    return obj


def field(title):
    edit = QLineEdit()
    edit.setAccessibleName(title)
    edit.setPlaceholderText(title)
    return edit


def review(parent, rows):
    canvas.check_lane(rows, None)
    parent.rows = rows
    parent.rebuild(max(parent.current, 0))


class Step(Form):
    def __init__(self, parent, title):
        super().__init__(parent)
        self.owner = parent
        self.w = parent.w
        self.setAccessibleName(title)
        self.form.addWidget(text(title, "section"))

    def reject(self):
        self.owner.pop()

    def accept(self):
        review(self.owner, self.result_rows)
        self.owner.pop()


class Confirm(Step):
    def __init__(self, parent, title, message, action, callback):
        super().__init__(parent, title)
        self.form.addWidget(text(message))

        def accepted():
            parent.pop()
            callback()

        self.applyBtn = button(action, accepted, True)
        self.footer()


class Recognize(Step):
    def __init__(self, parent):
        super().__init__(parent, "识别工程混音")
        self.model = Model(self, speech.WHISPER)
        self.language = pick("原声语言", LANGS)
        self.dual = Check("同时译为英语")
        self.form.addWidget(self.language)
        self.form.addWidget(self.dual)
        self.form.addWidget(self.model)
        self.status.setText(
            f"识别成功后替换 CC{parent.lane + 1} 的 {len(parent.rows)} 句草稿。"
            if parent.rows
            else "遵循轨道静音与独奏，识别后可校对。"
        )
        self.applyBtn = button(
            "识别并替换" if parent.rows else "开始识别", self.submit, True
        )
        self.footer()

    def submit(self):
        doc = self.owner.doc
        language = self.language.currentData()
        dual = self.dual.isChecked()
        self.model.process(
            "本地识别工程混音" + ("并译为英文" if dual else ""),
            lambda model, p, c: speech.recognize(doc, model, language, dual, p, c),
            self.ready,
        )

    def ready(self, rows):
        if not rows:
            self.status.setText("没有识别到语音，请检查音轨。")
            return
        parent = self.owner
        parent.clock = {}
        review(parent, rows)
        parent.pop()
        parent.status.setText(f"已识别 {len(rows)} 句，请校对文字和时间再应用。")


def replace_rows(rows, source, replacement, terms):
    fixes = {}
    for line in terms.splitlines():
        if not line.strip():
            continue
        key, sep, val = line.partition("=")
        if not key.strip() or not sep or not val.strip():
            raise ValueError("词库每行使用「误写=正确写法」")
        fixes[key.strip()] = val.strip()
    if source:
        fixes[source] = replacement
    if not fixes or len(fixes) > 200 or any(len(x) > 100 for x in fixes):
        raise ValueError("请输入查找内容，词库最多 200 项，每项不超过 100 字")
    pattern = re.compile("|".join(map(re.escape, sorted(fixes, key=len, reverse=True))))
    result = [[a, b, pattern.sub(lambda m: fixes[m.group()], s)] for a, b, s in rows]
    canvas.check_lane(result, None)
    return result


class Proofread(Step):
    def __init__(self, parent):
        super().__init__(parent, "批量校对 · 本轨")
        self.source = parent.rows
        box = self.form
        row = QFormLayout()
        self.find = field("查找")
        self.replace = field("替换为（留空删除）")
        row.addRow("查找", self.find)
        row.addRow("替换为", self.replace)
        box.addLayout(row)
        box.addWidget(text("专有词库    每行一组「误写=正写」"))
        self.terms = QPlainTextEdit()
        self.terms.setAccessibleName("本机专有词库")
        self.terms.setTabChangesFocus(True)
        self.terms.setPlaceholderText("例如    利利尔=利莉尔")
        self.terms.setFixedHeight(60)
        self.terms.setPlainText(self.w.settings.value("captions/terms", ""))
        box.addWidget(self.terms)
        self.save = Check("采用时将词库保存在本机")
        box.addWidget(self.save)
        self.preview = QListWidget()
        self.preview.setWordWrap(True)
        self.preview.setMinimumHeight(100)
        self.preview.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.preview.setTextElideMode(Qt.ElideNone)
        self.preview.setAccessibleName("校对前后对比")
        box.addWidget(self.preview)
        self.msg = self.status
        self.applyBtn = self.ok = button("采用修改", self.submit, True)
        self.footer()
        for obj in (self.find, self.replace, self.terms):
            obj.textChanged.connect(self.sync)
        self.sync()

    def sync(self):
        self.ok.setEnabled(False)
        self.preview.clear()
        self.ok.setText("采用修改")
        try:
            self.result_rows = replace_rows(
                self.source,
                self.find.text(),
                self.replace.text(),
                self.terms.toPlainText(),
            )
            for i, (before, after) in enumerate(zip(self.source, self.result_rows), 1):
                if before != after:
                    self.preview.addItem(f"{i}    {before[2]}\n→    {after[2]}")
            self.msg.setText(f"将修改 {self.preview.count()} 句")
            self.ok.setEnabled(bool(self.preview.count()))
            self.ok.setText(f"替换 {self.preview.count()} 句")
        except ValueError as e:
            self.msg.setText(str(e))

    def submit(self):
        if self.save.isChecked():
            self.w.settings.setValue("captions/terms", self.terms.toPlainText())
        self.accept()


def translated(rows, response, both):
    data = response.get("lines") if isinstance(response, dict) else None
    if (
        not isinstance(data, list)
        or len(data) != len(rows)
        or not all(isinstance(v, str) and v.strip() for v in data)
    ):
        raise ValueError("返回句数或格式异常，未更改字幕")
    out = [
        [a, b, (s + "\n" if both else "") + val.strip()]
        for (a, b, s), val in zip(rows, data)
    ]
    canvas.check_lane(out, None)
    return out


class Translate(Step):
    def __init__(self, parent):
        super().__init__(parent, "云端翻译与智能校对")
        self.source = parent.rows
        self.provider = ai_provider.Planner(self)
        box = self.form
        grid = QFormLayout()
        box.addLayout(grid)
        self.mode = pick(
            "处理方式",
            {"both": "原文与译文", "only": "只保留译文", "fix": "只校对错别字"},
        )
        self.target = pick("目标语言", {k: v for k, v in LANGS.items() if k != "auto"})
        self.target.setCurrentIndex(1)
        self.service = pick("服务", {n: n for n in ai_provider.PROVIDERS})
        self.model = field("模型 ID")
        self.key = field("API Key")
        self.key.setEchoMode(QLineEdit.Password)
        for name, obj in zip(
            ("处理", "目标语言", "服务", "模型", "密钥"),
            (self.mode, self.target, self.service, self.model, self.key),
        ):
            grid.addRow(name, obj)
        self.msg = self.status
        self.msg.setText(
            f"发送前可核对本轨 {len(parent.rows)} 句字幕。只发送文本，密钥不保存。"
        )
        self.applyBtn = self.send = button("核对请求", self.request, True)
        self.footer()
        self.provider.ready.connect(self.receive)
        self.provider.failed.connect(self.fail)
        self.service.currentIndexChanged.connect(self.refresh)
        self.mode.currentIndexChanged.connect(
            lambda: self.target.setEnabled(self.mode.currentData() != "fix")
        )
        self.refresh()

    def refresh(self):
        self.key.clear()
        self.model.setText(ai_provider.PROVIDERS[self.service.currentText()][1])

    def request(self):
        try:
            provider = self.service.currentText()
            model = self.model.text().strip()
            instruction = (
                "只修正错别字，保留原语言和语气"
                if self.mode.currentData() == "fix"
                else "将每句翻译成" + self.target.currentText()
            )
            req, body = ai_provider.request_data(
                provider,
                model,
                self.key.text().strip(),
                instruction,
                {"lines": [s for _, _, s in self.source]},
                captions=True,
            )

            def send():
                self.key.clear()
                self.busy(True)
                self.msg.setText("等待回复，取消会终止本次请求。")
                self.provider.send(req, body)

            step = Confirm(
                self,
                "确认发送",
                f"发送至 {provider} · {model}，可能产生 API 费用。请确认有权分享下列文字。",
                "发送一次",
                send,
            )
            step.details = QPlainTextEdit()
            step.details.setReadOnly(True)
            step.details.setAccessibleName("本次请求内容")
            step.details.setMinimumHeight(142)
            payload = json.loads(json.loads(body)["messages"][1]["content"])
            step.details.setPlainText(json.dumps(payload, ensure_ascii=False, indent=2))
            step.form.addWidget(step.details)
            self.push(step)
            step.cancelBtn.setFocus()
        except ValueError as e:
            self.fail(str(e))

    def busy(self, on):
        for obj in (
            self.mode,
            self.target,
            self.service,
            self.key,
            self.model,
            self.send,
        ):
            obj.setEnabled(not on)
        self.target.setEnabled(not on and self.mode.currentData() != "fix")

    def fail(self, msg):
        self.busy(False)
        self.msg.setText(msg)

    def receive(self, response):
        try:
            self.result_rows = translated(
                self.source, response, self.mode.currentData() == "both"
            )
            self.accept()
        except ValueError as e:
            self.fail(str(e))

    def dispose(self):
        self.provider.stop()
        self.key.clear()
        super().dispose()


def align(parent):
    try:
        canvas.check_lane(parent.rows, None)
    except ValueError as e:
        parent.status.setText(str(e)[:130])
        return

    def ready(clock):
        parent.clock = clock
        if not parent.motion.currentIndex():
            parent.motion.setCurrentIndex(1)
        parent.sync()
        parent.status.setText(
            f"已估算 {len(clock)} 句逐字节奏，时间范围改变后请重新分析。"
        )

    doc, rows = parent.doc, parent.rows
    run_task(
        parent,
        "分析工程混音中的停顿",
        lambda p, c: speech.analyze_speech(doc, rows, p, c),
        ready,
    )


def tools(parent):
    row = QHBoxLayout()
    parent.recognize = button("识别全片", lambda: parent.push(Recognize(parent)))
    parent.recognize.setToolTip("本地 Whisper 识别工程混音，遵循轨道静音与独奏")
    parent.translate = button("翻译校对", lambda: parent.push(Translate(parent)))
    parent.proof = button("查找替换", lambda: parent.push(Proofread(parent)))
    for item in (parent.recognize, parent.proof, parent.translate):
        row.addWidget(item)
    parent.form.addLayout(row)
    parent.alignBtn = button("跟随语音", lambda: align(parent))
    parent.alignBtn.setToolTip("根据混音中的停顿调整本轨逐字节奏。对白轨独奏时更准确。")
    parent.motion = pick("逐字动效", text_render.MOTIONS)
    parent.motion.setToolTip("整轨按字数均分，点击跟随语音可根据混音中的停顿对齐")
    parent.look = pick("花字与气泡", text_render.LOOKS)
