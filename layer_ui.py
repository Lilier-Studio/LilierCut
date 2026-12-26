"""Native sequence, audio bus and overlay editing commands."""

from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QSizePolicy,
)

import core
import layers
from workspace import Choice, Number, action, label


def install(w, menu):
    import presets

    w.effectMenu.addSeparator()
    from frei0r_ui import open_filter

    import creative_ui

    w.templates = {}
    w.packAction = action(
        w.effectMenu, "载入模板包…", None, lambda: creative_ui.load_templates(w)
    )
    w.freiAction = action(w.effectMenu, "frei0r 滤镜…", None, lambda: open_filter(w))
    w.savePreset = action(
        w.effectMenu, "另存效果组合…", None, lambda: presets.choose(w, True)
    )
    w.loadPreset = action(
        w.effectMenu, "追加效果组合…", None, lambda: presets.choose(w)
    )
    bar = w.layerMenu = menu.addMenu("图层")

    def bind(title, key, fn):
        a = action(bar, title, key, fn)
        a.setShortcutContext(Qt.WidgetShortcut)
        a.setAutoRepeat(False)
        w.line.addAction(a)
        return a

    w.nullLayer = bind("添加空对象", None, lambda: create(w, "null"))
    w.adjustLayer = bind("添加调整图层", "adjustment", lambda: create(w, "adjustment"))
    w.titleLayer = bind("添加文字…", "title", lambda: create(w, "title"))
    w.soundLayer = bind("添加音效…", None, lambda: creative_ui.show(w, "sound"))
    w.shapeLayer = bind("添加图形…", None, lambda: create(w, "shape"))
    import matte_ui

    w.matteAction = bind("遮罩与色度键…", "matte", lambda: matte_ui.show(w))
    w.pngSequence = bind("导入 PNG 序列…", None, lambda: png(w))
    w.fileMenu.addAction(w.pngSequence)
    bar.addSeparator()
    w.nestLayer = bind("预合成为复合片段", "nest", lambda: w.apply("nest"))
    w.editLayer = bind("编辑图层内容…", "edit_layer", lambda: edit_content(w))
    w.expandLayer = bind("展开复合片段…", "expand", lambda: expand(w))
    bar.addSeparator()
    w.mixes = {}
    for op, title in (("mute", "静音"), ("solo", "独奏")):
        cmd = bind(
            title,
            op,
            lambda mode=op: w.apply("track_audio", track=w.d[w.i]["track"], mode=mode),
        )
        cmd.setCheckable(True)
        w.mixes[op] = cmd
        cmd.setVisible(not w.nested)


def sync(w, c, editable, many):
    single = bool(editable and not many and "group" not in c)
    w.titlePanel.sync(c if c and not many and c["kind"] == "title" else None, single)
    w.matteAction.setEnabled(single and c["kind"] not in ("audio", "sound"))
    w.freiAction.setEnabled(w.matteAction.isEnabled())
    w.savePreset.setEnabled(bool(c and not many and c["fx"]))
    w.loadPreset.setEnabled(
        editable
        and all(w.d[i]["kind"] not in ("audio", "sound") for i in w.selection())
    )
    w.nestLayer.setEnabled(editable)
    w.expandLayer.setEnabled(single and c["kind"] == "compound")
    w.editLayer.setEnabled(
        single and c["kind"] in ("compound", "shape", "title", "sound")
    )
    w.editLayer.setText(
        "编辑子序列…" if c and c["kind"] == "compound" else "编辑图层内容…"
    )
    w.relinkAction.setEnabled(bool(c and c["kind"] not in layers.KINDS))
    w.adjustLayer.setEnabled(
        any(w.d[i]["kind"] not in ("audio", "sound") for i in w.selection())
    )
    for mode, cmd in w.mixes.items():
        name = "静音" if mode == "mute" else "独奏"
        cmd.setText(name + (f" T{c['track'] + 1}" if c else "当前轨道"))
        cmd.setChecked(bool(c and c["track"] in getattr(w.d, mode, [])))
        cmd.setEnabled(bool(c and not w.nested))


def png(w):
    paths = QFileDialog.getOpenFileNames(
        w, "导入 PNG 序列 · 按文件名自然排序，最多 120 张", "", "PNG (*.png)"
    )[0]
    if not paths:
        return
    hold, ok = QInputDialog.getInt(
        w, "导入 PNG 序列", f"{len(paths)} 张 · 每张占用帧数", 2, 1, 3
    )
    if ok:
        track = w.d[w.i]["track"] if w.d else 0
        start = max(
            (x["start"] + x["length"] for x in w.d if x["track"] == track), default=0
        )
        if w.apply("png_sequence", paths=paths, hold=hold, start=start, track=track):
            w.note(f"已添加 {len(paths)} 张 PNG · 每张 {hold} 帧 · 双击编辑子序列")


