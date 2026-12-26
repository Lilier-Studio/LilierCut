"""Entry points for local layer tools. Load numerical libraries only when needed."""

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QHBoxLayout,
)
from workspace import Choice, Check, FocusedButton


def install(w):
    def open_studio(page):
        if w.line.drag or w.view.origin or not w.maskStudio.isEnabled():
            return
        if w.playing:
            w.seek(w.f)
        from studio_workspace import Studio

        dialog = Studio(w, page)
        dialog.open()

    w.maskStudio.clicked.connect(lambda: open_studio(0))
    w.layerMenu.addSeparator()
    w.openMasks = w.layerMenu.addAction("蒙版与抠像…", w.maskStudio.click)
    w.trackingAction = w.layerMenu.addAction("运动追踪…", lambda: open_studio(1))
    w.bindAction = w.layerMenu.addAction("父级与追踪绑定…", lambda: binding(w))

    def settings():
        from vision_ui import Settings

        Settings(w).open()

    w.effectMenu.addAction("智能抠像设置…", settings)


def binding(w):
    import motion

    dlg = QDialog(w)
    dlg.setWindowTitle("父级与追踪绑定")
    form = QFormLayout(dlg)
    c = w.d[w.i]
    pick = Choice()
    pick.setAccessibleName("父图层或追踪器")
    pick.addItem("无父级", None)
    parent = c.get("parent", {})
    for i, peer in enumerate(w.d):
        if i == w.i or peer["kind"] in ("sound", "audio"):
            continue
        for uid in [None, *peer.get("trackers", {})]:
            title = f"T{peer['track'] + 1} · {peer['path'].split('/')[-1].split(chr(92))[-1][:22]}"
            if uid:
                title += (
                    " · " + motion.MODES[peer["trackers"][uid]["mode"]] + " " + uid[:5]
                )
            pick.addItem(title, (i, uid))
            if (
                parent
                and parent["id"] == peer.get("uid")
                and parent.get("tracker") == uid
            ):
                pick.setCurrentIndex(pick.count() - 1)
    form.addRow("父级", pick)
    checks = []
    row = QHBoxLayout()
    for name, key in zip(("位置", "旋转", "缩放"), motion.CHANNELS):
        box = Check(name)
        box.setChecked(key in parent.get("channels", motion.CHANNELS))
        checks.append(box)
        row.addWidget(box)
    form.addRow("绑定通道", row)
    keep = Check("绑定保留偏移，解绑保留当前世界变换")
    keep.setChecked(True)
    form.addRow(keep)
    bake = FocusedButton("将当前绑定转换为逐帧关键帧")
    form.addRow(bake)
    bake.setEnabled(bool(parent))
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    form.addRow(buttons)
    msg = QLabel()
    form.addRow(msg)

    def apply(convert=False):
        value = pick.currentData()
        if convert:
            ok = w.apply("bake")
        elif value:
            i, tracker = value
            channels = [k for k, b in zip(motion.CHANNELS, checks) if b.isChecked()]
            ok = w.apply(
                "bind",
                target=i,
                tracker=tracker,
                keep=keep.isChecked(),
                frame=w.f,
                channels=channels,
            )
        else:
            ok = w.apply("unbind", keep=keep.isChecked(), frame=w.f)
        if ok:
            dlg.accept()
        else:
            msg.setText("未应用，请检查是否成环、超出参数范围或没有变化")

    bake.clicked.connect(lambda: apply(True))
    buttons.accepted.connect(lambda: apply())
    buttons.rejected.connect(dlg.reject)
    dlg.exec()
