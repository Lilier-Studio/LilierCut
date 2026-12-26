"""Native effect menu and clip-scoped controls; all edits go through Editor.apply."""

from collections import Counter
from pathlib import Path

from PySide6.QtCore import QEvent, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import core
import effects
from curves import edit_interval
from theme import FOCUS, icon
from workspace import (
    Check,
    Choice,
    FocusedButton,
    GlassPanel,
    Header,
    Number,
    ParameterSlider,
    label,
    stack,
)


class Tool(QToolButton):
    def __init__(self, glyph, callback):
        super().__init__()
        self.setIcon(icon(glyph))
        self.setFocusPolicy(Qt.StrongFocus)
        self.clicked.connect(callback)

    def event(self, event):
        if event.type() == QEvent.ShortcutOverride and event.key() == Qt.Key_Space:
            event.accept()
            return True
        return super().event(event)


class EffectParameter(QWidget):
    """One parameter with a clip-local animation channel and frame-aware controls."""

    def __init__(self, w, key):
        super().__init__()
        self.w = w
        self.key = key
        self.instance = None
        _, self.spec = effects.PARAMETERS[key]
        p = self.spec
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 4)
        outer.setSpacing(4)
        layout = QHBoxLayout()
        layout.setSpacing(4)
        outer.addLayout(layout)
        self.diamond = Tool("key", self.toggle_key)
        layout.addWidget(self.diamond)
        title = QLabel(p.label)
        layout.addWidget(title)
        self.field = Number()
        title.setBuddy(self.field)
        self.field.setAccessibleName(p.label)
        self.field.setRange(p.minimum, p.maximum)
        self.field.set_unit(p.unit)
        self.field.setToolTip(f"{p.label}  {p.minimum}–{p.maximum} {p.unit} · Esc 还原")
        self.slider = ParameterSlider(w, self.field)
        layout.addWidget(self.slider, 1)
        self.field.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.field.setFixedWidth(78)
        layout.addWidget(self.field)
        self.reset = FocusedButton(icon("reset"), "")
        self.reset.setFixedSize(26, 26)
        self.reset.setObjectName("smallReset")
        self.reset.setAccessibleName("重置" + p.label)
        self.reset.setToolTip(f"恢复到 {p.default} {p.unit}")
        layout.addWidget(self.reset)

        self.animation = QWidget()
        bar = QHBoxLayout(self.animation)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(2)
        self.prev = Tool("left", lambda: self.jump(-1))
        self.count = QLabel()
        self.count.setAlignment(Qt.AlignCenter)
        self.next = Tool("right", lambda: self.jump(1))
        self.curve = Choice()
        self.curve.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        for mode, title in core.CURVES.items():
            self.curve.addItem(title, mode)
        self.curve.setPlaceholderText("分段")
        self.curve.activated.connect(self.set_curve)
        self.segment = FocusedButton("分段…")
        self.segment.clicked.connect(self.edit_segment)
        for item in (self.prev, self.count, self.next, self.curve, self.segment):
            bar.addWidget(item, 1 if item is self.curve else 0)
        outer.addWidget(self.animation)

        def change(value):
            if core.anchors(w.d[w.i], self.channel):
                w.apply(
                    "key",
                    frame=w.f,
                    channel=self.channel,
                    value=value,
                    merge=self.field.dragStart,
                )
            elif self.instance is None:
                w.apply(
                    "effect_param", merge=self.field.dragStart, key=key, value=value
                )
            else:
                w.apply(
                    "effect_param",
                    merge=self.field.dragStart,
                    instance=self.instance,
                    key=p.key,
                    value=value,
                )

        self.field.valueChanged.connect(change)
        self.reset.clicked.connect(lambda: self.field.setValue(p.default))
        self.hide()

    def select(self):
        self.w.choose_channel(self.channel)

    def toggle_key(self):
        self.select()
        self.w.toggleKey()

    def jump(self, direction):
        self.select()
        targets = [at for at in self.times if (at - self.w.f) * direction > 0]
        if targets:
            self.w.seek(min(targets, key=lambda at: abs(at - self.w.f)))
            self.w.line.follow()

    def set_curve(self):
        self.select()
        self.w.apply("curve", channel=self.channel, mode=self.curve.currentData())

    def edit_segment(self):
        self.select()
        edit_interval(self.w)

    def sync(self, row, editable, legacy=False):
        self.instance = None if legacy else row["id"]
        self.channel = effects.channel(row, self.spec)
        self.setEnabled(editable and row["enabled"])
        self.static = row["params"].get(self.spec.key, self.spec.default)
        self.times = core.keyframes(self.w.d[self.w.i], self.channel)
        self.animated = bool(core.anchors(self.w.d[self.w.i], self.channel))
        self.animation.setVisible(self.animated and row["enabled"])
        self.count.setText(f"{len(self.times)} 点")
        self.count.setToolTip("片段内的关键帧数量")
        name = self.field.accessibleName()
        for control, command in (
            (self.prev, "上一个关键帧"),
            (self.next, "下一个关键帧"),
            (self.curve, "全局插值"),
            (self.segment, "到下一关键帧的分段曲线"),
        ):
            control.setAccessibleName(name + " · " + command)
            control.setToolTip(control.accessibleName())
        with QSignalBlocker(self.curve):
            c = self.w.d[self.w.i]
            self.curve.setCurrentIndex(
                -1
                if c.get("intervals", {}).get(self.channel)
                else self.curve.findData(
                    c.get("curves", {}).get(self.channel, "linear")
                )
            )
        self.diamond.setProperty("marked", None)
        self.sync_frame(c, c["start"] <= self.w.f < c["start"] + c["length"])

    def sync_frame(self, clip, inside):
        frame = self.w.f
        marked = frame in self.times
        if self.diamond.property("marked") != marked:
            self.diamond.setProperty("marked", marked)
            self.diamond.setIcon(icon("marked" if marked else "key", FOCUS))
            name = (
                ("移除" if marked else "添加") + self.field.accessibleName() + "关键帧"
            )
            self.diamond.setAccessibleName(name)
            self.diamond.setToolTip(name + " · 播放头需在片段内")
        self.diamond.setEnabled(inside)
        self.prev.setEnabled(bool(self.times and frame > self.times[0]))
        self.next.setEnabled(bool(self.times and frame < self.times[-1]))
        self.segment.setEnabled(marked and frame != self.times[-1])
        self.field.setEnabled(inside or not self.animated)
        value = (
            core.value_at(clip, frame, self.channel) if self.animated else self.static
        )
        if self.field.value() != value:
            with QSignalBlocker(self.field):
                self.field.setValue(value)
        self.slider.sync()
        self.reset.setEnabled(self.field.isEnabled() and value != self.spec.default)