def create(w, kind):
    if w.playing:
        w.seek(w.f)
    doc = w.d
    targets = [doc[i] for i in w.selection()]
    if kind == "adjustment":
        start = min(x["start"] for x in targets)
        end = max(x["start"] + x["length"] for x in targets)
    else:
        start = w.f
        default = core.canvas.rate(doc) * 5
        end = (
            start + min(default, max(1, core.duration(doc) - start)) if doc else default
        )
    top = max(
        (
            x["track"]
            for x in doc
            if x["kind"] not in ("audio", "sound")
            and x["start"] < end
            and x["start"] + x["length"] > start
        ),
        default=-1,
    )
    count = core.track_count(doc)
    track = next(
        (
            t
            for t in range(top + 1, min(count + 1, 64))
            if t not in w.line.locked
            and not any(
                x["track"] == t
                and x["start"] < end
                and x["start"] + x["length"] > start
                for x in doc
            )
        ),
        None,
    )
    if track is None:
        w.note("上方没有可用轨道，请先解锁或腾出轨道")
        return
    if kind == "title":
        w.titlePanel.begin(track, start, end - start)
        return
    values = {} if kind in ("adjustment", "null") else shape_dialog(w)
    if (
        values is not None
        and w.d is doc
        and w.apply(
            "layer", kind=kind, track=track, start=start, length=end - start, **values
        )
    ):
        if kind == "adjustment":
            w.visuals.reveal()
            w.note(
                f"调整图层 T{track + 1} · 添加效果或调色，作用于此范围内所有下层画面"
            )
        else:
            w.note("双击编辑内容 · 在监视器拖动位置 · 拖动边缘调整时长")


def shape_dialog(w, source=None):
    kind = "shape"
    initial = source or {}
    dlg = QDialog(w)
    dlg.setWindowTitle(("编辑" if source else "添加") + layers.KINDS[kind])
    dlg.setMinimumWidth(384)
    layout = QVBoxLayout(dlg)
    layout.setContentsMargins(16, 16, 16, 16)
    layout.setSpacing(12)
    form = QFormLayout()
    form.setSpacing(8)
    layout.addLayout(form)
    readers = {}

    def row(name, key, field, reader):
        field.setAccessibleName(name)
        form.addRow(name, field)
        readers[key] = reader

    def number(name, key, value, a, b, unit):
        field = Number()
        field.setRange(a, b)
        field.set_unit(unit)
        field.setValue(initial.get(key, value))
        row(name, key, field, field.value)
        return field

    first = Choice()
    first.addItem("矩形", "rect")
    first.addItem("椭圆", "ellipse")
    first.setCurrentIndex(int(initial.get("shape") == "ellipse"))
    row("形状", "shape", first, first.currentData)
    number("画幅宽度", "width", 40, 1, 100, "%")
    number("画幅高度", "height", 40, 1, 100, "%")
    colors = QHBoxLayout()
    color = QLineEdit(initial.get("color", "#98C6E4"))
    color.setAccessibleName("颜色 HEX")
    colors.addWidget(color)
    choose = QPushButton("选择颜色…")
    choose.setAutoDefault(False)
    colors.addWidget(choose)
    form.addRow("颜色", colors)
    readers["color"] = color.text

    def select():
        value = QColorDialog.getColor(
            QColor(color.text()), dlg, "选择颜色", QColorDialog.DontUseNativeDialog
        )
        if value.isValid():
            color.setText(value.name().upper())

    choose.clicked.connect(select)
    status = label("", "muted")
    status.setWordWrap(True)
    status.setMinimumHeight(32)
    layout.addWidget(status)
    buttons = QDialogButtonBox(QDialogButtonBox.Cancel | QDialogButtonBox.Ok)
    ok = buttons.button(QDialogButtonBox.Ok)
    ok.setText("应用" if source else "添加")
    ok.setObjectName("confirm")
    buttons.button(QDialogButtonBox.Cancel).setText("取消")
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    footer = QHBoxLayout()
    layout.addLayout(footer)
    footer.addStretch()
    buttons.setLayoutDirection(Qt.RightToLeft)
    buttons.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    footer.addWidget(buttons)
    ok.setDefault(True)

    def values():
        return {k: get() for k, get in readers.items()}

    def validate():
        try:
            layers.validate(layers.new(kind, 0, 0, 1, **values()))
            status.setText("使用属性面板或监视器调整位置和大小。")
            ok.setEnabled(True)
        except ValueError as exc:
            ok.setEnabled(False)
            status.setText(str(exc))

    color.textChanged.connect(validate)
    validate()
    first.setFocus()
    result = values() if dlg.exec() and ok.isEnabled() else None
    dlg.deleteLater()
    return result


