"""Local-first analysis settings, separate from projects and undo records."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QLineEdit,
    QLabel,
    QMessageBox,
    QProgressBar,
)
from workspace import Choice, Number, FocusedButton
import segmentation as ai
from analysis_jobs import Job
from vision_vault import credential


def options(w):
    settings = w.settings
    provider = settings.value("vision/provider", "本机")
    args = dict(
        device=settings.value("vision/device", "auto"),
        budget=int(settings.value("vision/budget", 2048)),
        root=w.root / "models",
    )
    if provider in ai.PROVIDERS:
        url, model = ai.PROVIDERS[provider]
        api = (
            ai.OpenAIVisionProvider
            if provider == "OpenAI"
            else ai.DeepSeekVisionProvider
        )
        args["cloud"] = api(
            settings.value(provider + "/base", url),
            settings.value(provider + "/model", model),
            int(settings.value("vision/timeout", 60)),
        )
    return args


class Settings(QDialog):
    def __init__(self, w):
        super().__init__(w)
        self.w = w
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle("智能抠像设置")
        self.resize(496, 465)
        self.task = None
        self.root = w.root / "models"
        outer = QVBoxLayout(self)
        form = QFormLayout()
        form.setHorizontalSpacing(16)
        outer.addLayout(form)

        def field(name, kind, items=()):
            obj = kind()
            if items:
                obj.addItems(items)
            obj.setAccessibleName(name)
            form.addRow(name, obj)
            self.form = form
            return obj

        self.device = field(
            "推理设备", Choice, ["自动 · 优先 DirectML", "CPU", "DirectML"]
        )
        self.device.setCurrentIndex(
            ["auto", "cpu", "gpu"].index(w.settings.value("vision/device", "auto"))
        )
        self.budget = field("显存预算（MB）", Number)
        self.budget.setRange(256, 65536)
        self.budget.setValue(int(w.settings.value("vision/budget", 2048)))
        self.budget.setToolTip(
            "用于选择推理设备，非显存硬上限。自动模式低于 768 / 2048 MB 时人像 / 物体使用 CPU。"
        )
        self.host = field(
            "权重来源", Choice, ["https://huggingface.co", "https://hf-mirror.com"]
        )
        self.buttons = []
        for title, names in (
            ("MODNet · 26 MB", list(ai.MODELS)[:1]),
            ("SAM 2.1 Tiny · 156 MB", list(ai.MODELS)[1:]),
        ):
            row = QHBoxLayout()
            add = FocusedButton("下载并校验")
            add.clicked.connect(lambda _, n=names: self.download(n))
            remove = FocusedButton("移除")
            remove.clicked.connect(lambda _, n=names: self.remove(n))
            state = QLabel()
            row.addWidget(state)
            self.buttons.append((add, remove, names, state))
            row.addWidget(add)
            row.addWidget(remove)
            form.addRow(title, row)
        self.info = QLabel(
            "Apache 2.0 权重，校验 SHA-256。下载、移除和删除凭据立即生效。"
        )
        self.info.setWordWrap(True)
        form.addRow(self.info)
        self.provider = field("目标理解", Choice, ["本机", *ai.PROVIDERS])
        self.base = field("Base URL", QLineEdit)
        self.model = field("图片模型", QLineEdit)
        self.key = field("API Key", QLineEdit)
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("留空沿用此地址的 Windows 凭据")
        self.timeout = field("请求超时（秒）", Number)
        self.timeout.setRange(5, 300)
        self.timeout.setValue(int(w.settings.value("vision/timeout", 60)))
        self.test = FocusedButton("测试图片输入")
        self.test.clicked.connect(self.connect_test)
        self.clear = FocusedButton("删除凭据")
        self.clear.clicked.connect(self.forget)
        row = QHBoxLayout()
        row.addWidget(self.test)
        row.addWidget(self.clear)
        form.addRow(row)
        self.provider.setCurrentText(w.settings.value("vision/provider", "本机"))
        self.provider.currentIndexChanged.connect(self.reset)
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        outer.addWidget(self.msg)
        self.progress = QProgressBar()
        self.progress.hide()
        outer.addWidget(self.progress)
        row = QHBoxLayout()
        self.closeButton = FocusedButton("关闭")
        self.closeButton.clicked.connect(self.reject)
        self.saveButton = FocusedButton("保存")
        self.saveButton.setObjectName("primary")
        self.saveButton.clicked.connect(self.save)
        row.addStretch()
        row.addWidget(self.closeButton)
        row.addWidget(self.saveButton)
        outer.addLayout(row)
        self.reset()

    def reset(self):
        p = self.provider.currentText()
        self.key.clear()
        for b in (self.base, self.key, self.model, self.timeout, self.test, self.clear):
            b.setEnabled(p in ai.PROVIDERS)
            title = self.form.labelForField(b)
            if title:
                title.setEnabled(b.isEnabled())
        url, model = ai.PROVIDERS.get(p, ("", ""))
        self.base.setText(self.w.settings.value(p + "/base", url))
        self.model.setText(self.w.settings.value(p + "/model", model))
        self.update_models()

    def update_models(self):
        for add, remove, names, state in self.buttons:
            exists = all((self.root / n).is_file() for n in names)
            state.setText("已下载" if exists else "未下载")
            add.setText("重新校验" if exists else "下载并校验")
            remove.setEnabled(exists and not self.task)
            add.setEnabled(not self.task)

    def forget(self):
        if (
            QMessageBox.question(
                self,
                "删除凭据",
                "移除此服务地址保存在 Windows 中的 API Key？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        ):
            try:
                credential(self.provider.currentText(), self.base.text().strip(), "")
            except ValueError as e:
                self.msg.setText(str(e))
            else:
                self.msg.setText("已删除凭据")

    def remove(self, names):
        if (
            QMessageBox.question(
                self,
                "移除本地模型",
                "移除权重文件？已生成的 Alpha 仍保留。",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        ):
            for name in names:
                (self.root / name).unlink(missing_ok=True)
            self.update_models()

    def save(self):
        p = self.provider.currentText()
        if p in ai.PROVIDERS:
            try:
                api = ai.VisionProvider(
                    self.base.text().strip(), self.model.text().strip()
                )
                if self.key.text():
                    if self.key.text() in api.base or self.key.text() in api.model:
                        raise ValueError("请从地址和模型名称移除密钥")
                    credential(p, api.base, self.key.text())
                self.key.clear()
                self.w.settings.setValue(p + "/base", api.base)
                self.w.settings.setValue(p + "/model", api.model)
            except ValueError as e:
                self.msg.setText(str(e))
                return
        for k, v in dict(
            provider=p,
            device=["auto", "cpu", "gpu"][self.device.currentIndex()],
            budget=self.budget.value(),
            timeout=self.timeout.value(),
        ).items():
            self.w.settings.setValue("vision/" + k, v)
        self.w.settings.sync()
        self.msg.setText("设置已保存")

    def connect_test(self):
        if self.task:
            return
        if self.key.text() or self.provider.currentText() != self.w.settings.value(
            "vision/provider"
        ):
            self.msg.setText("请先保存服务和凭据")
            return
        api = options(self.w).get("cloud")
        if not api or (api.base, api.model) != (self.base.text(), self.model.text()):
            self.msg.setText("请先保存当前地址及模型")
            return
        if (
            QMessageBox.question(
                self,
                "测试模型",
                f"向 {api.base} 发送一张合成色块及定位指令，可能产生费用。继续？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return

        def probe(progress, checkpoint):
            import numpy as np

            image = np.zeros((128, 128, 3), np.uint8)
            image[30:90, 30:90, 0] = 255
            api.predict(image, prompt="Find the red square")

        self.start(probe, "图片请求通过，已收到有效目标框")

    def download(self, names):
        host = self.host.currentText()
        self.start(
            lambda p, c: ai.install(self.root, names, p, c, host), "本地模型已校验"
        )

    def start(self, fn, success):
        job = self.task = Job(self, fn)
        self.progress.setRange(0, 0)
        self.progress.show()
        self.msg.setText("处理中…")
        self.closeButton.setText("取消任务")
        self.update_models()
        self.provider.setEnabled(False)
        self.test.setEnabled(False)
        self.saveButton.setEnabled(False)
        job.progress.connect(self.report)
        job.failed.connect(self.msg.setText)
        job.done.connect(lambda _: self.msg.setText(success))
        job.finished.connect(self.end)
        job.start()

    def report(self, n, total):
        self.progress.setMaximum(total)
        self.progress.setValue(n)

    def end(self):
        self.task.deleteLater()
        self.task = None
        self.closeButton.setText("关闭")
        self.provider.setEnabled(True)
        self.test.setEnabled(self.provider.currentIndex() > 0)
        self.saveButton.setEnabled(True)
        self.progress.hide()
        self.update_models()

    def reject(self):
        if self.task:
            self.task.requestInterruption()
        else:
            super().reject()
