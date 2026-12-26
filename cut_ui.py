"""Timeline edit modes and keyboard alternative to edge and insertion drags."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QVBoxLayout,
)

from core import edit, track_count
from timeline import tc
from workspace import Choice, Number, action, label
from shortcuts import tip

MODES = (
    ("normal", "常规剪辑", "独立移动和裁边"),
    ("ripple_trim", "波纹裁剪", "拖动边缘改变时长，同轨后续片段跟随"),
    ("roll", "滚动编辑", "拖动相邻片段的切点，两段总长不变"),
    ("magnetic", "磁性编辑", "拖动插入，裁边和删除自动波纹"),
)


def sync_hints(w):
    lines = []
    for i, cmd in enumerate(w.cutModes):
        info = MODES[i][2]
        if i == 0:
            info += " · " + tip(w.editBtns[3], "波纹删除")
        if i == 3:
            info += " · " + tip(w.cutModes[0], "恢复常规")
        w.cutMode.setItemText(i, tip(cmd))
        w.cutMode.setItemData(i, info, Qt.ToolTipRole)
        lines.append(f"{tip(cmd)} · {info}")
    w.cutMode.setToolTip("\n".join(lines))


class ModeChoice(Choice):
    def wheelEvent(self, event):
        # Avoid changing the behavior of Delete while scrolling past the toolbar.
        event.ignore()


def install(w, tools):
    w.cutMode = ModeChoice()
    w.cutMode.setAccessibleName("时间轴剪辑模式")
    w.cutMenu = w.editMenu.addMenu("时间轴剪辑模式")
    w.cutModes = []
    group = QActionGroup(w.cutMenu)
    for index, (op, name, _) in enumerate(MODES):
        w.cutMode.addItem(name, op)
        cmd = action(w.cutMenu, name, op, lambda j=index: w.cutMode.setCurrentIndex(j))
        cmd.setCheckable(True)
        cmd.setAutoRepeat(False)
        cmd.setShortcutContext(Qt.WidgetShortcut)
        group.addAction(cmd)
        w.line.addAction(cmd)
        w.cutModes.append(cmd)
    w.cutModes[0].setChecked(True)
    w.cutMode.setMinimumWidth(114)
    tools.addWidget(w.cutMode)
    w.cutAction = action(w.editMenu, "精确裁剪与插入…", "precise", lambda: precise(w))
    w.cutAction.setShortcutContext(Qt.WidgetShortcut)
    w.cutAction.setAutoRepeat(False)
    w.line.addAction(w.cutAction)

    def changed(index):
        if w.line.drag:
            w.line.cancel_drag()
        w.cutModes[index].setChecked(True)
        w.refresh()
        w.note(
            w.cutMode.currentData(Qt.ToolTipRole) + " · " + tip(w.cutAction, "精确输入")
        )

    w.cutMode.currentIndexChanged.connect(changed)
    w.cutMode.activated.connect(lambda: w.line.setFocus())


def precise(w):
    if not w.cutAction.isEnabled() or w.line.drag or w.view.origin:
        return
    doc, i = w.d, w.i
    clip = doc[i]
    if w.playing:
        w.seek(w.f)
    dlg = QDialog(w)
    dlg.setWindowTitle("精确裁剪与插入")
    dlg.setMinimumWidth(396)
    layout = QVBoxLayout(dlg)
    layout.setContentsMargins(16, 16, 16, 16)
    layout.setSpacing(8)
    layout.addWidget(
        label(
            f"T{clip['track'] + 1}    {tc(clip['start'], w.d)}    ·    {clip['length']} 帧",
            "section",
        )
    )
    form = QFormLayout()
    form.setSpacing(8)
    layout.addLayout(form)
    mode, side = Choice(), Choice()
    for op, name, _ in MODES[1:]:
        mode.addItem("磁性插入" if op == "magnetic" else name, op)
    mode.setCurrentIndex(max(0, w.cutMode.currentIndex() - 1))
    side.addItem("右边缘", "right")
    side.addItem("左边缘", "left")
    delta, track, frame = Number(), Number(), Number()
    for name, field in (
        ("操作", mode),
        ("边缘", side),
        ("偏移帧数", delta),
        ("目标轨道", track),
        ("落点帧", frame),
    ):
        field.setAccessibleName(name)
        form.addRow(name, field)
        if isinstance(field, Number):
            field.setKeyboardTracking(True)
            field.setRange(-9999999 if field is delta else 0, 9999999)
    track.setRange(1, track_count(doc))
    track.setValue(clip["track"] + 1)
    frame.setValue(w.f)
    tip = QLabel()
    tip.setWordWrap(True)
    tip.setMinimumHeight(42)
    layout.addWidget(tip)
    status = label("", "section")
    status.setWordWrap(True)
    status.setMinimumHeight(42)
    status.setObjectName("cutStatus")
    layout.addWidget(status)
    buttons = QDialogButtonBox(QDialogButtonBox.Cancel | QDialogButtonBox.Ok)
    ok = buttons.button(QDialogButtonBox.Ok)
    ok.setText("应用")
    ok.setObjectName("confirm")
    buttons.button(QDialogButtonBox.Cancel).setText("取消")
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    layout.addWidget(buttons)

    def request():
        if mode.currentData() == "magnetic":
            return "magnetic_move", {"track": track.value() - 1, "frame": frame.value()}
        return mode.currentData(), {"side": side.currentData(), "delta": delta.value()}

    def update():
        op, args = request()
        insert = op == "magnetic_move"
        for field in (track, frame, side, delta):
            form.setRowVisible(field, insert == (field in (track, frame)))
        if insert:
            tip.setText("前半段插到片段之前，后半段插到片段之后。\n空轨从第 0 帧开始。")
        elif op == "roll":
            tip.setText("正数向后移切点，负数向前移。\n两段总长不变。")
        else:
            tip.setText(
                "正数向后移动边缘，负数向前移动。\n片段起点固定，同轨后续片段跟随。"
            )
        ok.setEnabled(False)
        try:
            if args.get("track") in w.line.locked or clip["track"] in w.line.locked:
                raise ValueError("轨道已锁定，请先解锁")
            after = edit(doc, op, i, **args)
            if after == doc:
                raise ValueError(
                    "落点未改变片段顺序" if insert else "请输入非零偏移帧数"
                )
            c = after[i]
            changed = sum(x != y for x, y in zip(doc, after))
            status.setText(
                f"T{c['track'] + 1}    {tc(c['start'], w.d)}  –  {tc(c['start'] + c['length'] - 1, w.d)}\n"
                f"当前段 {c['length']} 帧    ·    影响 {changed} 段"
            )
            ok.setEnabled(True)
        except ValueError as exc:
            status.setText(str(exc))
        for field in (side, delta, track, frame):
            field.setAccessibleDescription(status.text())

    for field in (mode, side):
        field.currentIndexChanged.connect(update)
    for field in (delta, track, frame):
        field.valueChanged.connect(update)
    update()
    focus = frame if mode.currentData() == "magnetic" else delta
    focus.setFocus()
    focus.selectAll()
    if dlg.exec() and ok.isEnabled():
        if w.d is doc and w.i == i and w.selection() == {i}:
            op, args = request()
            w.apply(op, **args)
        else:
            w.note("选区已变化，请重新选择片段")
    dlg.deleteLater()
