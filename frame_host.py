"""One outstanding request per persistent worker. No plugin paths or project data."""

import json
import os
import struct
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal

from host_protocol import MAX_HEADER, PLUGIN, VERSION, packet, validate


class FrameHost(QObject):
    described = Signal(object)
    rendered = Signal(bytes)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.process = None
        self.seq = 0
        self.descriptor = None
        self.expected = None
        self.buffer = bytearray()
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.setInterval(5000)
        self.deadline.timeout.connect(
            lambda: self.fail("宿主响应超时，已终止，可重新自检")
        )

    def start(self):
        self.stop()
        self.process = p = QProcess(self)
        env = QProcessEnvironment()
        # Never inherit provider keys or third-party plugin search paths.
        for name in ("SystemRoot", "WINDIR"):
            if name in os.environ:
                env.insert(name, os.environ[name])
        p.setProcessEnvironment(env)
        worker = Path(__file__).resolve().with_name("crossfade_worker.py")
        p.setWorkingDirectory(str(worker.parent))
        p.readyReadStandardOutput.connect(lambda: self.receive(p))
        p.errorOccurred.connect(lambda _: self.lost(p))
        p.finished.connect(lambda *_: self.lost(p))
        p.start(
            sys.executable,
            ["--frame-worker"]
            if getattr(sys, "frozen", False)
            else ["-I", "-S", "-B", str(worker)],
        )
        if self.process is p:
            self.send({"op": "describe"})

    def send(self, fields, a=b"", b=b""):
        if self.process is None or self.expected is not None:
            raise ValueError("宿主未就绪或正在处理上一帧")
        self.seq += 1
        header = {**fields, "v": VERSION, "seq": self.seq}
        size = validate(header)
        if (
            not isinstance(a, bytes)
            or not isinstance(b, bytes)
            or len(a) != size
            or len(b) != size
        ):
            raise ValueError("两路画面字节数必须匹配尺寸")
        block = packet(header, a + b)
        self.expected = size
        self.deadline.start()
        if self.process.write(block) != len(block):
            self.fail("宿主写入失败")

    def render(self, a, b, width, height, frame, length, reverse=False):
        if self.descriptor is None:
            raise ValueError("请等待宿主完成握手")
        self.send(
            {
                "op": "render",
                "id": PLUGIN,
                "w": width,
                "h": height,
                "stride": width * 4,
                "frame": frame,
                "length": length,
                "reverse": reverse,
            },
            a,
            b,
        )

    def receive(self, p):
        if self.process is not p:
            return
        self.buffer.extend(bytes(p.readAllStandardOutput()))
        if self.expected is None or len(self.buffer) > 4 + MAX_HEADER + self.expected:
            self.fail("宿主返回了意外数据")
            return
        if len(self.buffer) < 4:
            return
        length = struct.unpack_from(">I", self.buffer)[0]
        total = 4 + length + self.expected
        if not 0 < length <= MAX_HEADER or len(self.buffer) > total:
            self.fail("宿主响应长度无效")
            return
        if len(self.buffer) < total:
            return
        try:
            reply = json.loads(self.buffer[4 : 4 + length])
            if not isinstance(reply, dict) or any(
                type(reply.get(k)) is not int or reply[k] != v
                for k, v in (
                    ("seq", self.seq),
                    ("v", VERSION),
                    ("bytes", self.expected),
                )
            ):
                raise ValueError
            if not self.expected:
                desc = reply.get("descriptor")
                if (
                    not isinstance(desc, dict)
                    or desc.get("id") != PLUGIN
                    or type(desc.get("version")) is not int
                    or desc.get("version") != 1
                    or type(desc.get("inputs")) is not int
                    or desc.get("inputs") != 2
                    or desc.get("format") != "RGBA8 premultiplied"
                    or not isinstance(desc.get("parameters"), list)
                    or len(desc["parameters"]) != 1
                ):
                    raise ValueError
                param = desc["parameters"][0]
                if (
                    not isinstance(param, dict)
                    or param.get("key") != "reverse"
                    or param.get("type") != "bool"
                    or param.get("default") is not False
                ):
                    raise ValueError
                self.descriptor = desc
        except (ValueError, RecursionError):
            self.fail("宿主协议或帧编号不匹配")
            return
        pixels = bytes(self.buffer[4 + length :])
        self.buffer.clear()
        self.expected = None
        self.deadline.stop()
        if pixels:
            self.rendered.emit(pixels)
        else:
            self.described.emit(self.descriptor)

    def lost(self, p):
        if self.process is p:
            self.fail("宿主异常退出，编辑器未加载插件，可重新自检")

    def fail(self, message):
        self.stop()
        self.failed.emit(message)

    def stop(self):
        self.deadline.stop()
        self.buffer.clear()
        self.expected = None
        self.descriptor = None
        p, self.process = self.process, None
        if p is not None:
            if p.state() != QProcess.NotRunning:
                p.kill()
                p.waitForFinished(500)
            p.deleteLater()