class EffectRow(QWidget):
    """The name is a drag handle; the two arrow buttons are keyboard alternatives."""

    def __init__(self, panel, row):
        super().__init__()
        self.panel = panel
        self.uid = row["id"]
        self.spec = effects.BY_ID[row["type"]]
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(2)
        self.toggle = Check()
        self.toggle.setFixedSize(24, 26)
        self.toggle.clicked.connect(lambda on: self.edit("effect_enable", enabled=on))
        head.addWidget(self.toggle)
        self.fold = Tool("down", self.collapse)
        policy = self.fold.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.fold.setSizePolicy(policy)
        self.fold.setVisible(bool(self.spec.parameters))
        head.addWidget(self.fold)
        self.name = label("", "section")
        self.name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.name.setCursor(Qt.OpenHandCursor)
        self.name.setToolTip("拖到其他效果上调整顺序，也可用上移、下移按钮")
        self.name.setFocusPolicy(Qt.ClickFocus)
        self.name.installEventFilter(self)
        head.addWidget(self.name, 1)
        self.up = Tool("moveUp", lambda: self.move_to(self.index - 1))
        self.down = Tool("moveDown", lambda: self.move_to(self.index + 1))
        self.remove = Tool("delete", lambda: self.edit("effect_remove"))
        for button in (self.up, self.down, self.remove):
            head.addWidget(button)
        layout.addLayout(head)
        if self.spec in effects.STUDIO:
            from resource_ui import period

            self.period = FocusedButton()
            self.period.clicked.connect(lambda: period(self))
            layout.addWidget(self.period)
        self.fields = []
        for p in self.spec.parameters:
            field = EffectParameter(panel.w, self.spec.id + "." + p.key)
            self.fields.append(field)
            layout.addWidget(field)
        self.collapsed = False

    def collapse(self):
        self.collapsed = not self.collapsed
        self.update_fold()

    def update_fold(self):
        verb = "展开" if self.collapsed else "折叠"
        self.fold.setAccessibleName(verb + self.name.text() + "参数")
        self.fold.setToolTip(self.fold.accessibleName())
        self.fold.setIcon(icon("right" if self.collapsed else "down"))
        for field in self.fields:
            field.setVisible(not self.collapsed)

    def sync(self, row, index, count, editable, legacy):
        self.index = index
        if self.spec in effects.STUDIO:
            self.span = row.get("span")
            base = core.offset(self.panel.w.d[self.panel.w.i])
            self.period.setText(
                "作用区间 · 整段…"
                if not self.span
                else f"片段内 {self.span[0] - base}–{self.span[1] - base - 1} 帧…"
            )
            self.period.setEnabled(row["enabled"])
        self.setEnabled(editable)
        title = f"{index + 1}  {self.spec.name}"
        self.name.setText(title if row["enabled"] else title + "（已关闭）")
        self.name.setToolTip(self.name.text() + " · 拖到目标行排序，Esc 取消")
        self.name.setAccessibleName(self.name.text())
        self.toggle.setChecked(row["enabled"])
        self.up.setEnabled(index > 0)
        self.down.setEnabled(index + 1 < count)
        for button, verb in (
            (self.toggle, "启用或关闭"),
            (self.up, "上移"),
            (self.down, "下移"),
            (self.remove, "删除"),
        ):
            button.setAccessibleName(verb + title)
            button.setToolTip(verb + title)
        self.remove.setToolTip(self.panel.w.hint("remove_effect", "删除" + title))
        for field in self.fields:
            field.field.setAccessibleName(title + " · " + field.spec.label)
            field.reset.setAccessibleName("重置" + title + " · " + field.spec.label)
            field.slider.setAccessibleName(field.field.accessibleName())
            field.sync(row, editable, legacy)
        self.update_fold()

    def edit(self, op, **args):
        if not self.panel.w.apply(op, instance=self.uid, **args):
            self.panel.w.refresh()
        elif op == "effect_remove":
            rows = self.panel.rows
            target = (
                rows[min(self.index, len(rows) - 1)].toggle
                if rows
                else self.panel.w.line
            )
            target.setFocus()
            self.panel.w.note(
                "已移除" + self.spec.name + " · " + self.panel.w.hint("undo", "撤销")
            )

    def move_to(self, index):
        self.edit("effect_move", index=index)
        self.panel.scroll.ensureWidgetVisible(self)

    def eventFilter(self, obj, event):
        if obj is self.name and self.isEnabled():
            if (
                event.type() == QEvent.MouseButtonPress
                and event.button() == Qt.LeftButton
            ):
                self.name.setFocus()
                self.panel.drag = (self, event.globalPosition().toPoint())
                return True
            if self.panel.drag and self.panel.drag[0] is self:
                if event.type() in (QEvent.FocusOut, QEvent.Hide, QEvent.UngrabMouse):
                    self.panel.cancel_drag()
                elif (
                    event.type() == QEvent.ShortcutOverride
                    and event.key() == Qt.Key_Escape
                ):
                    event.accept()
                    return True
                elif event.type() == QEvent.KeyPress and event.key() == Qt.Key_Escape:
                    self.panel.cancel_drag()
                    return True
                elif event.type() in (QEvent.MouseMove, QEvent.MouseButtonRelease):
                    pos = event.globalPosition().toPoint()
                    target = self.panel.drop_target(pos)
                    if event.type() == QEvent.MouseButtonRelease:
                        self.panel.cancel_drag()
                        if target and event.button() == Qt.LeftButton:
                            self.move_to(target.index)
                    return True
        return super().eventFilter(obj, event)


