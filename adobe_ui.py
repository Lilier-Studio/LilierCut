"""Local handoff to an installed Adobe host, with an explicit rendered return."""

import subprocess
import tempfile
from pathlib import Path

from PySide6.QtCore import QProcess, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QVBoxLayout

import adobe_bridge as bridge
import canvas
import core
from ai_ui import button, text
from timeline import tc
from workspace import Choice


class HostDialog(QDialog):
    def __init__(self, w, hint=""):
        super().__init__(w)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle("Adobe 外部宿主")
        self.setObjectName("aiEditor")
        self.setMinimumWidth(620)
        self.w = w
        self.doc = w.d
        self.ids = w.selection()
        self.folder = None
        self.busy = False
        if w.playing:
            w.seek(w.f)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        self.host = Choice()
        self.host.setAccessibleName("外部宿主")
        self.host.addItems([bridge.AE, bridge.PR])
        if Path(hint).suffix.lower() == ".prm":
            self.host.setCurrentIndex(1)
        layout.addWidget(self.host)
        self.install = text("")
        self.install.setTextFormat(Qt.PlainText)
        layout.addWidget(self.install)
        if Path(hint).suffix.lower() in (".prm", ".aex"):
            label = text("", "section")
            label.setTextFormat(Qt.PlainText)
            label.setText(
                "文件线索（请在宿主中选效果）  ·  "
                + label.fontMetrics().elidedText(Path(hint).name, Qt.ElideMiddle, 360)
            )
            label.setToolTip(hint)
            layout.addWidget(label)
        self.source = text("", "section")
        layout.addWidget(self.source)
        layout.addWidget(
            text(
                "逐段生成静音 MP4，透明处填黑。保留片段内效果，跳过其他轨道、字幕和原转场。"
            )
        )
        self.guide = text("")
        layout.addWidget(self.guide)
        self.status = text("")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setTextInteractionFlags(
            Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard
        )
        layout.addWidget(self.status)
        self.prepare = button("选择目录并生成…", self.generate, True)
        self.showFiles = button("打开文件夹", self.reveal)
        self.launch = button("启动宿主", self.start_host)
        row = QHBoxLayout()
        for b in (self.prepare, self.showFiles, self.launch):
            row.addWidget(b)
        layout.addLayout(row)
        layout.addSpacing(8)
        layout.addWidget(text("回导  ·  在宿主导出同帧率、同总帧数的视频", "section"))
        layout.addWidget(
            text("回导至上方空轨，保留原片和声音。关闭后可重选相同片段再回导。")
        )
        bottom = QHBoxLayout()
        self.closeBtn = button("关闭", self.reject)
        self.receive = button("回导渲染视频…", self.import_video)
        bottom.addWidget(self.closeBtn)
        bottom.addStretch()
        bottom.addWidget(self.receive)
        layout.addLayout(bottom)
        self.host.currentIndexChanged.connect(self.update_host)
        self.update_host()
        try:
            self.clips = bridge.selection(self.doc, self.ids)
            self.start = self.clips[0]["start"]
            self.lengths = [c["length"] for c in self.clips]
            self.fps = canvas.rate(self.doc)
            self.size_out = canvas.dimensions(self.doc, 1080)
            self.source.setText(
                f"T{self.clips[0]['track'] + 1}   ·   {tc(self.start, self.doc)}   ·   "
                f"{len(self.clips)} 段   ·   {sum(self.lengths)} 帧   ·   "
                f"{self.fps} fps   ·   {self.size_out[0]} × {self.size_out[1]}"
            )
        except ValueError as exc:
            self.source.setText(str(exc))
            self.prepare.setEnabled(False)
            self.receive.setEnabled(False)

    def update_host(self):
        self.target = self.host.currentText()
        self.exe = bridge.installed(self.target)
        self.install.setText(
            "已找到  ·  " + str(self.exe)
            if self.exe
            else "未检测到安装路径，生成后可在宿主中手动打开"
        )
        self.guide.setText(
            "运行 Lilier.jsx 后，在 AE 搜索已注册效果。新合成加入当前 AE 工程，可撤销。"
            if self.target == bridge.AE
            else "在 Premiere 用「文件 → 导入」打开 Lilier.xml，再从效果面板添加效果或转场。"
        )
        self.status.setText("插件由宿主识别和授权，扫描到的文件不一定提供画面效果。")
        self.status.setToolTip("")
        self.highlight(self.prepare)
        self.folder = None
        self.showFiles.setEnabled(False)
        self.launch.setEnabled(False)
        self.launch.setText(
            "在 AE 中运行脚本" if self.target == bridge.AE else "启动 Premiere"
        )

    def highlight(self, button):
        for item in (self.prepare, self.showFiles, self.launch, self.receive):
            item.setObjectName("primary" if item is button else "")
            item.style().unpolish(item)
            item.style().polish(item)
            item.update()

    def check_selection(self):
        w = self.w
        if (
            w.d is not self.doc
            or w.selection() != self.ids
            or w.line.drag
            or w.view.origin
        ):
            raise ValueError("请结束拖动并重新选择片段后打开此窗口")

    def generate(self):
        root = QFileDialog.getExistingDirectory(self, "保存交接文件到新子目录")
        if not root:
            return
        try:
            self.check_selection()
            self.folder = Path(tempfile.mkdtemp(prefix="Lilier-", dir=root))
        except (OSError, ValueError) as exc:
            self.status.setText(str(exc))
            return
        self.files = []
        self.highlight(self.prepare)
        self.showFiles.setEnabled(True)
        self.launch.setEnabled(False)
        self.set_busy(True)
        self.next_clip()

    def set_busy(self, busy):
        self.busy = busy
        for obj in (self.prepare, self.host, self.receive):
            obj.setEnabled(not busy)
        self.closeBtn.setText("取消生成并关闭" if busy else "关闭")

    def next_clip(self, _=None):
        i = len(self.files)
        try:
            if i < len(self.clips):
                path = self.folder / f"clip-{i + 1:02}.mp4"
                cmd = bridge.render_args(self.doc, self.clips[i], path)
                self.files.append(path)
                self.status.setText(f"正在生成第 {i + 1} / {len(self.clips)} 段…")
                self.w.job("adobeExport", cmd, self.next_clip, self.failed)
                return
            args = self.files, self.lengths, self.fps, self.size_out
            if self.target == bridge.AE:
                self.handoff = self.folder / "Lilier.jsx"
                self.contents = bridge.ae_script(*args).encode("utf-8-sig")
            else:
                self.handoff = self.folder / "Lilier.xml"
                self.contents = bridge.premiere_xml(*args)
            with self.handoff.open("xb") as stream:
                stream.write(self.contents)
        except (OSError, ValueError) as exc:
            self.failed(str(exc))
            return
        self.set_busy(False)
        self.launch.setEnabled(bool(self.exe))
        self.highlight(self.launch if self.exe else self.showFiles)
        self.status.setToolTip(str(self.handoff))
        self.status.setText(f"已生成 {self.handoff.name}   ·   {self.folder.name}")

    def failed(self, message):
        self.set_busy(False)
        self.status.setText(
            "生成失败，已停止。请检查输出目录和素材。\n" + message[:180]
        )

    def reveal(self):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder))):
            self.status.setText(f"无法打开文件夹，请手动打开 {self.folder}")

    def start_host(self):
        args = []
        try:
            if self.target == bridge.AE:
                if self.handoff.read_bytes() != self.contents:
                    raise ValueError("交接脚本已更改，请重新生成")
                args = ["-r", str(self.handoff)]
            if not QProcess.startDetached(str(self.exe), args)[0]:
                raise ValueError("无法启动宿主，请手动打开交接文件")
            if self.target == bridge.PR:
                self.reveal()
            self.highlight(self.receive)
        except (OSError, ValueError) as exc:
            self.status.setText(str(exc))

    def import_video(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择宿主渲染的视频",
            str(self.folder or ""),
            "视频 (*.mp4 *.mov *.mxf *.avi *.mkv)",
        )
        if not path:
            return
        try:
            self.check_selection()
            track = bridge.return_track(self.doc, self.clips, self.w.line.locked)
            media = core.probe(path, self.fps)
            if (
                media.get("cadence") != self.fps
                or media["length"] != sum(self.lengths)
                or media["kind"] != "video"
            ):
                raise ValueError(
                    f"请选择恒定 {self.fps} fps、共 {sum(self.lengths)} 帧的渲染视频"
                )
            if not self.w.apply(
                "add", path=path, start=self.start, track=track, gain=0
            ):
                raise ValueError(self.w.statusBar().currentMessage())
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            self.status.setText(str(exc))
            return
        self.w.note(f"已回导至 T{track + 1} · 原片段与声音已保留 · " + self.w.hint("undo", "撤销"))
        self.accept()

    def done(self, result):
        if self.busy:
            self.w.cancel("adobeExport")
        super().done(result)
