"""Inline model selection and non-blocking local jobs owned by the editor."""

from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget,
    QHBoxLayout,
    QVBoxLayout,
    QLineEdit,
    QProgressBar,
)
import speech_tools as speech
from ai_ui import button, text
from rail_files import FileStep
from analysis_jobs import Job


class Task(QWidget):
    def __init__(self, page, caption, fn, success):
        super().__init__(page)
        self.page = page
        self.callback = success
        self.rail = page.w.rail
        self.value = self.error = None
        box = QVBoxLayout(self)
        box.addStretch()
        self.label = text(caption)
        box.addWidget(self.label)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setAccessibleName(caption)
        box.addWidget(self.progress)
        self.stop = button("取消处理", self.reject)
        box.addWidget(self.stop, 0, Qt.AlignRight)
        box.addStretch()
        self.job = Job(self.rail, fn)
        self.rail.workers.add(self.job)
        self.job.progress.connect(self.report)
        self.job.done.connect(self.success)
        self.job.failed.connect(self.fail)
        self.job.finished.connect(self.rail.worker_done)
        self.job.finished.connect(self.complete)
        self.job.finished.connect(self.job.deleteLater)
        self.job.start()

    def complete(self):
        page = self.page
        if page.task is self:
            page.task = None
            page.pop()
            if self.error:
                page.status.setText(self.error)
            elif self.callback and self.value is not None:
                try:
                    self.callback(self.value)
                except (OSError, ValueError) as exc:
                    page.status.setText(str(exc)[:160])
            else:
                page.status.setText("已取消，保留原有内容。")

    def success(self, result):
        self.value = result

    def fail(self, message):
        self.error = message

    def report(self, value, total):
        self.progress.setRange(0, 1000)
        self.progress.setValue(round(1000 * value / max(total, 1)))

    def reject(self):
        self.cancel()
        self.label.setText("正在取消，请稍候…")
        self.stop.setEnabled(False)

    def cancel(self):
        self.callback = None
        self.job.requestInterruption()

    def dispose(self):
        if self.page.task is self:
            self.cancel()
            self.page.task = None

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.reject()
        else:
            super().keyPressEvent(event)


def run_task(page, caption, fn, success):
    if not page.task:
        page.task = Task(page, caption, fn, success)
        page.push(page.task)
        page.task.stop.setFocus()


class Model(QWidget):
    def __init__(self, page, name):
        super().__init__()
        self.page = page
        self.name = name
        self.root = page.w.root / "models"
        url, size, _ = speech.MODELS[name]
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(text(f"本地模型   ·   {size / 1e6:.0f} MB", "section"))
        self.path = QLineEdit()
        self.path.setAccessibleName("本地模型文件")
        self.path.setPlaceholderText(name)
        self.path.setToolTip(name)
        if (self.root / name).is_file():
            self.path.setText(str(self.root / name))
        box.addWidget(self.path)
        row = QHBoxLayout()
        row.addWidget(button("浏览…", self.browse))
        row.addWidget(button("下载并校验", self.download))
        box.addLayout(row)
        box.addWidget(
            text(f"下载来源 {url.split('/')[2]}，音视频仅在本机处理。", "muted")
        )

    def browse(self):
        suffix = ".bin" if self.name == speech.WHISPER else ".onnx"
        self.page.push(
            FileStep(
                self.page,
                "选择可信的本地模型",
                self.path.setText,
                suffix,
                initial=self.path.text(),
            )
        )

    def download(self):
        root, name = self.root, self.name
        run_task(
            self.page,
            "下载并校验模型",
            lambda p, c: speech.install(root, name, p, c),
            self.installed,
        )

    def installed(self, path):
        self.path.setText(str(path))
        self.page.status.setText("已校验本地模型，可以开始处理。")

    def process(self, caption, fn, success):
        model = Path(self.path.text().strip())
        if not model.is_file():
            self.page.status.setText("请先选择本地模型，或下载并校验。")
            self.path.setFocus()
            return
        run_task(self.page, caption, lambda p, c: fn(model, p, c), success)