class EffectPanel(GlassPanel):
    def __init__(self, w, right):
        super().__init__("inspector")
        self.w = w
        self.rows = []
        self.drag = None
        self.target = None
        self.setMinimumWidth(282)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)
        self.title = label("", "section")
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        layout.addWidget(self.title)
        self.available = False
        self.has_content = False
        self.right = right
        self.message = label("", "")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.scroll = QScrollArea()
        box, self.form = stack()
        self.form.setSpacing(8)
        self.form.setAlignment(Qt.AlignTop)
        self.scroll.setWidget(box)
        self.scroll.setWidgetResizable(True)
        layout.addWidget(self.scroll, 1)
        self.dock = w.dock("效果控制", self, Qt.RightDockWidgetArea)
        Header("效果控制", "fx", self.dock)
        w.tabifyDockWidget(right, self.dock)
        right.raise_()
        self.dock.hide()
        self.legacy = FocusedButton()
        self.legacy.clicked.connect(self.edit_legacy)
        self.legacy.setToolTip("调整旧工程的滤镜强度、按住对比或移除")
        layout.addWidget(self.legacy)
        self.legacy.hide()

    def edit_legacy(self):
        import creative_ui

        creative_ui.show(self.w, "look")

    def restore(self):
        if not self.has_content:
            self.dock.hide()
        elif self.dock.isHidden():
            self.dock.show()

    def event(self, event):
        if event.type() in (QEvent.ShortcutOverride, QEvent.KeyPress):
            key = QKeySequence(event.keyCombination()).toString()
            keys = self.w.shortcuts.keys
            if not key or key not in (keys["delete"], keys["remove_effect"]):
                return super().event(event)
            focus = QApplication.focusWidget()
            row = next(
                (
                    r
                    for r in self.rows
                    if focus in (r.toggle, r.up, r.down, r.remove, r.fold, r.name)
                ),
                None,
            )
            if row is None and key != keys["delete"]:
                return super().event(event)
            if event.type() == QEvent.ShortcutOverride:
                event.accept()
                return True
            if (
                row
                and row.isEnabled()
                and not event.isAutoRepeat()
                and key == keys["remove_effect"]
            ):
                row.edit("effect_remove")
            return True
        return super().event(event)

    def mark_target(self, target):
        if self.target is target:
            return
        for row in (self.target, target):
            if row:
                row.name.setObjectName("dropEffect" if row is target else "section")
                row.name.style().unpolish(row.name)
                row.name.style().polish(row.name)
                row.name.update()
        self.target = target

    def cancel_drag(self):
        if self.drag:
            self.drag[0].name.setCursor(Qt.OpenHandCursor)
            self.drag = None
            self.mark_target(None)

    def drop_target(self, pos):
        source, start = self.drag
        viewport = self.scroll.viewport()
        target = None
        if (
            (pos - start).manhattanLength() >= QApplication.startDragDistance()
            and viewport.rect().contains(viewport.mapFromGlobal(pos))
        ):
            target = next(
                (
                    r
                    for r in self.rows
                    if r is not source and r.rect().contains(r.mapFromGlobal(pos))
                ),
                None,
            )
        self.mark_target(target)
        source.name.setCursor(Qt.ClosedHandCursor if target else Qt.ForbiddenCursor)
        return target

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_title()

    def update_title(self):
        name = Path(self.title.toolTip()).name or "未选择片段"
        self.title.setText(
            self.title.fontMetrics().elidedText(name, Qt.ElideMiddle, self.width() - 16)
        )

    def reveal(self):
        if not self.has_content:
            return
        self.dock.show()
        self.dock.raise_()

    def reveal_channel(self, channel):
        for row in self.rows:
            if any(field.channel == channel for field in row.fields):
                self.reveal()
                row.collapsed = False
                row.update_fold()
                QTimer.singleShot(
                    0, row, lambda r=row: self.scroll.ensureWidgetVisible(r, 0, 4)
                )
                break

    def sync_frame(self, clip, inside):
        for row in self.rows:
            for field in row.fields:
                if field.animated or field.diamond.isEnabledTo(field) != inside:
                    field.sync_frame(clip, inside)

    def append(self, key, **options):
        if not self.available:
            self.w.note(self.reason)
            return
        if self.w.apply("effect_add", type_id=key, **options):
            self.reveal()
            row = self.rows[-1]
            QTimer.singleShot(
                0, row, lambda: self.scroll.ensureWidgetVisible(row, 0, 4)
            )
            self.w.note("已添加" + row.spec.name + " · " + self.w.hint("undo", "撤销"))

    def sync(self, clip, editable):
        self.cancel_drag()
        reason = ""
        if not clip:
            reason = "请先选择视频或图片片段"
        elif len(self.w.selection()) != 1:
            reason = "请单选一个片段，编组片段需先解组"
        elif not editable:
            reason = "轨道已锁定，请先解锁"
        elif clip["kind"] in ("audio", "sound"):
            reason = "音频片段不支持画面效果"
        if clip and clip["kind"] == "null":
            reason = "空对象不输出画面"
        allowed = not reason
        self.available = allowed
        self.reason = reason
        self.title.setToolTip(clip["path"] if clip else "")
        self.update_title()
        data = effects.instances(clip) if clip and len(self.w.selection()) == 1 else []
        self.w.filters.sync_applied(data)
        self.w.visuals.sync_applied(data)
        counts = Counter(r["type"] for r in data)
        look = clip.get("look") if clip and len(self.w.selection()) == 1 else None
        if look:
            from creative import LOOKS

            self.legacy.setText(
                f"经典滤镜 · {LOOKS[look['id']][0]}  {look['strength']}%  ·  调整…"
            )
        self.legacy.setVisible(bool(look))
        self.legacy.setEnabled(allowed)
        self.message.setText(reason)
        self.message.setVisible(bool(reason))
        present = bool(data or look)
        if self.has_content != present:
            self.has_content = present
            if present:
                self.dock.show()
            else:
                active = not self.dock.visibleRegion().isEmpty()
                self.dock.hide()
                if active and not self.right.isHidden() and not self.right.isFloating():
                    self.right.raise_()
        self.dock.toggleViewAction().setEnabled(present)
        previous = {(r.uid, r.spec.id): r for r in self.rows}
        self.rows = []
        for i, item in enumerate(data):
            row = previous.pop((item["id"], item["type"]), None)
            if row is None:
                row = EffectRow(self, item)
            if self.form.indexOf(row) != i:
                self.form.insertWidget(i, row)
            legacy = not effects.is_stack(clip) and counts[row.spec.id] == 1
            row.sync(item, i, len(data), allowed, legacy)
            self.rows.append(row)
        self.w.fxParams = {
            field.key: field
            for row in self.rows
            for field in row.fields
            if counts[row.spec.id] == 1
        }
        for row in previous.values():
            self.form.removeWidget(row)
            row.hide()
            row.deleteLater()
