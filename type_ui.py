"""Rich title layout, sharing a draft with the existing appearance / motion tabs."""

from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QFormLayout,
    QSlider,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
)

import layers
import text_render
from ai_ui import button, text
from basics_ui import number
from caption_tools import field, pick
from creative_ui import TitlePreview
from tool_rail import Form


class Lines(QPlainTextEdit):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.setTabChangesFocus(True)
        self.document().setDocumentMargin(1)
        self.setFixedHeight(max(56, 2 * self.fontMetrics().lineSpacing() + 16))
        self.setToolTip("回车换行，Ctrl+Enter 应用，Esc 放弃修改")

    def text(self):
        return self.toPlainText()

    def setText(self, s):
        self.setPlainText(s)

    def keyPressEvent(self, event):
        if (
            event.key() in (Qt.Key_Return, Qt.Key_Enter)
            and event.modifiers() == Qt.ControlModifier
        ):
            self.panel.commit()
        elif event.key() == Qt.Key_Escape:
            self.panel.reset()
        else:
            super().keyPressEvent(event)


class TitleStep(Form):
    def __init__(self, panel):
        super().__init__(panel.pages["style"])
        self.panel = panel

    def reject(self):
        self.panel.layoutPage = None
        style = self.panel.pages["style"]
        style.stack.setCurrentIndex(0)
        style.stack.removeWidget(self)
        self.deleteLater()
        self.origin.setFocus()


class ColorPage(TitleStep):
    def __init__(self, panel):
        super().__init__(panel)
        self.origin = panel.choose
        self.form.addWidget(text("文字颜色", "section"))
        self.swatch = QLabel()
        self.swatch.setAlignment(Qt.AlignCenter)
        self.swatch.setScaledContents(True)
        self.swatch.setFixedHeight(38)
        self.form.addWidget(self.swatch)
        self.body = field("#RRGGBB")
        self.body.setAccessibleName("十六进制颜色")
        self.body.setMaxLength(7)
        self.form.addWidget(self.body)
        self.channels = []
        color = QColor(panel.color.text())
        for name, value in zip(("红", "绿", "蓝"), color.getRgb()[:3]):
            row = QHBoxLayout()
            row.addWidget(text(name))
            slider = QSlider(Qt.Horizontal)
            slider.setAccessibleName(name + "色分量")
            slider.setRange(0, 255)
            box = number(name + "色分量", 0, 255, value)
            box.setFixedWidth(64)
            slider.setValue(value)
            self.channels.append(box)
            slider.valueChanged.connect(box.setValue)
            box.valueChanged.connect(slider.setValue)
            box.valueChanged.connect(self.mix)
            row.addWidget(slider, 1)
            row.addWidget(box)
            self.form.addLayout(row)
        self.applyBtn = button("更新颜色", self.keep, True)
        self.footer()
        self.body.textChanged.connect(self.sync)
        self.mix()

    def mix(self):
        color = QColor(*(b.value() for b in self.channels))
        with QSignalBlocker(self.body):
            self.body.setText(color.name().upper())
        pix = QPixmap(1, 1)
        pix.fill(color)
        self.swatch.setPixmap(pix)
        self.applyBtn.setEnabled(True)
        self.status.clear()

    def sync(self, value):
        color = QColor(value)
        if not (value.startswith("#") and len(value) == 7 and color.isValid()):
            self.applyBtn.setEnabled(False)
            self.status.setText("请使用 #RRGGBB 格式。")
            return
        for box, part in zip(self.channels, color.getRgb()):
            box.setValue(part)
        self.mix()

    def keep(self):
        self.panel.color.setText(self.body.text())
        self.reject()


class LayoutPage(TitleStep):
    def __init__(self, panel):
        super().__init__(panel)
        self.origin = panel.pages["style"].layoutButton
        left = self.form
        self.demo = TitlePreview(panel.w, self, self.options, "layout")
        self.demo.frame.setFixedHeight(132)
        left.addWidget(self.demo.frame)
        self.body = QPlainTextEdit(panel.text.text())
        self.body.setTabChangesFocus(True)
        self.body.setAccessibleName("多行文字")
        self.body.setFixedHeight(62)
        left.addWidget(self.body)
        form = QFormLayout()
        form.setSpacing(6)
        left.addLayout(form)
        self.fields = {
            "align": pick("文字对齐", text_render.ALIGN),
            "spacing": number("字间距", 0, 50, 0, " px"),
            "leading": number("额外行距", 0, 150, 20, " %"),
            "look": pick("花字与气泡", {**text_render.LOOKS, "plain": "沿用文字样式"}),
            "loop": pick("循环动画", text_render.LOOPS),
            "accent": field("要强调的词"),
            "ink": field("#RRGGBB"),
        }
        self.fields["accent"].setMaxLength(60)
        self.fields["ink"].setMaxLength(7)
        for title, (key, obj) in zip(
            ("对齐", "字间距", "额外行距", "花字", "循环", "强调文字", "强调颜色"),
            self.fields.items(),
        ):
            form.addRow(title, obj)
            v = panel.layout_options[key]
            if hasattr(obj, "currentData"):
                obj.setCurrentIndex(obj.findData(v))
                obj.currentIndexChanged.connect(self.sync)
            elif hasattr(obj, "value"):
                obj.setValue(v)
                obj.valueChanged.connect(self.sync)
            else:
                obj.setText(v)
                obj.textChanged.connect(self.sync)
        self.body.textChanged.connect(self.sync)
        self.message = self.status
        self.applyBtn = self.keep = button("更新草稿", self.accept, True)
        self.footer()
        self.sync()

    def options(self):
        args = self.panel.values()
        args["text"] = self.body.toPlainText()
        args["layout"] = {
            k: obj.currentData()
            if hasattr(obj, "currentData")
            else obj.value()
            if hasattr(obj, "value")
            else obj.text()
            for k, obj in self.fields.items()
        }
        return args

    def sync(self):
        try:
            args = self.options()
            layers.validate(layers.new("title", 0, 0, 1, **args))
            self.message.setText("更新后回到文字页应用。")
            self.keep.setEnabled(True)
            self.demo.changed()
        except ValueError as e:
            self.message.setText(str(e))
            self.keep.setEnabled(False)
            self.demo.changed(str(e))

    def showEvent(self, event):
        super().showEvent(event)
        self.sync()

    def accept(self):
        args = self.options()
        self.panel.layout_options = args["layout"]
        self.panel.text.setText(args["text"])
        self.panel.validate()
        self.reject()

    def reject(self):
        self.demo.stop()
        super().reject()

    def hideEvent(self, event):
        self.demo.stop()
        super().hideEvent(event)
