from copy import deepcopy
from pathlib import Path
import re

from PySide6.QtCore import Qt, QTimer, QSignalBlocker
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QListWidget,
    QVBoxLayout,
)
import core
import frei0r_host as host
from ai_ui import button, text
from basics_ui import EditDialog
from creative_ui import preview, show_image


class FilterDialog(EditDialog):
    def __init__(self, w):
        super().__init__(w, "frei0r 滤镜 · 独立 FFmpeg 进程")
        self.setFixedWidth(756)
        c = self.doc[self.index]
        self.at = max(c["start"], min(w.f, c["start"] + c["length"] - 1))
        self.previous = c.get("frei0r")
        self.rows = deepcopy(host.stack(c))
        self.raw = [", ".join(map(str, row["params"])) for row in self.rows]
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.render)
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.expired)
        top = QHBoxLayout()
        self.form.addLayout(top)
        left = QVBoxLayout()
        left.addWidget(text(f"合成预览   ·   第 {self.at} 帧", "section"))
        self.image = preview(432, 243)
        left.addWidget(self.image)
        top.addLayout(left)
        right = QVBoxLayout()
        top.addLayout(right, 1)
        self.head = text("", "section")
        right.addWidget(self.head)
        self.items = QListWidget()
        self.items.setAccessibleName("外部滤镜，按从上至下顺序处理")
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.items.setTextElideMode(Qt.ElideMiddle)
        right.addWidget(self.items, 1)
        self.items.currentRowChanged.connect(self.selection)
        controls = QHBoxLayout()
        right.addLayout(controls)
        self.up = button("上移", lambda: self.move_slot(-1))
        self.down = button("下移", lambda: self.move_slot(1))
        self.bypass = button("旁路", self.toggle)
        self.removeBtn = button("移除", self.remove)
        for b in (self.up, self.down, self.bypass, self.removeBtn):
            controls.addWidget(b)
        row = QHBoxLayout()
        self.form.addLayout(row)
        self.params = QLineEdit()
        self.params.setAccessibleName("选中滤镜的数值参数")
        self.params.setPlaceholderText("留空使用插件默认值")
        self.params.textChanged.connect(self.edit_params)
        self.paramLabel = text("参数 0–1 · 逗号分隔")
        self.paramLabel.setWordWrap(False)
        row.addWidget(self.paramLabel)
        row.addWidget(self.params, 1)
        self.chooseBtn = button("添加并授权…", lambda: self.choose(False))
        self.reauth = button("重新授权…", lambda: self.choose(True))
        row.addWidget(self.reauth)
        row.addWidget(self.chooseBtn)
        import theme

        risk = text("授权仅限本次运行。第三方 DLL 以当前用户权限执行，无安全沙箱。")
        risk.setStyleSheet(f"color: {theme.WARN};")
        self.form.addWidget(risk)
        self.footer()
        self.status.setTextFormat(Qt.PlainText)
        self.rebuild(0)
        self.refresh()

    def rebuild(self, i):
        with QSignalBlocker(self.items):
            self.items.clear()
            for k, item in enumerate(self.rows):
                digest = item["sha256"]
                state = "启用" if item["enabled"] else "旁路"
                self.items.addItem(f"{k + 1:02}    {state}    {host.name(digest)}")
                self.items.item(k).setToolTip("SHA-256  " + digest)
            self.items.setCurrentRow(min(i, len(self.rows) - 1))
        self.head.setText(f"处理顺序    {len(self.rows)} / {host.MAX_SLOTS}")
        self.chooseBtn.setEnabled(len(self.rows) < host.MAX_SLOTS)
        self.selection(self.items.currentRow())

    def selection(self, i):
        self.up.setEnabled(i > 0)
        self.down.setEnabled(0 <= i < len(self.rows) - 1)
        for b in (self.removeBtn, self.bypass, self.reauth, self.params):
            b.setEnabled(i >= 0)
        self.bypass.setText(
            "启用" if i >= 0 and not self.rows[i]["enabled"] else "旁路"
        )
        with QSignalBlocker(self.params):
            self.params.setText(self.raw[i] if i >= 0 else "")

    def edit_params(self, value):
        i = self.items.currentRow()
        if i >= 0:
            self.raw[i] = value
            self.refresh()

    def move_slot(self, delta):
        i = self.items.currentRow()
        j = i + delta
        if i >= 0 and 0 <= j < len(self.rows):
            for seq in (self.rows, self.raw):
                seq.insert(j, seq.pop(i))
            self.rebuild(j)
            self.refresh()

    def toggle(self):
        i = self.items.currentRow()
        if i >= 0:
            row = self.rows[i]
            row["enabled"] = not row["enabled"]
            self.rebuild(i)
            self.refresh()

    def remove(self):
        i = self.items.currentRow()
        if i >= 0:
            self.rows.pop(i)
            self.raw.pop(i)
            self.rebuild(i)
            self.refresh()

    def refresh(self):
        self.stop()
        self.applyBtn.setEnabled(False)
        self.status.setText("正在合成…")
        self.timer.start(160)

    def render(self):
        try:
            for i, (row, value) in enumerate(zip(self.rows, self.raw), 1):
                try:
                    row["params"] = (
                        [float(x) for x in re.split("[,，]", value)]
                        if value.strip()
                        else []
                    )
                    host.validate(dict(kind="video", frei0r=[row]))
                except ValueError:
                    raise ValueError(
                        f"第 {i} 个滤镜参数无效。请输入最多 32 个 0–1 的数值。"
                    )
            self.value = host.packed(self.rows)
            doc = core.edit(self.doc, "frei0r", self.index, value=self.value)
            cmd = core.command(doc, "-", 270, self.at, 1)
            self.timeout.start(8000)
            self.w.job("freiPreview", cmd, self.ready, self.failed)
        except (ValueError, OSError) as exc:
            self.failed(str(exc))

    def ready(self, data):
        self.timeout.stop()
        pix = QPixmap()
        if not pix.loadFromData(data):
            self.failed("解码失败")
            return
        show_image(self.image, pix)
        active = sum(item["enabled"] for item in self.rows)
        self.status.setText(
            f"已启用 {active} 个滤镜   ·   上下移动可调整处理顺序，旁路保留参数。"
            if self.rows
            else (
                "已清空滤镜，应用后生效。"
                if self.previous
                else "添加可信的单输入滤镜，授权后即可预览。"
            )
        )
        self.applyBtn.setEnabled(bool(self.rows or self.previous))

    def choose(self, existing=False):
        path = QFileDialog.getOpenFileName(
            self, "选择可信的 frei0r DLL", "", "frei0r (*.dll)"
        )[0]
        if not path:
            return
        try:
            digest, _ = host.identify(path)
            i = self.items.currentRow()
            if existing and (i < 0 or digest != self.rows[i]["sha256"]):
                raise ValueError("与所选滤镜的摘要不符，请选择原 DLL")
            box = QMessageBox(self)
            box.setWindowTitle("仅授权本次运行")
            box.setIcon(QMessageBox.Warning)
            box.setTextFormat(Qt.PlainText)
            box.setText(
                "允许 FFmpeg 执行此 DLL？只授权来源可信的文件。该进程没有安全沙箱。"
            )
            box.setInformativeText(
                f"{Path(path).resolve()}\nSHA-256\n{digest}\n授权在关闭程序后失效，取消编辑不会撤回授权。"
            )
            box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
            box.setDefaultButton(QMessageBox.Cancel)
            if box.exec() != QMessageBox.Yes:
                return
            host.enable(path, digest)
            if not existing:
                i = len(self.rows)
                self.rows.append(dict(sha256=digest, params=[], enabled=True))
                self.raw.append("")
            self.rebuild(i)
            self.refresh()
        except (ValueError, OSError) as exc:
            self.status.setText(str(exc))

    def expired(self):
        self.w.cancel("freiPreview")
        self.failed("预览超时，已停止子进程")

    def failed(self, message):
        self.timeout.stop()
        self.applyBtn.setEnabled(False)
        self.image.setText("无法预览滤镜")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setText(message[:145])
        self.status.setToolTip(message)

    def stop(self):
        self.w.cancel("freiPreview")
        self.timer.stop()
        self.timeout.stop()

    def done(self, result):
        self.stop()
        super().done(result)

    def submit(self):
        if self.value == self.previous and self.doc is self.w.d:
            self.w.seek(self.w.f)
            self.accept()
        else:
            self.commit("frei0r", value=self.value)


def open_filter(w):
    if w.freiAction.isEnabled() and not w.line.drag and not w.view.origin:
        if w.playing:
            w.seek(w.f)
        dialog = FilterDialog(w)
        dialog.open()
        return dialog
