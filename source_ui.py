"""First-run AI device selection for the Windows source launcher."""

import json
import os
import subprocess
import sys

from PySide6.QtCore import QProcess, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

import theme
from gpu_probe import TARGET
from launch_source import ENV, MARK, PY, ROOT

CHOICE = ENV / "ai-device.txt"


def saved():
    try:
        value = CHOICE.read_text("utf8").strip()
        return value if value in ("gpu", "cpu") else None
    except (OSError, UnicodeError):
        return None


class DeviceDialog(QDialog):
    def __init__(self, previous=None):
        super().__init__()
        self.setWindowTitle("利莉尔 Cut · AI 加速设置")
        self.setMinimumWidth(460)
        self.device = None
        self.closing = False
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self.read)
        self.process.finished.connect(self.probe_finished)
        self.process.errorOccurred.connect(self.failed)
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(self.timeout)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        title = QLabel("使用显卡加速 AI 抠像？")
        title.setStyleSheet(f"font-size:16px;font-weight:bold;color:{theme.TEXT}")
        layout.addWidget(title)
        body = QLabel(
            "启用 GPU 会先检测显卡。若缺少 DirectML 组件，将从 PyPI 下载约 24\u00a0MB 的运行包。使用 CPU 可跳过检测和下载。"
        )
        body.setWordWrap(True)
        layout.addWidget(body)
        layout.addWidget(QLabel("此选择不改变视频编解码，也不会下载模型或驱动。"))
        self.status = QLabel(
            {"gpu": "上次选择了 GPU。", "cpu": "上次选择了 CPU。"}.get(
                previous, "以后可双击「AI 加速设置.cmd」更改。"
            )
        )
        self.status.setWordWrap(True)
        self.status.setStyleSheet(f"color:{theme.VALUE}")
        layout.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setAccessibleName("GPU 组件检查与下载")
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 0)
        self.bar.setFixedHeight(4)
        self.bar.hide()
        layout.addWidget(self.bar)
        layout.addSpacing(4)
        row = QHBoxLayout()
        self.cancel = QPushButton("取消")
        self.cpu = QPushButton("使用 CPU")
        self.gpu = QPushButton("启用 GPU")
        self.gpu.setObjectName("primary")
        for b in (self.cancel, self.cpu, self.gpu):
            b.setAutoDefault(True)
            row.addWidget(b)
            if b is self.cancel:
                row.addStretch()
        layout.addLayout(row)
        self.cancel.clicked.connect(self.reject)
        self.cpu.clicked.connect(lambda: self.choose("cpu"))
        self.gpu.clicked.connect(lambda: self.start(True))
        self.cpu.setFocus()

    def choose(self, device):
        self.device = device
        self.accept()

    def busy(self, active):
        self.cpu.setEnabled(not active)
        self.gpu.setEnabled(not active)
        self.bar.setVisible(active)
        if active:
            self.cancel.setFocus()
        else:
            self.cpu.setFocus()

    def start(self, allow_download):
        if self.process.state() != QProcess.NotRunning:
            return
        self.closing = False
        self.expired = False
        self.busy(True)
        self.status.setText("正在检测显卡…")
        args = ["-E", "-s", "-X", "utf8", "-u", str(ROOT / "gpu_probe.py")]
        if allow_download:
            args.append("--enable")
        self.process.start(str(PY), args)
        self.deadline.start(180000)

    def read(self):
        while self.process.canReadLine():
            self.status.setText(
                bytes(self.process.readLine()).decode("utf8", "replace").strip()
            )

    def timeout(self):
        self.expired = True
        self.process.kill()

    def failed(self, error):
        if error == QProcess.FailedToStart:
            self.deadline.stop()
            self.status.setText("无法启动检测程序。请修复基础环境或使用 CPU。")
            self.busy(False)

    def probe_finished(self, code, exit_status):
        self.deadline.stop()
        self.read()
        if self.closing:
            return
        if code == 0 and exit_status == QProcess.NormalExit:
            self.choose("gpu")
            return
        if self.expired or exit_status != QProcess.NormalExit:
            self.status.setText("检测超时或意外停止。可重试或使用 CPU。")
        self.gpu.setText("重试 GPU")
        self.busy(False)

    def reject(self):
        self.closing = True
        self.deadline.stop()
        if self.process.state() != QProcess.NotRunning:
            self.process.kill()
            self.process.waitForFinished(3000)
        super().reject()


def environment(device):
    media = json.loads(MARK.read_bytes())["media"]
    env = dict(
        os.environ,
        PATH=media + os.pathsep + os.environ.get("PATH", ""),
        PYTHONNOUSERSITE="1",
        PYTHONUTF8="1",
    )
    env.pop("PYTHONHOME", None)
    env.pop("PYTHONPATH", None)
    if device == "gpu":
        env["PYTHONPATH"] = str(TARGET)
    return env


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(theme.STYLE)
    previous = saved()
    settings = "--settings" in sys.argv
    device = previous
    if settings or previous is None:
        dialog = DeviceDialog(previous)
        if not dialog.exec():
            return
        device = dialog.device
    elif previous == "gpu":
        # No first-run prompt or network on subsequent starts. Reopen choices
        # if the hardware, driver or local provider changed.
        try:
            subprocess.run(
                [PY, "-E", "-s", "-X", "utf8", ROOT / "gpu_probe.py"],
                creationflags=subprocess.CREATE_NO_WINDOW,
                check=True,
                timeout=15,
            )
        except (OSError, subprocess.SubprocessError):
            dialog = DeviceDialog(previous)
            dialog.status.setText("GPU 复检未通过。可重新检测并补装组件，或使用 CPU。")
            if not dialog.exec():
                return
            device = dialog.device
    try:
        subprocess.Popen(
            [PY.with_name("pythonw.exe"), "-s", ROOT / "app.py"],
            cwd=ROOT,
            env=environment(device),
        )
        if previous != device:
            CHOICE.write_text(device, encoding="utf8")
    except (OSError, KeyError, ValueError) as error:
        QMessageBox.critical(None, "启动或保存设置失败", str(error))


if __name__ == "__main__":
    main()
