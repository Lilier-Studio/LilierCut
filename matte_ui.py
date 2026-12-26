"""Non-destructive mask preview on the selected project frame."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import core
from point_editor import PointEditor
import theme
from timeline import tc
from workspace import Check, Choice, Number, label


def show(w):
    if w.view.origin or w.line.drag or not w.matteAction.isEnabled():
        return
    if w.playing:
        w.seek(w.f)
    doc, index = w.d, w.i
    clip = doc[index]
    at = max(clip["start"], min(w.f, clip["start"] + clip["length"] - 1))
    current = clip.get("matte", {})
    dlg = QDialog(w)
    dlg.setWindowTitle("遮罩与色度键")
    layout = QVBoxLayout(dlg)
    layout.setSpacing(12)
    layout.setContentsMargins(16, 16, 16, 16)
    row = QHBoxLayout()
    row.setSpacing(16)
    layout.addLayout(row)
    preview = QLabel()
    preview.setAlignment(Qt.AlignCenter)
    preview.setFixedSize(480, 270)
    preview.setStyleSheet(f"background:{theme.BASE}")
    preview.setAccessibleName("合成预览 " + tc(at, w.d))
    path = PointEditor(
        current.get("points", [[170, 200], [830, 200], [830, 800], [170, 800]]),
        keys=w.shortcuts.keys,
    )
    row.addWidget(preview)
    right = QVBoxLayout()
    row.addLayout(right)
    form = QFormLayout()
    form.setSpacing(8)
    right.addLayout(form)
    mode = Choice()
    mode.setMinimumWidth(156)
    mode.setAccessibleName("遮罩类型")
    for kind, title in (
        ("rect", "矩形"),
        ("ellipse", "椭圆"),
        ("key", "色度键"),
        ("off", "移除遮罩"),
        ("path", "自由路径"),
    ):
        mode.addItem(title, kind)
    mode.setCurrentIndex(mode.findData(current.get("type", "ellipse")))
    form.addRow("类型", mode)
    row.insertWidget(0, path)
    fields = {}
    for k, title, lo, hi, default in (
        ("x", "中心 X", 0, 100, 50),
        ("y", "中心 Y", 0, 100, 50),
        ("width", "宽度", 1, 200, 70),
        ("height", "高度", 1, 200, 70),
        ("feather", "羽化", 0, 100, 10),
        ("similarity", "容差", 1, 100, 12),
        ("blend", "柔化", 0, 100, 6),
    ):
        field = Number()
        field.setAccessibleName(title)
        field.setRange(lo, hi)
        field.set_unit("%")
        field.setValue(current.get(k, default))
        fields[k] = field
        form.addRow(title, field)
    invert = Check("反转遮罩")
    invert.setChecked(current.get("invert", False))
    form.addRow("", invert)
    colors = QWidget()
    colorrow = QHBoxLayout(colors)
    colorrow.setContentsMargins(0, 0, 0, 0)
    color = QLineEdit(current.get("color", "#00FF00"))
    color.setFixedWidth(90)
    color.setAccessibleName("要移除的颜色 HEX")
    colorrow.addWidget(color)
    choose = QPushButton("取色…")
    choose.setAutoDefault(False)
    colorrow.addWidget(choose)

    def pick():
        value = QColorDialog.getColor(
            QColor(color.text()),
            dlg,
            "选择要移除的颜色",
            QColorDialog.DontUseNativeDialog,
        )
        if value.isValid():
            color.setText(value.name().upper())

    choose.clicked.connect(pick)
    form.addRow("移除色", colors)
    info = label("", "muted")
    info.setWordWrap(True)
    info.setFixedWidth(636)
    layout.addWidget(info)
    buttons = QDialogButtonBox(QDialogButtonBox.Cancel | QDialogButtonBox.Ok)
    ok = buttons.button(QDialogButtonBox.Ok)
    ok.setObjectName("confirm")
    ok.setText("应用")
    buttons.button(QDialogButtonBox.Cancel).setText("取消")
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    # Keep the editor-wide Cancel → Apply order while retaining native button roles.
    from PySide6.QtWidgets import QBoxLayout

    buttons.layout().setDirection(QBoxLayout.RightToLeft)
    layout.addWidget(buttons, 0, Qt.AlignRight)
    timer = QTimer(dlg)
    timer.setSingleShot(True)

    def params():
        kind = mode.currentData()
        if kind == "off":
            return None
        if kind == "path":
            return dict(
                type=kind,
                points=path.plot.points,
                invert=invert.isChecked(),
                feather=fields["feather"].value(),
            )
        if kind == "key":
            return dict(
                type=kind,
                color=color.text(),
                similarity=fields["similarity"].value(),
                blend=fields["blend"].value(),
            )
        return dict(
            type=kind,
            invert=invert.isChecked(),
            **{k: fields[k].value() for k in ("x", "y", "width", "height", "feather")},
        )

    def update():
        w.cancel("matte")
        ok.setEnabled(False)
        info.setText(tc(at, w.d) + "    正在合成…")
        kind = mode.currentData()
        editing = kind == "path"
        path.setVisible(editing)
        if editing and right.indexOf(preview) < 0:
            right.insertWidget(0, preview)
            preview.setFixedSize(288, 162)
        elif not editing and row.indexOf(preview) < 0:
            row.insertWidget(1, preview)
            preview.setFixedSize(480, 270)
        if editing and not path.plot.image:
            fetch_source()
        for k, field in fields.items():
            form.setRowVisible(
                field,
                (not editing or k == "feather")
                and kind != "off"
                and ((kind == "key") == (k in ("similarity", "blend"))),
            )
        form.setRowVisible(invert, kind in ("rect", "ellipse", "path"))
        form.setRowVisible(colors, kind == "key")
        dlg.adjustSize()
        timer.start(100)

    loading = False

    def fetch_source():
        nonlocal loading
        if loading:
            return
        loading = True

        def received(data):
            nonlocal loading
            loading = False
            pix = QPixmap()
            if pix.loadFromData(data):
                path.plot.image = pix
                path.plot.update()
            else:
                info.setText("底图不可用，请检查素材与解码器")

        try:
            w.job(
                "pathSource",
                core.command(doc, "-", 270, at, 1, matte_source=index),
                received,
                lambda _: received(b""),
            )
        except (OSError, ValueError):
            received(b"")

    def fail(message):
        preview.clear()
        ok.setEnabled(False)
        info.setText(message[:160])

    def ready(data):
        pix = QPixmap()
        if not pix.loadFromData(data):
            fail("无法生成预览，请检查素材")
            return
        preview.setPixmap(
            pix.scaled(preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        )
        changed = params() != clip.get("matte")
        info.setText(
            tc(at, w.d) + ("    合成预览" if changed else "    当前设置未改变")
        )
        if mode.currentData() == "path" and changed:
            info.setText(
                f"{tc(at, w.d)}   左侧为变换前底图，右侧为合成。单击在选中点之后插入，方向键微调。"
            )
        ok.setEnabled(changed)

    def render():
        try:
            doc2 = core.edit(doc, "matte", index, value=params())
            w.job("matte", core.command(doc2, "-", 270, at, 1), ready, fail)
        except (ValueError, OSError) as exc:
            fail(str(exc))

    path.changed.connect(update)
    timer.timeout.connect(render)
    mode.currentIndexChanged.connect(update)
    color.textChanged.connect(update)
    invert.toggled.connect(update)
    for field in fields.values():
        field.valueChanged.connect(update)
    update()
    accepted = dlg.exec()
    timer.stop()
    w.cancel("pathSource")
    w.cancel("matte")
    if accepted and ok.isEnabled() and w.d is doc and w.i == index:
        w.apply("matte", value=params())
    dlg.deleteLater()
