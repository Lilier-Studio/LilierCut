"""Short, cancellable local mix previews. No media is written to disk."""

from PySide6.QtCore import QBuffer, QIODevice, QObject, Signal
from PySide6.QtMultimedia import QAudio, QAudioFormat, QAudioSink, QMediaDevices

import core


class Audition(QObject):
    changed = Signal(str)

    def __init__(self, w, parent):
        super().__init__(parent)
        self.w = w
        self.buffer = QBuffer(self)
        self.sink = None
        self.job = "speechMix"
        self.active = False

    def stop(self, message=""):
        if not self.active:
            return
        self.active = False
        self.w.cancel(self.job)
        if self.sink:
            sink, self.sink = self.sink, None
            sink.stop()
            sink.deleteLater()
        self.buffer.close()
        self.buffer.setData(b"")
        self.changed.emit(message)

    def play(self, doc, start, count):
        self.stop()
        self.active = True
        try:
            args = core.command(
                doc,
                "-",
                start=start,
                count=min(
                    max(600, core.canvas.rate(doc) * 10),
                    count,
                    core.duration(doc) - start,
                ),
                audition=True,
            )
            self.changed.emit("正在合成试听…")
            self.w.job(
                self.job,
                args,
                self.output,
                lambda _: self.stop("声音合成失败，请检查音轨"),
            )
        except (ValueError, OSError) as exc:
            self.stop(str(exc))

    def output(self, data):
        if not self.active:
            return
        device = QMediaDevices.defaultAudioOutput()
        fmt = QAudioFormat()
        fmt.setSampleRate(48000)
        fmt.setChannelCount(2)
        fmt.setSampleFormat(QAudioFormat.Int16)
        if device.isNull() or not device.isFormatSupported(fmt) or not data:
            self.stop("无法试听，请检查音频设备或音轨")
            return
        self.buffer.setData(data)
        self.buffer.open(QIODevice.ReadOnly)
        sink = QAudioSink(device, fmt, self)
        self.sink = sink

        def state_changed(state):
            if self.sink is sink and state in (QAudio.IdleState, QAudio.StoppedState):
                self.stop("试听结束" if state == QAudio.IdleState else "音频设备已停止")

        sink.stateChanged.connect(state_changed)
        self.changed.emit("正在试听…")
        sink.start(self.buffer)
        if self.sink is sink and sink.state() == QAudio.StoppedState:
            self.stop("无法启动音频设备")