def expand(w):
    c = w.d[w.i]
    if (
        any(
            c.get(k)
            for k in (
                "keys",
                "motion",
                "fx",
                "fades",
                "angle",
                "x",
                "y",
                "matte",
                "look",
                "frei0r",
                "aex",
                "pivot",
            )
        )
        or core.color_active(c)
        or any(c[k] != 100 for k in ("opacity", "scale", "gain"))
    ) and (
        QMessageBox.question(
            w,
            "展开复合片段",
            "展开将移除外层变换、遮罩、调色、效果和声音设置。保留子序列内的编辑。继续吗？",
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        != QMessageBox.Yes
    ):
        return
    if w.apply("expand"):
        w.note("已展开为独立片段 · " + w.hint("undo", "恢复复合片段"))


def edit_content(w):
    if not w.editLayer.isEnabled() or w.line.drag or w.view.origin:
        return
    if w.playing:
        w.seek(w.f)
    c = w.d[w.i]
    if c["kind"] == "sound":
        import creative_ui

        creative_ui.show(w, "edit")
    elif c["kind"] == "compound":
        edit_sequence(w, c)
    elif c["kind"] == "title":
        if w.titlePanel.insert is not None:
            w.titlePanel.reset()
        elif w.titlePanel.source is not c:
            w.refresh()
        w.titlePanel.focus_text()
    else:
        values = shape_dialog(w, c)
        if values is not None and w.d and w.d[w.i] is c:
            w.apply("layer_style", **values)


def edit_sequence(w, c):
    # Embed a real Editor with its own history, jobs and recovery location.
    # No child commands touch the parent until the entire sequence validates.
    Editor = type(w)

    dlg = QDialog(w)
    dlg.setWindowTitle("编辑子序列 · " + c["path"])
    dlg.resize(w.size())
    layout = QVBoxLayout(dlg)
    layout.setContentsMargins(0, 0, 0, 8)
    inner = Editor(
        Path(w.tmp.name) / uuid4().hex, nested=True, preset_root=w.preset_root
    )
    inner.setWindowFlags(Qt.Widget)
    layout.addWidget(inner, 1)
    for gallery in w.titlePanel.galleries.values():
        dlg.finished.connect(gallery.reload)
    for cmd in inner.fileMenu.actions():
        if (
            cmd not in (inner.relinkAction, inner.pngSequence)
            and cmd is not inner.importAction
        ):
            cmd.setVisible(False)
    inner.aiAction.setVisible(False)
    inner.dialogueAction.setVisible(False)
    inner.captionAction.setVisible(False)
    for cmd in inner.line.pointActions.values():
        cmd.setVisible(False)
    for cmd in inner.line.markActions.values():
        cmd.setVisible(False)
    child = core.Project(
        c["children"], max(5, 1 + max(x["track"] for x in c["children"]))
    )
    child.fps = core.canvas.rate(w.d)
    child.aspect, child.fill = (
        w.d.aspect if hasattr(w.d, "aspect") else "16:9",
        getattr(w.d, "fill", False),
    )
    inner.replace(child, None, child)
    inner.seek(c["src"] + max(0, min(w.f - c["start"], c["length"] - 1)))
    row = QHBoxLayout()
    row.setContentsMargins(12, 0, 12, 0)
    info = label("子序列内可独立撤销。取消将放弃本次修改。", "muted")
    info.setWordWrap(True)
    row.addWidget(info, 1)
    buttons = QDialogButtonBox(QDialogButtonBox.Cancel | QDialogButtonBox.Ok)
    ok = buttons.button(QDialogButtonBox.Ok)
    ok.setText("应用到主时间轴" if not w.nested else "应用到上级序列")
    ok.setObjectName("confirm")
    buttons.button(QDialogButtonBox.Cancel).setText("取消")
    row.addWidget(buttons)
    layout.addLayout(row)

    def submit():
        if not w.d or w.d[w.i] is not c:
            info.setText("外层选区已变化，请取消后重新打开")
            return
        if inner.line.drag or inner.view.origin:
            info.setText("请先结束拖动")
            return
        try:
            core.edit(w.d, "replace_children", w.i, children=inner.d)
        except ValueError as exc:
            info.setText(str(exc))
            return
        if list(child) == list(inner.d) or w.apply(
            "replace_children", children=inner.d
        ):
            dlg.accept()

    buttons.accepted.connect(submit)
    buttons.rejected.connect(dlg.reject)
    inner.line.setFocus()
    from PySide6.QtCore import QTimer

    QTimer.singleShot(0, inner.fit)
    dlg.exec()
    inner.saved = inner.d
    inner.close()
    dlg.deleteLater()
